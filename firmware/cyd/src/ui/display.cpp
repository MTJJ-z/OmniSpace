#include "display.h"

#include <Arduino.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <esp_system.h>
#include "board/pins.h"
#include "board/touch.h"
#include "config/settings.h"
#include "gateway/status.h"
#include "provisioning/portal.h"

namespace ui {
namespace {
TFT_eSPI screen;
uint8_t page = 0;
String rowCache[6];
bool uiDirty = true;
bool touchLatched = false;
uint32_t uiAt = 0, touchAt = 0;

void touchTick() {
  if (digitalRead(Pins::touchIrq) == HIGH) {
    touchLatched = false;
    return;
  }
  if (touchLatched || uint32_t(millis() - touchAt) < 20)
    return;
  touchAt = millis();
  uint16_t rawX, rawY;
  touch::Point point;
  if (!touch::read(point, rawX, rawY))
    return;
  touchLatched = true;
  if (point.y >= 264) {
    uint8_t next = point.x / 80;
    if (next != page) {
      page = next;
      uiDirty = true;
    }
  }
}

void row(uint8_t n, const char *name, const String &value) {
  if (rowCache[n] == value)
    return;
  rowCache[n] = value;
  int y = 52 + n * 34;
  screen.fillRect(8, y, 224, 32, 0x0841);
  screen.setTextSize(1);
  screen.setTextColor(0x8C71, 0x0841);
  screen.setCursor(10, y);
  screen.print(name);
  screen.setTextColor(TFT_WHITE, 0x0841);
  screen.setCursor(10, y + 13);
  screen.print(value.substring(0, 36));
}
void uiTick() {
  if (!uiDirty && uint32_t(millis() - uiAt) < 1000)
    return;
  uiAt = millis();
  const auto portalState = portal::read();
  const auto snapshot = status::read();
  const auto &cfg = config::settings();
  const int rssi = snapshot.wifiConnected ? WiFi.RSSI() : 0;
  const char *transport =
      !cfg.mqttConfigured ? "Wi-Fi only / HA pending"
                          : (cfg.labPlain ? "LAB PLAIN / onboard only" : "TLS / CA verification");
  if (uiDirty) {
    for (auto &cached : rowCache)
      cached = "\x01";
    screen.fillScreen(0x0841);
    screen.setTextSize(2);
    screen.setTextColor(TFT_WHITE, 0x0841);
    screen.setCursor(10, 8);
    screen.print("OmniSpace CYD");
    screen.setTextSize(1);
    screen.setCursor(10, 33);
    screen.print(String("ROOM GATEWAY  /  v") + status::VERSION);
    const char *tabs[] = {"STATUS", "DIAG", "SETUP"};
    for (int i = 0; i < 3; i++) {
      screen.fillRect(i * 80, 264, 79, 56, i == page ? 0x2965 : 0x10A2);
      screen.setCursor(i * 80 + 16, 284);
      screen.print(tabs[i]);
    }
    uiDirty = false;
  }
  if (page == 0) {
    row(0, "ROOM", snapshot.room);
    row(1, "WI-FI", snapshot.wifiConnected ? snapshot.wifiAddress : "Offline");
    row(2, "BROKER", snapshot.brokerConnected ? "Connected" : "Offline");
    row(3, "HA CONTROLLER", snapshot.controllerActive ? "Active" : "Unavailable");
    row(4, "INDICATOR", snapshot.indicator);
    row(5, "LAST RESULT", snapshot.lastResult);
  } else if (page == 1) {
    row(0, "GATEWAY ID", status::identity().gatewayId);
    row(1, "BOOT ID", status::identity().bootId);
    row(2, "UPTIME / HEAP", String((millis() / 1000)) + "s / " + ESP.getFreeHeap());
    row(3, "RSSI / RESET", String(rssi) + "dBm / " + int(esp_reset_reason()));
    row(4, "CONFIG REVISION", String(snapshot.revision));
    row(5, "CAPABILITIES", "RGB / diagnostics / IR");
  } else {
    if (portalState.active) {
      if (portalState.apMode) {
        row(0, "SETUP AP", portalState.apName);
        row(1, "AP PASSWORD", portalState.apPassword);
        row(2, "CONFIG PAGE", "http://192.168.4.1");
      } else {
        row(0, "WI-FI", snapshot.wifiConnected ? snapshot.wifiAddress : "Connecting...");
        row(1, "CONFIG PAGE",
            snapshot.wifiConnected ? String("http://") + snapshot.wifiAddress + "/"
                                   : "Waiting for Wi-Fi");
        row(2, "SETUP MODE", "Home network only");
      }
      row(3, "RSSI", snapshot.wifiConnected ? String(rssi) + " dBm" : "Not connected");
      row(4, "HA BINDING", cfg.mqttConfigured ? "Configured" : "Optional - configure later");
      row(5, "SERIAL", "115200 baud recovery");
    } else {
      row(0, "CONFIGURATION", snapshot.configured ? "Saved in NVS" : "Use USB serial to configure");
      row(1, "SERIAL", "115200 baud; newline JSON");
      row(2, "TRANSPORT", transport);
      row(3, "PROVISIONING", "Phone AP setup available");
      row(4, "HA LOCATION", "Raspberry Pi 4B / HA OS");
      row(5, "SUPPORT", "USB / local OTA");
    }
  }
}
}  // namespace

void begin() {
  touch::begin();
  screen.init();
  screen.setRotation(0);
}

void tick() {
  touchTick();
  uiTick();
}
}  // namespace ui
