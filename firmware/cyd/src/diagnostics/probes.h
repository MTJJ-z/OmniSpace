#pragma once

#include <Arduino.h>

namespace diagnostics {
struct ProbeResult {
  String text;
  bool ok;
};

ProbeResult probeSd();
void playTone();
ProbeResult scanWifi();
ProbeResult scanBle();
}  // namespace diagnostics
