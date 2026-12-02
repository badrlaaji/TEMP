import csv
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import alerts, history, telegram
from .api import etat_courant
from .forms import ConfigurationForm, ValidationForm
from .models import Alerte, Configuration, Dht11, EvenementAlerte, Profil


def _profil(user):
    profil, _ = Profil.objects.get_or_create(user=user, defaults={"niveau": Profil.ADMIN if user.is_superuser else None})
    return profil


def _alertes_ouvertes(cfg):
    lst = list(Alerte.objects.filter(statut=Alerte.OUVERTE).select_related("validee_par").order_by("cree_le"))
    for a in lst:
        a.escalade_le, a.escalade_niveau = alerts.prochaine_escalade(a, cfg)
        a.escalade_niveau_nom = dict(Profil.NIVEAUX).get(a.escalade_niveau)
        a.notifies = alerts.membres(a.niveau_actuel) if a.niveau_actuel else []
    return lst


GRANDEURS = {
    "temperature": {
        "cle": "temp",
        "titre": "Température",
        "unite": "°C",
        "champ": "temperature",
        "decimales": 1,
    },
    "humidite": {
        "cle": "hum",
        "titre": "Humidité",
        "unite": "%",
        "champ": "humidity",
        "decimales": 0,
    },
}


def _safe_next(request, defaut):
    suivant = request.POST.get("next", "")
    return suivant if suivant.startswith("/") and not suivant.startswith("//") else defaut


@login_required
def dht_view(request):
    cfg = Configuration.get()
    etat = etat_courant()
    derniere = Dht11.objects.order_by("-date").first()
    cartes = []
    for slug, bas, haut, marge in (
        ("temperature", cfg.temp_min, cfg.temp_max, 0.6),
        ("humidite", cfg.hum_min, cfg.hum_max, 0.35),
    ):
        g = GRANDEURS[slug]
        valeur = getattr(derniere, g["champ"]) if derniere else None
        cartes.append(
            {
                **g,
                "slug": slug,
                "bas": bas,
                "haut": haut,
                "valeur": valeur,
                "hors": valeur is not None and not (bas <= valeur <= haut),
                "echelle": {"min": bas - (haut - bas) * marge, "max": haut + (haut - bas) * marge},
            }
        )
    ouvertes = {a.pk: a for a in _alertes_ouvertes(cfg)}
    incidents = []
    for a in Alerte.objects.select_related("validee_par")[:5]:
        incidents.append(ouvertes.get(a.pk, a))
    affichees = {a.pk for a in incidents}
    return render(
        request,
        "DHT/dashboard.html",
        {
            "cfg": cfg,
            "etat": etat,
            "derniere": derniere,
            "cartes": cartes,
            "incidents": incidents,
            "nb_ouvertes": len(ouvertes),
            "ouvertes_cachees": len([pk for pk in ouvertes if pk not in affichees]),
            "total_mesures": Dht11.objects.count(),
            "profil": _profil(request.user),
            "nav": "dashboard",
        },
    )


@login_required
def mesure_detail(request, grandeur):
    if grandeur not in GRANDEURS:
        raise Http404
    cfg = Configuration.get()
    g = GRANDEURS[grandeur]
    derniere = Dht11.objects.order_by("-date").first()
    etat = etat_courant()
    valeur = getattr(derniere, g["champ"]) if derniere else None
    if g["cle"] == "temp":
        bas, haut = cfg.temp_min, cfg.temp_max
    else:
        bas, haut = cfg.hum_min, cfg.hum_max
    return render(
        request,
        "DHT/mesure.html",
        {
            "cfg": cfg,
            "g": g,
            "grandeur": grandeur,
            "autre": "humidite" if grandeur == "temperature" else "temperature",
            "derniere": derniere,
            "valeur": valeur,
            "hors": valeur is not None and not (bas <= valeur <= haut),
            "bas": bas,
            "haut": haut,
            "hors_ligne": etat["statut"] == "hors_ligne",
            "periodes": history.PERIODES,
            "nav": grandeur,
        },
    )


@login_required
def historique(request):
    cfg = Configuration.get()
    periode = history.periode_depuis_requete(request.GET)
    qs = history.mesures(periode).order_by("-date")
    filtre = request.GET.get("filtre", "")
    if filtre == "hors":
        qs = qs.filter(
            Q(temperature__gt=cfg.temp_max)
            | Q(temperature__lt=cfg.temp_min)
            | Q(humidity__gt=cfg.hum_max)
            | Q(humidity__lt=cfg.hum_min)
        )
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    for m in page:
        m.ecarts = cfg.statut_mesure(m.temperature, m.humidity)
    stats = history.statistiques(periode, cfg)
    derniere = Dht11.objects.order_by("-date").values_list("date", flat=True).first()
    return render(
        request,
        "DHT/historique.html",
        {
            "cfg": cfg,
            "periode": periode,
            "periodes": history.PERIODES,
            "page": page,
            "filtre": filtre,
            "stats": stats,
            "derniere_date": derniere,
            "nav": "historique",
        },
    )


def _fr(v, n=1):
    return "" if v is None else f"{v:.{n}f}".replace(".", ",")


@login_required
def export_csv(request):
    """CSV (compatible Excel FR). ?grandeur=temperature|humidite limite l'export à une seule mesure."""
    cfg = Configuration.get()
    periode = history.periode_depuis_requete(request.GET)
    grandeur = request.GET.get("grandeur", "")
    g = GRANDEURS.get(grandeur)
    reponse = HttpResponse(content_type="text/csv; charset=utf-8")
    prefixe = grandeur if g else "mesures"
    nom = f"{prefixe}_{timezone.localtime(periode.debut):%Y%m%d-%H%M}_{timezone.localtime(periode.fin):%Y%m%d-%H%M}.csv"
    reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
    reponse.write("\ufeff")  # BOM pour qu'Excel lise les accents
    w = csv.writer(reponse, delimiter=";")
    libelles = dict(Alerte.TYPES)
    if g:
        w.writerow(["Date", "Heure", f"{g['titre']} ({g['unite']})", "Seuil min", "Seuil max", "Statut"])
        bas, haut = (cfg.temp_min, cfg.temp_max) if g["cle"] == "temp" else (cfg.hum_min, cfg.hum_max)
        for d, v in history.mesures(periode).order_by("date").values_list("date", g["champ"]).iterator():
            loc = timezone.localtime(d)
            statut = "Conforme" if bas <= v <= haut else ("Trop haute" if v > haut else "Trop basse")
            w.writerow([loc.strftime("%d/%m/%Y"), loc.strftime("%H:%M:%S"), _fr(v), _fr(bas), _fr(haut), statut])
        return reponse
    w.writerow(["Date", "Heure", "Température (°C)", "Humidité (%)", "Statut", "Écarts"])
    for d, t, h in history.mesures(periode).order_by("date").values_list("date", "temperature", "humidity").iterator():
        ecarts = cfg.statut_mesure(t, h)
        loc = timezone.localtime(d)
        w.writerow(
            [
                loc.strftime("%d/%m/%Y"),
                loc.strftime("%H:%M:%S"),
                _fr(t),
                _fr(h),
                "Hors limites" if ecarts else "Conforme",
                ", ".join(libelles[e] for e in ecarts),
            ]
        )
    return reponse


@login_required
def rapport(request):
    cfg = Configuration.get()
    periode = history.periode_depuis_requete(request.GET)
    alertes_periode = (
        Alerte.objects.filter(cree_le__gte=periode.debut, cree_le__lte=periode.fin)
        .exclude(type=Alerte.TEST)
        .select_related("validee_par")
        .order_by("cree_le")
    )
    return render(
        request,
        "DHT/rapport.html",
        {
            "cfg": cfg,
            "periode": periode,
            "stats": history.statistiques(periode, cfg),
            "alertes": alertes_periode,
            "genere_le": timezone.now(),
            "auteur": request.user,
        },
    )


@login_required
def liste_alertes(request):
    qs = Alerte.objects.select_related("validee_par")
    statut = request.GET.get("statut", "")
    type_ = request.GET.get("type", "")
    if statut in (Alerte.OUVERTE, Alerte.VALIDEE):
        qs = qs.filter(statut=statut)
    if type_ in dict(Alerte.TYPES):
        qs = qs.filter(type=type_)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    for a in page:
        if a.validee_le:
            a.delai_validation = a.validee_le - a.cree_le
    return render(
        request,
        "DHT/alertes.html",
        {
            "page": page,
            "statut": statut,
            "type": type_,
            "types": Alerte.TYPES,
            "nb_ouvertes": Alerte.objects.filter(statut=Alerte.OUVERTE).count(),
            "nav": "alertes",
        },
    )


@login_required
def detail_alerte(request, pk):
    cfg = Configuration.get()
    alerte = get_object_or_404(Alerte.objects.select_related("validee_par"), pk=pk)
    alerte.escalade_le, alerte.escalade_niveau = alerts.prochaine_escalade(alerte, cfg)
    alerte.escalade_niveau_nom = dict(Profil.NIVEAUX).get(alerte.escalade_niveau)
    alerte.notifies = alerts.membres(alerte.niveau_actuel) if alerte.niveau_actuel else []
    debut = alerte.cree_le - timedelta(minutes=30)
    fin = (alerte.fin or timezone.now()) + timedelta(minutes=30)
    query = (
        f"debut={timezone.localtime(debut):%Y-%m-%dT%H:%M}&fin={timezone.localtime(fin):%Y-%m-%dT%H:%M}"
    )
    etapes = []
    for niveau in (Profil.OPERATEUR, Profil.SUPERVISEUR, Profil.ADMIN):
        m = alerts.membres(niveau)
        if not m:
            continue
        evs = alerte.evenements.filter(
            type__in=[EvenementAlerte.NOTIFICATION, EvenementAlerte.ECHEC, EvenementAlerte.INFO], destinataire__in=m
        ).order_by("date")
        premier = evs.first()
        recu = evs.filter(type=EvenementAlerte.NOTIFICATION).exists()
        etapes.append(
            {
                "niveau": niveau,
                "nom": dict(Profil.NIVEAUX)[niveau],
                "membres": m,
                "notifie_le": premier.date if premier else None,
                "sans_canal": bool(premier) and not recu,
            }
        )
    return render(
        request,
        "DHT/alerte_detail.html",
        {
            "alerte": alerte,
            "evenements": alerte.evenements.select_related("destinataire"),
            "etapes": etapes,
            "query": query,
            "grandeur_graphe": "humidite" if alerte.type in (Alerte.HUM_HAUTE, Alerte.HUM_BASSE) else "temperature",
            "peut_valider": alerts.peut_valider(request.user),
            "nav": "alertes",
        },
    )


@login_required
@require_POST
def valider_alerte(request, pk):
    alerte = get_object_or_404(Alerte, pk=pk)
    if not alerts.peut_valider(request.user):
        return HttpResponseForbidden("Seuls les membres de la hiérarchie (employé, manager, chef) peuvent valider.")
    suivant = _safe_next(request, "/")
    form = ValidationForm(request.POST)
    if not form.is_valid():
        if "recu" in form.errors:
            messages.error(request, form.errors["recu"][0])
        else:
            messages.error(request, "Commentaire invalide (1000 caractères maximum).")
        return redirect(suivant)
    if alerts.valider(alerte, request.user, form.cleaned_data["commentaire"]):
        messages.success(request, f"Incident #{alerte.pk} : réception confirmée et validé. L’escalade est arrêtée.")
    else:
        messages.info(request, f"L’incident #{alerte.pk} avait déjà été validé.")
    return redirect(suivant)


@login_required
def parametres(request):
    cfg = Configuration.get()
    profil = _profil(request.user)
    form = ConfigurationForm(request.POST or None, instance=cfg)
    if request.method == "POST":
        if not profil.peut_configurer:
            return HttpResponseForbidden("Réservé au chef.")
        if form.is_valid():
            form.save()
            messages.success(request, "Paramètres enregistrés.")
            return redirect("parametres")
    hierarchie = []
    for niveau, nom in sorted(Profil.NIVEAUX, key=lambda x: -x[0]):
        hierarchie.append({"niveau": niveau, "nom": nom, "membres": alerts.membres(niveau)})
    consultation = get_user_model().objects.filter(is_active=True).filter(
        Q(profil__isnull=True) | Q(profil__niveau__isnull=True)
    )
    return render(
        request,
        "DHT/parametres.html",
        {
            "form": form,
            "cfg": cfg,
            "profil": profil,
            "hierarchie": hierarchie,
            "consultation": consultation,
            "telegram_ok": telegram.est_configure(),
            "api_key_ok": bool(settings.DHT_API_KEY),
            "nav": "parametres",
        },
    )


@login_required
@require_POST
def alerte_test(request):
    """Incident de test (faux incident) : suit exactement le parcours d'un vrai (notification, escalade)."""
    if not alerts.peut_valider(request.user):
        return HttpResponseForbidden("Réservé aux membres de la hiérarchie (employé, manager, chef).")
    a = alerts.alerte_de_test(request.user)
    messages.success(request, f"Incident de test #{a.pk} créé et envoyé au premier niveau.")
    if request.POST.get("next"):
        return redirect(_safe_next(request, "dht-home"))
    return redirect("alerte-detail", pk=a.pk)


@login_required
def profil(request):
    p = _profil(request.user)
    lien = ""
    if settings.TELEGRAM_BOT_USERNAME:
        lien = f"https://t.me/{settings.TELEGRAM_BOT_USERNAME.lstrip('@')}?start={p.code_liaison}"
    return render(
        request,
        "DHT/profil.html",
        {"profil": p, "lien_telegram": lien, "telegram_ok": telegram.est_configure(), "nav": "profil"},
    )


@login_required
@require_POST
def profil_action(request):
    p = _profil(request.user)
    action = request.POST.get("action")
    if action == "delier":
        p.telegram_chat_id = ""
        p.telegram_nom = ""
        p.save(update_fields=["telegram_chat_id", "telegram_nom"])
        p.nouveau_code()
        messages.success(request, "Telegram délié.")
    elif action == "nouveau_code":
        p.nouveau_code()
        messages.success(request, "Nouveau lien généré.")
    elif action == "test":
        if not p.telegram_chat_id:
            messages.error(request, "Lie d'abord ton compte Telegram.")
        else:
            try:
                telegram.envoyer(p.telegram_chat_id, "🔔 Message de test : les alertes de la chaîne du froid arriveront ici.")
                messages.success(request, "Message de test envoyé sur Telegram.")
            except telegram.TelegramError as exc:
                messages.error(request, f"Échec de l'envoi : {exc}")
    elif action == "email":
        p.notifier_email = request.POST.get("notifier_email") == "on"
        p.save(update_fields=["notifier_email"])
        messages.success(request, "Préférence email enregistrée.")
    return redirect("profil")
