# Déployer Cold Chain sur PythonAnywhere

Remplacer `VOTRE_USER` par ton nom d'utilisateur PythonAnywhere.

## 0. Limites à connaître (d'après l'aide PythonAnywhere)

- **Compte gratuit** : pas de tâche « Always-on ». Le worker (`coldchain_worker`) ne peut donc pas tourner en continu.
  Les tâches planifiées gratuites existent seulement pour les comptes créés avant le 15/01/2026, une fois par jour.
- **Compte payant** : une Always-on task fait tourner le worker (escalades toutes les 2 h, capteur hors ligne, bot Telegram).
- Sans worker, le site et la réception des mesures fonctionnent. Les escalades sont alors évaluées seulement quand une mesure arrive
  (`/post/` appelle déjà `traiter_escalades`), mais « capteur hors ligne » et les boutons Telegram ne marchent pas.
- À vérifier sur ton compte : l'accès sortant vers `api.telegram.org` (liste d'autorisation du plan gratuit).

## 1. Code et environnement (console Bash PythonAnywhere)

```bash
git clone https://github.com/badrlaaji/TEMP.git coldchain
cd coldchain
python3.12 -m venv ~/.virtualenvs/coldchain
source ~/.virtualenvs/coldchain/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```

Dans `.env` :

```
DJANGO_DEBUG=0
DJANGO_SECRET_KEY=<longue chaîne aléatoire>
DJANGO_ALLOWED_HOSTS=VOTRE_USER.pythonanywhere.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://VOTRE_USER.pythonanywhere.com
DHT_API_KEY=<clé partagée avec l'ESP8266>
SITE_URL=https://VOTRE_USER.pythonanywhere.com
```

Générer une valeur aléatoire : `python -c "import secrets; print(secrets.token_urlsafe(50))"`.

## 2. Base et fichiers statiques

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py collectstatic --noinput
```

## 3. Web app (onglet Web)

1. *Add a new web app* → *Manual configuration* → même version de Python que le venv.
2. **Source code** : `/home/VOTRE_USER/coldchain`
3. **Virtualenv** : `/home/VOTRE_USER/.virtualenvs/coldchain`
4. **Static files** : URL `/static/` → dossier `/home/VOTRE_USER/coldchain/staticfiles`
5. Fichier WSGI (lien dans l'onglet Web), remplacer le contenu par :

```python
import os, sys
path = "/home/VOTRE_USER/coldchain"
if path not in sys.path:
    sys.path.insert(0, path)
os.environ["DJANGO_SETTINGS_MODULE"] = "projet.settings"
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

6. Activer *Force HTTPS*, puis **Reload**.
7. Compte gratuit : la web app s'arrête si elle n'est pas prolongée. Revenir régulièrement dans l'onglet Web
   et cliquer sur le bouton de prolongation (*Run until …*).

Le fichier `.env` est lu par `settings.py` depuis la racine du projet.

## 4a. Telegram sans worker (compte gratuit)

Le webhook reçoit les clics sur « Valider » directement dans le site, sans processus permanent.

1. Dans `.env` : `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` et `TELEGRAM_WEBHOOK_SECRET=<chaîne aléatoire>`.
2. *Reload* la web app, puis dans la console Bash :

```bash
python manage.py telegram_webhook https://VOTRE_USER.pythonanywhere.com
```

3. Si la commande échoue (connexion refusée), `api.telegram.org` n'est pas accessible depuis ton compte gratuit :
   Telegram ne marchera pas sans passer au plan payant. Les alertes restent visibles sur le site.

Ce qui reste perdu sans worker : la détection « capteur hors ligne » et les escalades quand plus aucune mesure n'arrive
(elles ne sont évaluées qu'à la réception d'une mesure).

## 4b. Worker (compte payant)

Onglet *Tasks* → *Always-on tasks* → commande :

```
/home/VOTRE_USER/.virtualenvs/coldchain/bin/python /home/VOTRE_USER/coldchain/manage.py coldchain_worker
```

Telegram : suivre le README (token dans `.env`). Le worker utilise le long polling, pas besoin de webhook.

## 5. ESP8266

Ouvrir `firmware/esp8266_dht11/esp8266_dht11.ino` dans l'Arduino IDE. Dans le même dossier, copier
`secrets.h.example` en `secrets.h` (ignoré par git : il ne doit jamais être publié) et le remplir :

- `WIFI_SSID`, `WIFI_PASS` : ton Wi-Fi (2,4 GHz).
- `API_URL` : `https://VOTRE_USER.pythonanywhere.com/post/`
- `API_KEY` : la même valeur que `DHT_API_KEY`.

Sans capteur sous la main, `python tools/simulate_sensor.py https://VOTRE_USER.pythonanywhere.com` (clé dans la
variable `DHT_API_KEY`) envoie des mesures de test et affiche la réponse du serveur.

Le sketch utilise HTTPS sans vérifier le certificat (`setInsecure()`). La clé API empêche l'envoi par un tiers,
mais n'empêche pas l'écoute sur le réseau. Une vérification par empreinte ou certificat racine est possible plus tard.

## 6. Vérifications

```bash
curl -i -X POST https://VOTRE_USER.pythonanywhere.com/post/ \
  -H "Content-Type: application/json" -H "X-API-Key: <DHT_API_KEY>" \
  -d '{"temperature": 4.2, "humidity": 61}'
```

Attendu : `201` avec un champ `statut`. Sans clé : `403`. Puis ouvrir le site, se connecter, voir la mesure sur le tableau de bord.

Si une page s'affiche sans mise en forme : le mapping *Static files* (étape 3.4) ou `collectstatic` manque.
Si erreur 500/400 : lire le *Error log* (onglet Web) ; souvent `DJANGO_ALLOWED_HOSTS` mal écrit dans `.env`.
Moniteur série de l'ESP8266 (115200 bauds) : `... -> 201 ...`.

## Mises à jour

```bash
cd ~/coldchain && git pull && source ~/.virtualenvs/coldchain/bin/activate
pip install -r requirements.txt && python manage.py migrate && python manage.py collectstatic --noinput
```

Puis *Reload* dans l'onglet Web (et redémarrer l'Always-on task).
