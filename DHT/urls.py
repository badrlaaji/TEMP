from django.contrib.auth import views as auth_views
from django.urls import path

from . import api, views
from .api import Dhtviews, Dlist

urlpatterns = [
    # Pages
    path("", views.dht_view, name="dht-home"),
    path("mesures/<slug:grandeur>/", views.mesure_detail, name="mesure-detail"),
    path("historique/", views.historique, name="historique"),
    path("historique/export.csv", views.export_csv, name="export-csv"),
    path("rapport/", views.rapport, name="rapport"),
    path("alertes/", views.liste_alertes, name="alertes"),
    path("alertes/test/", views.alerte_test, name="alerte-test"),
    path("alertes/<int:pk>/", views.detail_alerte, name="alerte-detail"),
    path("alertes/<int:pk>/valider/", views.valider_alerte, name="alerte-valider"),
    path("parametres/", views.parametres, name="parametres"),
    path("profil/", views.profil, name="profil"),
    path("profil/action/", views.profil_action, name="profil-action"),
    path("connexion/", auth_views.LoginView.as_view(template_name="DHT/login.html"), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    # API capteur (inchangées pour l'ESP8266)
    path("list/", Dlist, name="dht-list"),
    path("post/", Dhtviews.as_view(), name="dht-create"),
    # JSON du tableau de bord
    path("api/historique/", api.api_historique, name="api-historique"),
    path("api/etat/", api.api_etat, name="api-etat"),
    path("telegram/webhook/", api.telegram_webhook, name="telegram-webhook"),
]
