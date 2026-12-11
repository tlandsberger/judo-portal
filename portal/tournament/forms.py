from __future__ import annotations

from dataclasses import fields
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django import forms

from . import classes, source
from .models import AgeClass, Competitor, Match, MatchResult
from .results import RESULT_LABELS
from .services import DRAW_MODES, Settings

LABELS = {
    "group_size": "Zielgröße einer Gruppe",
    "weight_spread_pct": "Gewichtsabstand in Prozent vom Leichtesten",
    "age_years": "Altersabstand in Jahrgängen",
    "grade_steps": "Graduierungsabstand in Stufen",
    "weight_factor": "Gewicht gewichten",
    "age_factor": "Alter gewichten",
    "grade_factor": "Graduierung gewichten",
    "gender_penalty": "Aufschlag bei gemischten Geschlechtern",
    "pool_max": "Jeder gegen jeden bis",
    "prepool_max": "K.-o. mit Vorrunde bis",
    "draw_mode": "Auslosung",
    "min_rest": "Mindestpause in Kämpfen",
    "pair_bouts": "Kämpfe beim Freundschaftskampf",
}
HELP = {
    "group_size": "Wie viele Wettkämpfer eine Gruppe im Vorschlag möglichst hat.",
    "weight_spread_pct": "Wie weit das Gewicht in einer Gruppe auseinanderliegen darf, bevor es markiert wird.",
    "pool_max": "Bis zu dieser Gruppengröße kämpft jeder gegen jeden.",
    "prepool_max": "Bis zu dieser Gruppengröße gibt es K.-o. mit Vorrunde, darüber Doppel-K.-o.",
}


POSITIVE = ("group_size", "pool_max", "prepool_max", "pair_bouts")


class SettingsForm(forms.Form):
    """Alle Einstellungen des Vorschlags; ein leeres Feld bedeutet die Voreinstellung."""

    def __init__(self, *args: Any, settings: Settings, **kwargs: Any) -> None:
        defaults = Settings()
        kwargs.setdefault("initial", {f.name: getattr(settings, f.name) for f in fields(Settings)})
        super().__init__(*args, **kwargs)
        for field in fields(Settings):
            default = getattr(defaults, field.name)
            label = LABELS[field.name]
            help_text = HELP.get(field.name, "")
            if field.name == "draw_mode":
                self.fields[field.name] = forms.ChoiceField(
                    label=label, choices=DRAW_MODES, required=False, help_text=help_text
                )
            elif isinstance(default, float):
                self.fields[field.name] = forms.FloatField(
                    label=label, required=False, min_value=0, help_text=help_text
                )
            else:
                minimum = 1 if field.name in POSITIVE else 0
                self.fields[field.name] = forms.IntegerField(
                    label=label, required=False, min_value=minimum, help_text=help_text
                )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        defaults = Settings()
        for field in fields(Settings):
            if cleaned.get(field.name) in (None, ""):
                cleaned[field.name] = getattr(defaults, field.name)
        pool, prepool = cleaned.get("pool_max"), cleaned.get("prepool_max")
        if (
            "pool_max" not in self.errors
            and "prepool_max" not in self.errors
            and pool is not None
            and prepool is not None
            and pool > prepool
        ):
            self.add_error("pool_max", "„Jeder gegen jeden bis“ darf nicht größer sein als „K.-o. mit Vorrunde bis“.")
        return cleaned

    def to_settings(self) -> Settings:
        return Settings(**{f.name: self.cleaned_data[f.name] for f in fields(Settings)})


class AgeClassForm(forms.ModelForm):
    """Altersklasse mit ihren Gewichtsklassen als Liste, z. B. „-24, -27, +50“ (die „+“-Klasse ist offen)."""

    weights_m = forms.CharField(
        label="Gewichtsklassen männlich", required=False, help_text="Kommagetrennt, z. B. -24, -27, +50."
    )
    weights_w = forms.CharField(label="Gewichtsklassen weiblich", required=False)

    class Meta:
        model = AgeClass
        fields = (
            "name",
            "min_age",
            "max_age",
            "fight_seconds",
            "golden_score_seconds",
            "osaekomi_ippon_seconds",
            "osaekomi_wazaari_seconds",
            "notes",
        )
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["weights_m"].initial = classes.format_weights(self.instance, "m")
            self.fields["weights_w"].initial = classes.format_weights(self.instance, "w")

    def _clean_weights(self, name: str) -> list:
        try:
            return classes.parse_weights(self.cleaned_data.get(name, ""))
        except ValueError:
            raise forms.ValidationError("Bitte Gewichte wie „-24, -27, +50“ angeben.") from None

    def clean_weights_m(self) -> list:
        return self._clean_weights("weights_m")

    def clean_weights_w(self) -> list:
        return self._clean_weights("weights_w")

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        low, high = cleaned.get("min_age"), cleaned.get("max_age")
        if low is not None and high is not None and low > high:
            self.add_error("max_age", "Das Höchstalter darf nicht kleiner sein als das Mindestalter.")
        return cleaned

    def has_changed(self) -> bool:
        return super().has_changed()

    def save(self, commit: bool = True) -> AgeClass:
        instance = super().save(commit=commit)
        if commit:
            for gender in ("m", "w"):
                limits = self.cleaned_data[f"weights_{gender}"]
                if limits != classes.parse_weights(classes.format_weights(instance, gender)):
                    classes.set_weights(instance, gender, limits)
        return instance


class CompetitorForm(forms.ModelForm):
    gender = forms.ChoiceField(label="Geschlecht", required=False, choices=[("", "offen"), *source.GENDER_CHOICES])
    grade = forms.ChoiceField(label="Graduierung", required=False, choices=[("", "–"), *source.GRADE_CHOICES])

    class Meta:
        model = Competitor
        fields = ("first_name", "last_name", "club", "birth_year", "gender", "grade", "reported_kg", "weighed_kg")
        help_texts = {
            "reported_kg": "Beim Termin angegeben oder bei der Nachmeldung genannt.",
            "weighed_kg": "Ergebnis des Wiegens; zählt vor dem gemeldeten Gewicht.",
        }


class WeighForm(forms.Form):
    """Gewicht aus dem Handy-Feld: Komma oder Punkt, ein Nachkommastelle genügt."""

    kg = forms.CharField(label="Gewicht (kg)", max_length=10)

    def clean_kg(self) -> Decimal:
        raw = (self.cleaned_data["kg"] or "").strip().replace(",", ".")
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise forms.ValidationError("Bitte ein Gewicht wie 34,8 eingeben.") from None
        if not value.is_finite() or not Decimal("1") <= value <= Decimal("300"):
            raise forms.ValidationError("Bitte ein Gewicht wie 34,8 eingeben.")
        return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def competitor_label(competitor: Competitor | None) -> str:
    """Name mit Verein, wie er am Kampf steht."""
    if competitor is None:
        return "offen"
    return f"{competitor} ({competitor.club})" if competitor.club else str(competitor)


class ResultForm(forms.Form):
    """Ergebnis eines Kampfs: Sieger (Weiß/Blau) und Wertung; Unentschieden nur im Freundschaftskampf."""

    winner = forms.ChoiceField(label="Sieger", required=False, widget=forms.RadioSelect)
    result = forms.ChoiceField(label="Wertung", widget=forms.RadioSelect)

    def __init__(self, *args: Any, match: Match, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.match = match
        self.fields["winner"].choices = [  # type: ignore[attr-defined]
            ("white", f"Weiß: {competitor_label(match.white)}"),
            ("blue", f"Blau: {competitor_label(match.blue)}"),
        ]
        self.fields["result"].choices = [  # type: ignore[attr-defined]
            (value, label) for value, label in RESULT_LABELS.items() if value != MatchResult.DRAW or match.friendly
        ]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if data.get("result") == MatchResult.DRAW:
            data["winner"] = ""
        elif data.get("result") and not data.get("winner"):
            self.add_error("winner", "Bitte wähle den Sieger.")
        return data

    def winner_competitor(self) -> Competitor | None:
        side = self.cleaned_data.get("winner")
        return self.match.white if side == "white" else self.match.blue if side == "blue" else None
