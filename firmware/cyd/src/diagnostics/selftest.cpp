#include "selftest.h"

#include <Arduino.h>
#include <TFT_eSPI.h>

#include "board/pins.h"
#include "board/touch.h"
#include "probes.h"

namespace diagnostics {
namespace {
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
}  // namespace Colors

TFT_eSPI tft;

enum class Page : uint8_t { Core, Connectivity };
Page page = Page::Core;
String lastResult = "READY - room edge node";
uint16_t rawTouchX = 0;
uint16_t rawTouchY = 0;
bool bootPressed = false;
bool touchLatched = false;
unsigned long lastTouchAt = 0;
unsigned long lastBootSampleAt = 0;
unsigned long lastStatusAt = 0;

void setResult(const String &message, uint16_t color = Colors::cyan) {
  lastResult = message;
  tft.fillRect(8, 284, 224, 27, Colors::bg);
  tft.setTextColor(color, Colors::bg);
  tft.setTextSize(1);
  tft.setCursor(12, 292);
  tft.print(lastResult.substring(0, 36));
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
  tft.fillRoundRect(122, 43, 110, 14, 3,
                    page == Page::Connectivity ? Colors::green : Colors::panel);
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
    board::ledOff();
    digitalWrite(pins[i], LOW);
    setResult(String("RGB ") + names[i] + " ON", colors[i]);
    delay(450);
  }
  board::ledOff();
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

void showReport(const ProbeResult &report) {
  setResult(report.text, report.ok ? Colors::green : Colors::red);
}

void runTouchTest() {
  setResult(String("Touch raw X:") + rawTouchX + " Y:" + rawTouchY,
            rawTouchX || rawTouchY ? Colors::green : Colors::amber);
  if (rawTouchX && rawTouchY) {
    const auto point = touch::project(rawTouchX, rawTouchY);
    tft.fillCircle(constrain(point.x, 2, 237), constrain(point.y, 48, 274), 3, Colors::amber);
  }
}

void runSelectedTest(uint8_t index) {
  if (page == Page::Core) {
    switch (index) {
      case 0:
        runDisplayTest();
        break;
      case 1:
        runTouchTest();
        break;
      case 2:
        runRgbTest();
        break;
      case 3:
        runBacklightTest();
        break;
      case 4:
        runBootTest();
        runBatteryTest();
        break;
    }
  } else {
    switch (index) {
      case 0:
        setResult("Mounting SD - no format", Colors::amber);
        showReport(probeSd());
        break;
      case 1:
        playTone();
        setResult("Audio DAC signal test complete", Colors::green);
        break;
      case 2:
        setResult("Scanning 2.4 GHz networks...", Colors::amber);
        showReport(scanWifi());
        break;
      case 3:
        setResult("BLE scan: 5 seconds...", Colors::amber);
        showReport(scanBle());
        break;
      case 4:
        setResult("CYD=room node; Pi4B=Home Assistant", Colors::cyan);
        break;
    }
  }
}

void handleTouch() {
  if (digitalRead(Pins::touchIrq) == HIGH) {
    touchLatched = false;
    return;
  }
  if (touchLatched)
    return;

  touch::Point point{};
  if (!touch::read(point, rawTouchX, rawTouchY))
    return;
  touchLatched = true;
  const unsigned long now = millis();
  if (now - lastTouchAt < 300)
    return;
  lastTouchAt = now;

  if (point.y >= 43 && point.y < 58) {
    const Page selectedPage = point.x < 120 ? Page::Core : Page::Connectivity;
    if (selectedPage != page) {
      page = selectedPage;
      drawPage();
    }
    return;
  }
  const int16_t row = (point.y - 62) / 41;
  if (row >= 0 && row < 5)
    runSelectedTest(static_cast<uint8_t>(row));
}

void drawTouchTelemetry() {
  if (millis() - lastStatusAt < 500)
    return;
  lastStatusAt = millis();
  tft.fillRect(8, 263, 224, 13, Colors::bg);
  tft.setTextColor(Colors::muted, Colors::bg);
  tft.setTextSize(1);
  tft.setCursor(10, 265);
  tft.printf("TOUCH %u,%u   BOOT %s", rawTouchX, rawTouchY, bootPressed ? "DOWN" : "UP");
}
}  // namespace

void begin() {
  board::beginOutputs();
  pinMode(Pins::boot, INPUT_PULLUP);
  pinMode(Pins::batteryAdc, INPUT);
  analogReadResolution(12);
  touch::begin();
  digitalWrite(Pins::touchMosi, HIGH);

  tft.init();
  tft.setRotation(0);
  tft.fillScreen(Colors::bg);
  page = Page::Core;
  drawPage();
}

void tick() {
  if (millis() - lastBootSampleAt >= 80) {
    lastBootSampleAt = millis();
    bootPressed = digitalRead(Pins::boot) == LOW;
  }
  handleTouch();
  drawTouchTelemetry();
  delay(8);
}
}  // namespace diagnostics
