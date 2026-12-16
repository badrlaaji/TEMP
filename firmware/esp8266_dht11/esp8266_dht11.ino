// ESP8266 + DHT11 : envoie la mesure à l'API (POST /post/) en HTTP ou HTTPS.
// Bibliothèques : ESP8266WiFi, ESP8266HTTPClient, "DHT sensor library" (Adafruit)
// + "Adafruit Unified Sensor".
//
// Réglages : copier secrets.h.example en secrets.h et le remplir (Wi-Fi, URL, clé API).
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecure.h>
#include <DHT.h>
#include "secrets.h"

#define DHTPIN D4
#define INTERVALLE_MS 10000UL  // une mesure toutes les 10 s
DHT dht(DHTPIN, DHT11);

bool connecterWifi(unsigned long delaiMax) {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long debut = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - debut < delaiMax) {
    delay(500);
    Serial.print(".");
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\nWiFi OK : " + WiFi.localIP().toString());
    return true;
  }
  Serial.println("\nWiFi indisponible (mot de passe ? réseau 2,4 GHz ?)");
  return false;
}

// Le DHT11 échoue parfois : on réessaie avant de renoncer.
bool lireCapteur(float &t, float &h) {
  for (int essai = 0; essai < 3; essai++) {
    t = dht.readTemperature();
    h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) return true;
    delay(2000);  // le DHT11 ne supporte pas plus d'une lecture toutes les ~1-2 s
  }
  return false;
}

void envoyer(float t, float h) {
  WiFiClient clientHttp;
  WiFiClientSecure clientHttps;
  clientHttps.setInsecure();  // pas de vérification du certificat (la clé API protège l'envoi)
  clientHttps.setTimeout(10000);
  HTTPClient http;
  http.setTimeout(10000);
  bool https = String(API_URL).startsWith("https://");
  bool ok = https ? http.begin(clientHttps, API_URL) : http.begin(clientHttp, API_URL);
  if (!ok) { Serial.println("URL invalide : " API_URL); return; }
  http.addHeader("Content-Type", "application/json");
  if (strlen(API_KEY)) http.addHeader("X-API-Key", API_KEY);
  String body = "{\"temperature\":" + String(t, 1) + ",\"humidity\":" + String(h, 1) + "}";
  int code = http.POST(body);
  Serial.printf("%s -> %d %s\n", body.c_str(), code, code > 0 ? http.getString().c_str() : http.errorToString(code).c_str());
  if (code == 403) Serial.println("403 : la clé API (API_KEY) ne correspond pas à DHT_API_KEY du serveur.");
  http.end();
}

void setup() {
  Serial.begin(115200);
  Serial.println();
  dht.begin();
  connecterWifi(20000);
}

void loop() {
  unsigned long debut = millis();
  float t, h;
  if (!lireCapteur(t, h)) {
    Serial.println("Lecture DHT11 impossible : vérifier le câblage (VCC 3V3, GND, DATA sur D4).");
  } else if (connecterWifi(15000)) {
    envoyer(t, h);
  }
  unsigned long duree = millis() - debut;
  delay(duree < INTERVALLE_MS ? INTERVALLE_MS - duree : 0);
}
