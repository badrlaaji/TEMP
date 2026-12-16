#!/usr/bin/env python3
"""Simule l'ESP8266 : envoie des mesures à l'API pour tester le site sans capteur.

Exemples :
  python tools/simulate_sensor.py https://VOTRE_USER.pythonanywhere.com --cle "$DHT_API_KEY"
  python tools/simulate_sensor.py http://127.0.0.1:8000 --nombre 5 --temperature 12 --humidite 90

La clé peut aussi être donnée par la variable d'environnement DHT_API_KEY
(préférable : elle n'apparaît pas dans l'historique du shell).
"""
import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request


def envoyer(url, cle, temperature, humidite):
    req = urllib.request.Request(
        url.rstrip("/") + "/post/",
        data=json.dumps({"temperature": temperature, "humidity": humidite}).encode(),
        headers={"Content-Type": "application/json", **({"X-API-Key": cle} if cle else {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url", help="adresse du site, ex. https://VOTRE_USER.pythonanywhere.com")
    p.add_argument("--cle", default=os.environ.get("DHT_API_KEY", ""), help="clé API (sinon variable DHT_API_KEY)")
    p.add_argument("--nombre", type=int, default=3, help="nombre de mesures (défaut 3)")
    p.add_argument("--intervalle", type=float, default=2, help="secondes entre deux mesures (défaut 2)")
    p.add_argument("--temperature", type=float, default=5.0, help="température moyenne simulée (défaut 5)")
    p.add_argument("--humidite", type=float, default=55.0, help="humidité moyenne simulée (défaut 55)")
    a = p.parse_args()

    echecs = 0
    for i in range(a.nombre):
        t = round(a.temperature + random.uniform(-0.3, 0.3), 1)
        h = round(a.humidite + random.uniform(-1, 1), 1)
        code, corps = envoyer(a.url, a.cle, t, h)
        print(f"{i + 1}/{a.nombre}  T={t} °C  HR={h} %  ->  HTTP {code}  {corps[:120]}")
        if code != 201:
            echecs += 1
            if code == 403:
                print("403 : clé API absente ou différente de DHT_API_KEY du serveur.", file=sys.stderr)
                break
        if i < a.nombre - 1:
            time.sleep(a.intervalle)
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
