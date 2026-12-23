#include "serial.h"

#include <WiFi.h>
#include "config/settings.h"
#include "config/validation.h"
#include "gateway/status.h"
#include "ota/updater.h"

namespace provisioning {
namespace {
String serialLine;
bool serialOverflow = false;
}  // namespace

void beginSerial() {
  Serial.begin(115200);
  serialLine.reserve(6144);
}

void serialTick() {
  uint16_t budget = 128;
  while (Serial.available() && budget--) {
    char c = Serial.read();
    if (c == '\r')
      continue;
    if (c != '\n') {
      if (serialLine.length() < 6144 && !serialOverflow)
        serialLine += c;
      else {
        serialLine = "";
        serialOverflow = true;
      }
      continue;
    }
    if (serialOverflow) {
      Serial.println("ERR input too long");
      serialOverflow = false;
      serialLine = "";
      continue;
    }
    if (serialLine == "status") {
      const auto snapshot = status::read();
      const auto &cfg = config::settings();
      Serial.printf(
          "id=%s boot=%s firmware=%s wifi=%d wifi_status=%d target_ssid=%s ip=%s broker=%d "
          "active=%d config_valid=%d config_mode=%s uptime_ms=%lu\n",
          status::identity().gatewayId.c_str(), status::identity().bootId.c_str(), status::VERSION,
          snapshot.wifiConnected, int(WiFi.status()), cfg.ssid.c_str(),
          WiFi.localIP().toString().c_str(), snapshot.brokerConnected, snapshot.controllerActive,
          snapshot.configured,
          cfg.mqttConfigured ? "wifi+mqtt" : (snapshot.configured ? "wifi-only" : "none"),
          millis());
    } else if (serialLine == "reboot") {
      Serial.println("Rebooting");
      Serial.flush();
      ESP.restart();
    } else if (serialLine == "help")
      Serial.println(
          "status | reboot | ota reset CONFIRM | JSON {op:configure,...} | erase CONFIRM");
    else if (serialLine == "ota reset CONFIRM") {
      ota::clearPassword();
      Serial.println("OTA password cleared; open /ota-password to set a new password");
    } else if (serialLine == "erase CONFIRM") {
      config::erase();
      Serial.println("Config erased; rebooting");
      Serial.flush();
      ESP.restart();
    } else {
      DynamicJsonDocument d(8192);
      if (deserializeJson(d, serialLine) || d["op"].as<String>() != "configure" ||
          !config::validConfig(d.as<JsonObject>()))
        Serial.println("ERR invalid config; no change");
      else {
        d.remove("op");
        if (!config::save(d))
          Serial.println("ERR storage failed");
        else {
          Serial.println("Config saved; rebooting");
          Serial.flush();
          ESP.restart();
        }
      }
    }
    serialLine = "";
  }
}
}  // namespace provisioning
