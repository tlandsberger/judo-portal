from django.db import migrations

# Veranstaltungsarten und Teilnahme-Rollen für eine neue Datenbank (ADR 0012). Danach pflegt sie die
# Abteilungsleitung im Portal.
TYPES = ["Training", "Wettkampf", "Lehrgang", "Prüfung", "Sonstiges"]
# Name, Arten (leer: alle), Benutzerrollen, Übungsleiter, abrechnungsrelevant, Rolle bei Anmeldung
ROLES = [
    ("Teilnehmer", [], [], False, False, True),
    ("Trainer", ["Training", "Lehrgang"], ["trainer"], True, True, False),
    ("Co-Trainer", ["Training", "Lehrgang"], ["trainer"], True, True, False),
    ("Prüfer", ["Prüfung"], ["trainer"], True, False, False),
    ("Betreuer", ["Wettkampf", "Lehrgang"], ["trainer"], True, False, False),
]


def create_defaults(apps, schema_editor):
    EventType = apps.get_model("events", "EventType")
    ParticipantRole = apps.get_model("events", "ParticipantRole")
    types = {name: EventType.objects.create(name=name, order=order * 10) for order, name in enumerate(TYPES)}
    for order, (name, kinds, user_roles, team, billable, default) in enumerate(ROLES):
        role = ParticipantRole.objects.create(
            name=name, order=order * 10, user_roles=user_roles, is_team=team, is_billable=billable, is_default=default
        )
        role.event_types.set([types[kind] for kind in kinds])


class Migration(migrations.Migration):
    dependencies = [("events", "0001_initial")]

    operations = [migrations.RunPython(create_defaults, migrations.RunPython.noop)]
