from __future__ import annotations

from dataclasses import fields
from typing import Any

from django import forms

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
                self.fields[field.name] = forms.IntegerField(
                    label=label, required=False, min_value=0, help_text=help_text
                )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        defaults = Settings()
        for field in fields(Settings):
            if cleaned.get(field.name) in (None, ""):
                cleaned[field.name] = getattr(defaults, field.name)
        return cleaned

    def to_settings(self) -> Settings:
        return Settings(**{f.name: self.cleaned_data[f.name] for f in fields(Settings)})
