"""Externe Gäste: Eintragen durch das Team, öffentlicher Anmeldelink mit Double-Opt-in, Gast-Seite (ADR 0013).

Gäste haben keinen Benutzer. Ihr geheimer Schlüssel (``Guest.token``) öffnet die Gast-Seite; jede Mail enthält den
Link. Nachrichten an Gäste gehen immer per Mail.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import Max
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from portal.accounts.models import User
from portal.core import audit

from . import calendar, services
from .models import Event, Guest, Occurrence, Participation, ParticipationStatus

log = logging.getLogger(__name__)

PENDING_HOURS = 24
KEEP_DAYS = 90


def _token() -> str:
    return secrets.token_urlsafe(24)


# Anmeldelink der Veranstaltung


def enable_link(event: Event) -> str:
    if not event.guest_token:
        event.guest_token = _token()
        event.save(update_fields=["guest_token"])
    return event.guest_token


def renew_link(event: Event) -> str:
    """Neuer Anmeldelink, z. B. wenn der alte in falsche Hände geraten ist; der alte gilt nicht mehr."""
    event.guest_token = _token()
    event.save(update_fields=["guest_token"])
    return event.guest_token


def event_for_link(token: str) -> Event | None:
    if not token:
        return None
    return Event.objects.filter(guest_token=token, guests_welcome=True).first()


def open_occurrences(event: Event, now: datetime | None = None) -> list[Occurrence]:
    """Kommende Termine mit offener Anmeldung, zu denen sich Gäste selbst anmelden können."""
    now = now or timezone.now()
    rows = event.occurrences.filter(starts_at__gt=now, cancelled_at__isnull=True).select_related("event")
    return [occurrence for occurrence in rows if services.window(occurrence, now) == "open"]


# Anmelden


def _check(occurrence: Occurrence, guest: Guest) -> None:
    if occurrence.is_cancelled:
        raise services.RegistrationError("Der Termin ist abgesagt.")
    if services.window(occurrence) != "open":
        raise services.RegistrationError("Die Anmeldung zu diesem Termin ist nicht offen.")
    if services.match_occurrence(occurrence, guest) == services.Match.NO and not services.is_recommendation(occurrence):
        raise services.RegistrationError(f"{occurrence.event.title} passt leider nicht zu {guest.first_name}.")


def _off_target(occurrence: Occurrence, guest: Guest) -> bool:
    """Über den Link außerhalb einer empfohlenen Zielgruppe angemeldet (ADR 0019)."""
    return services.match_occurrence(occurrence, guest) == services.Match.NO


def _status(occurrence: Occurrence) -> ParticipationStatus:
    capacity = occurrence.event.capacity
    full = capacity is not None and services.registered_count(occurrence) >= capacity
    return ParticipationStatus.WAITLIST if full else ParticipationStatus.REGISTERED


@transaction.atomic
def register(event: Event, data: dict[str, Any], occurrences: Iterable[Occurrence], *, by: User | None = None) -> Guest:
    """Gast anlegen und für Termine anmelden.

    - Über den öffentlichen Link (``by`` leer): nur offene, passende Termine; die Anmeldung gilt erst nach der
      Bestätigung per Mail.
    - Vom Team (``by``): sofort gültig, auch nach dem Anmeldeschluss und über die Höchstzahl hinaus (Ausnahme).
    """
    occurrences = list(occurrences)
    if not occurrences:
        raise services.RegistrationError("Bitte wähle mindestens einen Termin.")
    if by is None and not event.guests_welcome:
        raise services.RegistrationError("Für diese Veranstaltung ist keine Anmeldung von Gästen möglich.")
    now = timezone.now()
    guest = Guest(event=event, token=_token(), consent_at=now, created_by=by, **data)
    if by is not None:
        guest.confirmed_at = now
    for occurrence in occurrences:
        if occurrence.event_id != event.pk:
            raise services.RegistrationError("Der Termin gehört nicht zu dieser Veranstaltung.")
        if by is None:
            _check(occurrence, guest)
        elif occurrence.is_cancelled:
            raise services.RegistrationError("Der Termin ist abgesagt.")
    guest.save()
    role = services.default_role()
    for occurrence in occurrences:
        Participation.objects.create(
            occurrence=occurrence,
            guest=guest,
            role=role,
            status=ParticipationStatus.REGISTERED if by else ParticipationStatus.PENDING,
            registered_by=by,
            exception_by=by,
            off_target=by is None and _off_target(occurrence, guest),
            weight=guest.weight,
        )
    log.info("Gast %s für %s Termine von %s", guest.pk, len(occurrences), "Team" if by else "Link")
    how = "von den Übungsleitern eingetragen" if by else "über den Link angemeldet, noch unbestätigt"
    audit.log(
        by, audit.Area.EVENTS, "guest_register", f"Gast {guest.display_name} für {event.title} {how}", guest=guest
    )
    transaction.on_commit(lambda: send_welcome(guest) if by else send_confirm_request(guest))
    return guest


@transaction.atomic
def confirm(guest: Guest) -> None:
    """Double-Opt-in: Erst jetzt zählen die Anmeldungen (bei vollem Termin: Warteliste)."""
    if guest.confirmed_at:
        return
    now = timezone.now()
    # Bedingt schreiben: Doppelklick oder Link-Vorabruf bestätigen nur einmal (und schicken eine Mail).
    if not Guest.objects.filter(pk=guest.pk, confirmed_at__isnull=True).update(confirmed_at=now):
        guest.refresh_from_db(fields=["confirmed_at"])
        return
    guest.confirmed_at = now
    audit.log(
        None, audit.Area.EVENTS, "guest_confirm", f"Gast {guest.display_name} hat die Anmeldung bestätigt", guest=guest
    )
    for participation in guest.participations.filter(status=ParticipationStatus.PENDING).select_related(
        "occurrence__event"
    ):
        participation.status = _status(participation.occurrence)
        participation.save(update_fields=["status", "updated_at"])
        if participation.off_target:
            _notify_off_target(participation)
    transaction.on_commit(lambda: send_welcome(guest))  # mit den Terminen als ICS-Anhang


def _notify_off_target(participation: Participation) -> None:
    transaction.on_commit(lambda: services.notices.off_target(participation))


@transaction.atomic
def add(guest: Guest, occurrence: Occurrence) -> Participation:
    """Der Gast meldet sich auf seiner Seite für einen weiteren Termin an."""
    if occurrence.event_id != guest.event_id:
        raise services.RegistrationError("Der Termin gehört nicht zu dieser Veranstaltung.")
    _check(occurrence, guest)
    existing = guest.participations.filter(occurrence=occurrence).first()
    if existing and existing.is_active:
        return existing
    participation, _ = Participation.objects.update_or_create(
        occurrence=occurrence,
        guest=guest,
        defaults={
            "role": services.default_role(),
            "status": _status(occurrence) if guest.confirmed_at else ParticipationStatus.PENDING,
            "weight": guest.weight,
            "off_target": _off_target(occurrence, guest),
            "created_at": timezone.now(),
        },
    )
    if participation.off_target and guest.confirmed_at:
        _notify_off_target(participation)
    if guest.confirmed_at:
        transaction.on_commit(lambda: send_added(participation))
    audit.log(
        None,
        audit.Area.EVENTS,
        "guest_add",
        f"Gast {guest.display_name} hat sich für {occurrence.event.title} am "
        f"{timezone.localtime(occurrence.starts_at):%d.%m.%Y} angemeldet",
        guest=guest,
    )
    return participation


def unregister(participation: Participation) -> None:
    """Der Gast meldet sich ab – bis zum Anmeldeschluss."""
    if services.window(participation.occurrence) == "closed":
        raise services.RegistrationError("Nach dem Anmeldeschluss sag bitte direkt beim Trainer Bescheid.")
    was_registered = participation.status == ParticipationStatus.REGISTERED
    participation.status = ParticipationStatus.CANCELLED
    participation.save(update_fields=["status", "updated_at"])
    audit.log(
        None,
        audit.Area.EVENTS,
        "guest_unregister",
        f"Gast {participation.person.display_name} hat sich von {participation.occurrence.event.title} am "
        f"{timezone.localtime(participation.occurrence.starts_at):%d.%m.%Y} abgemeldet",
        guest=participation.guest_id,
    )
    if was_registered:
        services.promote(participation.occurrence)


def update(guest: Guest, data: dict[str, Any]) -> None:
    fields = list(data)
    before = audit.snapshot(guest, fields)
    for name, value in data.items():
        setattr(guest, name, value)
    guest.save()
    changes = audit.diff(before, audit.snapshot(guest, fields), audit.labels_for(Guest, fields))
    if changes:
        audit.log(
            None,
            audit.Area.EVENTS,
            "guest_update",
            f"Gast {guest.display_name} hat seine Angaben geändert: {', '.join(changes)}",
            guest=guest,
            changes=changes,
        )
    if "weight" in data:
        guest.participations.filter(occurrence__starts_at__gt=timezone.now()).update(weight=guest.weight)


# Aufräumen


def expire_pending(now: datetime | None = None) -> int:
    """Unbestätigte Anmeldungen verfallen nach 24 Stunden; der Gast wird mit ihnen gelöscht."""
    now = now or timezone.now()
    stale = Guest.objects.filter(confirmed_at__isnull=True, created_at__lt=now - timedelta(hours=PENDING_HOURS))
    return _delete(stale, "unbestätigt nach 24 Stunden")


def _delete(guests: Any, reason: str) -> int:
    """Gäste mit ihren Protokolleinträgen löschen; übrig bleibt nur die Anzahl (ADR 0015)."""
    ids = list(guests.values_list("pk", flat=True))
    if not ids:
        return 0
    for guest_id in ids:
        audit.forget_guest(guest_id)
    Guest.objects.filter(pk__in=ids).delete()
    audit.log(None, audit.Area.PRIVACY, "guests_deleted", f"{len(ids)} Gäste gelöscht ({reason})")
    return len(ids)


def cleanup(now: datetime | None = None) -> int:
    """Gastdaten 90 Tage nach dem letzten Termin des Gastes löschen."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = Guest.objects.annotate(last=Max("participations__occurrence__ends_at")).filter(last__lt=cutoff)
    count = _delete(old, f"{KEEP_DAYS} Tage nach dem letzten Termin")
    if count:
        log.info("%s Gäste gelöscht (letzter Termin vor mehr als %s Tagen)", count, KEEP_DAYS)
    return count


# Mails


def page_url(guest: Guest) -> str:
    return settings.BASE_URL + reverse("guest_page", args=[guest.token])


def send_mail(guest: Guest, title: str, body: str, *, dates: Iterable[Participation] = ()) -> None:
    """Mail an den Gast; mit ``dates`` hängt ``termine.ics`` für die Kalender-App an (ADR 0033)."""
    dates = list(dates)
    context = {"guest": guest, "title": title, "body": body, "url": page_url(guest), "ics": bool(dates)}
    message = EmailMultiAlternatives(
        subject=settings.EMAIL_SUBJECT_PREFIX + title,
        body=render_to_string("events/email/guest.txt", context),
        to=[guest.email],
    )
    message.attach_alternative(render_to_string("events/email/guest.html", context), "text/html")
    if dates:
        message.attach("termine.ics", calendar.guest_ics(dates, page_url(guest)), "text/calendar; charset=utf-8")
    message.send()


def _active(guest: Guest) -> list[Participation]:
    rows = guest.participations.filter(status__in=services.ACTIVE).select_related("occurrence__event", "role")
    return list(rows.order_by("occurrence__starts_at"))


def _dates(guest: Guest) -> str:
    rows = guest.participations.exclude(status=ParticipationStatus.CANCELLED).select_related("occurrence")
    return ", ".join(
        f"{timezone.localtime(p.occurrence.starts_at):%d.%m.%Y um %H:%M} Uhr" for p in rows.order_by("occurrence")
    )


def send_confirm_request(guest: Guest) -> None:
    send_mail(
        guest,
        f"Bitte bestätigen: {guest.event.title}",
        f"Danke für deine Anmeldung zu {guest.event.title} ({_dates(guest)}). Bitte bestätige sie innerhalb von "
        f"{PENDING_HOURS} Stunden über den Link – erst dann ist dein Platz reserviert. Hast du dich nicht angemeldet, "
        "ignoriere diese Mail einfach; die Daten werden dann gelöscht.",
    )


def send_welcome(guest: Guest) -> None:
    dates = _active(guest)
    if dates and all(p.status == ParticipationStatus.WAITLIST for p in dates):
        subject = f"Warteliste: {guest.event.title}"
        text = f"Du stehst für {guest.event.title} auf der Warteliste ({_dates(guest)}). Wird ein Platz frei, rückst "
        text += "du automatisch nach und bekommst eine Mail."
    else:
        subject = f"Angemeldet: {guest.event.title}"
        text = f"Du bist für {guest.event.title} angemeldet ({_dates(guest)})."
    text += " Über den Link siehst du deine Anmeldung und deine Daten und kannst sie ändern oder absagen."
    send_mail(guest, subject, text, dates=dates)


def send_added(participation: Participation) -> None:
    """Bestätigung, wenn sich ein bestätigter Gast auf seiner Seite für einen weiteren Termin anmeldet."""
    guest, occurrence = participation.guest, participation.occurrence
    if guest is None:
        return
    when = f"{timezone.localtime(occurrence.starts_at):%d.%m.%Y um %H:%M} Uhr"
    waitlist = participation.status == ParticipationStatus.WAITLIST
    send_mail(
        guest,
        f"{'Warteliste' if waitlist else 'Angemeldet'}: {occurrence.event.title} am "
        f"{timezone.localtime(occurrence.starts_at):%d.%m.}",
        f"Du bist für {occurrence.event.title} am {when} "
        + ("auf der Warteliste. Wird ein Platz frei, rückst du automatisch nach." if waitlist else "angemeldet."),
        dates=[participation],
    )


def notify(occurrence: Occurrence, title: str, body: str) -> None:
    """Absage oder Änderung eines Termins an seine Gäste (per Mail, nach dem Commit)."""
    for guest in services.participant_guests(occurrence):
        transaction.on_commit(lambda guest=guest: _send_change(guest, occurrence, title, body))  # type: ignore[misc]


def _send_change(guest: Guest, occurrence: Occurrence, title: str, body: str) -> None:
    """Absage oder Änderung mit dem aktuellen Stand des Termins im Anhang (gleiche UID ersetzt den Eintrag)."""
    dates = guest.participations.filter(occurrence=occurrence).select_related("occurrence__event", "role")
    send_mail(guest, title, body, dates=dates)


def run_periodic() -> None:
    expire_pending()


def run_daily() -> None:
    cleanup()


def register_all() -> None:
    from portal.core import scheduler

    scheduler.register_periodic(run_periodic)
    scheduler.register_daily(run_daily)
