#include "portal.h"
#include "setup_page.h"

#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_system.h>
#include <mutex>

#include "config/settings.h"
#include "config/validation.h"
#include "gateway/status.h"
#include "ota/updater.h"

namespace portal {
namespace {
std::mutex portalMutex;
WebServer setupServer(80);
DNSServer setupDns;
String setupSsid, setupPassword;
bool setupPortalActive = false, setupApMode = false;

void setupApStart(bool keepStation) {
  if (setupApMode)
    return;
  uint64_t mac = ESP.getEfuseMac();
  char ssid[33], password[13];
  snprintf(ssid, sizeof(ssid), "OmniSpace-%04x%08x", unsigned((mac >> 32) & 0xffff), unsigned(mac));
  setupSsid = ssid;
  setupPassword = config::apPassword();
  if (setupPassword.length() < 8 || setupPassword.length() > 63) {
    snprintf(password, sizeof(password), "%04lx%08lx", (unsigned long)(esp_random() & 0xffff),
             (unsigned long)esp_random());
    setupPassword = password;
    if (!config::saveApPassword(setupPassword))
      Serial.println("WARN setup AP password could not be persisted");
  }
  WiFi.mode(keepStation ? WIFI_AP_STA : WIFI_AP);
  if (!WiFi.softAP(setupSsid.c_str(), setupPassword.c_str())) {
    status::result("Setup AP start failed");
    return;
  }
  delay(100);
  IPAddress ip(192, 168, 4, 1);
  setupDns.start(53, "*", ip);
  setupApMode = true;
  Serial.printf("Setup AP: SSID=%s password=%s URL=http://192.168.4.1/\n", setupSsid.c_str(),
                setupPassword.c_str());
}
void setupApStop() {
  if (!setupApMode)
    return;
  setupDns.stop();
  WiFi.softAPdisconnect(false);
  setupApMode = false;
  setupSsid = "";
  setupPassword = "";
}

void saveSettings() {
  const auto &cfg = config::settings();
  if (cfg.mqttConfigured && WiFi.status() == WL_CONNECTED && !setupApMode) {
    setupServer.send(403, "text/plain; charset=utf-8", "已绑定设备请进入恢复 AP 后再修改配置。");
    return;
  }
  DynamicJsonDocument d(8192);
  JsonObject o = d.to<JsonObject>();
  o["ssid"] = setupServer.arg("ssid").length() ? setupServer.arg("ssid") : cfg.ssid;
  const bool clearWifiPassword = setupServer.hasArg("clear_wifi_password");
  o["wifi_password"] = setupServer.arg("wifi_password").length()
                           ? setupServer.arg("wifi_password")
                           : (clearWifiPassword ? "" : cfg.wifiPassword);
  o["host"] = setupServer.arg("host");
  o["ntp_server"] = setupServer.arg("ntp_server");
  o["port"] = setupServer.arg("port").toInt();
  o["user"] = setupServer.arg("user");
  o["password"] = setupServer.arg("password");
  o["controller_id"] = setupServer.arg("controller_id");
  o["binding_token"] = setupServer.arg("binding_token");
  o["lab_plain"] = setupServer.arg("transport") == "plain";
  o["ca"] = setupServer.arg("ca");
  if (!config::validConfig(o)) {
    setupServer.send(400, "text/plain; charset=utf-8",
                     "配置无效：Wi-Fi 必须有效；如填写 MQTT 信息，需补齐 "
                     "Broker、NTP、账号、密码、控制器 ID 和绑定令牌，并检查 TLS CA。");
    return;
  }
  String nextOtaPassword = setupServer.arg("ota_password");
  if (nextOtaPassword.length() && ota::hasPassword()) {
    setupServer.send(403, "text/plain; charset=utf-8",
                     "已有 OTA 密码，请通过修改 OTA 密码页面验证原密码后修改。");
    return;
  }
  if (nextOtaPassword.length() && !config::validOtaPasswordLength(nextOtaPassword.length())) {
    setupServer.send(400, "text/plain; charset=utf-8", "OTA 密码需为 12 至 63 字节。");
    return;
  }
  if (nextOtaPassword.length() && !ota::savePassword(nextOtaPassword)) {
    setupServer.send(500, "text/plain; charset=utf-8", "OTA 密码保存失败。");
    return;
  }
  if (!config::save(d)) {
    setupServer.send(500, "text/plain; charset=utf-8", "保存失败，请检查设备存储。");
    return;
  }
  Serial.printf("AP config saved: ssid=%s mode=%s bytes=%u; rebooting\n",
                o["ssid"].as<const char *>(),
                config::hasBrokerConfig(o) ? "wifi+mqtt" : "wifi-only", unsigned(measureJson(d)));
  setupServer.send(
      200, "text/html; charset=utf-8",
      config::hasBrokerConfig(o)
          ? "<!doctype html><meta charset=utf-8><h2>Wi-Fi 与 HA 绑定配置已保存，设备正在重启</h2>"
          : "<!doctype html><meta charset=utf-8><h2>Wi-Fi 配置已保存，设备正在重启</h2><p>HA "
            "绑定尚未配置。设备接入家庭 Wi-Fi "
            "后，请在同一局域网访问屏幕或串口显示的设备地址继续配置。</p>");
  delay(500);
  ESP.restart();
}

void start(bool keepStation) {
  setupServer.on("/", HTTP_GET, [] {
    if (config::settings().mqttConfigured && WiFi.status() == WL_CONNECTED && !setupApMode) {
      setupServer.send(200, "text/html; charset=utf-8",
                       "<!doctype html><meta charset=utf-8><meta name=viewport "
                       "content='width=device-width,initial-scale=1'>"
                       "<title>全域智联 CYD</title><h1>全域智联 CYD</h1><a "
                       "href=/update>固件升级</a><p><a href=/ota-password>修改 OTA 密码</a></p>");
    } else
      setupServer.send_P(200, "text/html; charset=utf-8", SETUP_PAGE);
  });
  ota::registerRoutes(setupServer);
  setupServer.on("/save", HTTP_POST, saveSettings);
  setupServer.onNotFound([]() { setupServer.send_P(200, "text/html; charset=utf-8", SETUP_PAGE); });
  setupApStart(keepStation);
  setupServer.begin();
  setupPortalActive = true;
  status::result("Setup AP ready - open 192.168.4.1");
}
}  // namespace

void begin(bool keepStation) {
  std::lock_guard<std::mutex> guard(portalMutex);
  start(keepStation);
}

// Network task changes AP availability, but only the Arduino loop serves requests.
void recover() {
  std::lock_guard<std::mutex> guard(portalMutex);
  if (!setupPortalActive)
    start(true);
  else if (!setupApMode)
    setupApStart(true);
}

void stationConnected() {
  std::lock_guard<std::mutex> guard(portalMutex);
  setupApStop();
}

void tick() {
  std::lock_guard<std::mutex> guard(portalMutex);
  if (!setupPortalActive)
    return;
  if (setupApMode)
    setupDns.processNextRequest();
  setupServer.handleClient();
}

Snapshot read() {
  std::lock_guard<std::mutex> guard(portalMutex);
  return {setupPortalActive, setupApMode, setupSsid, setupPassword};
}
}  // namespace portal
