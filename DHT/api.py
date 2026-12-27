"""API REST : réception des mesures de l'ESP8266, lecture, données des graphes, webhook Telegram."""
import hmac
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from . import alerts, bot, history
from .models import Alerte, Configuration, Dht11
from .serializers import DHT11serialize


class CleCapteur(BasePermission):
    """Si DHT_API_KEY est défini, le capteur doit l'envoyer (en-tête X-API-Key ou ?key=)."""

    message = "Clé API du capteur absente ou invalide."

    def has_permission(self, request, view):
        attendu = getattr(settings, "DHT_API_KEY", "")
        if not attendu:
            return True
        recu = request.headers.get("X-API-Key") or request.query_params.get("key") or ""
        return hmac.compare_digest(recu, attendu)


class LectureAutorisee(BasePermission):
    """Lecture : utilisateur connecté ou clé API."""

    def has_permission(self, request, view):
        if request.user and request.user.is_authenticated:
            return True
        attendu = getattr(settings, "DHT_API_KEY", "")
        recu = request.headers.get("X-API-Key") or request.query_params.get("key") or ""
        return bool(attendu) and hmac.compare_digest(recu, attendu)


def _apres_reception(mesure):
    alerts.evaluer_mesure(mesure)
    alerts.traiter_escalades()
    cfg = Configuration.get()
    return cfg.statut_mesure(mesure.temperature, mesure.humidity)


@api_view(["GET"])
@permission_classes([LectureAutorisee])
def Dlist(request):
    """GET /list/ – dernières mesures (paramètre ?limit=, 500 par défaut)."""
    try:
        limite = min(max(int(request.query_params.get("limit", 500)), 1), 10000)
    except ValueError:
        limite = 500
    qs = Dht11.objects.order_by("-date")[:limite]
    return Response(DHT11serialize(qs, many=True).data)


class Dhtviews(generics.CreateAPIView):
    """POST /post/ – appelé par l'ESP8266 : {"temperature": 4.2, "humidity": 61}."""

    queryset = Dht11.objects.all()
    serializer_class = DHT11serialize
    authentication_classes = []
    permission_classes = [CleCapteur]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mesure = serializer.save()
        ecarts = _apres_reception(mesure)
        data = dict(serializer.data)
        data["statut"] = "hors_limites" if ecarts else "conforme"
        data["ecarts"] = ecarts
        return Response(data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# JSON pour le tableau de bord (session)
# ---------------------------------------------------------------------------
@login_required
@require_GET
def api_historique(request):
    periode = history.periode_depuis_requete(request.GET)
    cfg = Configuration.get()
    lignes = list(history.mesures(periode).order_by("date").values_list("date", "temperature", "humidity"))
    try:
        points_max = min(max(int(request.GET.get("max", history.POINTS_MAX)), 50), history.POINTS_MAX_LIMITE)
    except ValueError:
        points_max = history.POINTS_MAX
    data = history.serie(periode, cfg, lignes, points_max)
    stats = history.statistiques(periode, cfg, lignes)
    for k in ("premiere", "derniere"):
        if k in stats:
            stats[k] = stats[k].isoformat()
    data["stats"] = stats
    data["pas_libelle"] = history.libelle_pas(data["pas_secondes"])
    return JsonResponse(data)


def etat_courant():
    cfg = Configuration.get()
    m = Dht11.objects.order_by("-date").first()
    ouvertes = Alerte.objects.filter(statut=Alerte.OUVERTE)
    etat = {
        "mesure": None,
        "statut": "aucune_donnee",
        "ecarts": [],
        "alertes_ouvertes": ouvertes.count(),
        "alertes_ids": list(ouvertes.values_list("id", flat=True)),
        "maintenant": timezone.now().isoformat(),
    }
    if m:
        ecarts = cfg.statut_mesure(m.temperature, m.humidity)
        age = (timezone.now() - m.date).total_seconds()
        statut = "hors_limites" if ecarts else "conforme"
        if age > cfg.delai_hors_ligne_minutes * 60:
            statut = "hors_ligne"
        etat.update(
            {
                "mesure": {
                    "id": m.pk,
                    "temperature": m.temperature,
                    "humidity": m.humidity,
                    "date": m.date.isoformat(),
                    "age_secondes": int(age),
                },
                "statut": statut,
                "ecarts": ecarts,
            }
        )
    return etat


@login_required
@require_GET
def api_etat(request):
    return JsonResponse(etat_courant())


# ---------------------------------------------------------------------------
# Webhook Telegram (optionnel : sinon le worker fait du long-polling)
# ---------------------------------------------------------------------------
@csrf_exempt
@require_POST
def telegram_webhook(request):
    secret = getattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
    recu = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secret or not hmac.compare_digest(recu, secret):
        return HttpResponseForbidden("secret invalide")
    try:
        update = json.loads(request.body.decode())
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False}, status=400)
    bot.traiter_update(update)
    return JsonResponse({"ok": True})
