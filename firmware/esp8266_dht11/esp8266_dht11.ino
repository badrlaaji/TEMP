// ESP8266 + DHT11 : envoie la mesure à l'API (POST /post/) en HTTP ou HTTPS.
// Bibliothèques : ESP8266WiFi, ESP8266HTTPClient, "DHT sensor library" (Adafruit).
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecure.h>
#include <DHT.h>
#include "secrets.h"  // WIFI_SSID, WIFI_PASS, API_KEY : copier secrets.example.h en secrets.h

// IP Wi-Fi du PC qui lance Django (commande ipconfig). Elle peut changer : la vérifier si l'envoi échoue.
const char* API_URL   = "http://192.168.3.64:8000/post/";

#define DHTPIN D1
DHT dht(DHTPIN, DHT11);

void setup() {
  Serial.begin(115200);
  dht.begin();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println("\nWiFi OK : " + WiFi.localIP().toString());
}

void loop() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) { Serial.println("Lecture DHT11 impossible"); delay(2000); return; }

  if (WiFi.status() == WL_CONNECTED) {
    WiFiClient clientHttp;
    WiFiClientSecure clientHttps;
    clientHttps.setInsecure();      // pas de vérification du certificat (la clé API protège l'envoi)
    clientHttps.setTimeout(10000);
    HTTPClient http;
    bool https = String(API_URL).startsWith("https://");
    if (https) http.begin(clientHttps, API_URL);
    else       http.begin(clientHttp, API_URL);
    http.addHeader("Content-Type", "application/json");
    if (strlen(API_KEY)) http.addHeader("X-API-Key", API_KEY);
    String body = "{\"temperature\":" + String(t, 1) + ",\"humidity\":" + String(h, 1) + "}";
    int code = http.POST(body);
    Serial.printf("%s -> %d %s\n", body.c_str(), code, http.getString().c_str());
    http.end();
  }
  delay(10000);  // une mesure toutes les 10 s
}
