#pragma once

#include <Arduino.h>

namespace Pins {
constexpr uint8_t lcdBacklight = TFT_BL;
constexpr uint8_t touchClock = 25;
constexpr uint8_t touchMosi = 32;
constexpr uint8_t touchMiso = 39;
constexpr uint8_t touchCs = 33;
constexpr uint8_t touchIrq = 36;
constexpr uint8_t ledRed = 4;
constexpr uint8_t ledGreen = 16;
constexpr uint8_t ledBlue = 17;
constexpr uint8_t sdCs = 5;
constexpr uint8_t sdClock = 18;
constexpr uint8_t sdMiso = 19;
constexpr uint8_t sdMosi = 23;
constexpr uint8_t speakerDac = 26;
constexpr uint8_t boot = 0;
constexpr uint8_t batteryAdc = 34;
constexpr uint8_t irSend = 22;
constexpr uint8_t irReceive = 27;
}  // namespace Pins

namespace board {
inline void ledOff() {
  digitalWrite(Pins::ledRed, HIGH);
  digitalWrite(Pins::ledGreen, HIGH);
  digitalWrite(Pins::ledBlue, HIGH);
}

inline void beginOutputs() {
  pinMode(Pins::lcdBacklight, OUTPUT);
  digitalWrite(Pins::lcdBacklight, HIGH);
  pinMode(Pins::ledRed, OUTPUT);
  pinMode(Pins::ledGreen, OUTPUT);
  pinMode(Pins::ledBlue, OUTPUT);
  ledOff();
  pinMode(Pins::speakerDac, OUTPUT);
  dacWrite(Pins::speakerDac, 128);
}
}  // namespace board
