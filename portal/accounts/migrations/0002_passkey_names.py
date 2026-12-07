"""Passkeys mit allauths Standardnamen („Hauptschlüssel“ …) einmalig nach dem Passwortmanager benennen (ADR 0031).

Selbst vergebene Namen bleiben. Das Gerät ist nachträglich nicht bekannt; ohne erkannten Passwortmanager bleibt der
Name, wie er ist.
"""

from django.db import migrations


def rename(apps, schema_editor):
    from portal.accounts import passkeys

    Authenticator = apps.get_model("mfa", "Authenticator")
    rows = Authenticator.objects.filter(type="webauthn").order_by("user_id", "pk")
    taken: dict[int, set[str]] = {}
    for row in rows:
        taken.setdefault(row.user_id, set()).add(str(row.data.get("name", "")))
    for row in rows:
        name = str(row.data.get("name", ""))
        if not passkeys.DEFAULT_NAME.match(name):
            continue
        provider = passkeys.provider_name(passkeys.aaguid_of(row.data.get("credential") or {}))
        if not provider:
            continue
        names = taken[row.user_id] - {name}
        row.data["name"] = passkeys.suggest_name(provider, "", names)
        row.save(update_fields=["data"])
        taken[row.user_id] = names | {row.data["name"]}


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
        ("mfa", "0003_authenticator_type_uniq"),
    ]

    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]
