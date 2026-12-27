from datetime import timedelta

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

_PATHS = {
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "check-circle": '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    "alert": '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
    "alert-circle": '<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>',
    "offline": '<path d="M2 2l20 20"/><path d="M8.5 16.5a5 5 0 0 1 7 0M5 13a10 10 0 0 1 5.2-2.8M19 13a10 10 0 0 0-2.3-1.6M2 8.8a15 15 0 0 1 4.2-2.6M22 8.8A15 15 0 0 0 10.7 5M12 20h.01"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "arrow-up": '<path d="M12 19V5M5 12l7-7 7 7"/>',
    "bell": '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
    "download": '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    "printer": '<path d="M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 14h12v7H6z"/>',
    "send": '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
    "chevron": '<path d="m9 18 6-6-6-6"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "thermo": '<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/><path d="M12 9v8"/>',
    "droplet": '<path d="M12 2.7s-6.5 7-6.5 11.6a6.5 6.5 0 0 0 13 0C18.5 9.7 12 2.7 12 2.7z"/>',
    "flask": '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2.2h12.4a1.5 1.5 0 0 0 1.3-2.2L14 9V3"/><path d="M7.5 15h9"/>',
    "chevron-left": '<path d="m15 18-6-6 6-6"/>',
    "first": '<path d="m17 18-6-6 6-6M7 6v12"/>',
    "last": '<path d="m7 18 6-6-6-6M17 6v12"/>',
    "zoom-in": '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom-out": '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3M8 11h6"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
}


@register.simple_tag
def icon(name, size=None):
    s = f' width="{size}" height="{size}"' if size else ""
    return mark_safe(
        f'<svg viewBox="0 0 24 24"{s} fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_PATHS.get(name, "")}</svg>'
    )


@register.filter
def duree(valeur):
    """timedelta ou minutes -> '2 h 05', '12 min', '3 j 4 h'."""
    if valeur is None or valeur == "":
        return "–"
    minutes = int(valeur.total_seconds() // 60) if isinstance(valeur, timedelta) else int(valeur)
    if minutes < 1:
        return "< 1 min"
    j, reste = divmod(minutes, 1440)
    h, m = divmod(reste, 60)
    if j:
        return f"{j} j {h} h" if h else f"{j} j"
    if h:
        return f"{h} h {m:02d}" if m else f"{h} h"
    return f"{m} min"


@register.simple_tag
def echelle(vmin, vmax, marge_ratio=0.6):
    """Bornes d'affichage d'une jauge autour de la plage autorisée."""
    marge = (vmax - vmin) * marge_ratio
    return {"min": vmin - marge, "max": vmax + marge}


@register.simple_tag
def position(valeur, bas, haut):
    if valeur is None or haut == bas:
        return 0
    return max(0, min(100, round((valeur - bas) / (haut - bas) * 100, 1)))


@register.simple_tag(takes_context=True)
def query_avec(context, **kwargs):
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v in (None, ""):
            q.pop(k, None)
        else:
            q[k] = v
    return q.urlencode()


@register.filter
def initiales(user):
    nom = user.get_full_name() or user.get_username()
    parties = nom.split()
    return "".join(p[0] for p in parties[:2]) if parties else "?"


@register.filter
def nom_affiche(user):
    return user.get_full_name() or user.get_username() if user else "–"


@register.inclusion_tag("DHT/_statut_alerte.html")
def statut_alerte(alerte):
    return {"a": alerte}


@register.simple_tag
def droite(valeur, bas, haut):
    """Distance depuis le bord droit (en %), pour la propriété CSS `right`."""
    return round(100 - position(valeur, bas, haut), 1)
