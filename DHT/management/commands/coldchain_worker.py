"""Tâche de fond : escalade des alertes, détection capteur hors ligne, bot Telegram.

    python manage.py coldchain_worker          # boucle infinie (à laisser tourner)
    python manage.py coldchain_worker --once   # un seul passage (pour cron / planificateur)
"""
import logging
import time

from django.core.management.base import BaseCommand

from DHT import alerts, bot, telegram

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Surveille les escalades d'alertes et répond au bot Telegram."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Un seul passage puis arrêt.")
        parser.add_argument("--sans-telegram", action="store_true", help="Ne pas lire les messages Telegram (webhook).")
        parser.add_argument("--intervalle", type=int, default=20, help="Secondes entre deux vérifications.")

    def verifier(self):
        a = alerts.verifier_hors_ligne()
        if a:
            self.stdout.write(self.style.WARNING(f"Alerte #{a.pk} : capteur hors ligne"))
        for a in alerts.traiter_escalades():
            self.stdout.write(self.style.WARNING(f"Alerte #{a.pk} escaladée au niveau {a.get_niveau_actuel_display()}"))

    def handle(self, *args, **opts):
        polling = telegram.est_configure() and not opts["sans_telegram"]
        if polling:
            try:
                telegram.supprimer_webhook()  # getUpdates est refusé si un webhook est actif
                moi = telegram.info_bot()
                self.stdout.write(self.style.SUCCESS(f"Bot Telegram @{moi.get('username')} en écoute."))
            except telegram.TelegramError as exc:
                self.stdout.write(self.style.ERROR(f"Telegram indisponible : {exc}"))
        else:
            self.stdout.write("Telegram : non configuré ou désactivé (TELEGRAM_BOT_TOKEN).")

        offset = None
        while True:
            try:
                self.verifier()
            except Exception:  # noqa: BLE001
                log.exception("Erreur pendant la vérification des alertes")
            if opts["once"]:
                if polling:
                    try:
                        maj = telegram.recuperer_mises_a_jour(None, attente=0)
                        for u in maj:
                            bot.traiter_update(u)
                        if maj:  # confirme la lecture pour ne pas les retraiter au prochain passage
                            telegram.recuperer_mises_a_jour(maj[-1]["update_id"] + 1, attente=0)
                    except telegram.TelegramError as exc:
                        self.stdout.write(self.style.ERROR(str(exc)))
                return
            if polling:
                try:
                    for u in telegram.recuperer_mises_a_jour(offset, attente=opts["intervalle"]):
                        offset = u["update_id"] + 1
                        bot.traiter_update(u)
                except telegram.TelegramError as exc:
                    self.stdout.write(self.style.ERROR(f"Telegram : {exc}"))
                    time.sleep(opts["intervalle"])
            else:
                time.sleep(opts["intervalle"])
