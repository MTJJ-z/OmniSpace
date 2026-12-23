#pragma once

struct SimulatedWiFi {
  int RSSI() const { return -52; }
};
inline SimulatedWiFi WiFi;
