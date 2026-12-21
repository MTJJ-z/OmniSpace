#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>

namespace config {
struct Config {
  String ssid, wifiPassword, host, ntp, user, password, controller, token, ca;
  uint16_t port = 8883;
  bool labPlain = false;
  bool configured = false;
  bool mqttConfigured = false;
};

// The running settings are immutable after boot. Saving takes effect on reboot.
void begin();
const Config &settings();
bool save(JsonDocument &document);
void erase();

String apPassword();
bool saveApPassword(const String &value);
String otaPassword();
bool saveOtaPassword(const String &value);
void clearOtaPassword();
void loadIrLibrary(void *slots, size_t bytes);
bool saveIrLibrary(const void *slots, size_t bytes);
}  // namespace config
