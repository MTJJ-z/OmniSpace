#include "messages.h"

#include <WiFi.h>
#include <esp_system.h>
#include "components/indicator.h"
#include "components/infrared.h"
#include "config/settings.h"
#include "gateway/status.h"

namespace protocol {
namespace {
CommandResult dispatch(const char *target, const char *action, JsonVariantConst params) {
  if (!strcmp(action, "set_indicator") && !strcmp(target, "onboard.rgb")) {
    if (!indicator::set(params["color"] | ""))
      return CommandResult::reject("INVALID_ARGUMENT");
    return CommandResult::ok();
  }
  if (!strcmp(action, "request_diagnostics") && !strcmp(target, "gateway"))
    return CommandResult::ok();
  return infrared::execute(target, action, params);
}
}  // namespace

void Messages::envelope(JsonDocument &d) {
  d["schema"] = SCHEMA;
  d["gateway_id"] = status::identity().gatewayId;
  d["boot_id"] = status::identity().bootId;
  d["sequence"] = ++messageSeq_;
  d["uptime_ms"] = millis();
}

bool Messages::send(const char *suffix, JsonDocument &d) {
  String out;
  serializeJson(d, out);
  if (d.overflowed() || out.length() > kMaxPayload || !publish_(suffix, out.c_str())) {
    status::result("Publish failed");
    return false;
  }
  return true;
}

void Messages::sendState(bool hello) {
  const auto snapshot = status::read();
  DynamicJsonDocument d(8192);
  envelope(d);
  d["firmware"] = status::VERSION;
  d["room"] = snapshot.room;
  d["config_revision"] = snapshot.revision;
  d["controller_online"] = snapshot.controllerActive;
  d["wifi_rssi"] = WiFi.RSSI();
  d["free_heap"] = ESP.getFreeHeap();
  d["min_free_heap"] = ESP.getMinFreeHeap();
  d["reset_reason"] = int(esp_reset_reason());
  d["indicator"] = snapshot.indicator;
  d["state_confidence"] = "output_level_only";
  d["last_result"] = snapshot.lastResult;
  d["transport"] = config::settings().labPlain ? "lab_plain" : "tls";
  infrared::appendTelemetry(d, hello);
  send(hello ? "hello" : "state", d);
}

void Messages::ack(const char *id, const Reply &reply) {
  StaticJsonDocument<768> d;
  envelope(d);
  d["command_id"] = id;
  d["result"] = reply.event == Event::Reject ? "rejected" : "executed";
  d["error_code"] = reply.result.error;
  d["session_id"] = session_.id();
  d["indicator"] = status::read().indicator;
  d["confidence"] = reply.result.confidence;
  send("ack", d);
}

void Messages::receive(const char *channel, uint8_t *payload, unsigned int length) {
  if (length > kMaxPayload) {
    status::result("Message too large");
    return;
  }
  DynamicJsonDocument d(12288);
  if (deserializeJson(d, payload, length)) {
    status::result("Invalid JSON");
    return;
  }
  const auto o = d.as<JsonObjectConst>();
  const auto &device = status::identity();
  const auto &cfg = config::settings();
  if (!authenticated(o, device.gatewayId.c_str(), device.bootId.c_str(), cfg.controller.c_str(),
                     cfg.token.c_str())) {
    status::result("Rejected unauthenticated message");
    return;
  }

  const Reply reply = session_.handle(channel, o, status::read().controllerActive, dispatch);
  switch (reply.event) {
    case Event::Ignore:
      return;
    case Event::Heartbeat:
      status::heartbeat(millis());
      return;
    case Event::Config: {
      status::room(session_.revision(), session_.room());
      StaticJsonDocument<512> response;
      envelope(response);
      response["config_revision"] = session_.revision();
      response["error_code"] = reply.result.error;
      response["persisted"] = false;
      send("config_ack", response);
      return;
    }
    case Event::Reject:
    case Event::Replay:
      ack(o["command_id"] | "", reply);
      return;
    case Event::Execute:
      // The IR driver supplies its own result to distinguish sending from feedback.
      if (strcmp(reply.result.confidence, "transmitted_only") != 0)
        status::result(String("Executed ") + (o["action"] | ""));
      // PubSubClient reuses the inbound buffer on publish. Read all fields first.
      ack(o["command_id"] | "", reply);
      sendState();
      return;
  }
}
}  // namespace protocol
