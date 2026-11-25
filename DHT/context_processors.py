from .models import Alerte


def navigation(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    return {"nb_alertes_ouvertes": Alerte.objects.filter(statut=Alerte.OUVERTE).count()}
