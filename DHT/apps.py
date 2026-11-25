from django.apps import AppConfig


class DhtConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "DHT"
    verbose_name = "Chaîne du froid"

    def ready(self):
        from . import signals  # noqa: F401
