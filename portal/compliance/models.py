"""Erklärungen und Nachweise (ADR 0037). Alles hängt am Mitglied, der abgebende Benutzer wird vermerkt."""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from portal.accounts.models import Role

from . import files


class Kind(models.TextChoices):
    DECLARATION = "declaration", "Erklärung"
    CONSENT = "consent", "Einwilligung"
    PROOF = "proof", "Nachweis"


class Marker(models.TextChoices):
    """Merkmale, an denen Verhalten im Portal hängt (je Merkmal höchstens eine aktive Vorlage)."""

    POLICE_CERTIFICATE = "police_certificate", "Führungszeugnis nach § 72a SGB VIII"
    TRAINER_ALLOWANCE = "trainer_allowance", "Gehört zur Übungsleiterpauschale"
    PHOTO_CONSENT = "photo_consent", "Fotoerlaubnis"


# Art, zu der ein Merkmal gehört
MARKER_KIND = {
    Marker.POLICE_CERTIFICATE: Kind.PROOF,
    Marker.TRAINER_ALLOWANCE: Kind.DECLARATION,
    Marker.PHOTO_CONSENT: Kind.CONSENT,
}


class Cycle(models.TextChoices):
    ONCE = "once", "einmalig"
    YEARLY = "yearly", "jährlich"


class Attachment(models.TextChoices):
    FORBIDDEN = "forbidden", "kein Anhang"
    ALLOWED = "allowed", "Anhang möglich"
    REQUIRED = "required", "Anhang verpflichtend"


class Template(models.Model):
    """Vorlage für eine Erklärung, Einwilligung oder einen Nachweis; der Text steht in den Versionen."""

    kind = models.CharField("Art", max_length=12, choices=Kind.choices)
    name = models.CharField("Name", max_length=120, unique=True)
    description = models.TextField("Beschreibung", blank=True)
    marker = models.CharField("Merkmal", max_length=30, choices=Marker.choices, blank=True)
    is_active = models.BooleanField("Aktiv", default=False)
    cycle = models.CharField("Turnus", max_length=10, choices=Cycle.choices, default=Cycle.ONCE)
    valid_years = models.PositiveSmallIntegerField("Gültig (Jahre)", null=True, blank=True)
    valid_until_entered = models.BooleanField("Gültig bis wird eingetragen", default=False)
    remind_weeks = models.PositiveSmallIntegerField("Erinnerung (Wochen vorher)", default=8)
    attachment = models.CharField("Anhang", max_length=10, choices=Attachment.choices, default=Attachment.FORBIDDEN)
    delete_attachment_after_confirm = models.BooleanField("Anhang nach Bestätigung löschen", default=True)
    reviewer_role = models.CharField(
        "Prüfer",
        max_length=20,
        choices=[(Role.DEPARTMENT_HEAD.value, Role.DEPARTMENT_HEAD.label), (Role.ADMIN.value, Role.ADMIN.label)],
        default=Role.DEPARTMENT_HEAD,
    )
    four_eyes = models.BooleanField("Vier-Augen-Prinzip", default=False)
    position = models.PositiveSmallIntegerField("Reihenfolge", default=0)
    created_at = models.DateTimeField("Angelegt", default=timezone.now)

    class Meta:
        ordering = ["position", "name"]
        verbose_name = "Vorlage"
        verbose_name_plural = "Vorlagen"

    def __str__(self) -> str:
        return self.name

    def save(self, *args: object, **kwargs: object) -> None:
        if self.marker == Marker.POLICE_CERTIFICATE:
            self.attachment = Attachment.FORBIDDEN  # technisch nicht umstellbar
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def clean(self) -> None:
        errors: dict[str, str] = {}
        if self.marker and MARKER_KIND[Marker(self.marker)] != self.kind:
            errors["marker"] = "Das Merkmal passt nicht zur Art der Vorlage."
        if self.marker == Marker.POLICE_CERTIFICATE and self.attachment != Attachment.FORBIDDEN:
            errors["attachment"] = "Beim Führungszeugnis ist kein Anhang erlaubt."
        if self.marker and self.is_active:
            others = Template.objects.filter(marker=self.marker, is_active=True).exclude(pk=self.pk)
            if others.exists():
                errors["marker"] = "Für dieses Merkmal gibt es schon eine aktive Vorlage."
        if errors:
            raise ValidationError(errors)

    @property
    def current_version(self) -> TemplateVersion | None:
        """Gültige Textversion: die höchste Nummer, die schon gilt."""
        return self.versions.filter(valid_from__lte=timezone.now()).order_by("-number").first()


class TemplateVersion(models.Model):
    template = models.ForeignKey(Template, on_delete=models.CASCADE, related_name="versions", verbose_name="Vorlage")
    number = models.PositiveSmallIntegerField("Nummer")
    text = models.TextField("Text")
    valid_from = models.DateTimeField("Gilt ab", default=timezone.now)
    requires_renewal = models.BooleanField("Erneute Abgabe nötig", default=False)
    created_by_name = models.CharField("Angelegt von", max_length=200, blank=True)

    class Meta:
        ordering = ["template", "-number"]
        verbose_name = "Textversion"
        verbose_name_plural = "Textversionen"
        constraints = [models.UniqueConstraint(fields=["template", "number"], name="compliance_version_number")]

    def __str__(self) -> str:
        return f"{self.template} (Version {self.number})"


class Statement(models.Model):
    """Abgegebene Erklärung (später auch Einwilligung) eines Mitglieds zu einer Textversion."""

    template = models.ForeignKey(Template, on_delete=models.PROTECT, related_name="statements", verbose_name="Vorlage")
    version = models.ForeignKey(
        TemplateVersion, on_delete=models.PROTECT, related_name="statements", verbose_name="Textversion"
    )
    member = models.ForeignKey(
        "members.Member", on_delete=models.CASCADE, related_name="statements", verbose_name="Mitglied"
    )
    year = models.PositiveSmallIntegerField("Jahr", null=True, blank=True)
    given_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Abgegeben von",
    )
    given_by_name = models.CharField("Abgegeben von (Name)", max_length=200, blank=True)
    on_paper_date = models.DateField("Auf Papier abgegeben am", null=True, blank=True)
    given_at = models.DateTimeField("Abgegeben", default=timezone.now)

    class Meta:
        ordering = ["-given_at"]
        verbose_name = "Erklärung"
        verbose_name_plural = "Erklärungen"
        constraints = [
            models.UniqueConstraint(fields=["template", "member", "year", "version"], name="compliance_statement_once")
        ]

    def __str__(self) -> str:
        return f"{self.template} – {self.member}"


class ProofStatus(models.TextChoices):
    ANNOUNCED = "announced", "angekündigt"
    SUBMITTED = "submitted", "eingereicht"
    FIRST_REVIEW = "first_review", "erste Prüfung erfolgt"
    CONFIRMED = "confirmed", "bestätigt"
    REJECTED = "rejected", "abgelehnt"


class Proof(models.Model):
    """Eingereichter Nachweis eines Mitglieds, z. B. Führungszeugnis oder Erste-Hilfe-Kurs."""

    template = models.ForeignKey(Template, on_delete=models.PROTECT, related_name="proofs", verbose_name="Vorlage")
    member = models.ForeignKey(
        "members.Member", on_delete=models.CASCADE, related_name="proofs", verbose_name="Mitglied"
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Eingereicht von",
    )
    submitted_by_name = models.CharField("Eingereicht von (Name)", max_length=200, blank=True)
    submitted_at = models.DateTimeField("Eingereicht", default=timezone.now)
    issued_on = models.DateField("Ausgestellt am", null=True, blank=True)
    valid_until = models.DateField("Gültig bis", null=True, blank=True)
    file = models.FileField("Datei", upload_to=files.proof_path, max_length=200, blank=True)
    filename = models.CharField("Dateiname", max_length=200, blank=True)
    note = models.TextField("Anmerkung", blank=True)
    status = models.CharField("Status", max_length=14, choices=ProofStatus.choices, default=ProofStatus.SUBMITTED)

    class Meta:
        ordering = ["-submitted_at"]
        verbose_name = "Nachweis"
        verbose_name_plural = "Nachweise"

    def __str__(self) -> str:
        return f"{self.template} – {self.member}"

    @property
    def is_expired(self) -> bool:
        return (
            self.status == ProofStatus.CONFIRMED
            and self.valid_until is not None
            and self.valid_until < timezone.localdate()
        )


class ProofReview(models.Model):
    """Prüfschritt zu einem Nachweis; je Prüfer höchstens einer."""

    proof = models.ForeignKey(Proof, on_delete=models.CASCADE, related_name="reviews", verbose_name="Nachweis")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Prüfer",
    )
    reviewer_name = models.CharField("Prüfer (Name)", max_length=200, blank=True)
    at = models.DateTimeField("Zeitpunkt", default=timezone.now)
    approved = models.BooleanField("Bestätigt")
    reason = models.TextField("Begründung", blank=True)

    class Meta:
        ordering = ["at"]
        verbose_name = "Prüfung"
        verbose_name_plural = "Prüfungen"
        constraints = [models.UniqueConstraint(fields=["proof", "reviewer"], name="compliance_review_once")]

    def __str__(self) -> str:
        return f"{self.proof} – {self.reviewer_name}"


class TrainerActivity(models.Model):
    """Ende der Übungsleiter-Tätigkeit eines Mitglieds (für die Löschfrist des Führungszeugnisses)."""

    member = models.OneToOneField(
        "members.Member", on_delete=models.CASCADE, related_name="trainer_activity", verbose_name="Mitglied"
    )
    ended_on = models.DateField("Tätigkeit beendet am", null=True, blank=True)

    class Meta:
        verbose_name = "Übungsleiter-Tätigkeit"
        verbose_name_plural = "Übungsleiter-Tätigkeiten"

    def __str__(self) -> str:
        return str(self.member)
