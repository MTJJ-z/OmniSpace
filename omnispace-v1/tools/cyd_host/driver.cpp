// The driver has no network, GPIO, IR library or persistent storage. The real
// firmware handles MQTT envelopes, sessions, command parsing and discoverable state.
#include <iostream>
#include <string>
#include "components/infrared.h"
#include "components/ir_transmit.h"
#include "config/settings.h"
#include "gateway/status.h"
#include "protocol/messages.h"

namespace {
config::Config settings;
status::Identity device;
status::Snapshot snapshot;
uint32_t heartbeatAt = 0;
int irCalls = 0, ledCalls = 0;

bool publish(const char *channel, const char *payload) {
  std::cout << channel << '\t' << payload << '\n';
  return true;
}
}  // namespace

namespace config {
const Config &settings() { return ::settings; }
void loadIrLibrary(void *, size_t) {}
bool saveIrLibrary(const void *, size_t) { return false; }
}  // namespace config

namespace status {
const Identity &identity() { return device; }
Snapshot read() {
  if (snapshot.controllerActive && !protocol::heartbeatFresh(millis(), heartbeatAt))
    snapshot.controllerActive = false;
  return snapshot;
}
void heartbeat(uint32_t now) {
  heartbeatAt = now;
  snapshot.controllerActive = true;
}
void room(uint32_t revision, const char *name) {
  snapshot.room = name;
  snapshot.revision = revision;
}
void result(const String &message) { snapshot.lastResult = message; }
void indicator(const String &color) {
  ++ledCalls;
  snapshot.indicator = color;
}
}  // namespace status

namespace infrared {
void beginTransmitter() {}
// Limit this stub to one synthetic parsed test vector. No waveforms or saved codes.
void sendSlot(const IrSlot &) { std::abort(); }
void sendRaw(const RawSignal &) { std::abort(); }
bool sendParsed(const ParsedSignal &s) {
  if (strcmp(s.protocol, "NEC") || s.bits != 32 || s.command != 0 || s.address != 0)
    return false;
  ++irCalls;
  return true;
}
}  // namespace infrared

int main() {
  static_assert(ARDUINOJSON_VERSION_MAJOR == 6 && ARDUINOJSON_VERSION_MINOR == 21 &&
                    ARDUINOJSON_VERSION_REVISION == 5, "ArduinoJson 6.21.5 required");
  if (!(std::cin >> device.gatewayId >> device.bootId >> settings.controller >> settings.token))
    return 1;
  settings.labPlain = true;
  infrared::begin();
  protocol::Messages messages(publish);
  std::string line;
  std::getline(std::cin, line);
  while (std::getline(std::cin, line)) {
    if (line == "hello" || line == "state") {
      messages.sendState(line == "hello");
    } else {
      const auto sep = line.find('\t');
      if (sep == std::string::npos || line.size() > protocol::kMaxPayload + 12)
        return 2;
      const auto channel = line.substr(0, sep);
      if (channel != "config" && channel != "controller" && channel != "cmd")
        return 3;
      auto payload = line.substr(sep + 1);
      messages.receive(channel.c_str(), reinterpret_cast<uint8_t *>(payload.data()), payload.size());
    }
    std::cout << ".\t" << ledCalls << '\t' << irCalls << '\n' << std::flush;
  }
  return 0;
}
