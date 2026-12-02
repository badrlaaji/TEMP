"""Sélection de période, agrégation des mesures et statistiques."""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from .models import Alerte, Configuration, Dht11

PERIODES = [
    ("1h", "1 h", timedelta(hours=1)),
    ("6h", "6 h", timedelta(hours=6)),
    ("24h", "24 h", timedelta(hours=24)),
    ("7j", "7 jours", timedelta(days=7)),
    ("30j", "30 jours", timedelta(days=30)),
]
PERIODES_DICT = {code: duree for code, _, duree in PERIODES}
PAS_POSSIBLES = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400]
POINTS_MAX = 600
POINTS_MAX_LIMITE = 4000  # plafond demandable par le client (?max=)


@dataclass
class Periode:
    debut: datetime
    fin: datetime
    code: str  # '1h', '24h', ..., 'tout', 'perso'
    ancre: str = "maintenant"  # 'maintenant' ou 'derniere' (fin = dernière mesure)

    @property
    def libelle(self):
        return {c: l for c, l, _ in PERIODES}.get(self.code, "")

    @property
    def query(self):
        if self.code == "perso":
            return (
                f"debut={timezone.localtime(self.debut).strftime('%Y-%m-%dT%H:%M')}"
                f"&fin={timezone.localtime(self.fin).strftime('%Y-%m-%dT%H:%M')}"
            )
        q = f"periode={self.code}"
        if self.ancre == "derniere":
            q += "&ancre=derniere"
        return q


def _parse_local(valeur):
    if not valeur:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return timezone.make_aware(datetime.strptime(valeur, fmt))
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(valeur)
        return dt if timezone.is_aware(dt) else timezone.make_aware(dt)
    except ValueError:
        return None


def periode_depuis_requete(params, defaut="24h"):
    debut = _parse_local(params.get("debut"))
    fin = _parse_local(params.get("fin"))
    if debut or fin:
        fin = fin or timezone.now()
        if fin.hour == 0 and fin.minute == 0 and len(params.get("fin", "")) == 10:
            fin += timedelta(days=1)  # date seule = jusqu'à la fin de la journée
        debut = debut or fin - timedelta(hours=24)
        if debut > fin:
            debut, fin = fin, debut
        return Periode(debut, fin, "perso")

    code = params.get("periode", defaut)
    ancre = params.get("ancre", "maintenant")
    if code == "tout":
        premiere = Dht11.objects.order_by("date").values_list("date", flat=True).first()
        derniere = Dht11.objects.order_by("-date").values_list("date", flat=True).first()
        now = timezone.now()
        return Periode(premiere or now - timedelta(hours=24), (derniere or now) + timedelta(seconds=1), "tout")
    if code not in PERIODES_DICT:
        code = defaut
    fin = timezone.now()
    if ancre == "derniere":
        derniere = Dht11.objects.order_by("-date").values_list("date", flat=True).first()
        if derniere:
            fin = derniere + timedelta(seconds=1)
    else:
        ancre = "maintenant"
    return Periode(fin - PERIODES_DICT[code], fin, code, ancre)


def mesures(periode):
    return Dht11.objects.filter(date__gte=periode.debut, date__lte=periode.fin)


def temperature_cinetique_moyenne(temperatures):
    """TCM / MKT (Mean Kinetic Temperature), ΔH/R = 10 000 K – référence des BPD pharmaceutiques."""
    if not temperatures:
        return None
    dh_r = 10000.0
    somme = sum(math.exp(-dh_r / (t + 273.15)) for t in temperatures)
    return dh_r / -math.log(somme / len(temperatures)) - 273.15


def statistiques(periode, cfg=None, lignes=None):
    cfg = cfg or Configuration.get()
    if lignes is None:
        lignes = list(mesures(periode).order_by("date").values_list("date", "temperature", "humidity"))
    n = len(lignes)
    alertes = Alerte.objects.filter(cree_le__gte=periode.debut, cree_le__lte=periode.fin).exclude(type=Alerte.TEST)
    stats = {
        "nombre": n,
        "alertes": alertes.count(),
        "alertes_ouvertes": alertes.filter(statut=Alerte.OUVERTE).count(),
    }
    if not n:
        return stats
    temps = [t for _, t, _ in lignes]
    hums = [h for _, _, h in lignes]
    temp_ok = sum(1 for t in temps if cfg.temp_ok(t))
    hum_ok = sum(1 for h in hums if cfg.hum_ok(h))
    tout_ok = sum(1 for _, t, h in lignes if cfg.temp_ok(t) and cfg.hum_ok(h))

    # temps cumulé hors limites (chaque mesure "vaut" l'intervalle jusqu'à la suivante, plafonné)
    duree_hors = timedelta()
    plafond = timedelta(minutes=max(cfg.delai_hors_ligne_minutes, 1))
    for (d1, t, h), (d2, _, _) in zip(lignes, lignes[1:]):
        if not (cfg.temp_ok(t) and cfg.hum_ok(h)):
            duree_hors += min(d2 - d1, plafond)

    stats.update(
        {
            "temp_min": min(temps),
            "temp_max": max(temps),
            "temp_moy": sum(temps) / n,
            "temp_tcm": temperature_cinetique_moyenne(temps),
            "hum_min": min(hums),
            "hum_max": max(hums),
            "hum_moy": sum(hums) / n,
            "conformite": 100.0 * tout_ok / n,
            "conformite_temp": 100.0 * temp_ok / n,
            "conformite_hum": 100.0 * hum_ok / n,
            "hors_limites": n - tout_ok,
            "duree_hors_minutes": round(duree_hors.total_seconds() / 60),
            "premiere": lignes[0][0],
            "derniere": lignes[-1][0],
        }
    )
    return stats


def _choisir_pas(duree_s, n, points_max=POINTS_MAX):
    if n <= points_max * 1.5:
        return 0  # pas d'agrégation : points bruts
    cible = duree_s / points_max
    for pas in PAS_POSSIBLES:
        if pas >= cible:
            return pas
    return PAS_POSSIBLES[-1]


def serie(periode, cfg=None, lignes=None, points_max=POINTS_MAX):
    """Série pour les graphes : points bruts, ou agrégés (moy/min/max) si trop nombreux.

    Une valeur `null` est insérée quand le capteur s'est tu, pour que la courbe
    s'interrompe au lieu de relier deux points éloignés.
    """
    cfg = cfg or Configuration.get()
    if lignes is None:
        lignes = list(mesures(periode).order_by("date").values_list("date", "temperature", "humidity"))
    duree_s = max((periode.fin - periode.debut).total_seconds(), 1)
    pas = _choisir_pas(duree_s, len(lignes), points_max)
    trou = max(cfg.delai_hors_ligne_minutes * 60, pas * 3, 60)

    points = []
    if pas == 0:
        for d, t, h in lignes:
            points.append([d, t, t, t, h, h, h, 1])
    else:
        seaux = {}
        for d, t, h in lignes:
            cle = int(d.timestamp() // pas) * pas
            s = seaux.setdefault(cle, [0, 0.0, t, t, 0.0, h, h])
            s[0] += 1
            s[1] += t
            s[2] = min(s[2], t)
            s[3] = max(s[3], t)
            s[4] += h
            s[5] = min(s[5], h)
            s[6] = max(s[6], h)
        for cle in sorted(seaux):
            n, st, tmin, tmax, sh, hmin, hmax = seaux[cle]
            d = datetime.fromtimestamp(cle + pas / 2, tz=timezone.get_current_timezone())
            points.append([d, st / n, tmin, tmax, sh / n, hmin, hmax, n])

    sortie = []
    precedent = None
    for p in points:
        if precedent is not None and (p[0] - precedent).total_seconds() > trou:
            sortie.append([int((precedent.timestamp() + 1) * 1000)] + [None] * 7)
        precedent = p[0]
        sortie.append([int(p[0].timestamp() * 1000)] + [round(v, 2) if isinstance(v, float) else v for v in p[1:]])

    alertes = [
        {
            "id": a.pk,
            "type": a.type,
            "libelle": a.get_type_display(),
            "debut": int(a.cree_le.timestamp() * 1000),
            "fin": int((a.retour_normale_le or a.validee_le or timezone.now()).timestamp() * 1000),
            "statut": a.statut,
        }
        for a in Alerte.objects.filter(cree_le__lte=periode.fin)
        .exclude(type=Alerte.TEST)
        .filter(models_q_fin_apres(periode.debut))
    ]
    return {
        "debut": int(periode.debut.timestamp() * 1000),
        "fin": int(periode.fin.timestamp() * 1000),
        "pas_secondes": pas,
        "colonnes": ["t", "temp", "temp_min", "temp_max", "hum", "hum_min", "hum_max", "n"],
        "points": sortie,
        "seuils": {
            "temp_min": cfg.temp_min,
            "temp_max": cfg.temp_max,
            "hum_min": cfg.hum_min,
            "hum_max": cfg.hum_max,
        },
        "alertes": alertes,
    }


def models_q_fin_apres(debut):
    from django.db.models import Q

    return Q(retour_normale_le__isnull=True, validee_le__isnull=True) | Q(retour_normale_le__gte=debut) | Q(
        retour_normale_le__isnull=True, validee_le__gte=debut
    )


def libelle_pas(pas):
    if pas == 0:
        return "mesures brutes"
    if pas < 60:
        return f"moyenne par {pas} s"
    if pas < 3600:
        return f"moyenne par {pas // 60} min"
    if pas < 86400:
        return f"moyenne par {pas // 3600} h"
    return "moyenne par jour"
