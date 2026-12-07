from __future__ import annotations

from typing import Any

from django import forms

from . import services
from .models import Interest, LinkKind, Member


class DateInput(forms.DateInput):
    """Datum. Die Obergrenze hält das Jahr bei vier Stellen, sonst nimmt Chrome bis zu sechs an (#105)."""

    input_type = "date"

    def __init__(self, **kwargs: Any) -> None:
        kwargs["attrs"] = {"max": "9999-12-31", **(kwargs.get("attrs") or {})}
        super().__init__(format="%Y-%m-%d", **kwargs)


class WeightInput(forms.TextInput):
    """Gewicht mit Komma (deutsche Tastatur am Handy); Django liest „65,5“ über localize."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(attrs={"inputmode": "decimal", "autocomplete": "off"}, **kwargs)


class ActiveInterestsMixin:
    """Beim Feld „interests“ nur aktive Interessen anbieten; schon gewählte inaktive bleiben sichtbar und erhalten."""

    fields: dict[str, Any]
    instance: Any

    def limit_interests(self) -> None:
        if "interests" not in self.fields:
            return
        selected = list(self.instance.interests.values_list("pk", flat=True)) if self.instance.pk else []
        self.fields["interests"].queryset = services.selectable_interests(selected)


class MemberForm(ActiveInterestsMixin, forms.ModelForm):
    """Alle Daten eines Mitglieds (Abteilungsleitung)."""

    layout = (
        ("first_name", "last_name"),
        ("birth_date", "gender"),
        ("joined_on", "left_on"),
        ("email", "phone"),
        ("grade", "weight"),
    )

    class Meta:
        model = Member
        fields = (
            "first_name",
            "last_name",
            "birth_date",
            "gender",
            "member_number",
            "joined_on",
            "left_on",
            "email",
            "phone",
            "grade",
            "weight",
            "interests",
        )
        localized_fields = ("weight",)
        widgets = {
            "interests": forms.CheckboxSelectMultiple(),
            "birth_date": DateInput(),
            "joined_on": DateInput(),
            "left_on": DateInput(),
            "weight": WeightInput(),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
        }

    def clean_member_number(self) -> str | None:
        return (self.cleaned_data.get("member_number") or "").strip() or None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.limit_interests()


class SelfServiceForm(ActiveInterestsMixin, forms.ModelForm):
    """Was Mitglieder und Eltern selbst pflegen: Kontakt- und Judo-Daten."""

    layout = (("email", "phone"), ("grade", "weight"))

    class Meta:
        model = Member
        fields = ("email", "phone", "grade", "weight", "interests")
        localized_fields = ("weight",)
        widgets = {
            "weight": WeightInput(),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
            "interests": forms.CheckboxSelectMultiple(),
        }
        help_texts = {"interests": "Danach zeigt dir das Portal passende Veranstaltungen."}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.limit_interests()


class AccessForm(forms.Form):
    """Zugang für ein Mitglied: das Mitglied selbst (jedes Alter) oder ein Elternteil (bis 18)."""

    kind = forms.ChoiceField(label="Für", widget=forms.RadioSelect)
    email = forms.EmailField(label="E-Mail")

    def __init__(self, *args: Any, kinds: list[LinkKind], member: Member, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        labels = {LinkKind.SELF: f"{member.first_name} selbst", LinkKind.GUARDIAN: "Elternteil"}
        choices = [(kind.value, labels[kind]) for kind in kinds]
        self.fields["kind"].choices = choices  # type: ignore[attr-defined]
        if kinds:
            self.fields["kind"].initial = kinds[0].value
        if member.email and LinkKind.SELF in kinds:
            self.fields["email"].initial = member.email

    def clean_email(self) -> str:
        return str(self.cleaned_data["email"]).strip().lower()


class ImportForm(forms.Form):
    file = forms.FileField(
        label="CSV-Datei", help_text="Spalten wie in der Vorlage, getrennt mit Semikolon oder Komma."
    )


class InterestForm(forms.ModelForm):
    class Meta:
        model = Interest
        fields = ("name", "is_active")


class ChildAccessForm(forms.Form):
    """Eltern richten den eigenen Zugang ihres Kindes ein: Einladung an die Adresse des Kindes."""

    email = forms.EmailField(label="E-Mail-Adresse")
    sync_member = forms.BooleanField(required=False, initial=True)

    def __init__(self, *args: Any, member: Member, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["email"].label = f"E-Mail-Adresse von {member.first_name}"
        self.fields["email"].help_text = f"Die eigene Adresse von {member.first_name}, nicht deine."
        self.fields["sync_member"].label = f"Auch in die Mitgliedsdaten von {member.first_name} übernehmen"

    def clean_email(self) -> str:
        return str(self.cleaned_data["email"]).strip().lower()
