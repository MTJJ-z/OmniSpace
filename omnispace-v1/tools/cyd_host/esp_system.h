#pragma once

struct SimulatedESP {
  int getFreeHeap() const { return 150000; }
  int getMinFreeHeap() const { return 120000; }
};
inline SimulatedESP ESP;
inline int esp_reset_reason() { return 1; }
