#include "connection.h"

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <time.h>

#include "components/infrared.h"
#include "config/settings.h"
#include "gateway/status.h"
#include "protocol/messages.h"
#include "provisioning/portal.h"

namespace network {
namespace {
WiFiClient plain;
WiFiClientSecure secure;
PubSubClient mqtt;
String prefix;
bool enabled = false;
bool waitingForBindingNotice = false;
uint32_t wifiAttempt = 0, mqttAttempt = 0, retryMs = 1000, stateAt = 0, helloAt = 0;

bool publish(const char *suffix, const char *payload) {
  return mqtt.publish((prefix + suffix).c_str(), payload, false);
}
protocol::Messages messages(publish);

void receive(char *topic, uint8_t *payload, unsigned int length) {
  if (strncmp(topic, prefix.c_str(), prefix.length()) != 0)
    return;
  messages.receive(topic + prefix.length(), payload, length);
}

void connectBroker(uint32_t now) {
  const auto &cfg = config::settings();
  status::broker(false);
  if (uint32_t(now - mqttAttempt) < retryMs)
    return;
  mqttAttempt = now;
  bool ok =
      mqtt.connect(status::identity().gatewayId.c_str(), cfg.user.c_str(), cfg.password.c_str(),
                   (prefix + "availability").c_str(), 1, true, "offline", true);
  if (ok) {
    retryMs = 1000;
    bool subscribed = mqtt.subscribe((prefix + "controller").c_str(), 1) &&
                      mqtt.subscribe((prefix + "config").c_str(), 1) &&
                      mqtt.subscribe((prefix + "cmd").c_str(), 1);
    if (!subscribed) {
      mqtt.disconnect();
      status::result("Subscribe failed");
      return;
    }
    status::broker(true);
    mqtt.publish((prefix + "availability").c_str(), "online", true);
    status::result(cfg.labPlain ? "LAB MODE - local testing" : "Waiting for controller");
    messages.sendState(true);
    messages.sendState();
    stateAt = helloAt = now;
  } else {
    retryMs = min(retryMs * 2, uint32_t(30000));
    status::result("Broker connection failed");
  }
}

void networkTick() {
  if (!enabled)
    return;
  const auto &cfg = config::settings();
  const uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    status::wifi(false, "Offline");
    waitingForBindingNotice = false;
    if (mqtt.connected())
      mqtt.disconnect();
    portal::recover();
    if (uint32_t(now - wifiAttempt) >= 15000) {
      wifiAttempt = now;
      WiFi.begin(cfg.ssid.c_str(), cfg.wifiPassword.c_str());
    }
    return;
  }
  status::wifi(true, WiFi.localIP().toString());
  portal::stationConnected();
  if (!cfg.mqttConfigured) {
    if (!waitingForBindingNotice) {
      status::result("Wi-Fi connected; open http://" + WiFi.localIP().toString() + "/");
      Serial.printf("Wi-Fi connected; setup URL: http://%s/\n", WiFi.localIP().toString().c_str());
      waitingForBindingNotice = true;
    }
    return;
  }
  // TLS certificate validation needs a plausible local/system clock.
  if (!cfg.labPlain && time(nullptr) < 1700000000) {
    status::result("TLS waiting for local NTP");
    return;
  }
  if (!mqtt.connected()) {
    connectBroker(now);
    return;
  }
  mqtt.loop();
  infrared::tick([](bool hello) { messages.sendState(hello); });
  if (!mqtt.connected()) {
    status::broker(false);
    return;
  }
  if (uint32_t(now - stateAt) >= 10000) {
    stateAt = now;
    messages.sendState();
  }
  if (uint32_t(now - helloAt) >= 30000) {
    helloAt = now;
    messages.sendState(true);
  }
}

void networkTask(void *) {
  for (;;) {
    networkTick();
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}
}  // namespace

void begin() {
  const auto &cfg = config::settings();
  prefix = "qyzl/prototype/v1/gateway/" + status::identity().gatewayId + "/";
  if (!cfg.configured) {
    portal::begin(false);
    return;
  }
  WiFi.setAutoReconnect(true);
  portal::begin(true);
  WiFi.begin(cfg.ssid.c_str(), cfg.wifiPassword.c_str());
  if (cfg.mqttConfigured) {
    // Provision an actual LAN NTP server; the MQTT Broker is not a time service.
    configTime(0, 0, cfg.ntp.c_str());
    if (cfg.labPlain)
      mqtt.setClient(plain);
    else {
      secure.setCACert(cfg.ca.c_str());
      secure.setHandshakeTimeout(3);
      mqtt.setClient(secure);
    }
    mqtt.setServer(cfg.host.c_str(), cfg.port);
    mqtt.setCallback(receive);
    if (!mqtt.setBufferSize(4608)) {
      status::result("MQTT allocation failed");
      return;
    }
    mqtt.setSocketTimeout(2);
    mqtt.setKeepAlive(15);
    status::result("Connecting to Wi-Fi");
  } else
    status::result("Wi-Fi saved; HA binding can be added later");
  enabled = true;
  status::configured();
}

void startTask() {
  if (xTaskCreatePinnedToCore(networkTask, "cyd_network", 12288, nullptr, 2, nullptr, 0) != pdPASS)
    status::result("Network task allocation failed");
}
}  // namespace network
