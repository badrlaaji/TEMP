"""Client minimal de l'API Telegram Bot (sans dépendance externe)."""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)


class TelegramError(Exception):
    pass


def est_configure():
    return bool(getattr(settings, "TELEGRAM_BOT_TOKEN", ""))


def appel(methode, _timeout=15, **params):
    """Appelle une méthode de l'API Bot et retourne le champ `result`."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN n'est pas défini.")
    url = f"https://api.telegram.org/bot{token}/{methode}"
    data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=_timeout) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode())
        except Exception:  # noqa: BLE001
            raise TelegramError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TelegramError(f"Telegram injoignable : {exc}") from exc
    if not payload.get("ok"):
        raise TelegramError(payload.get("description", "Erreur Telegram inconnue"))
    return payload.get("result")


def clavier_validation(alerte_id):
    boutons = [[{"text": "✅ Valider l'alerte", "callback_data": f"ack:{alerte_id}"}]]
    site = getattr(settings, "SITE_URL", "")
    if site.startswith("https://"):
        boutons.append([{"text": "Ouvrir le tableau de bord", "url": f"{site.rstrip('/')}/alertes/{alerte_id}/"}])
    return {"inline_keyboard": boutons}


def envoyer(chat_id, texte, clavier=None):
    return appel(
        "sendMessage",
        chat_id=chat_id,
        text=texte,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=clavier,
    )


def modifier_message(chat_id, message_id, texte):
    """Remplace le texte d'un message et retire ses boutons."""
    return appel(
        "editMessageText",
        chat_id=chat_id,
        message_id=message_id,
        text=texte,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup={"inline_keyboard": []},
    )


def repondre_callback(callback_id, texte, alerte=False):
    return appel("answerCallbackQuery", callback_query_id=callback_id, text=texte, show_alert=alerte)


def recuperer_mises_a_jour(offset=None, attente=20):
    """Long-polling : attend jusqu'à `attente` secondes de nouveaux messages."""
    return appel(
        "getUpdates",
        _timeout=attente + 10,
        offset=offset,
        timeout=attente,
        allowed_updates=["message", "callback_query"],
    )


def definir_webhook(url, secret=""):
    return appel("setWebhook", url=url, secret_token=secret or None, allowed_updates=["message", "callback_query"])


def supprimer_webhook():
    return appel("deleteWebhook")


def info_bot():
    return appel("getMe")
