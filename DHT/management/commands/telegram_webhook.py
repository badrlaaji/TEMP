"""Déclare l'URL publique (HTTPS) du webhook auprès de Telegram.

    python manage.py telegram_webhook https://mon-domaine.ma
    python manage.py telegram_webhook --supprimer
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from DHT import telegram


class Command(BaseCommand):
    help = "Active ou supprime le webhook Telegram."

    def add_arguments(self, parser):
        parser.add_argument("url", nargs="?", help="URL publique du site, ex. https://exemple.ma")
        parser.add_argument("--supprimer", action="store_true")

    def handle(self, *args, **opts):
        if opts["supprimer"]:
            telegram.supprimer_webhook()
            self.stdout.write(self.style.SUCCESS("Webhook supprimé : utilisez coldchain_worker (polling)."))
            return
        if not opts["url"] or not opts["url"].startswith("https://"):
            raise CommandError("Une URL HTTPS est obligatoire.")
        if not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError("Définissez TELEGRAM_WEBHOOK_SECRET dans .env.")
        url = opts["url"].rstrip("/") + "/telegram/webhook/"
        telegram.definir_webhook(url, settings.TELEGRAM_WEBHOOK_SECRET)
        self.stdout.write(self.style.SUCCESS(f"Webhook actif : {url}"))
        self.stdout.write("Lancez le worker avec --sans-telegram pour garder les escalades.")
