"""Vorlagen zum Start: inaktiv und mit Platzhaltertexten, die die Abteilungsleitung vor dem Aktivieren ersetzt."""

from django.db import migrations

# (Name, Art, Merkmal, Turnus, gültig Jahre, Gültig bis eintragen, Anhang, Text)
SEEDS = [
    (
        "Erklärung zur Übungsleiterpauschale",
        "declaration",
        "trainer_allowance",
        "yearly",
        None,
        False,
        "forbidden",
        "Platzhalter: Hier steht der Text der Erklärung zur Übungsleiterpauschale.",
    ),
    (
        "Ehrenkodex / Selbstverpflichtung",
        "declaration",
        "",
        "once",
        None,
        False,
        "forbidden",
        "Platzhalter: Hier steht der Text des Ehrenkodex.",
    ),
    (
        "Erweitertes Führungszeugnis",
        "proof",
        "police_certificate",
        "once",
        5,
        False,
        "forbidden",
        "Platzhalter: Hier steht der Hinweis zum erweiterten Führungszeugnis.",
    ),
    (
        "Erste-Hilfe-Kurs",
        "proof",
        "",
        "once",
        2,
        False,
        "allowed",
        "Platzhalter: Hier steht der Hinweis zum Nachweis des Erste-Hilfe-Kurses.",
    ),
    (
        "Trainerlizenz",
        "proof",
        "",
        "once",
        None,
        True,
        "allowed",
        "Platzhalter: Hier steht der Hinweis zum Nachweis der Trainerlizenz.",
    ),
]


def seed(apps, schema_editor):
    Template = apps.get_model("compliance", "Template")
    TemplateVersion = apps.get_model("compliance", "TemplateVersion")
    for position, (name, kind, marker, cycle, years, until_entered, attachment, text) in enumerate(SEEDS, start=1):
        template = Template.objects.create(
            name=name,
            kind=kind,
            marker=marker,
            cycle=cycle,
            valid_years=years,
            valid_until_entered=until_entered,
            attachment=attachment,
            is_active=False,
            position=position,
        )
        TemplateVersion.objects.create(template=template, number=1, text=text, created_by_name="Portal")


def unseed(apps, schema_editor):
    apps.get_model("compliance", "Template").objects.filter(name__in=[s[0] for s in SEEDS]).delete()


class Migration(migrations.Migration):
    dependencies = [("compliance", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
