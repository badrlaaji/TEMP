"""Traitement des messages et des clics reçus par le bot Telegram."""
import html
import logging

from django.utils import timezone

from . import alerts, telegram
from .models import Alerte, Configuration, Dht11, Profil

log = logging.getLogger(__name__)

AIDE = (
    "Commandes disponibles :\n"
    "/etat – dernière mesure et statut\n"
    "/alertes – alertes en attente de validation\n"
    "/aide – cette aide"
)


def _profil_par_chat(chat_id):
    return Profil.objects.select_related("user").filter(telegram_chat_id=str(chat_id), user__is_active=True).first()


def _texte_etat():
    cfg = Configuration.get()
    m = Dht11.objects.order_by("-date").first()
    if not m:
        return "Aucune mesure enregistrée pour le moment."
    ecarts = cfg.statut_mesure(m.temperature, m.humidity)
    statut = "✅ Conforme" if not ecarts else "🚨 Hors limites"
    age = int((timezone.now() - m.date).total_seconds() // 60)
    if cfg.surveiller_hors_ligne and age >= cfg.delai_hors_ligne_minutes:
        statut = f"📡 Capteur silencieux depuis {age} min"
    t = lambda v: f"{v:.1f}".replace(".", ",")  # noqa: E731
    return (
        f"<b>{statut}</b>\n"
        f"🌡 Température : <b>{t(m.temperature)} °C</b> (plage {t(cfg.temp_min)} – {t(cfg.temp_max)})\n"
        f"💧 Humidité : <b>{t(m.humidity)} %</b> (plage {t(cfg.hum_min)} – {t(cfg.hum_max)})\n"
        f"Mesure du {timezone.localtime(m.date).strftime('%d/%m à %H:%M:%S')}"
    )


def _lier(chat, code):
    profil = Profil.objects.select_related("user").filter(code_liaison=code).first()
    if not profil:
        return "Code de liaison inconnu ou expiré. Génère un nouveau lien depuis la page Profil du tableau de bord."
    Profil.objects.filter(telegram_chat_id=str(chat["id"])).exclude(pk=profil.pk).update(telegram_chat_id="")
    profil.telegram_chat_id = str(chat["id"])
    profil.telegram_nom = (chat.get("username") and "@" + chat["username"]) or chat.get("first_name", "")
    profil.save(update_fields=["telegram_chat_id", "telegram_nom"])
    profil.nouveau_code()  # le lien ne peut servir qu'une fois
    niveau = profil.get_niveau_display() or "consultation (aucune alerte)"
    return (
        f"✅ Compte lié à <b>{html.escape(profil.user.get_username())}</b>.\n"
        f"Niveau d'alerte : <b>{niveau}</b>.\n\n{AIDE}"
    )


def traiter_message(message):
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    texte = (message.get("text") or "").strip()
    if not chat_id or not texte.startswith("/"):
        return
    commande, _, argument = texte.partition(" ")
    commande = commande.split("@")[0].lower()
    profil = _profil_par_chat(chat_id)

    if commande == "/start":
        if argument.strip():
            reponse = _lier(chat, argument.strip())
        elif profil:
            reponse = f"Bonjour {html.escape(profil.user.get_username())} 👋\n\n{AIDE}"
        else:
            reponse = (
                "Bonjour 👋 Ce bot envoie les alertes de la chaîne du froid.\n"
                "Pour lier ton compte, ouvre la page <b>Profil</b> du tableau de bord et clique sur "
                "« Lier mon Telegram ».\n"
                f"Ton identifiant Telegram : <code>{chat_id}</code>"
            )
        telegram.envoyer(chat_id, reponse)
        return

    if not profil:
        telegram.envoyer(chat_id, "Compte non lié. Utilise le lien de la page Profil du tableau de bord.")
        return

    if commande == "/etat":
        telegram.envoyer(chat_id, _texte_etat())
    elif commande == "/alertes":
        ouvertes = list(Alerte.objects.filter(statut=Alerte.OUVERTE).order_by("cree_le")[:10])
        if not ouvertes:
            telegram.envoyer(chat_id, "✅ Aucune alerte en attente de validation.")
        for a in ouvertes:
            telegram.envoyer(
                chat_id,
                f"<b>#{a.pk} {html.escape(a.get_type_display())}</b>\n{html.escape(alerts.description(a))}\n"
                f"Depuis le {timezone.localtime(a.cree_le).strftime('%d/%m à %H:%M')} · "
                f"niveau {a.get_niveau_actuel_display() or '–'}",
                telegram.clavier_validation(a.pk) if alerts.peut_valider(profil.user) else None,
            )
    else:
        telegram.envoyer(chat_id, AIDE)


def traiter_callback(callback):
    data = callback.get("data", "")
    chat_id = callback.get("from", {}).get("id")
    profil = _profil_par_chat(chat_id)
    if not data.startswith("ack:"):
        telegram.repondre_callback(callback["id"], "Action inconnue.")
        return
    if not profil or not alerts.peut_valider(profil.user):
        telegram.repondre_callback(callback["id"], "Tu n'es pas autorisé à valider les alertes.", alerte=True)
        return
    try:
        alerte = Alerte.objects.get(pk=int(data.split(":", 1)[1]))
    except (Alerte.DoesNotExist, ValueError):
        telegram.repondre_callback(callback["id"], "Alerte introuvable.", alerte=True)
        return
    if alerts.valider(alerte, profil.user, canal="Telegram"):
        telegram.repondre_callback(callback["id"], "Alerte validée ✅ – l'escalade est arrêtée.")
    else:
        alerte.refresh_from_db()
        qui = alerte.validee_par.username if alerte.validee_par else "?"
        telegram.repondre_callback(callback["id"], f"Déjà validée par {qui}.")
        msg = callback.get("message") or {}
        if msg.get("message_id"):
            try:
                telegram.modifier_message(msg["chat"]["id"], msg["message_id"], alerts.texte_validee(alerte))
            except telegram.TelegramError:
                pass


def traiter_update(update):
    try:
        if "callback_query" in update:
            traiter_callback(update["callback_query"])
        elif "message" in update:
            traiter_message(update["message"])
    except telegram.TelegramError as exc:
        log.warning("Erreur Telegram en traitant une mise à jour : %s", exc)
