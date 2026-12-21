#include "gateway.h"

#include <Arduino.h>
#include <esp_system.h>
#include "board/pins.h"
#include "components/infrared.h"
#include "config/settings.h"
#include "gateway/status.h"
#include "network/connection.h"
#include "ota/updater.h"
#include "provisioning/portal.h"
#include "provisioning/serial.h"
#include "ui/display.h"

namespace gateway {
void begin() {
  provisioning::beginSerial();
  delay(50);
  Serial.printf("Reset reason=%d\n", int(esp_reset_reason()));
  board::beginOutputs();
  pinMode(Pins::irSend, OUTPUT);
  ui::begin();

  status::begin();
  config::begin();
  infrared::begin();
  ota::begin();
  network::begin();
  Serial.printf("OmniSpace CYD prototype %s. Send help; input is not echoed.\n", status::VERSION);
  ui::tick();
  network::startTask();
}

void tick() {
  provisioning::serialTick();
  portal::tick();
  ui::tick();
  delay(2);
}
}  // namespace gateway
