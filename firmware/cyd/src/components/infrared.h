#pragma once

#include <ArduinoJson.h>
#include "protocol/session.h"

namespace infrared {
void begin();
void tick(void (*publishState)(bool hello));
void appendTelemetry(JsonDocument &document, bool hello);
protocol::CommandResult execute(const char *target, const char *action,
                                JsonVariantConst parameters);
}  // namespace infrared
