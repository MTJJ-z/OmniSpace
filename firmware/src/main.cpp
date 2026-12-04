#if defined(CYD_SELFTEST)
#include <Arduino.h>
#include <TFT_eSPI.h>
#include <SPI.h>
#include <SD.h>
#include <WiFi.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

namespace Pins {
constexpr uint8_t lcdBacklight = 21;
constexpr uint8_t touchClock = 25;
constexpr uint8_t touchMosi = 32;
constexpr uint8_t touchMiso = 39;
constexpr uint8_t touchCs = 33;
constexpr uint8_t touchIrq = 36;
constexpr uint8_t ledRed = 4;
constexpr uint8_t ledGreen = 16;
constexpr uint8_t ledBlue = 17;
constexpr uint8_t sdCs = 5;
constexpr uint8_t speakerDac = 26;
constexpr uint8_t boot = 0;
constexpr uint8_t batteryAdc = 34;
}

namespace Colors {
constexpr uint16_t bg = 0x0841;
constexpr uint16_t panel = 0x10A2;
constexpr uint16_t line = 0x2965;
constexpr uint16_t text = 0xEF7D;
constexpr uint16_t muted = 0x8C71;
constexpr uint16_t green = 0x47F2;
constexpr uint16_t cyan = 0x4E7F;
constexpr uint16_t amber = 0xFDA0;
constexpr uint16_t red = 0xF986;
}

TFT_eSPI tft;
SPIClass sdSpi(VSPI);
BLEScan *bleScan = nullptr;

enum class Page : uint8_t { Core, Connectivity };
Page page = Page::Core;
String lastResult = "READY - room edge node";
uint16_t rawTouchX = 0;
uint16_t rawTouchY = 0;
int16_t touchMinX = 250;
int16_t touchMaxX = 3800;
int16_t touchMinY = 250;
int16_t touchMaxY = 3800;
bool touchSwapAxes = true;
bool touchInvertX = false;
bool touchInvertY = true;
bool bootPressed = false;
bool touchLatched = false;
unsigned long lastTouchAt = 0;
unsigned long lastBootSampleAt = 0;
unsigned long lastStatusAt = 0;
int16_t lastTouchScreenX = -1;
int16_t lastTouchScreenY = -1;

struct TouchPoint {
  uint16_t x;
  uint16_t y;
};

void setResult(const String &message, uint16_t color = Colors::cyan) {
  lastResult = message;
  tft.fillRect(8, 284, 224, 27, Colors::bg);
  tft.setTextColor(color, Colors::bg);
  tft.setTextSize(1);
  tft.setCursor(12, 292);
  tft.print(lastResult.substring(0, 36));
}

void ledOff() {
  digitalWrite(Pins::ledRed, HIGH);
  digitalWrite(Pins::ledGreen, HIGH);
  digitalWrite(Pins::ledBlue, HIGH);
}

void paintHeader() {
  tft.fillRect(0, 0, 240, 41, Colors::bg);
  tft.setTextColor(Colors::text, Colors::bg);
  tft.setTextSize(2);
  tft.setCursor(10, 7);
  tft.print("OmniSpace");
  tft.setTextSize(1);
  tft.setTextColor(Colors::cyan, Colors::bg);
  tft.setCursor(11, 30);
  tft.print("ROOM EDGE NODE / CYD SELF TEST");
  tft.drawFastHLine(8, 40, 224, Colors::line);
  tft.fillRoundRect(8, 43, 108, 14, 3, page == Page::Core ? Colors::green : Colors::panel);
  tft.fillRoundRect(122, 43, 110, 14, 3, page == Page::Connectivity ? Colors::green : Colors::panel);
  tft.setTextColor(page == Page::Core ? Colors::bg : Colors::muted,
                   page == Page::Core ? Colors::green : Colors::panel);
  tft.setCursor(39, 46);
  tft.print("CORE");
  tft.setTextColor(page == Page::Connectivity ? Colors::bg : Colors::muted,
                   page == Page::Connectivity ? Colors::green : Colors::panel);
  tft.setCursor(145, 46);
  tft.print("RADIO / SD");
}

void drawButton(uint8_t index, const char *label, const char *detail, uint16_t accent) {
  const int16_t y = 62 + index * 41;
  tft.fillRoundRect(8, y, 224, 35, 4, Colors::panel);
  tft.drawRoundRect(8, y, 224, 35, 4, Colors::line);
  tft.fillRect(8, y + 4, 3, 27, accent);
  tft.setTextColor(Colors::text, Colors::panel);
  tft.setTextSize(1);
  tft.setCursor(17, y + 7);
  tft.print(label);
  tft.setTextColor(Colors::muted, Colors::panel);
  tft.setCursor(17, y + 20);
  tft.print(detail);
}

void drawFooter() {
  tft.drawFastHLine(8, 278, 224, Colors::line);
  tft.setTextSize(1);
  tft.setTextColor(Colors::muted, Colors::bg);
  tft.setCursor(10, 280);
  tft.print(page == Page::Core ? "CORE TESTS  1/2" : "RADIO / STORAGE  2/2");
  setResult(lastResult);
}

void drawPage() {
  tft.fillScreen(Colors::bg);
  paintHeader();
  if (page == Page::Core) {
    drawButton(0, "LCD COLOR BARS", "RGB primary / white / black", Colors::cyan);
    drawButton(1, "TOUCH PANEL", "tap rows - raw point appears below", Colors::green);
    drawButton(2, "RGB INDICATORS", "active-low R / G / B test", Colors::red);
    drawButton(3, "BACKLIGHT", "toggle and restore panel light", Colors::amber);
    drawButton(4, "BOOT + BATTERY ADC", "button state / raw ADC reading", Colors::cyan);
  } else {
    drawButton(0, "MICROSD SAFE PROBE", "mount, temp write/read/delete", Colors::green);
    drawButton(1, "AUDIO OUTPUT", "short low-volume DAC test", Colors::amber);
    drawButton(2, "WI-FI SCAN", "2.4 GHz access point discovery", Colors::cyan);
    drawButton(3, "BLE SCAN", "nearby BLE advertising count", Colors::green);
    drawButton(4, "NODE ROLE", "local UI + diagnostics; HA on Pi 4B", Colors::amber);
  }
  drawFooter();
}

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

bool readTouch(TouchPoint &point) {
  if (digitalRead(Pins::touchIrq) == HIGH) return false;
  const uint16_t x = touchRead12(0xD0);
  const uint16_t y = touchRead12(0x90);
  rawTouchX = x;
  rawTouchY = y;
  if (x < 40 || x > 4050 || y < 40 || y > 4050) return false;

  int16_t px = map(touchSwapAxes ? y : x,
                   touchSwapAxes ? touchMinY : touchMinX,
                   touchSwapAxes ? touchMaxY : touchMaxX, 0, tft.width() - 1);
  int16_t py = map(touchSwapAxes ? x : y,
                   touchSwapAxes ? touchMinX : touchMinY,
                   touchSwapAxes ? touchMaxX : touchMaxY, 0, tft.height() - 1);
  if (touchInvertX) px = tft.width() - 1 - px;
  if (touchInvertY) py = tft.height() - 1 - py;
  point.x = constrain(px, 0, tft.width() - 1);
  point.y = constrain(py, 0, tft.height() - 1);
  return true;
}

void runDisplayTest() {
  const uint16_t bars[] = {TFT_RED, TFT_GREEN, TFT_BLUE, TFT_WHITE, TFT_BLACK};
  const char *names[] = {"RED", "GREEN", "BLUE", "WHITE", "BLACK"};
  for (uint8_t i = 0; i < 5; ++i) {
    tft.fillScreen(bars[i]);
    tft.setTextColor(i == 4 ? TFT_WHITE : TFT_BLACK, bars[i]);
    tft.setTextSize(2);
    tft.setCursor(72, 146);
    tft.print(names[i]);
    delay(350);
  }
  drawPage();
  setResult("LCD color sequence complete", Colors::green);
}

void runRgbTest() {
  const uint8_t pins[] = {Pins::ledRed, Pins::ledGreen, Pins::ledBlue};
  const char *names[] = {"RED", "GREEN", "BLUE"};
  const uint16_t colors[] = {Colors::red, Colors::green, Colors::cyan};
  for (uint8_t i = 0; i < 3; ++i) {
    ledOff();
    digitalWrite(pins[i], LOW);
    setResult(String("RGB ") + names[i] + " ON", colors[i]);
    delay(450);
  }
  ledOff();
  setResult("RGB test complete", Colors::green);
}

void runBacklightTest() {
  for (uint8_t i = 0; i < 3; ++i) {
    digitalWrite(Pins::lcdBacklight, LOW);
    delay(250);
    digitalWrite(Pins::lcdBacklight, HIGH);
    delay(250);
  }
  setResult("Backlight toggled and restored", Colors::green);
}

void runBatteryTest() {
  const uint16_t raw = analogRead(Pins::batteryAdc);
  setResult(String("GPIO34 ADC raw: ") + raw, Colors::cyan);
}

void runBootTest() {
  setResult(bootPressed ? "BOOT button: PRESSED" : "BOOT button: released",
            bootPressed ? Colors::amber : Colors::green);
}

void runSdTest() {
  setResult("Mounting SD - no format", Colors::amber);
  sdSpi.begin(18, 19, 23, Pins::sdCs);
  if (!SD.begin(Pins::sdCs, sdSpi, 20000000)) {
    setResult("SD mount failed - check card", Colors::red);
    return;
  }
  char path[32];
  snprintf(path, sizeof(path), "/os_probe_%lu.tmp", millis());
  const char payload[] = "OmniSpace CYD SD probe";
  File file = SD.open(path, FILE_WRITE);
  if (!file) {
    SD.end();
    setResult("SD mounted; temporary write failed", Colors::red);
    return;
  }
  const size_t written = file.write(reinterpret_cast<const uint8_t *>(payload), sizeof(payload) - 1);
  file.close();
  bool verified = false;
  file = SD.open(path, FILE_READ);
  if (file && written == sizeof(payload) - 1) {
    char check[sizeof(payload)] = {};
    const size_t got = file.readBytes(check, sizeof(payload) - 1);
    verified = got == sizeof(payload) - 1 && memcmp(check, payload, sizeof(payload) - 1) == 0;
    file.close();
  }
  const bool removed = SD.remove(path);
  SD.end();
  setResult(verified && removed ? "SD read/write/delete OK" : "SD probe incomplete", 
            verified && removed ? Colors::green : Colors::red);
}

void runAudioTest() {
  for (uint8_t burst = 0; burst < 2; ++burst) {
    for (uint16_t i = 0; i < 180; ++i) {
      dacWrite(Pins::speakerDac, (i & 1) ? 185 : 70);
      delayMicroseconds(500);
    }
    dacWrite(Pins::speakerDac, 128);
    delay(90);
  }
  setResult("Audio DAC signal test complete", Colors::green);
}

void runWifiScan() {
  setResult("Scanning 2.4 GHz networks...", Colors::amber);
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  delay(80);
  const int count = WiFi.scanNetworks(false, true, false, 350);
  if (count < 0) {
    setResult("Wi-Fi scan failed", Colors::red);
  } else {
    setResult(String("Wi-Fi networks found: ") + count, Colors::green);
  }
  WiFi.scanDelete();
  WiFi.mode(WIFI_OFF);
}

void runBleScan() {
  setResult("BLE scan: 5 seconds...", Colors::amber);
  BLEDevice::init("OmniSpace-CYD-Test");
  bleScan = BLEDevice::getScan();
  bleScan->setActiveScan(true);
  bleScan->setInterval(100);
  bleScan->setWindow(80);
  BLEScanResults results = bleScan->start(5, false);
  const int count = results.getCount();
  bleScan->clearResults();
  BLEDevice::deinit(false);
  setResult(String("BLE advertisers found: ") + count, Colors::green);
}

void runTouchTest() {
  setResult(String("Touch raw X:") + rawTouchX + " Y:" + rawTouchY,
            rawTouchX || rawTouchY ? Colors::green : Colors::amber);
  if (rawTouchX && rawTouchY) {
    const int16_t px = map(touchSwapAxes ? rawTouchY : rawTouchX,
                           touchSwapAxes ? touchMinY : touchMinX,
                           touchSwapAxes ? touchMaxY : touchMaxX, 0, 239);
    const int16_t py = map(touchSwapAxes ? rawTouchX : rawTouchY,
                           touchSwapAxes ? touchMinX : touchMinY,
                           touchSwapAxes ? touchMaxX : touchMaxY, 0, 319);
    tft.fillCircle(constrain(touchInvertX ? 239 - px : px, 2, 237),
                   constrain(touchInvertY ? 319 - py : py, 48, 274), 3, Colors::amber);
  }
}

void runSelectedTest(uint8_t index) {
  if (page == Page::Core) {
    switch (index) {
      case 0: runDisplayTest(); break;
      case 1: runTouchTest(); break;
      case 2: runRgbTest(); break;
      case 3: runBacklightTest(); break;
      case 4: runBootTest(); runBatteryTest(); break;
    }
  } else {
    switch (index) {
      case 0: runSdTest(); break;
      case 1: runAudioTest(); break;
      case 2: runWifiScan(); break;
      case 3: runBleScan(); break;
      case 4: setResult("CYD=room node; Pi4B=Home Assistant", Colors::cyan); break;
    }
  }
}

void handleTouch() {
  if (digitalRead(Pins::touchIrq) == HIGH) {
    touchLatched = false;
    return;
  }
  if (touchLatched) return;

  TouchPoint point{};
  if (!readTouch(point)) return;
  touchLatched = true;
  const unsigned long now = millis();
  if (now - lastTouchAt < 300) return;
  lastTouchAt = now;
  lastTouchScreenX = point.x;
  lastTouchScreenY = point.y;

  if (point.y >= 43 && point.y < 58) {
    const Page selectedPage = point.x < 120 ? Page::Core : Page::Connectivity;
    if (selectedPage != page) {
      page = selectedPage;
      drawPage();
    }
    return;
  }
  const int16_t row = (point.y - 62) / 41;
  if (row >= 0 && row < 5) runSelectedTest(static_cast<uint8_t>(row));
}

void drawTouchTelemetry() {
  if (millis() - lastStatusAt < 500) return;
  lastStatusAt = millis();
  tft.fillRect(8, 263, 224, 13, Colors::bg);
  tft.setTextColor(Colors::muted, Colors::bg);
  tft.setTextSize(1);
  tft.setCursor(10, 265);
  tft.printf("TOUCH %u,%u   BOOT %s", rawTouchX, rawTouchY, bootPressed ? "DOWN" : "UP");
}

void setup() {
  pinMode(Pins::lcdBacklight, OUTPUT);
  digitalWrite(Pins::lcdBacklight, HIGH);
  pinMode(Pins::ledRed, OUTPUT);
  pinMode(Pins::ledGreen, OUTPUT);
  pinMode(Pins::ledBlue, OUTPUT);
  ledOff();
  pinMode(Pins::speakerDac, OUTPUT);
  dacWrite(Pins::speakerDac, 128);
  pinMode(Pins::boot, INPUT_PULLUP);
  pinMode(Pins::batteryAdc, INPUT);
  analogReadResolution(12);
  pinMode(Pins::touchClock, OUTPUT);
  pinMode(Pins::touchMosi, OUTPUT);
  pinMode(Pins::touchMiso, INPUT);
  pinMode(Pins::touchCs, OUTPUT);
  pinMode(Pins::touchIrq, INPUT);
  digitalWrite(Pins::touchCs, HIGH);
  digitalWrite(Pins::touchClock, HIGH);
  digitalWrite(Pins::touchMosi, HIGH);

  tft.init();
  tft.setRotation(0);
  tft.fillScreen(Colors::bg);
  page = Page::Core;
  drawPage();
}

void loop() {
  if (millis() - lastBootSampleAt >= 80) {
    lastBootSampleAt = millis();
    bootPressed = digitalRead(Pins::boot) == LOW;
  }
  handleTouch();
  drawTouchTelemetry();
  delay(8);
}
#endif
