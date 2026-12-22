"""Formulare zum Pflegen von Vorlagen (ADR 0037)."""

from __future__ import annotations

from typing import Any

from django import forms

from . import files, services
from .models import MARKER_KIND, Attachment, Kind, Marker, Template

COMMON = ["name", "description", "marker", "is_active", "position"]
FIELDS_BY_KIND: dict[str, list[str]] = {
    Kind.DECLARATION: [*COMMON, "cycle", "remind_weeks"],
    Kind.CONSENT: list(COMMON),
    Kind.PROOF: [
        *COMMON,
        "valid_years",
        "valid_until_entered",
        "remind_weeks",
        "attachment",
        "delete_attachment_after_confirm",
        "reviewer_role",
        "four_eyes",
    ],
}


class TemplateForm(forms.ModelForm):
    """Vorlage anlegen oder ändern; welche Felder es gibt, hängt von der Art ab (die Art ist nicht änderbar)."""

    class Meta:
        model = Template
        fields = ["kind", *FIELDS_BY_KIND[Kind.PROOF], "cycle"]
        help_texts = {
            "marker": "Merkmale lösen Verhalten im Portal aus; je Merkmal gibt es höchstens eine aktive Vorlage.",
            "is_active": "Nur aktive Vorlagen mit einer gültigen Textversion erscheinen bei den Übungsleitern.",
            "valid_years": "Leer lassen, wenn der Nachweis nicht abläuft.",
            "valid_until_entered": "Der Übungsleiter trägt beim Einreichen ein, bis wann der Nachweis gilt.",
            "remind_weeks": "So viele Wochen vor Ablauf erinnern wir.",
            "delete_attachment_after_confirm": "Die Datei wird gelöscht, sobald der Nachweis bestätigt ist.",
            "four_eyes": "Zwei verschiedene Prüfer müssen bestätigen.",
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args: Any, kind: str | None = None, **kwargs: Any) -> None:
        instance = kwargs.get("instance")
        if instance is not None and instance.pk:
            kind = instance.kind
        kind = kind or Kind.DECLARATION
        if instance is None:
            instance = kwargs["instance"] = Template(kind=kind)
        self.kind = kind
        self.warnings: list[str] = []
        super().__init__(*args, **kwargs)
        wanted = {"kind", *FIELDS_BY_KIND[kind]}
        for name in list(self.fields):
            if name not in wanted:
                del self.fields[name]
        self.fields["kind"].disabled = True
        marker_field: Any = self.fields["marker"]
        marker_field.choices = [("", "---------")] + [(m.value, m.label) for m in Marker if MARKER_KIND[m] == kind]
        if "attachment" in self.fields and self._marker() == Marker.POLICE_CERTIFICATE:
            self.fields["attachment"].disabled = True
            self.fields["attachment"].help_text = "Beim Führungszeugnis wird nie ein Anhang gespeichert."

    def _marker(self) -> str:
        if self.is_bound:
            return str(self.data.get(self.add_prefix("marker"), ""))
        return str(self.instance.marker)

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        if cleaned.get("four_eyes") and not services.four_eyes_possible(
            Template(reviewer_role=cleaned.get("reviewer_role") or self.instance.reviewer_role)
        ):
            self.warnings.append(
                "Für das Vier-Augen-Prinzip braucht es mindestens zwei Benutzer mit der Prüfer-Rolle. "
                "Solange es nur einen gibt, kann kein Nachweis bestätigt werden."
            )
        return cleaned


class VersionForm(forms.Form):
    text = forms.CharField(label="Text", widget=forms.Textarea(attrs={"rows": 10}))
    requires_renewal = forms.BooleanField(
        label="Erneute Abgabe nötig",
        required=False,
        help_text="Alle, die schon abgegeben haben, müssen diese Version noch einmal abgeben.",
    )


class DeclareForm(forms.Form):
    """Erklärung abgeben: die angezeigte Textversion steht als ID im Formular."""

    version = forms.IntegerField(widget=forms.HiddenInput)
    confirm = forms.BooleanField(
        label="Ich gebe diese Erklärung ab.", error_messages={"required": "Bitte bestätige die Erklärung."}
    )


class ProofForm(forms.Form):
    """Nachweis einreichen; welche Felder es gibt, hängt von der Vorlage ab."""

    issued_on = forms.DateField(label="Ausgestellt am", widget=forms.DateInput(attrs={"type": "date"}))
    valid_until = forms.DateField(label="Gültig bis", widget=forms.DateInput(attrs={"type": "date"}))
    upload = forms.FileField(label="Datei (PDF, JPG oder PNG, höchstens 10 MB)")
    note = forms.CharField(label="Anmerkung", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args: Any, template: Template, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not template.valid_until_entered or template.valid_years:
            del self.fields["valid_until"]
        if template.attachment == Attachment.FORBIDDEN:
            del self.fields["upload"]
        else:
            self.fields["upload"].required = template.attachment == Attachment.REQUIRED
            upload: Any = self.fields["upload"]
            upload.widget.attrs["accept"] = files.ACCEPT


class ReviewForm(forms.Form):
    """Nachweis prüfen: bestätigen oder ablehnen; beim Führungszeugnis mit Ausstellungsdatum und Bestätigung, ohne
    Grund bei „Nicht bestätigen“."""

    decision = forms.ChoiceField(
        label="Entscheidung",
        choices=[("approve", "Bestätigen"), ("reject", "Ablehnen")],
        widget=forms.RadioSelect,
        initial="approve",
    )
    issued_on = forms.DateField(
        label="Ausgestellt am", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    confirm = forms.BooleanField(label="Original eingesehen, kein einschlägiger Eintrag", required=False)
    reason = forms.CharField(
        label="Grund der Ablehnung",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Nur bei einer Ablehnung. Der Übungsleiter bekommt den Grund zu sehen.",
    )

    def __init__(self, *args: Any, police: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.police = police
        if police:
            # Beim Führungszeugnis wird kein Grund gespeichert (ADR 0037).
            del self.fields["reason"]
            decision: Any = self.fields["decision"]
            decision.choices = [("approve", "Bestätigen"), ("reject", "Nicht bestätigen")]
        else:
            del self.fields["issued_on"]
            del self.fields["confirm"]

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        if cleaned.get("decision") == "reject":
            if not self.police and not (cleaned.get("reason") or "").strip():
                self.add_error("reason", "Bitte gib einen Grund für die Ablehnung an.")
        elif self.police:
            if not cleaned.get("issued_on") and "issued_on" not in self.errors:
                self.add_error("issued_on", "Bitte trage ein, wann das Führungszeugnis ausgestellt wurde.")
            if not cleaned.get("confirm"):
                self.add_error("confirm", "Bitte bestätige, dass du das Original eingesehen hast.")
        return cleaned


class RecordCertificateForm(forms.Form):
    """Führungszeugnis direkt erfassen (ohne vorherige Ankündigung)."""

    issued_on = forms.DateField(
        label="Ausgestellt am", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    confirm = forms.BooleanField(
        label="Original eingesehen, kein einschlägiger Eintrag",
        error_messages={"required": "Bitte bestätige, dass du das Original eingesehen hast."},
    )
