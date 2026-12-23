#pragma once

#include <string>
#include "ir_values.h"

namespace infrared {
struct Model {
  IrSlot irSlots[IR_SLOT_COUNT]{};
  uint8_t selectedIrSlot = 0;
  uint32_t irCaptureSequence = 0;
  bool irCaptureActive = false;
  bool haveIrCapture = false;
  std::string lastIrProtocol = "UNKNOWN";

  IrSlot &selected() { return irSlots[selectedIrSlot]; }
  void appendTelemetry(JsonDocument &d, bool hello) const;
};

std::string irSlotName(uint8_t slot);
}  // namespace infrared
