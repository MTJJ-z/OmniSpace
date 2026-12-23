#include "touch.h"
#include "pins.h"

namespace touch {
namespace {
void touchClock(bool high) {
  digitalWrite(Pins::touchClock, high ? HIGH : LOW);
  delayMicroseconds(2);
}

void touchSendByte(uint8_t value) {
  for (int8_t bit = 7; bit >= 0; --bit) {
    digitalWrite(Pins::touchMosi, (value >> bit) & 0x01);
    touchClock(false);
    touchClock(true);
  }
}

uint16_t touchRead12(uint8_t command) {
  digitalWrite(Pins::touchCs, LOW);
  touchSendByte(command);
  uint16_t value = 0;
  for (uint8_t bit = 0; bit < 16; ++bit) {
    touchClock(false);
    touchClock(true);
    value = (value << 1) | digitalRead(Pins::touchMiso);
  }
  digitalWrite(Pins::touchCs, HIGH);
  return (value >> 3) & 0x0FFF;
}
}  // namespace

void begin() {
  pinMode(Pins::touchClock, OUTPUT);
  pinMode(Pins::touchMosi, OUTPUT);
  pinMode(Pins::touchMiso, INPUT);
  pinMode(Pins::touchCs, OUTPUT);
  pinMode(Pins::touchIrq, INPUT);
  digitalWrite(Pins::touchCs, HIGH);
  digitalWrite(Pins::touchClock, HIGH);
}

bool read(Point &point, uint16_t &rawX, uint16_t &rawY) {
  if (digitalRead(Pins::touchIrq) == HIGH)
    return false;
  rawX = touchRead12(0xD0);
  rawY = touchRead12(0x90);
  if (!valid(rawX, rawY))
    return false;
  point = project(rawX, rawY);
  return true;
}
}  // namespace touch
