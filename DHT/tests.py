from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import alerts, bot, history
from .models import Alerte, Configuration, Dht11, EvenementAlerte, Profil

User = get_user_model()


def mesure(t, h=50, quand=None):
    m = Dht11.objects.create(temperature=t, humidity=h)
    if quand:
        Dht11.objects.filter(pk=m.pk).update(date=quand)
        m.refresh_from_db()
    return m


class FauxTelegram:
    """Remplace l'API Telegram : enregistre les messages au lieu de les envoyer."""

    def __init__(self):
        self.envoyes = []
        self.modifies = []
        self.callbacks = []

    def envoyer(self, chat_id, texte, clavier=None):
        self.envoyes.append((str(chat_id), texte, clavier))
        return {"message_id": len(self.envoyes)}

    def modifier_message(self, chat_id, message_id, texte):
        self.modifies.append((str(chat_id), message_id, texte))

    def repondre_callback(self, cid, texte, alerte=False):
        self.callbacks.append(texte)

    def a_recu(self, chat_id):
        return [e for e in self.envoyes if e[0] == str(chat_id)]


@override_settings(TELEGRAM_BOT_TOKEN="test-token", DHT_API_KEY="")
class BaseAlerteTest(TestCase):
    def setUp(self):
        self.tg = FauxTelegram()
        patches = [
            mock.patch("DHT.telegram.envoyer", self.tg.envoyer),
            mock.patch("DHT.telegram.modifier_message", self.tg.modifier_message),
            mock.patch("DHT.telegram.repondre_callback", self.tg.repondre_callback),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.cfg = Configuration.get()
        self.cfg.temp_min, self.cfg.temp_max, self.cfg.confirmations, self.cfg.delai_escalade_minutes = 2, 8, 3, 120
        self.cfg.save()
        self.admin = self._user("admin", Profil.ADMIN, "100", superuser=True)
        self.chef = self._user("chef", Profil.SUPERVISEUR, "200")
        self.op = self._user("operateur", Profil.OPERATEUR, "300")

    def _user(self, nom, niveau, chat, superuser=False):
        u = (User.objects.create_superuser if superuser else User.objects.create_user)(nom, f"{nom}@x.ma", "motdepasse-123")
        u.profil.niveau = niveau
        u.profil.telegram_chat_id = chat
        u.profil.save()
        return u

    def declencher(self, t=9.5):
        for _ in range(self.cfg.confirmations):
            alerts.evaluer_mesure(mesure(t))
        return Alerte.objects.get(type=Alerte.TEMP_HAUTE)


class DetectionTests(BaseAlerteTest):
    def test_une_mesure_isolee_ne_declenche_pas(self):
        alerts.evaluer_mesure(mesure(9.5))
        alerts.evaluer_mesure(mesure(5))
        alerts.evaluer_mesure(mesure(9.5))
        self.assertFalse(Alerte.objects.exists())

    def test_alerte_apres_confirmations_et_operateur_prevenu_en_premier(self):
        a = self.declencher()
        self.assertEqual(a.niveau_actuel, Profil.OPERATEUR)
        self.assertEqual(len(self.tg.a_recu("300")), 1)
        self.assertEqual(self.tg.a_recu("200"), [])
        self.assertEqual(self.tg.a_recu("100"), [])
        # le message porte le bouton de validation
        clavier = self.tg.a_recu("300")[0][2]
        self.assertEqual(clavier["inline_keyboard"][0][0]["callback_data"], f"ack:{a.pk}")

    def test_pas_de_doublon_tant_que_l_ecart_dure(self):
        self.declencher()
        for t in (10, 11, 9):
            alerts.evaluer_mesure(mesure(t))
        self.assertEqual(Alerte.objects.count(), 1)
        self.assertEqual(Alerte.objects.get().valeur_extreme, 11)

    def test_retour_normale_puis_nouvelle_alerte_apres_validation(self):
        a = self.declencher()
        alerts.evaluer_mesure(mesure(5))
        a.refresh_from_db()
        self.assertIsNotNone(a.retour_normale_le)
        self.assertTrue(a.est_ouverte)  # reste à valider
        alerts.valider(a, self.op)
        for _ in range(3):
            alerts.evaluer_mesure(mesure(1.0))
        self.assertTrue(Alerte.objects.filter(type=Alerte.TEMP_BASSE).exists())
        for _ in range(3):
            alerts.evaluer_mesure(mesure(9.9))
        self.assertEqual(Alerte.objects.filter(type=Alerte.TEMP_HAUTE).count(), 2)

    def test_validee_mais_toujours_hors_limites_ne_recree_pas(self):
        a = self.declencher()
        alerts.valider(a, self.op)
        for _ in range(5):
            alerts.evaluer_mesure(mesure(9.5))
        self.assertEqual(Alerte.objects.count(), 1)

    def test_capteur_hors_ligne(self):
        mesure(5, quand=timezone.now() - timedelta(minutes=30))
        a = alerts.verifier_hors_ligne()
        self.assertEqual(a.type, Alerte.HORS_LIGNE)
        self.assertIsNone(alerts.verifier_hors_ligne())  # pas de doublon
        alerts.evaluer_mesure(mesure(5))
        a.refresh_from_db()
        self.assertIsNotNone(a.retour_normale_le)


class EscaladeTests(BaseAlerteTest):
    def test_escalade_operateur_superviseur_admin(self):
        a = self.declencher()
        t0 = a.derniere_notification
        self.assertEqual(alerts.traiter_escalades(t0 + timedelta(minutes=119)), [])

        alerts.traiter_escalades(t0 + timedelta(minutes=121))
        a.refresh_from_db()
        self.assertEqual(a.niveau_actuel, Profil.SUPERVISEUR)
        self.assertEqual(len(self.tg.a_recu("200")), 1)
        self.assertIn("escaladée", self.tg.a_recu("200")[0][1])
        self.assertEqual(self.tg.a_recu("100"), [])

        # le délai repart de la nouvelle notification
        self.assertEqual(alerts.traiter_escalades(t0 + timedelta(minutes=200)), [])
        alerts.traiter_escalades(t0 + timedelta(minutes=242))
        a.refresh_from_db()
        self.assertEqual(a.niveau_actuel, Profil.ADMIN)
        self.assertEqual(len(self.tg.a_recu("100")), 1)

        # l'admin est le dernier niveau
        self.assertEqual(alerts.traiter_escalades(t0 + timedelta(days=1)), [])
        self.assertEqual(EvenementAlerte.objects.filter(alerte=a, type=EvenementAlerte.ESCALADE).count(), 2)

    def test_validation_arrete_l_escalade(self):
        a = self.declencher()
        alerts.valider(a, self.op, "porte refermée")
        self.assertEqual(alerts.traiter_escalades(timezone.now() + timedelta(hours=5)), [])
        self.assertEqual(self.tg.a_recu("200"), [])
        # le message d'origine est modifié (bouton retiré)
        self.assertEqual(len(self.tg.modifies), 1)
        self.assertIn("porte refermée", self.tg.modifies[0][2])

    def test_niveau_vide_saute(self):
        self.chef.profil.niveau = None
        self.chef.profil.save()
        a = self.declencher()
        alerts.traiter_escalades(a.derniere_notification + timedelta(minutes=121))
        a.refresh_from_db()
        self.assertEqual(a.niveau_actuel, Profil.ADMIN)

    def test_delai_configurable(self):
        self.cfg.delai_escalade_minutes = 2
        self.cfg.save()
        a = self.declencher()
        alerts.traiter_escalades(a.derniere_notification + timedelta(minutes=3))
        a.refresh_from_db()
        self.assertEqual(a.niveau_actuel, Profil.SUPERVISEUR)


class BotTests(BaseAlerteTest):
    def _clic(self, chat_id, data):
        bot.traiter_update({"callback_query": {"id": "cb1", "data": data, "from": {"id": int(chat_id)}, "message": {}}})

    def test_bouton_valider(self):
        a = self.declencher()
        self._clic("300", f"ack:{a.pk}")
        a.refresh_from_db()
        self.assertEqual(a.statut, Alerte.VALIDEE)
        self.assertEqual(a.validee_par, self.op)
        self.assertIn("validée", self.tg.callbacks[-1])

    def test_superieur_peut_valider_avant_escalade(self):
        a = self.declencher()
        self._clic("100", f"ack:{a.pk}")
        a.refresh_from_db()
        self.assertEqual(a.validee_par, self.admin)

    def test_chat_inconnu_refuse(self):
        a = self.declencher()
        self._clic("999", f"ack:{a.pk}")
        a.refresh_from_db()
        self.assertEqual(a.statut, Alerte.OUVERTE)
        self.assertIn("pas autorisé", self.tg.callbacks[-1])

    def test_double_validation(self):
        a = self.declencher()
        self._clic("300", f"ack:{a.pk}")
        self._clic("200", f"ack:{a.pk}")
        self.assertIn("Déjà validée", self.tg.callbacks[-1])

    def test_liaison_par_code(self):
        u = User.objects.create_user("nouveau", password="x-123456789")
        code = u.profil.code_liaison
        bot.traiter_update({"message": {"chat": {"id": 555, "username": "nv"}, "text": f"/start {code}"}})
        u.profil.refresh_from_db()
        self.assertEqual(u.profil.telegram_chat_id, "555")
        self.assertNotEqual(u.profil.code_liaison, code)  # usage unique

    def test_commande_etat(self):
        mesure(4.2, 60)
        bot.traiter_update({"message": {"chat": {"id": 300}, "text": "/etat"}})
        self.assertIn("4,2 °C", self.tg.envoyes[-1][1])


@override_settings(TELEGRAM_BOT_TOKEN="", DHT_API_KEY="")
class ApiTests(TestCase):
    def test_post_compatible_esp8266(self):
        r = self.client.post("/post/", {"temperature": 4.5, "humidity": 55}, content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["statut"], "conforme")
        self.assertEqual(Dht11.objects.count(), 1)

    def test_post_valeur_aberrante_refusee(self):
        r = self.client.post("/post/", {"temperature": 999, "humidity": 55}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    @override_settings(DHT_API_KEY="secret")
    def test_cle_api(self):
        data = {"temperature": 4.5, "humidity": 55}
        self.assertEqual(self.client.post("/post/", data, content_type="application/json").status_code, 403)
        r = self.client.post("/post/", data, content_type="application/json", HTTP_X_API_KEY="secret")
        self.assertEqual(r.status_code, 201)

    def test_list_demande_connexion(self):
        self.assertEqual(self.client.get("/list/").status_code, 403)


@override_settings(TELEGRAM_BOT_TOKEN="")
class PagesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin", "a@x.ma", "motdepasse-123")
        base = timezone.now() - timedelta(hours=3)
        Dht11.objects.bulk_create([Dht11(temperature=5 + (i % 7) * 0.5, humidity=60) for i in range(200)])
        for i, m in enumerate(Dht11.objects.order_by("id")):
            Dht11.objects.filter(pk=m.pk).update(date=base + timedelta(seconds=10 * i))
        alerts.creer_alerte(Alerte.TEMP_HAUTE, valeur=9, seuil=8)

    def test_connexion_obligatoire(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/connexion/", r["Location"])

    def test_toutes_les_pages(self):
        self.client.force_login(self.user)
        a = Alerte.objects.first()
        for url in ["/", "/historique/", "/historique/?periode=7j", "/historique/?periode=tout&filtre=hors",
                    "/historique/?debut=2026-01-01T00:00&fin=2026-01-02T00:00", "/alertes/", f"/alertes/{a.pk}/",
                    "/parametres/", "/profil/", "/rapport/?periode=24h", "/api/etat/", "/api/historique/?periode=24h"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_validation_depuis_le_tableau_de_bord(self):
        self.client.force_login(self.user)
        a = Alerte.objects.first()
        r = self.client.post(reverse("alerte-valider", args=[a.pk]), {"commentaire": "ok", "recu": "on", "next": "/"})
        self.assertRedirects(r, "/")
        a.refresh_from_db()
        self.assertEqual(a.statut, Alerte.VALIDEE)
        self.assertEqual(a.commentaire, "ok")

    def test_validation_exige_accuse_de_reception(self):
        self.client.force_login(self.user)
        a = Alerte.objects.first()
        r = self.client.post(reverse("alerte-valider", args=[a.pk]), {"commentaire": "ok", "next": "/"})
        self.assertRedirects(r, "/")
        a.refresh_from_db()
        self.assertEqual(a.statut, Alerte.OUVERTE)

    def test_pages_graphe_par_grandeur(self):
        self.client.force_login(self.user)
        for g in ("temperature", "humidite"):
            with self.subTest(g=g):
                self.assertEqual(self.client.get(reverse("mesure-detail", args=[g])).status_code, 200)
        self.assertEqual(self.client.get("/mesures/pression/").status_code, 404)

    def test_tableau_de_bord_trois_cartes(self):
        self.client.force_login(self.user)
        for _ in range(6):
            alerts.alerte_de_test(self.user)
        r = self.client.get("/")
        self.assertEqual(len(r.context["incidents"]), 5)
        self.assertContains(r, reverse("mesure-detail", args=["temperature"]))
        self.assertContains(r, reverse("mesure-detail", args=["humidite"]))
        self.assertContains(r, "J’ai bien vu et reçu cet incident")
        self.assertContains(r, "Créer un incident de test")

    def test_export_csv_par_grandeur_et_intervalle(self):
        self.client.force_login(self.user)
        premiere = Dht11.objects.order_by("date").first().date
        debut = premiere.isoformat()
        fin = (premiere + timedelta(seconds=95)).isoformat()
        r = self.client.get("/historique/export.csv", {"grandeur": "humidite", "debut": debut, "fin": fin})
        lignes = r.content.decode("utf-8-sig").strip().splitlines()
        self.assertIn("Humidité (%)", lignes[0])
        self.assertNotIn("Température", lignes[0])
        self.assertEqual(len(lignes), 1 + 10)  # 10 mesures (toutes les 10 s) dans l'intervalle
        self.assertIn("humidite_", r["Content-Disposition"])

    def test_api_resolution_demandee(self):
        self.client.force_login(self.user)
        d = self.client.get("/api/historique/?periode=24h&max=50").json()
        self.assertGreater(d["pas_secondes"], 0)  # 200 mesures > 75 : agrégées
        d = self.client.get("/api/historique/?periode=24h&max=4000").json()
        self.assertEqual(d["pas_secondes"], 0)

    def test_employe_peut_creer_un_incident_de_test(self):
        emp = User.objects.create_user("emp", password="motdepasse-123")
        emp.profil.niveau = Profil.OPERATEUR
        emp.profil.save()
        self.client.force_login(emp)
        r = self.client.post(reverse("alerte-test"), {"next": "/"})
        self.assertRedirects(r, "/")
        self.assertTrue(Alerte.objects.filter(type=Alerte.TEST).exists())

    def test_consultation_ne_peut_pas_creer_d_incident_de_test(self):
        u = User.objects.create_user("lecteur", password="motdepasse-123")
        self.client.force_login(u)
        self.assertEqual(self.client.post(reverse("alerte-test")).status_code, 403)

    def test_export_csv(self):
        self.client.force_login(self.user)
        r = self.client.get("/historique/export.csv?periode=24h")
        lignes = r.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(len(lignes), 201)
        self.assertIn("Température", lignes[0])

    def test_parametres_enregistres(self):
        self.client.force_login(self.user)
        r = self.client.post("/parametres/", {"temp_min": 1, "temp_max": 9, "hum_min": 20, "hum_max": 90,
                                               "confirmations": 2, "delai_escalade_minutes": 60,
                                               "surveiller_hors_ligne": "on", "delai_hors_ligne_minutes": 5})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Configuration.get().temp_max, 9)

    def test_parametres_seuils_incoherents(self):
        self.client.force_login(self.user)
        r = self.client.post("/parametres/", {"temp_min": 9, "temp_max": 1, "hum_min": 20, "hum_max": 90,
                                               "confirmations": 2, "delai_escalade_minutes": 60,
                                               "delai_hors_ligne_minutes": 5})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Configuration.get().temp_max, 8)

    def test_operateur_ne_peut_pas_configurer(self):
        op = User.objects.create_user("op", password="motdepasse-123")
        op.profil.niveau = Profil.OPERATEUR
        op.profil.save()
        self.client.force_login(op)
        r = self.client.post("/parametres/", {"temp_min": 1, "temp_max": 9})
        self.assertEqual(r.status_code, 403)


class HistoriqueTests(TestCase):
    def test_agregation_et_trous(self):
        base = timezone.now() - timedelta(days=2)
        objs = [Dht11(temperature=5, humidity=50) for _ in range(3000)]
        Dht11.objects.bulk_create(objs)
        ids = list(Dht11.objects.order_by("id").values_list("id", flat=True))
        for i, pk in enumerate(ids):
            # 1500 mesures, un silence de 6 h, puis 1500 mesures
            d = base + timedelta(seconds=30 * i) + (timedelta(hours=6) if i >= 1500 else timedelta())
            Dht11.objects.filter(pk=pk).update(date=d)
        p = history.periode_depuis_requete({"periode": "7j"})
        s = history.serie(p)
        self.assertGreater(s["pas_secondes"], 0)
        self.assertLessEqual(len(s["points"]), history.POINTS_MAX + 50)
        self.assertTrue(any(pt[1] is None for pt in s["points"]))  # la courbe s'interrompt

    def test_tcm(self):
        self.assertAlmostEqual(history.temperature_cinetique_moyenne([5, 5, 5]), 5, places=6)
        self.assertGreater(history.temperature_cinetique_moyenne([2, 8]), 5)  # la TCM pénalise les pics chauds
