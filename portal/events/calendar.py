"""Persönliches Kalender-Abo: die Termine eines Mitglieds als ICS-Datei für die Kalender-App (ADR 0032).

Je Benutzer und eigenem Mitglied (eigenes Profil, Kinder unter 18) gibt es einen eigenen Link mit geheimem Schlüssel.
Die Kalender-App ruft ihn selbst in ihrem Takt ab; ein Login ist dafür nicht möglich. Im Abo stehen Anmeldungen,
auch auf der Warteliste, und Einteilungen als Übungsleiter der letzten 180 Tage und alle kommenden. Abgesagte Termine
bleiben als „abgesagt“ stehen, abgemeldete verschwinden. Daten anderer Personen stehen nicht darin.

Dazu kommen kommende Termine von Veranstaltungen, denen das Mitglied folgt, als „unter Vorbehalt“ (ADR 0033), und die
ICS-Anhänge für Mails an externe Teilnehmer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar
from icalendar import Event as CalendarEvent

from portal.core import audit
from portal.members import services as members
from portal.members.models import LinkKind, Member

from .models import CalendarFeed, CalendarHint, Occurrence, Participation, ParticipationStatus

PAST_DAYS = 180
FETCH_MARK = timedelta(hours=1)  # „Zuletzt abgerufen“ höchstens stündlich schreiben, Apps fragen oft öfter


@dataclass
class FeedRow:
    """Ein Abo auf der Seite „Kalender abonnieren“."""

    member: Member
    title: str  # „Meine Termine“ oder „Termine von Mia“
    feed: CalendarFeed

    @property
    def url(self) -> str:
        return feed_url(self.feed)

    @property
    def webcal_url(self) -> str:
        return "webcal://" + self.url.split("://", 1)[1]


def _title(member: Member, kind: str) -> str:
    return "Meine Termine" if kind == LinkKind.SELF else f"Termine von {member.first_name}"


def feed_for(user: Any, member: Member) -> CalendarFeed:
    """Abo des Benutzers für das Mitglied; beim ersten Aufruf wird der Link angelegt."""
    feed = CalendarFeed.objects.filter(user=user, member=member).first()
    if feed:
        return feed
    try:
        with transaction.atomic():
            return CalendarFeed.objects.create(user=user, member=member)
    except IntegrityError:  # gleichzeitig angelegt
        return CalendarFeed.objects.get(user=user, member=member)


def feeds(user: Any) -> list[FeedRow]:
    """Ein Abo je eigenem Mitglied, eigenes Profil zuerst."""
    return [
        FeedRow(member=link.member, title=_title(link.member, link.kind), feed=feed_for(user, link.member))
        for link in members.effective_links(user)
    ]


def feed_url(feed: CalendarFeed) -> str:
    return settings.BASE_URL + reverse("calendar_feed", args=[feed.token])


def regenerate(feed: CalendarFeed, by: Any) -> CalendarFeed:
    """Neuer Schlüssel; der alte Link liefert sofort nichts mehr. Andere Benutzer behalten ihren Link."""
    feed.token = CalendarFeed._meta.get_field("token").get_default()
    feed.created_at = timezone.now()
    feed.last_fetched_at = None
    feed.save(update_fields=["token", "created_at", "last_fetched_at"])
    audit.log(
        by,
        audit.Area.EVENTS,
        "calendar_feed_renew",
        f"Link zum Kalender-Abo für {feed.member.display_name} neu erzeugt",
        member=feed.member,
        user=feed.user,
    )
    return feed


def resolve(token: str) -> CalendarFeed | None:
    """Abo zum Schlüssel, aber nur, solange der Benutzer aktiv und das Mitglied für ihn ein eigenes ist."""
    feed = CalendarFeed.objects.select_related("user", "member").filter(token=token).first()
    if feed is None or not feed.user.is_active:
        return None
    if not any(link.member_id == feed.member_id for link in members.effective_links(feed.user)):
        return None
    return feed


def mark_fetched(feed: CalendarFeed, now: datetime | None = None) -> None:
    now = now or timezone.now()
    if feed.last_fetched_at is None or now - feed.last_fetched_at >= FETCH_MARK:
        CalendarFeed.objects.filter(pk=feed.pk).update(last_fetched_at=now)
        feed.last_fetched_at = now


def entries(member: Member, now: datetime | None = None) -> list[Participation]:
    """Anmeldungen (auch Warteliste) und Einteilungen der letzten 180 Tage und alle kommenden."""
    since = (now or timezone.now()) - timedelta(days=PAST_DAYS)
    return list(
        Participation.objects.filter(
            member=member,
            status__in=(ParticipationStatus.REGISTERED, ParticipationStatus.WAITLIST),
            occurrence__ends_at__gte=since,
        )
        .select_related("occurrence__event", "role")
        .order_by("occurrence__starts_at")
    )


def _summary(participation: Participation) -> str:
    occurrence = participation.occurrence
    summary = occurrence.event.title
    if participation.role.is_team:
        summary += f" ({participation.role.name})"
    elif participation.status == ParticipationStatus.WAITLIST:
        summary += " (Warteliste)"
    return f"Abgesagt: {summary}" if occurrence.is_cancelled else summary


def _description(participation: Participation, link: str) -> str:
    occurrence = participation.occurrence
    lines = []
    if occurrence.is_cancelled:
        lines.append("Der Termin ist abgesagt.")
    elif participation.status == ParticipationStatus.WAITLIST:
        lines.append("Auf der Warteliste – du bekommst Bescheid, wenn ein Platz frei wird.")
    if occurrence.note:
        lines.append(occurrence.note)
    if not occurrence.is_cancelled and not participation.role.is_team:
        closes = timezone.localtime(occurrence.registration_closes)
        lines.append(f"Abmelden bis {closes:%d.%m.%Y, %H:%M} Uhr.")
    lines.append(f"Zum Termin: {link}")
    return "\n\n".join(lines)


def _host() -> str:
    return settings.BASE_URL.split("://", 1)[-1].split("/", 1)[0] or "localhost"


def _calendar(title: str | None = None) -> Calendar:
    calendar = Calendar()
    calendar.add("prodid", "-//Wedeler TSV Judo//Vereinsportal//DE")
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    if title:  # nur für Abos; ein Anhang soll sich in den vorhandenen Kalender einfügen
        calendar.add("x-wr-calname", f"{title} – Wedeler TSV Judo")
        calendar.add("x-wr-timezone", settings.TIME_ZONE)
        calendar.add("refresh-interval", timedelta(hours=1), parameters={"VALUE": "DURATION"})
        calendar.add("x-published-ttl", "PT1H")
    return calendar


def _event(
    occurrence: Occurrence, uid: str, summary: str, description: str, link: str, now: datetime, *, tentative: bool
) -> CalendarEvent:
    """Ein Termin. Zeiten in UTC, damit jede Kalender-App sie ohne Zeitzonen-Daten richtig zeigt.

    Kein LAST-MODIFIED: Verschiebungen ändern die Teilnahme nicht, ein veralteter Wert ließe manche Apps die neue Zeit
    übergehen. Abos lesen die Datei bei jedem Abruf ganz neu ein.
    """
    event = CalendarEvent()
    event.add("uid", f"{uid}@{_host()}")
    event.add("dtstamp", now)
    event.add("dtstart", occurrence.starts_at)
    event.add("dtend", occurrence.ends_at)
    event.add("summary", summary)
    if occurrence.place:
        event.add("location", occurrence.place)
    event.add("url", link)
    event.add("description", description)
    if occurrence.is_cancelled:
        event.add("status", "CANCELLED")
    else:
        event.add("status", "TENTATIVE" if tentative else "CONFIRMED")
    event.add("transp", "TRANSPARENT" if occurrence.is_cancelled or tentative else "OPAQUE")
    return event


def _occurrence_link(occurrence: Occurrence) -> str:
    return settings.BASE_URL + reverse("occurrence_detail", args=[occurrence.pk])


def followed(member: Member, exclude: set[int], now: datetime | None = None) -> list[Occurrence]:
    """Kommende Termine gefolgter Veranstaltungen, für die das Mitglied nicht eingetragen ist."""
    return list(
        Occurrence.objects.filter(event__follows__member=member, ends_at__gte=now or timezone.now())
        .exclude(pk__in=exclude)
        .select_related("event")
        .order_by("starts_at")
    )


def _followed_description(occurrence: Occurrence, link: str) -> str:
    lines = [
        "Der Termin ist abgesagt." if occurrence.is_cancelled else "Unter Vorbehalt: gefolgt, aber nicht angemeldet."
    ]
    if occurrence.note:
        lines.append(occurrence.note)
    lines.append(f"Zum Termin: {link}")
    return "\n\n".join(lines)


def render(feed: CalendarFeed, title: str, now: datetime | None = None) -> bytes:
    """ICS-Datei des Abos: Teilnahmen und, unter Vorbehalt, kommende Termine gefolgter Veranstaltungen (ADR 0033)."""
    now = now or timezone.now()
    calendar = _calendar(title)
    rows = entries(feed.member, now)
    for participation in rows:
        occurrence = participation.occurrence
        link = _occurrence_link(occurrence)
        # Je Termin und Mitglied eindeutig; gleich bei allen Benutzern, damit Kalender Doppelungen erkennen.
        uid = f"termin-{occurrence.pk}-mitglied-{feed.member_id}"
        summary, description = _summary(participation), _description(participation, link)
        calendar.add_component(_event(occurrence, uid, summary, description, link, now, tentative=False))
    for occurrence in followed(feed.member, {p.occurrence_id for p in rows}, now):
        link = _occurrence_link(occurrence)
        uid = f"termin-{occurrence.pk}-mitglied-{feed.member_id}"
        title_ = occurrence.event.title
        summary = f"Abgesagt: {title_}" if occurrence.is_cancelled else f"{title_} (unter Vorbehalt)"
        description = _followed_description(occurrence, link)
        calendar.add_component(_event(occurrence, uid, summary, description, link, now, tentative=True))
    return calendar.to_ical()


def guest_ics(participations: list[Participation], page_url: str, now: datetime | None = None) -> bytes:
    """Anhang für Mails an externe Teilnehmer: ihre Termine, mit Link zu ihrer persönlichen Seite (ohne Login).

    Gleiche UID wie in früheren Mails, damit Kalender-Apps den Eintrag bei Änderung oder Absage ersetzen.
    """
    now = now or timezone.now()
    calendar = _calendar()
    for participation in participations:
        occurrence = participation.occurrence
        uid = f"termin-{occurrence.pk}-gast-{participation.guest_id}"
        summary = _summary(participation)
        lines = []
        if occurrence.is_cancelled:
            lines.append("Der Termin ist abgesagt.")
        elif participation.status == ParticipationStatus.WAITLIST:
            lines.append("Auf der Warteliste – du bekommst Bescheid, wenn ein Platz frei wird.")
        if occurrence.note:
            lines.append(occurrence.note)
        if not occurrence.is_cancelled and occurrence.registration_closes > now:  # wie guests.unregister
            closes = timezone.localtime(occurrence.registration_closes)
            lines.append(f"Abmelden bis {closes:%d.%m.%Y, %H:%M} Uhr über deine Seite.")
        lines.append(f"Deine Anmeldung: {page_url}")
        description = "\n\n".join(lines)
        event = _event(occurrence, uid, summary, description, page_url, now, tentative=False)
        event.add("sequence", int(now.timestamp()))  # spätere Mail gewinnt, auch wenn eine ältere später ankommt
        calendar.add_component(event)
    return calendar.to_ical()


def title_for(feed: CalendarFeed) -> str:
    link = feed.member.links.filter(user=feed.user).first()
    return _title(feed.member, link.kind if link else LinkKind.GUARDIAN)


def show_hint(user: Any) -> bool:
    """Hinweis unter „Termine“: mit eigenen Mitgliedern, solange kein Abo abgerufen und er nicht ausgeblendet ist."""
    if not user.is_authenticated or not members.effective_links(user):
        return False
    if CalendarHint.objects.filter(user=user).exists():
        return False
    return not CalendarFeed.objects.filter(user=user, last_fetched_at__isnull=False).exists()


def dismiss_hint(user: Any) -> None:
    CalendarHint.objects.get_or_create(user=user)
