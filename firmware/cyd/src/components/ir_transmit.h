#pragma once

#include "ir_values.h"

namespace infrared {
void beginTransmitter();
void sendSlot(const IrSlot &slot);
void sendRaw(const RawSignal &signal);
bool sendParsed(const ParsedSignal &signal);
}  // namespace infrared
