#pragma once

#include <Arduino.h>

namespace status {
constexpr char VERSION[] = "0.3.2";

struct Identity {
  String gatewayId, bootId;
};
void begin();
const Identity &identity();

// Only value copies cross the network/UI task boundary.
struct Snapshot {
  String room = "Unassigned";
  String indicator = "off";
  String lastResult = "Not configured";
  String wifiAddress = "Offline";
  uint32_t revision = 0;
  bool configured = false;
  bool wifiConnected = false;
  bool brokerConnected = false;
  bool controllerActive = false;
};

Snapshot read();
void result(const String &message);
void indicator(const String &color);
void configured();
void wifi(bool connected, const String &address);
void broker(bool connected);
void heartbeat(uint32_t now);
void room(uint32_t revision, const char *name);
}  // namespace status
