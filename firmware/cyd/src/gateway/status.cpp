#include "status.h"

#include <esp_system.h>
#include <mutex>
#include "protocol/session.h"

namespace status {
namespace {
Identity device;
Snapshot current;
std::mutex stateLock;
bool haveHeartbeat = false;
uint32_t heartbeatAt = 0;
}  // namespace

void begin() {
  uint64_t mac = ESP.getEfuseMac();
  char id[32], boot[20];
  snprintf(id, sizeof(id), "cyd_%04x%08x", unsigned((mac >> 32) & 0xffff), unsigned(mac));
  device.gatewayId = id;
  snprintf(boot, sizeof(boot), "%08lx%08lx", (unsigned long)esp_random(),
           (unsigned long)esp_random());
  device.bootId = boot;
}

const Identity &identity() { return device; }

Snapshot read() {
  std::lock_guard<std::mutex> guard(stateLock);
  Snapshot snapshot = current;
  snapshot.controllerActive =
      snapshot.brokerConnected && haveHeartbeat && protocol::heartbeatFresh(millis(), heartbeatAt);
  return snapshot;
}

void result(const String &message) {
  std::lock_guard<std::mutex> guard(stateLock);
  current.lastResult = message;
}

void indicator(const String &color) {
  std::lock_guard<std::mutex> guard(stateLock);
  current.indicator = color;
}

void configured() {
  std::lock_guard<std::mutex> guard(stateLock);
  current.configured = true;
}

void wifi(bool connected, const String &address) {
  std::lock_guard<std::mutex> guard(stateLock);
  current.wifiConnected = connected;
  current.wifiAddress = address;
  if (!connected) {
    current.brokerConnected = false;
    haveHeartbeat = false;
  }
}

void broker(bool connected) {
  std::lock_guard<std::mutex> guard(stateLock);
  current.brokerConnected = connected;
  if (!connected)
    haveHeartbeat = false;
}

void heartbeat(uint32_t now) {
  std::lock_guard<std::mutex> guard(stateLock);
  heartbeatAt = now;
  haveHeartbeat = true;
}

void room(uint32_t revision, const char *name) {
  std::lock_guard<std::mutex> guard(stateLock);
  current.revision = revision;
  current.room = name;
}
}  // namespace status
