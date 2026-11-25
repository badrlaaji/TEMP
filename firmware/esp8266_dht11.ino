// Exemple ESP8266 + DHT11 compatible avec l'API (POST /post/).
// Bibliothèques : ESP8266WiFi, ESP8266HTTPClient, "DHT sensor library" (Adafruit).
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <DHT.h>

const char* WIFI_SSID = "MON_WIFI";
const char* WIFI_PASS = "MOT_DE_PASSE";
const char* API_URL   = "http://192.168.1.10:8000/post/";  // IP du PC qui lance Django
const char* API_KEY   = "";                                // = DHT_API_KEY du fichier .env (vide si non utilisé)

#define DHTPIN D4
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
    WiFiClient client;
    HTTPClient http;
    http.begin(client, API_URL);
    http.addHeader("Content-Type", "application/json");
    if (strlen(API_KEY)) http.addHeader("X-API-Key", API_KEY);
    String body = "{\"temperature\":" + String(t, 1) + ",\"humidity\":" + String(h, 1) + "}";
    int code = http.POST(body);
    Serial.printf("%s -> %d %s\n", body.c_str(), code, http.getString().c_str());
    http.end();
  }
  delay(10000);  // une mesure toutes les 10 s
}
