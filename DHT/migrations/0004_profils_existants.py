import secrets

from django.conf import settings
from django.db import migrations


def creer(apps, schema_editor):
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    Profil = apps.get_model("DHT", "Profil")
    Configuration = apps.get_model("DHT", "Configuration")
    Configuration.objects.get_or_create(pk=1)
    for user in User.objects.all():
        if not Profil.objects.filter(user=user).exists():
            Profil.objects.create(
                user=user,
                niveau=1 if user.is_superuser else None,
                code_liaison=secrets.token_urlsafe(9)[:12],
            )


class Migration(migrations.Migration):
    dependencies = [("DHT", "0003_alertes_hierarchie"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.RunPython(creer, migrations.RunPython.noop)]
