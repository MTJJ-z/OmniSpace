#include "settings.h"
#include "validation.h"

#include <Preferences.h>
#include <mutex>

namespace config {
namespace {
Preferences prefs;
Config cfg;
// The portal/serial loop and the IR receiver share the same NVS namespace.
std::mutex storageLock;

void readConfig(JsonObject o) {
  cfg.ssid = o["ssid"].as<String>();
  cfg.wifiPassword = o["wifi_password"].as<String>();
  cfg.host = o["host"].as<String>();
  cfg.ntp = o["ntp_server"].as<String>();
  cfg.user = o["user"].as<String>();
  cfg.password = o["password"].as<String>();
  cfg.controller = o["controller_id"].as<String>();
  cfg.token = o["binding_token"].as<String>();
  cfg.ca = o["ca"] | "";
  cfg.port = o["port"] | 1883;
  cfg.labPlain = o["lab_plain"] | false;
  cfg.configured = true;
  cfg.mqttConfigured = hasBrokerConfig(o);
}

bool put(const char *key, const String &value) {
  std::lock_guard<std::mutex> guard(storageLock);
  return prefs.putString(key, value) == value.length();
}
}  // namespace

void begin() {
  prefs.begin("qyzl-cyd", false);
  String saved = prefs.getString("config", "");
  if (!saved.length())
    return;
  DynamicJsonDocument d(8192);
  if (!deserializeJson(d, saved) && validConfig(d.as<JsonObject>()))
    readConfig(d.as<JsonObject>());
}

const Config &settings() { return cfg; }

bool save(JsonDocument &document) {
  String saved;
  serializeJson(document, saved);
  return put("config", saved);
}

void erase() {
  std::lock_guard<std::mutex> guard(storageLock);
  prefs.remove("config");
}

String apPassword() {
  std::lock_guard<std::mutex> guard(storageLock);
  return prefs.getString("ap_pwd", "");
}

bool saveApPassword(const String &value) { return put("ap_pwd", value); }

String otaPassword() {
  std::lock_guard<std::mutex> guard(storageLock);
  return prefs.getString("ota_pwd", "");
}

bool saveOtaPassword(const String &value) { return put("ota_pwd", value); }

void clearOtaPassword() {
  std::lock_guard<std::mutex> guard(storageLock);
  prefs.remove("ota_pwd");
}

void loadIrLibrary(void *slots, size_t bytes) {
  std::lock_guard<std::mutex> guard(storageLock);
  if (prefs.getBytesLength("ir_slots") == bytes)
    prefs.getBytes("ir_slots", slots, bytes);
}

bool saveIrLibrary(const void *slots, size_t bytes) {
  std::lock_guard<std::mutex> guard(storageLock);
  return prefs.putBytes("ir_slots", slots, bytes) == bytes;
}
}  // namespace config
