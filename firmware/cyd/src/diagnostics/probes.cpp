#include "probes.h"

#include <SPI.h>
#include <SD.h>
#include <WiFi.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

#include "board/pins.h"

namespace diagnostics {
namespace {
SPIClass sdSpi(VSPI);
}  // namespace

ProbeResult probeSd() {
  sdSpi.begin(Pins::sdClock, Pins::sdMiso, Pins::sdMosi, Pins::sdCs);
  if (!SD.begin(Pins::sdCs, sdSpi, 20000000)) {
    return {"SD mount failed - check card", false};
  }
  char path[32];
  snprintf(path, sizeof(path), "/os_probe_%lu.tmp", millis());
  const char payload[] = "OmniSpace CYD SD probe";
  File file = SD.open(path, FILE_WRITE);
  if (!file) {
    SD.end();
    return {"SD mounted; temporary write failed", false};
  }
  const size_t written =
      file.write(reinterpret_cast<const uint8_t *>(payload), sizeof(payload) - 1);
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
  if (verified && removed)
    return {"SD read/write/delete OK", true};
  return {"SD probe incomplete", false};
}

void playTone() {
  for (uint8_t burst = 0; burst < 2; ++burst) {
    for (uint16_t i = 0; i < 180; ++i) {
      dacWrite(Pins::speakerDac, (i & 1) ? 185 : 70);
      delayMicroseconds(500);
    }
    dacWrite(Pins::speakerDac, 128);
    delay(90);
  }
}

ProbeResult scanWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  delay(80);
  const int count = WiFi.scanNetworks(false, true, false, 350);
  WiFi.scanDelete();
  WiFi.mode(WIFI_OFF);
  if (count < 0)
    return {"Wi-Fi scan failed", false};
  return {String("Wi-Fi networks found: ") + count, true};
}

ProbeResult scanBle() {
  BLEDevice::init("OmniSpace-CYD-Test");
  BLEScan *bleScan = BLEDevice::getScan();
  bleScan->setActiveScan(true);
  bleScan->setInterval(100);
  bleScan->setWindow(80);
  BLEScanResults results = bleScan->start(5, false);
  const int count = results.getCount();
  bleScan->clearResults();
  BLEDevice::deinit(false);
  return {String("BLE advertisers found: ") + count, true};
}
}  // namespace diagnostics
