#include "board/touch.h"
#include "components/ir_model.h"
#include "config/validation.h"

#include <cassert>
#include <cstdio>
#include <cstring>

void testSession();

namespace {
void checkTouch() {
  assert(touch::valid(40, 4050));
  assert(!touch::valid(39, 4050));
  assert(!touch::valid(40, 4051));
  auto point = touch::project(250, 250);
  assert(point.x == 0 && point.y == 319);
  point = touch::project(3800, 3800);
  assert(point.x == 239 && point.y == 0);
  point = touch::project(40, 4050);
  assert(point.x == 239 && point.y == 319);
  point = touch::project(2025, 250);
  assert(point.x == 0 && point.y == 160);
}

void checkConfig() {
  DynamicJsonDocument doc(16384);
  auto o = doc.to<JsonObject>();
  assert(!config::validConfig(o));
  o["ssid"] = "lab";
  o["wifi_password"] = "";
  assert(config::validConfig(o) && !config::hasBrokerConfig(o));
  o["host"] = "broker";
  assert(!config::validConfig(o) && config::hasBrokerConfig(o));
  o["ntp_server"] = "time";
  o["user"] = "node";
  o["password"] = std::string(12, 'p');
  o["controller_id"] = "controller";
  o["binding_token"] = std::string(31, 'x');
  o["port"] = 1883;
  o["lab_plain"] = true;
  assert(!config::validConfig(o));
  o["binding_token"] = std::string(32, 'x');
  assert(config::validConfig(o));
  o["port"] = 65536;
  assert(!config::validConfig(o));
  o["port"] = 8883;
  o["lab_plain"] = false;
  assert(!config::validConfig(o));
  o["ca"] = std::string(100, 'x');
  assert(!config::validConfig(o));
  o["ca"] = std::string(4096, 'x');
  assert(config::validConfig(o));
  o["ca"] = std::string(4097, 'x');
  assert(!config::validConfig(o));
  assert(!doc.overflowed());
  assert(!config::validOtaPasswordLength(11) && config::validOtaPasswordLength(12));
  assert(config::validOtaPasswordLength(63) && !config::validOtaPasswordLength(64));
}

void checkInfrared() {
  using namespace infrared;
  assert(slotIndex("1") == 0 && slotIndex("8") == 7);
  for (const char *label : {"", "0", "9", "01", "-1", "1abc"})
    assert(slotIndex(label) == -1);
  assert(!validCaptureDuration(99) && validCaptureDuration(100));
  assert(validCaptureDuration(30000) && !validCaptureDuration(30001));

  DynamicJsonDocument doc(32768);
  auto o = doc.to<JsonObject>();
  RawSignal signal;
  o["frequency_khz"] = 30;
  o["duty_cycle"] = 20;
  auto raw = o.createNestedArray("raw");
  raw.add(65535);
  assert(!parseRaw(o, signal));
  raw.add(1000000);
  assert(parseRaw(o, signal) && signal.count == 2 && signal.timings[1] == 1000000);
  raw[1] = 1000001;
  assert(!parseRaw(o, signal));
  raw[1] = 100;
  raw[0] = 65536;
  assert(!parseRaw(o, signal));
  raw[0] = "100";
  assert(!parseRaw(o, signal));
  raw[0] = 100;
  o["frequency_khz"] = 61;
  assert(!parseRaw(o, signal));
  o["frequency_khz"] = 60;
  o["duty_cycle"] = 19;
  assert(!parseRaw(o, signal));
  o["duty_cycle"] = 50;
  for (int i = 2; i < 500; ++i)
    raw.add(500);
  assert(parseRaw(o, signal) && signal.count == 500);
  raw.add(500);
  assert(!parseRaw(o, signal));
  assert(!doc.overflowed());

  ParsedSignal parsed;
  assert(!deserializeJson(doc, R"({"protocol":"NEC","address":1,"command":2,"bits":32})"));
  o = doc.as<JsonObject>();
  assert(!parseProtocol(o, parsed));
  assert(!strcmp(parsed.protocol, "NEC") && parsed.address == 1 && parsed.command == 2 &&
         parsed.bits == 32);
  o["vendor_data"] = 0;
  assert(!strcmp(parseProtocol(o, parsed), "UNSUPPORTED_VENDOR_DATA"));
  o["vendor_data"] = "0";
  assert(!strcmp(parseProtocol(o, parsed), "INVALID_ARGUMENT"));
}

void checkTelemetry() {
  infrared::Model model;
  DynamicJsonDocument doc(32768);
  model.appendTelemetry(doc, true);
  auto components = doc["components"].as<JsonArrayConst>();
  assert(doc["component_model"] == 1 && components.size() == 3);
  assert(components[0]["commands"][0]["action"] == "ir.capture.set");
  assert(components[1]["options"].size() == 8 && components[1]["options"][7] == "8");
  assert(components[1]["commands"][0]["action"] == "ir.slot.select");
  assert(components[2]["commands"][0]["action"] == "ir.send_raw");
  assert(components[2]["commands"][1]["action"] == "ir.send_parsed");
  assert(!doc["component_states"].containsKey("ir_signal"));
  assert(!doc.overflowed());

  doc.clear();
  model.selectedIrSlot = 7;
  model.haveIrCapture = true;
  model.irCaptureSequence = 42;
  model.lastIrProtocol = "NEC";
  auto &slot = model.selected();
  slot.occupied = true;
  slot.count = 2;
  slot.raw[0] = 9000;
  slot.raw[1] = 4500;
  model.appendTelemetry(doc, true);
  assert(doc["components"].size() == 4);
  assert(doc["components"][3]["id"] == "ir.slot.8");
  assert(doc["components"][3]["commands"][0]["action"] == "ir.slot.send");
  doc.clear();
  model.appendTelemetry(doc, false);
  assert(!doc.containsKey("components") && !doc.containsKey("capabilities"));
  auto states = doc["component_states"];
  assert(states["ir_selected_slot"]["value"] == "8");
  assert(states["ir_signal"]["value"] == "NEC");
  auto attributes = states["ir_signal"]["attributes"];
  assert(attributes["slot"] == 8 && attributes["capture_id"] == 42);
  assert(attributes["raw"].size() == 2 && attributes["raw"][1] == 4500);
  assert(attributes["frequency_khz"] == 38 && attributes["frequency_assumed"] == true);
  assert(!doc.overflowed());
}
}  // namespace

int main() {
  checkTouch();
  checkConfig();
  checkInfrared();
  checkTelemetry();
  testSession();
  puts("CYD: touch, provisioning, IR, component telemetry and MQTT session checks passed.");
}
