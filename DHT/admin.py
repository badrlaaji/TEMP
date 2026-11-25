from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .models import Alerte, Configuration, Dht11, EvenementAlerte, Profil

admin.site.site_header = "Chaîne du froid – administration"


@admin.register(Dht11)
class Dht11Admin(admin.ModelAdmin):
    list_display = ("date", "temperature", "humidity")
    date_hierarchy = "date"
    list_filter = ("date",)


@admin.register(Configuration)
class ConfigurationAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Configuration.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class EvenementInline(admin.TabularInline):
    model = EvenementAlerte
    extra = 0
    readonly_fields = ("date", "type", "destinataire", "canal", "message")
    exclude = ("tg_chat_id", "tg_message_id")
    can_delete = False


@admin.register(Alerte)
class AlerteAdmin(admin.ModelAdmin):
    list_display = ("id", "type", "statut", "cree_le", "niveau_actuel", "validee_par", "validee_le")
    list_filter = ("statut", "type", "niveau_actuel")
    inlines = [EvenementInline]


class ProfilInline(admin.StackedInline):
    model = Profil
    can_delete = False
    fields = ("niveau", "telephone", "telegram_chat_id", "telegram_nom", "notifier_email")
    verbose_name_plural = "Hiérarchie d'alerte et Telegram"


User = get_user_model()
admin.site.unregister(User)


@admin.register(User)
class UtilisateurAdmin(UserAdmin):
    inlines = [ProfilInline]
    list_display = ("username", "first_name", "last_name", "email", "niveau", "telegram", "is_active")

    @admin.display(description="Niveau")
    def niveau(self, obj):
        return getattr(getattr(obj, "profil", None), "get_niveau_display", lambda: "")() or "–"

    @admin.display(description="Telegram", boolean=True)
    def telegram(self, obj):
        return bool(getattr(getattr(obj, "profil", None), "telegram_chat_id", ""))
