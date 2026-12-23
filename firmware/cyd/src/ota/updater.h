#pragma once
#include <Arduino.h>
class WebServer;

namespace ota {
void begin();
bool hasPassword();
bool savePassword(const String &value);
void clearPassword();
void registerRoutes(WebServer &setupServer);
}  // namespace ota
