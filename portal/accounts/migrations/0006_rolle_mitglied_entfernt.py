"""Die Rolle „Mitglied“ entfällt: Ob jemand Mitglied ist, zeigt die Verknüpfung mit dem eigenen Profil."""

from django.db import migrations


def remove_member_role(apps, schema_editor):
    for name in ("User", "Invitation"):
        model = apps.get_model("accounts", name)
        for obj in model.objects.all():
            if "member" in obj.roles:
                obj.roles = [role for role in obj.roles if role != "member"]
                obj.save(update_fields=["roles"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0005_email_aendern")]

    operations = [migrations.RunPython(remove_member_role, migrations.RunPython.noop)]
