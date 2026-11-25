"""Détection des écarts, escalade hiérarchique et notifications.

Fonctionnement de l'escalade :
  1. Une alerte est créée quand N mesures consécutives sortent des seuils
     (ou quand le capteur se tait plus de X minutes).
  2. Elle est envoyée au niveau le plus bas de la hiérarchie qui a des membres
     (Opérateur, puis Superviseur, puis Administrateur).
  3. Si personne ne la valide pendant `delai_escalade_minutes` (2 h par défaut),
     elle passe au niveau supérieur, et ainsi de suite jusqu'à l'administrateur.
  4. La validation (bouton Telegram ou tableau de bord) arrête l'escalade.
"""
import html
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import telegram
from .models import Alerte, Configuration, Dht11, EvenementAlerte, Profil

log = logging.getLogger(__name__)

NOMS_NIVEAUX = dict(Profil.NIVEAUX)


# --------------------------------------------------------------------------- #
# Hiérarchie
# --------------------------------------------------------------------------- #
def membres(niveau):
    return list(
        get_user_model()
        .objects.filter(is_active=True, profil__niveau=niveau)
        .select_related("profil")
        .order_by("username")
    )


def premier_niveau():
    """Niveau le plus bas (numéro le plus grand) qui a au moins un membre."""
    for niveau in (Profil.OPERATEUR, Profil.SUPERVISEUR, Profil.ADMIN):
        if membres(niveau):
            return niveau
    return None


def niveau_superieur(niveau):
    """Prochain niveau au-dessus qui a des membres, ou None."""
    for n in range(niveau - 1, 0, -1):
        if membres(n):
            return n
    return None


def prochaine_escalade(alerte, cfg=None):
    """(date, niveau) de la prochaine escalade prévue, ou (None, None)."""
    if not alerte.est_ouverte or not alerte.niveau_actuel or not alerte.derniere_notification:
        return None, None
    suivant = niveau_superieur(alerte.niveau_actuel)
    if suivant is None:
        return None, None
    cfg = cfg or Configuration.get()
    return alerte.derniere_notification + timedelta(minutes=cfg.delai_escalade_minutes), suivant


# --------------------------------------------------------------------------- #
# Formatage des messages
# --------------------------------------------------------------------------- #
def _fmt(v, unite):
    if v is None:
        return "–"
    return f"{v:.1f} {unite}".replace(".", ",")


def _heure(dt):
    return timezone.localtime(dt).strftime("%d/%m à %H:%M")


def description(alerte):
    if alerte.type == Alerte.HORS_LIGNE:
        return f"Aucune mesure reçue depuis {int(alerte.valeur or 0)} min"
    if alerte.type == Alerte.TEST:
        return "Ceci est une alerte de test déclenchée depuis le tableau de bord"
    sens = "max" if alerte.type in (Alerte.TEMP_HAUTE, Alerte.HUM_HAUTE) else "min"
    return f"{_fmt(alerte.valeur, alerte.unite)} (seuil {sens} {_fmt(alerte.seuil, alerte.unite)})"


def texte_alerte(alerte, escalade_depuis=None):
    cfg = Configuration.get()
    titre = "🚨 <b>Alerte chaîne du froid</b>" if escalade_depuis is None else "⚠️ <b>Alerte escaladée</b>"
    lignes = [
        titre,
        f"<b>{html.escape(alerte.get_type_display())}</b> : {html.escape(description(alerte))}",
        f"Début : {_heure(alerte.cree_le)} · Alerte #{alerte.pk}",
    ]
    if escalade_depuis is not None:
        noms = ", ".join(u.get_full_name() or u.username for u in membres(escalade_depuis)) or "–"
        lignes.append(
            f"Non validée par le niveau {NOMS_NIVEAUX[escalade_depuis]} ({html.escape(noms)}) "
            f"depuis {cfg.delai_escalade_minutes} min."
        )
    lignes.append(f"Vous êtes prévenu en tant que <b>{NOMS_NIVEAUX[alerte.niveau_actuel]}</b>.")
    suivant = niveau_superieur(alerte.niveau_actuel)
    if suivant:
        limite = alerte.derniere_notification + timedelta(minutes=cfg.delai_escalade_minutes)
        lignes.append(
            f"Sans validation avant {timezone.localtime(limite).strftime('%H:%M')}, "
            f"le niveau {NOMS_NIVEAUX[suivant]} sera prévenu."
        )
    return "\n".join(lignes)


def texte_validee(alerte):
    qui = alerte.validee_par.get_full_name() or alerte.validee_par.username if alerte.validee_par else "?"
    t = (
        f"✅ <b>Alerte #{alerte.pk} validée</b>\n"
        f"{html.escape(alerte.get_type_display())} : {html.escape(description(alerte))}\n"
        f"Validée par <b>{html.escape(qui)}</b> le {_heure(alerte.validee_le)}"
    )
    if alerte.commentaire:
        t += f"\n💬 {html.escape(alerte.commentaire)}"
    return t


# --------------------------------------------------------------------------- #
# Envoi
# --------------------------------------------------------------------------- #
def _notifier_utilisateur(alerte, user, texte, avec_bouton=True):
    profil = getattr(user, "profil", None)
    envoye = False
    if profil and profil.telegram_chat_id and telegram.est_configure():
        try:
            res = telegram.envoyer(
                profil.telegram_chat_id, texte, telegram.clavier_validation(alerte.pk) if avec_bouton else None
            )
            EvenementAlerte.objects.create(
                alerte=alerte,
                type=EvenementAlerte.NOTIFICATION,
                destinataire=user,
                canal="telegram",
                message=f"Telegram envoyé à {user.username}",
                tg_chat_id=str(profil.telegram_chat_id),
                tg_message_id=(res or {}).get("message_id"),
            )
            envoye = True
        except telegram.TelegramError as exc:
            log.warning("Échec Telegram pour %s : %s", user.username, exc)
            EvenementAlerte.objects.create(
                alerte=alerte, type=EvenementAlerte.ECHEC, destinataire=user, canal="telegram", message=str(exc)
            )
    if user.email and (getattr(settings, "ALERTES_EMAIL", False) or (profil and profil.notifier_email)):
        try:
            send_mail(
                f"[Chaîne du froid] {alerte.get_type_display()} – alerte #{alerte.pk}",
                html.unescape(texte.replace("<b>", "").replace("</b>", "")),
                None,
                [user.email],
            )
            EvenementAlerte.objects.create(
                alerte=alerte,
                type=EvenementAlerte.NOTIFICATION,
                destinataire=user,
                canal="email",
                message=f"Email envoyé à {user.email}",
            )
            envoye = True
        except Exception as exc:  # noqa: BLE001
            EvenementAlerte.objects.create(
                alerte=alerte, type=EvenementAlerte.ECHEC, destinataire=user, canal="email", message=str(exc)
            )
    if not envoye:
        EvenementAlerte.objects.create(
            alerte=alerte,
            type=EvenementAlerte.INFO,
            destinataire=user,
            message=f"{user.username} n'a aucun canal de notification actif (Telegram non lié).",
        )
    return envoye


def notifier_niveau(alerte, niveau, escalade_depuis=None, now=None):
    alerte.niveau_actuel = niveau
    alerte.derniere_notification = now or timezone.now()
    alerte.save(update_fields=["niveau_actuel", "derniere_notification"])
    texte = texte_alerte(alerte, escalade_depuis)
    for user in membres(niveau):
        _notifier_utilisateur(alerte, user, texte)


def destinataires_notifies(alerte):
    ids = alerte.evenements.filter(type=EvenementAlerte.NOTIFICATION).values_list("destinataire_id", flat=True)
    return list(get_user_model().objects.filter(id__in=set(ids)).select_related("profil"))


# --------------------------------------------------------------------------- #
# Cycle de vie
# --------------------------------------------------------------------------- #
def creer_alerte(type_, valeur=None, seuil=None, now=None):
    now = now or timezone.now()
    alerte = Alerte.objects.create(type=type_, valeur=valeur, valeur_extreme=valeur, seuil=seuil)
    if now != alerte.cree_le:
        Alerte.objects.filter(pk=alerte.pk).update(cree_le=now)
        alerte.cree_le = now
    EvenementAlerte.objects.create(alerte=alerte, type=EvenementAlerte.CREATION, message=description(alerte))
    niveau = premier_niveau()
    if niveau is None:
        EvenementAlerte.objects.create(
            alerte=alerte,
            type=EvenementAlerte.INFO,
            message="Aucun membre dans la hiérarchie d'alerte : personne n'a été prévenu.",
        )
        return alerte
    notifier_niveau(alerte, niveau, now=now)
    return alerte


def _active(type_):
    """Dernière alerte de ce type si elle est encore 'en cours' (ouverte ou pas revenue à la normale)."""
    dernier = Alerte.objects.filter(type=type_).order_by("-cree_le", "-id").first()
    if dernier and (dernier.statut == Alerte.OUVERTE or dernier.retour_normale_le is None):
        return dernier
    return None


def _marquer_retour(alerte, now, message):
    alerte.retour_normale_le = now
    alerte.save(update_fields=["retour_normale_le"])
    EvenementAlerte.objects.create(alerte=alerte, type=EvenementAlerte.RETOUR, message=message)
    if alerte.est_ouverte and telegram.est_configure():
        texte = (
            f"ℹ️ <b>Alerte #{alerte.pk}</b> : retour à la normale ({html.escape(message)}).\n"
            "L'alerte reste à valider."
        )
        for user in membres(alerte.niveau_actuel) if alerte.niveau_actuel else []:
            if user.profil.telegram_chat_id:
                try:
                    telegram.envoyer(user.profil.telegram_chat_id, texte, telegram.clavier_validation(alerte.pk))
                except telegram.TelegramError:
                    pass


REGLES = [
    # type, champ, test "hors limite", attribut seuil, pire valeur
    (Alerte.TEMP_HAUTE, "temperature", lambda v, c: v > c.temp_max, "temp_max", max),
    (Alerte.TEMP_BASSE, "temperature", lambda v, c: v < c.temp_min, "temp_min", min),
    (Alerte.HUM_HAUTE, "humidity", lambda v, c: v > c.hum_max, "hum_max", max),
    (Alerte.HUM_BASSE, "humidity", lambda v, c: v < c.hum_min, "hum_min", min),
]


@transaction.atomic
def evaluer_mesure(mesure, now=None):
    """Appelée à chaque nouvelle mesure. Retourne les alertes créées."""
    now = now or mesure.date or timezone.now()
    cfg = Configuration.get()
    creees = []

    hors_ligne = _active(Alerte.HORS_LIGNE)
    if hors_ligne and hors_ligne.retour_normale_le is None:
        _marquer_retour(hors_ligne, now, "le capteur émet de nouveau")

    recentes = None
    for type_, champ, hors, attr_seuil, pire in REGLES:
        valeur = getattr(mesure, champ)
        active = _active(type_)
        if hors(valeur, cfg):
            if active:
                if active.retour_normale_le is None:
                    active.valeur_extreme = pire(active.valeur_extreme or valeur, valeur)
                    active.save(update_fields=["valeur_extreme"])
                    continue
                # alerte ouverte mais revenue à la normale puis nouvel écart : on rouvre le suivi
                active.retour_normale_le = None
                active.valeur_extreme = pire(active.valeur_extreme or valeur, valeur)
                active.save(update_fields=["retour_normale_le", "valeur_extreme"])
                EvenementAlerte.objects.create(
                    alerte=active, type=EvenementAlerte.INFO, message=f"Nouvel écart : {_fmt(valeur, active.unite)}"
                )
                continue
            if recentes is None:
                recentes = list(Dht11.objects.order_by("-date", "-id")[: cfg.confirmations])
            if len(recentes) >= cfg.confirmations and all(hors(getattr(r, champ), cfg) for r in recentes):
                creees.append(creer_alerte(type_, valeur=valeur, seuil=getattr(cfg, attr_seuil), now=now))
        elif active and active.retour_normale_le is None:
            _marquer_retour(active, now, f"{_fmt(valeur, active.unite)}")
    return creees


def verifier_hors_ligne(now=None):
    now = now or timezone.now()
    cfg = Configuration.get()
    if not cfg.surveiller_hors_ligne:
        return None
    derniere = Dht11.objects.order_by("-date").first()
    if not derniere:
        return None
    silence = now - derniere.date
    if silence < timedelta(minutes=cfg.delai_hors_ligne_minutes):
        return None
    if _active(Alerte.HORS_LIGNE):
        return None
    return creer_alerte(Alerte.HORS_LIGNE, valeur=round(silence.total_seconds() / 60), now=now)


def traiter_escalades(now=None):
    """Fait monter d'un niveau les alertes non validées dans le délai. Retourne les alertes escaladées."""
    now = now or timezone.now()
    cfg = Configuration.get()
    limite = now - timedelta(minutes=cfg.delai_escalade_minutes)
    escaladees = []
    qs = Alerte.objects.filter(
        statut=Alerte.OUVERTE, niveau_actuel__gt=Profil.ADMIN, derniere_notification__lte=limite
    )
    for alerte in qs:
        with transaction.atomic():
            alerte = Alerte.objects.select_for_update().get(pk=alerte.pk)
            if alerte.statut != Alerte.OUVERTE:
                continue
            suivant = niveau_superieur(alerte.niveau_actuel)
            if suivant is None:
                continue
            ancien = alerte.niveau_actuel
            EvenementAlerte.objects.create(
                alerte=alerte,
                type=EvenementAlerte.ESCALADE,
                message=f"Non validée en {cfg.delai_escalade_minutes} min : "
                f"{NOMS_NIVEAUX[ancien]} → {NOMS_NIVEAUX[suivant]}",
            )
            notifier_niveau(alerte, suivant, escalade_depuis=ancien, now=now)
            escaladees.append(alerte)
    return escaladees


def peut_valider(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False
    profil = getattr(user, "profil", None)
    return user.is_superuser or (profil is not None and profil.niveau is not None)


def valider(alerte, user, commentaire="", canal="tableau de bord"):
    """Valide l'alerte. Retourne False si elle l'était déjà."""
    with transaction.atomic():
        alerte = Alerte.objects.select_for_update().get(pk=alerte.pk)
        if alerte.statut == Alerte.VALIDEE:
            return False
        alerte.statut = Alerte.VALIDEE
        alerte.validee_par = user
        alerte.validee_le = timezone.now()
        alerte.commentaire = (commentaire or "").strip()[:1000]
        alerte.save(update_fields=["statut", "validee_par", "validee_le", "commentaire"])
        EvenementAlerte.objects.create(
            alerte=alerte,
            type=EvenementAlerte.VALIDATION,
            destinataire=user,
            canal=canal,
            message=f"Validée par {user.get_full_name() or user.username} via {canal}"
            + (f" : « {alerte.commentaire} »" if alerte.commentaire else ""),
        )
    _informer_validation(alerte)
    return True


def _informer_validation(alerte):
    """Retire les boutons des messages envoyés et prévient les personnes notifiées."""
    if not telegram.est_configure():
        return
    texte = texte_validee(alerte)
    deja = set()
    for ev in alerte.evenements.filter(type=EvenementAlerte.NOTIFICATION, canal="telegram"):
        if not ev.tg_chat_id or not ev.tg_message_id:
            continue
        try:
            telegram.modifier_message(ev.tg_chat_id, ev.tg_message_id, texte)
            deja.add(ev.tg_chat_id)
        except telegram.TelegramError as exc:
            log.info("Impossible de modifier le message %s : %s", ev.tg_message_id, exc)


def alerte_de_test(user):
    return creer_alerte(Alerte.TEST)
