#pragma once
#include <Arduino.h>

namespace portal {
struct Snapshot {
  bool active, apMode;
  String apName, apPassword;
};

void begin(bool keepStation);
void recover();
void stationConnected();
void tick();
Snapshot read();
}  // namespace portal
