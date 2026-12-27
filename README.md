# Cold Chain – surveillance température / humidité (ESP8266 + DHT11 + Django)

Un ESP8266 envoie toutes les 10 s la température et l’humidité mesurées par un DHT11.
L’application les enregistre, les compare à des seuils, affiche un tableau de bord et
**prévient l’équipe sur Telegram avec une escalade hiérarchique**.

## Fonctionnalités

| | |
|---|---|
| **Collecte** | `POST /post/` (inchangé pour l’ESP8266), clé API optionnelle `X-API-Key`, rejet des valeurs aberrantes |
| **Seuils & statut** | plage de température et d’humidité, chaque mesure est *Conforme* ou *Hors limites* |
| **Alertes** | température haute/basse, humidité haute/basse, **capteur hors ligne** ; déclenchées après N mesures consécutives (anti-fausse alerte) |
| **Escalade** | Employé(s) → Manager → Chef. Sans validation en **2 h** (réglable), l’incident passe au niveau supérieur. Un niveau vide est sauté |
| **Telegram** | message avec bouton **✅ Valider l’alerte** ; à la validation les messages sont mis à jour pour tous. Commandes `/etat`, `/alertes`. Liaison du compte en un clic depuis la page Profil |
| **Email** | canal de secours optionnel |
| **Tableau de bord** | 3 cartes en direct (rafraîchies toutes les 15 s) : **Température** et **Humidité** (valeur, « il y a … », jauge de la plage) cliquables vers leur graphe détaillé ; **Incidents** : les 5 derniers, case « J’ai bien vu et reçu cet incident » obligatoire pour valider, bouton « Créer un incident de test » |
| **Graphe détaillé** | `/mesures/temperature/` et `/mesures/humidite/` : intervalle rapide ou libre sans rechargement, zoom qui recharge plus de détail (jusqu’aux mesures brutes), parcours point par point (clic, ← →, saut d’écart en écart), export CSV de l’intervalle ou de la vue zoomée, image PNG |
| **Historique** | périodes rapides (1 h → 30 j, tout) ou dates libres, graphes zoomables et synchronisés, plages autorisées et périodes d’alerte affichées, tableau paginé filtrable « hors limites » |
| **Indicateurs** | conformité %, min/moy/max, **TCM** (température cinétique moyenne), durée cumulée hors limites |
| **Exports** | CSV (compatible Excel FR) et **rapport imprimable / PDF** avec zone de signature |
| **Traçabilité** | chaque alerte garde sa chronologie : déclenchement, notifications, escalades, retour à la normale, validation (qui, quand, via quel canal, commentaire) |
| **Comptes** | connexion obligatoire ; seuls les membres de la hiérarchie valident ; seul l’administrateur modifie les seuils |

## Installation

```bash
python -m venv venv && venv\Scripts\activate      # Windows  (Linux/Mac : source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env                            # puis remplir le fichier
python manage.py migrate
python manage.py createsuperuser                  # si besoin (le superuser devient Administrateur)
python manage.py runserver 0.0.0.0:8000           # terminal 1 : site + API
python manage.py coldchain_worker                 # terminal 2 : escalades + bot Telegram
```

Le **worker** doit tourner en permanence : c’est lui qui fait monter les alertes toutes
les 2 h, détecte un capteur muet et reçoit les clics sur le bouton Telegram.

## Configurer Telegram (5 minutes)

1. Dans Telegram, parler à **@BotFather** → `/newbot` → récupérer le *token*.
2. Dans `.env` : `TELEGRAM_BOT_TOKEN=...` et `TELEGRAM_BOT_USERNAME=nom_du_bot`.
3. Relancer `runserver` et `coldchain_worker`.
4. Chaque personne se connecte au site → **Profil** → **Lier mon Telegram** → *Démarrer*.
5. **Admin Django** (`/admin/` → Utilisateurs) : donner à chacun son niveau
   (Employé, Manager, Chef).
6. **Tableau de bord** → *Créer un incident de test*. Pour une démo, mettre le délai
   d’escalade à 2 min.

Pas d’URL publique nécessaire : le worker interroge Telegram (long polling).
Pour un serveur en HTTPS, on peut utiliser un webhook :
`python manage.py telegram_webhook https://mon-domaine` puis
`python manage.py coldchain_worker --sans-telegram`.

## API

| Méthode | URL | Usage |
|---|---|---|
| POST | `/post/` | ESP8266 : `{"temperature": 4.2, "humidity": 61}` → `201` + `statut` |
| GET | `/list/?limit=500` | dernières mesures (connecté ou clé API) |
| GET | `/api/etat/` | état courant (tableau de bord) |
| GET | `/api/historique/?periode=24h` ou `?debut=…&fin=…` (`&max=` : nb de points, 50–4000) | séries agrégées + statistiques |
| GET | `/historique/export.csv?…&grandeur=temperature` | CSV d’une seule grandeur (sans `grandeur` : les deux) |

Un exemple de code ESP8266 est dans `firmware/esp8266_dht11/esp8266_dht11.ino` (DHT11 : `+` sur `3V3`, données sur `D1`, `-` sur `GND`).

### Relier l’ESP8266 au PC (en local)

1. Le PC et l’ESP8266 doivent être sur le même Wi-Fi, en 2,4 GHz (l’ESP8266 ne capte pas le 5 GHz).
2. Lancer le serveur sur `0.0.0.0:8000`, pas sur `127.0.0.1`.
3. `ipconfig` donne l’IPv4 de la carte Wi-Fi : la mettre dans `API_URL`.
4. Copier `firmware/esp8266_dht11/secrets.example.h` en `secrets.h` (ignoré par Git) et y mettre le Wi-Fi et la valeur de `DHT_API_KEY` (fichier `.env`).
5. Autoriser le port 8000 en entrée dans le pare-feu Windows (réseau privé).

Moniteur série à 115200 bauds : `201` = mesure enregistrée, `403` = mauvaise clé, `-1` = PC injoignable (IP ou pare-feu).

## Tests

```bash
python manage.py test DHT
```

## Notes

* Les seuils par défaut sont ceux de la chaîne du froid pharmaceutique (**2–8 °C**).
  Pour une démo à température ambiante, les changer dans **Paramètres** (par ex. 18–26 °C).
* Les graphes utilisent Apache ECharts, servi en local (`DHT/static/DHT/vendor`) :
  ils fonctionnent sans Internet.
* Ne jamais commiter `.env`. La `SECRET_KEY` et les tokens ne sont plus dans le code.
