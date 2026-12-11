"""Turniere zu einem Termin: Altersklassen, Wettkämpfer und Protokoll.

``occurrence_id`` und die Bezüge ``member_id``/``guest_id`` sind bewusst keine Fremdschlüssel: Die Ergebnisse bleiben
unbefristet erhalten, auch wenn Termin, Mitglied oder Gast später gelöscht werden.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db import models


class TournamentKind(models.TextChoices):
    OFFICIAL = "official", "Offizielle Klassen"
    MATCHED = "matched", "Gruppen bilden"


class Tournament(models.Model):
    occurrence_id = models.PositiveIntegerField("Termin", unique=True)
    title = models.CharField("Titel", max_length=200)
    day = models.DateField("Tag")
    kind = models.CharField("Art", max_length=10, choices=TournamentKind.choices, default=TournamentKind.MATCHED)
    mats = models.PositiveSmallIntegerField("Matten", default=2)
    settings = models.JSONField("Einstellungen", default=dict, blank=True)
    created_at = models.DateTimeField("Angelegt am", auto_now_add=True)

    class Meta:
        verbose_name = "Turnier"
        verbose_name_plural = "Turniere"
        ordering = ["-day", "-pk"]

    def __str__(self) -> str:
        return f"{self.title} ({self.day:%d.%m.%Y})"


class AgeClass(models.Model):
    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="age_classes")
    name = models.CharField("Name", max_length=60)
    min_age = models.PositiveSmallIntegerField("Mindestalter", default=0)
    max_age = models.PositiveSmallIntegerField("Höchstalter", default=99)
    mode = models.CharField("Art", max_length=10, choices=TournamentKind.choices, default=TournamentKind.MATCHED)
    fight_seconds = models.PositiveIntegerField("Kampfzeit (Sekunden)", default=120)
    golden_score_seconds = models.PositiveIntegerField("Golden Score (Sekunden, 0 = unbegrenzt)", default=0)
    osaekomi_ippon_seconds = models.PositiveSmallIntegerField("Haltegriff Ippon (Sekunden)", default=20)
    osaekomi_wazaari_seconds = models.PositiveSmallIntegerField("Haltegriff Waza-ari (Sekunden)", default=10)
    notes = models.TextField("Hinweise", blank=True)
    order = models.PositiveSmallIntegerField("Reihenfolge", default=0)

    class Meta:
        verbose_name = "Altersklasse"
        verbose_name_plural = "Altersklassen"
        ordering = ["order", "min_age", "pk"]

    def __str__(self) -> str:
        return self.name


class WeightClass(models.Model):
    class Gender(models.TextChoices):
        MALE = "m", "männlich"
        FEMALE = "w", "weiblich"

    age_class = models.ForeignKey(AgeClass, on_delete=models.CASCADE, related_name="weight_classes")
    gender = models.CharField("Geschlecht", max_length=1, choices=Gender.choices)
    upper_kg = models.DecimalField("Obergrenze (kg)", max_digits=5, decimal_places=1, null=True, blank=True)
    order = models.PositiveSmallIntegerField("Reihenfolge", default=0)

    class Meta:
        verbose_name = "Gewichtsklasse"
        verbose_name_plural = "Gewichtsklassen"
        ordering = ["age_class", "gender", "order"]

    def __str__(self) -> str:
        limit = "+" if self.upper_kg is None else f"-{self.upper_kg.normalize():f}"
        return f"{self.gender} {limit} kg"


class CompetitorStatus(models.TextChoices):
    PRESENT = "present", "dabei"
    ABSENT = "absent", "nicht erschienen"
    WITHDRAWN = "withdrawn", "ausgeschieden"


GENDER_LABELS = {"m": "männlich", "w": "weiblich", "d": "divers"}


class GroupSystem(models.TextChoices):
    AUTO = "", "automatisch"
    POOL = "pool", "Pool"
    PREPOOL = "prepool", "Vorgepooltes K.-o."
    DOUBLE_KO = "double_ko", "Doppel-K.-o."


class Group(models.Model):
    """Gruppe eines Turniers: Wettkämpfer, die gegeneinander kämpfen."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="groups")
    number = models.PositiveSmallIntegerField("Nummer", default=1)
    name = models.CharField("Name", max_length=120)
    age_class = models.ForeignKey(AgeClass, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    gender = models.CharField("Geschlecht", max_length=1, blank=True)
    weight_class = models.ForeignKey(WeightClass, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    fixed = models.BooleanField("Festgehalten", default=False)
    system = models.CharField("Kampfsystem", max_length=10, choices=GroupSystem.choices, blank=True, default="")
    draw_mode = models.CharField("Auslosung", max_length=10, blank=True, default="")
    mat = models.PositiveSmallIntegerField("Matte", null=True, blank=True)
    order = models.PositiveSmallIntegerField("Reihenfolge", default=0)
    draw_seed = models.PositiveIntegerField("Seed der Auslosung", null=True, blank=True)
    # Reihung von Hand für Gleichstände, die nichts auflöst (nach einem Stichkampf): Wettkämpfer-IDs in Platzfolge;
    # gilt nur innerhalb gleichstehender Blöcke, eine klare Reihung bleibt.
    manual_ranking = models.JSONField("Reihung von Hand", default=list, blank=True)

    class Meta:
        verbose_name = "Gruppe"
        verbose_name_plural = "Gruppen"
        ordering = ["number", "pk"]

    def __str__(self) -> str:
        return self.name

    def _has_matches(self) -> bool:
        """Haken für die Kampfplanung: Gibt es für die Gruppe schon ausgeloste Kämpfe?"""
        return self.pk is not None and self.matches.exists()

    @property
    def has_matches(self) -> bool:
        return self._has_matches()


class Competitor(models.Model):
    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="competitors")
    member_id = models.PositiveIntegerField("Mitglied", null=True, blank=True)
    guest_id = models.PositiveIntegerField("Gast", null=True, blank=True)
    first_name = models.CharField("Vorname", max_length=100)
    last_name = models.CharField("Nachname", max_length=100)
    club = models.CharField("Verein", max_length=120, blank=True)
    birth_year = models.PositiveSmallIntegerField("Geburtsjahr", null=True, blank=True)
    gender = models.CharField("Geschlecht", max_length=1, blank=True)
    grade = models.CharField("Graduierung", max_length=10, blank=True)
    reported_kg = models.DecimalField("Gemeldetes Gewicht (kg)", max_digits=5, decimal_places=1, null=True, blank=True)
    weighed_kg = models.DecimalField("Gewogen (kg)", max_digits=5, decimal_places=1, null=True, blank=True)
    weighed_at = models.DateTimeField("Gewogen um", null=True, blank=True)
    status = models.CharField(
        "Status", max_length=10, choices=CompetitorStatus.choices, default=CompetitorStatus.PRESENT
    )
    late = models.BooleanField("Nachmeldung", default=False)
    group = models.ForeignKey(Group, on_delete=models.SET_NULL, null=True, blank=True, related_name="members")
    weight_changed_after_grouping = models.BooleanField("Gewicht nach Einteilung geändert", default=False)

    class Meta:
        verbose_name = "Wettkämpfer"
        verbose_name_plural = "Wettkämpfer"
        ordering = ["last_name", "first_name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "member_id"],
                condition=models.Q(member_id__isnull=False),
                name="competitor_unique_member",
            ),
            models.UniqueConstraint(
                fields=["tournament", "guest_id"],
                condition=models.Q(guest_id__isnull=False),
                name="competitor_unique_guest",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def gender_label(self) -> str:
        return GENDER_LABELS.get(self.gender, "")

    @property
    def weight(self) -> Decimal | None:
        """Maßgebliches Gewicht: gewogen, sonst gemeldet."""
        return self.weighed_kg if self.weighed_kg is not None else self.reported_kg

    def age(self, year: int | None = None) -> int | None:
        if self.birth_year is None:
            return None
        return (year if year is not None else date.today().year) - self.birth_year


class TournamentLog(models.Model):
    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="log")
    at = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    actor_name = models.CharField("Wer", max_length=200, blank=True)
    action = models.CharField("Aktion", max_length=60)
    summary = models.CharField("Zusammenfassung", max_length=300)
    changes = models.JSONField("Änderungen", default=dict, blank=True)

    class Meta:
        verbose_name = "Turnierprotokoll"
        verbose_name_plural = "Turnierprotokoll"
        ordering = ["-at", "-pk"]

    def __str__(self) -> str:
        return f"{self.at:%d.%m.%Y %H:%M} {self.summary}"


class DeviceTask(models.TextChoices):
    SCALE = "scale", "Waage"
    MAT = "mat", "Matte"
    DISPLAY = "display", "Anzeige"


class Device(models.Model):
    """Gekoppeltes Gerät (Handy an der Waage, Tablet an der Matte, Anzeige) eines Turniers.

    ``token`` steht im QR-Code, ``code`` ist der Einmalcode zum Abtippen; beide gelten nur kurz und einmal. Beim
    Koppeln entsteht ``access``, das als Cookie im Browser des Geräts liegt.
    """

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="devices")
    task = models.CharField("Aufgabe", max_length=10, choices=DeviceTask.choices)
    mat = models.PositiveSmallIntegerField("Matte", null=True, blank=True)
    label = models.CharField("Bezeichnung", max_length=60)
    token = models.CharField("Token", max_length=48, unique=True)
    code = models.CharField("Einmalcode", max_length=6, db_index=True)
    code_expires_at = models.DateTimeField("Code gültig bis")
    access = models.CharField("Zugang", max_length=64, blank=True, db_index=True)
    paired_at = models.DateTimeField("Gekoppelt am", null=True, blank=True)
    valid_until = models.DateTimeField("Gültig bis")
    revoked_at = models.DateTimeField("Entzogen am", null=True, blank=True)
    created_at = models.DateTimeField("Angelegt am", auto_now_add=True)

    class Meta:
        verbose_name = "Gerät"
        verbose_name_plural = "Geräte"
        ordering = ["created_at", "pk"]

    def __str__(self) -> str:
        return f"{self.label} ({self.tournament})"

    @property
    def display_name(self) -> str:
        """Name als Akteur im Protokoll."""
        return self.label


class MatchBracket(models.TextChoices):
    POOL = "pool", "Pool"
    POOL_A = "pool_a", "Pool A"
    POOL_B = "pool_b", "Pool B"
    MAIN = "main", "Hauptrunde"
    REP_A = "rep_a", "Trostrunde A"
    REP_B = "rep_b", "Trostrunde B"
    SEMI = "semi", "Halbfinale"
    FINAL = "final", "Finale"
    BRONZE = "bronze", "Kampf um Platz 3"
    FRIENDLY = "friendly", "Freundschaftskampf"


class MatchStatus(models.TextChoices):
    PLANNED = "planned", "geplant"
    READY = "ready", "bereit"
    DONE = "done", "entschieden"
    VOID = "void", "entfällt"


class MatchResult(models.TextChoices):
    NONE = "", "offen"
    IPPON = "ippon", "Ippon"
    WAZAARI = "wazaari", "Waza-ari"
    YUKO_DECISION = "yuko_decision", "Entscheidung"
    HANSOKU = "hansoku", "Hansoku-make"
    FUSEN = "fusen", "Fusen-gachi"
    KIKEN = "kiken", "Kiken"
    DRAW = "draw", "Unentschieden"


class Match(models.Model):
    """Ein Kampf einer Gruppe.

    Im K.-o. stehen die Kämpfer anfangs nicht fest: ``white_from``/``blue_from`` verweisen auf den Kampf, dessen Sieger
    (``*_from_winner``) bzw. Verlierer die Seite füllt (``systems.advance``). Ein Freilos ist ein Kampf mit nur einem
    Kämpfer, der sofort entschieden ist (Fusen-gachi).
    """

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="matches")
    bracket = models.CharField("Runde", max_length=10, choices=MatchBracket.choices)
    round = models.PositiveSmallIntegerField("Runde", default=1)
    slot = models.PositiveSmallIntegerField("Platz in der Runde", default=0)
    white = models.ForeignKey(
        Competitor, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Weiß"
    )
    blue = models.ForeignKey(
        Competitor, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Blau"
    )
    white_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Weiß aus Kampf"
    )
    white_from_winner = models.BooleanField("Weiß ist Sieger (sonst Verlierer)", default=True)
    blue_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Blau aus Kampf"
    )
    blue_from_winner = models.BooleanField("Blau ist Sieger (sonst Verlierer)", default=True)
    friendly = models.BooleanField("Freundschaftskampf", default=False)
    mat = models.PositiveSmallIntegerField("Matte", null=True, blank=True)
    order = models.PositiveIntegerField("Reihenfolge", null=True, blank=True)
    status = models.CharField("Status", max_length=10, choices=MatchStatus.choices, default=MatchStatus.PLANNED)
    winner = models.ForeignKey(
        Competitor, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Sieger"
    )
    result = models.CharField("Wertung", max_length=15, choices=MatchResult.choices, blank=True, default="")
    white_points = models.PositiveSmallIntegerField("Punkte Weiß", default=0)
    blue_points = models.PositiveSmallIntegerField("Punkte Blau", default=0)
    note = models.CharField("Hinweis", max_length=60, blank=True)
    decided_at = models.DateTimeField("Entschieden am", null=True, blank=True)

    class Meta:
        verbose_name = "Kampf"
        verbose_name_plural = "Kämpfe"
        ordering = ["group", "pk"]

    def __str__(self) -> str:
        return f"{self.group}: {self.white or '–'} – {self.blue or '–'}"

    @property
    def is_bye(self) -> bool:
        """Freilos: entschieden, aber nur ein Kämpfer stand fest."""
        return self.status == MatchStatus.DONE and (self.white_id is None or self.blue_id is None)

    @property
    def loser(self) -> Competitor | None:
        """Verlierer eines entschiedenen Kampfs; ``None`` bei Freilos, Unentschieden oder offenem Kampf."""
        if self.status != MatchStatus.DONE or self.winner_id is None or self.white_id is None or self.blue_id is None:
            return None
        return self.blue if self.winner_id == self.white_id else self.white
