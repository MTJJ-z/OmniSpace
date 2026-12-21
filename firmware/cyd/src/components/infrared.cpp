#include "infrared.h"

#include <Arduino.h>
#include <IRrecv.h>
#include <IRutils.h>
#include "board/pins.h"
#include "config/settings.h"
#include "gateway/status.h"
#include "ir_model.h"
#include "ir_transmit.h"

namespace infrared {
using protocol::CommandResult;
namespace {
Model model;
IRrecv irrecv(Pins::irReceive, 1024, 50, true);
decode_results irResults;
uint32_t irCaptureDeadline = 0;

void startCapture() {
  // disableIRIn() releases the ESP32 timer.  Calling resume() before
  // enableIRIn() would dereference that released timer and panic on the
  // first learning attempt after boot.
  irCaptureDeadline = millis() + IR_CAPTURE_TIMEOUT_MS;
  if (model.irCaptureActive)
    return;
  model.irCaptureActive = true;
  irrecv.enableIRIn();
  status::result("IR capture active");
}

void storeCapture(uint16_t count) {
  auto &slot = model.selected();
  slot.occupied = true;
  if (!slot.name[0])
    strlcpy(slot.name, irSlotName(model.selectedIrSlot).c_str(), sizeof(slot.name));
  model.lastIrProtocol = typeToString(irResults.decode_type).c_str();
  strlcpy(slot.protocol, model.lastIrProtocol.c_str(), sizeof(slot.protocol));
  slot.bits = irResults.bits;
  slot.count = count;
  for (uint16_t i = 0; i < count; i++)
    slot.raw[i] = uint32_t(irResults.rawbuf[i + 1]) * kRawTick;
  ++model.irCaptureSequence;
  model.haveIrCapture = true;
  const bool saved = config::saveIrLibrary(model.irSlots, sizeof(model.irSlots));
  status::result(saved ? "IR code saved to slot " + String(model.selectedIrSlot + 1)
                       : "IR code captured; library save failed");
}
}  // namespace

void begin() {
  beginTransmitter();
  irrecv.enableIRIn();
  irrecv.disableIRIn();
  config::loadIrLibrary(model.irSlots, sizeof(model.irSlots));
  for (auto &slot : model.irSlots) {
    if (slot.count < IR_MIN_RAW || slot.count > IR_MAX_RAW)
      slot.occupied = false;
    slot.name[sizeof(slot.name) - 1] = '\0';
    slot.protocol[sizeof(slot.protocol) - 1] = '\0';
  }
}

void stopCapture() {
  if (!model.irCaptureActive)
    return;
  model.irCaptureActive = false;
  irrecv.disableIRIn();
  status::result("IR capture stopped");
}

void tick(void (*publishState)(bool)) {
  if (!model.irCaptureActive)
    return;
  if (int32_t(millis() - irCaptureDeadline) >= 0) {
    stopCapture();
    publishState(false);
    return;
  }
  if (!irrecv.decode(&irResults))
    return;
  // The first decoder entry is the leading gap. Validate the whole capture
  // before replacing the selected slot, including its previous waveform.
  if (irResults.overflow || irResults.rawlen > IR_MAX_RAW + 1) {
    status::result("IR capture too long; signal not saved");
  } else if (irResults.rawlen >= IR_MIN_RAW + 1) {
    const uint16_t count = irResults.rawlen - 1;
    for (uint16_t i = 0; i < count; i++) {
      if (!validCaptureDuration(uint32_t(irResults.rawbuf[i + 1]) * kRawTick)) {
        status::result("IR timing outside supported range; signal not saved");
        irrecv.resume();
        return;
      }
    }
    storeCapture(count);
    publishState(true);
  }
  irrecv.resume();
}

void appendTelemetry(JsonDocument &document, bool hello) { model.appendTelemetry(document, hello); }

CommandResult execute(const char *target, const char *action, JsonVariantConst parameters) {
  const auto params = parameters.as<JsonObjectConst>();
  if (!strcmp(target, "ir.capture") && !strcmp(action, "ir.capture.set") && params &&
      params.size() == 1 && params["enabled"].is<bool>()) {
    if (params["enabled"].as<bool>())
      startCapture();
    else
      stopCapture();
    return CommandResult::ok();
  }
  if (!strcmp(target, "ir.library") && !strcmp(action, "ir.slot.select") && params &&
      params.size() == 1 && params["slot"].is<const char *>()) {
    const int slot = slotIndex(params["slot"]);
    if (slot < 0)
      return CommandResult::reject("INVALID_ARGUMENT");
    model.selectedIrSlot = slot;
    model.haveIrCapture = model.selected().occupied;
    if (model.haveIrCapture)
      model.lastIrProtocol = model.selected().protocol;
    return CommandResult::ok();
  }
  if (!strncmp(target, "ir.slot.", 8) && !strcmp(action, "ir.slot.send") && params &&
      params.size() == 0) {
    const int slot = slotIndex(target + 8);
    if (slot < 0 || !model.irSlots[slot].occupied)
      return CommandResult::reject("NO_SAVED_CODE");
    stopCapture();
    sendSlot(model.irSlots[slot]);
    status::result("IR slot transmitted; device state unknown");
    return CommandResult::transmitted();
  }
  if (!strcmp(target, "ir.signal")) {
    if (!strcmp(action, "ir.send_raw")) {
      RawSignal signal;
      if (!parseRaw(params, signal))
        return CommandResult::reject("INVALID_ARGUMENT");
      stopCapture();
      sendRaw(signal);
      status::result("IR waveform transmitted; device state unknown");
      return CommandResult::transmitted();
    }
    if (!strcmp(action, "ir.send_parsed")) {
      ParsedSignal signal;
      if (const char *error = parseProtocol(params, signal))
        return CommandResult::reject(error);
      stopCapture();
      if (!sendParsed(signal))
        return CommandResult::reject("UNSUPPORTED_PROTOCOL_OR_FIELDS");
      status::result("IR protocol command transmitted; device state unknown");
      return CommandResult::transmitted();
    }
  }
  return CommandResult::reject("UNSUPPORTED_CAPABILITY");
}
}  // namespace infrared
