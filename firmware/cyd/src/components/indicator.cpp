#include "indicator.h"

#include "board/pins.h"
#include "gateway/status.h"

namespace indicator {
bool set(const String &color) {
  if (color != "off" && color != "red" && color != "green" && color != "blue")
    return false;
  digitalWrite(Pins::ledRed, color == "red" ? LOW : HIGH);
  digitalWrite(Pins::ledGreen, color == "green" ? LOW : HIGH);
  digitalWrite(Pins::ledBlue, color == "blue" ? LOW : HIGH);
  status::indicator(color);
  return true;
}
}  // namespace indicator
