#pragma once

#include <ArduinoJson.h>
#include <cstddef>
#include <cstring>
#include <stdint.h>

namespace infrared {
constexpr uint16_t IR_MAX_RAW = 500;
constexpr uint16_t IR_MIN_RAW = 2;
constexpr uint8_t IR_MIN_KHZ = 30, IR_MAX_KHZ = 60, IR_ASSUMED_KHZ = 38;
constexpr uint8_t IR_MIN_DUTY = 20, IR_MAX_DUTY = 50;
constexpr uint8_t IR_SLOT_COUNT = 8;
constexpr uint32_t IR_CAPTURE_TIMEOUT_MS = 30000;

// Persisted directly as the NVS ir_slots byte array. Keep field order, widths
// and padding compatible with the 0.3.2 firmware.
struct IrSlot {
  bool occupied = false;
  char name[32]{};
  char protocol[24]{};
  uint16_t bits = 0, count = 0;
  uint32_t raw[IR_MAX_RAW]{};
};
static_assert(sizeof(IrSlot) == 2064 && offsetof(IrSlot, name) == 1 &&
                  offsetof(IrSlot, protocol) == 33 && offsetof(IrSlot, bits) == 58 &&
                  offsetof(IrSlot, count) == 60 && offsetof(IrSlot, raw) == 64,
              "NVS slot layout changed");

// The UI and the wire protocol count slots from 1. Only advertised labels are valid.
inline int slotIndex(const char *label) {
  static_assert(IR_SLOT_COUNT <= 9, "Update slot labels for multiple digits");
  if (!label || label[0] < '1' || label[0] >= '1' + IR_SLOT_COUNT || label[1])
    return -1;
  return label[0] - '1';
}

inline bool validCaptureDuration(uint32_t duration) { return duration >= 100 && duration <= 30000; }

struct RawSignal {
  uint32_t frequency, duty;
  uint32_t timings[IR_MAX_RAW];
  uint16_t count;
};

struct ParsedSignal {
  const char *protocol;
  uint32_t address, command, bits;
};

inline const char *parseProtocol(JsonObjectConst params, ParsedSignal &out) {
  if (!params || !params["protocol"].is<const char *>() || !params["address"].is<uint32_t>() ||
      !params["command"].is<uint32_t>() || !params["bits"].is<uint32_t>())
    return "INVALID_ARGUMENT";
  if (params.containsKey("vendor_data"))
    return params.size() == 5 && params["vendor_data"].is<uint32_t>() ? "UNSUPPORTED_VENDOR_DATA"
                                                                      : "INVALID_ARGUMENT";
  if (params.size() != 4)
    return "INVALID_ARGUMENT";
  out = {params["protocol"].as<const char *>(), params["address"].as<uint32_t>(),
         params["command"].as<uint32_t>(), params["bits"].as<uint32_t>()};
  return nullptr;
}

inline bool parseRaw(JsonObjectConst params, RawSignal &out) {
  if (!params || params.size() != 3 || !params["frequency_khz"].is<uint32_t>() ||
      !params["duty_cycle"].is<uint32_t>())
    return false;
  const auto raw = params["raw"].as<JsonArrayConst>();
  out.frequency = params["frequency_khz"].as<uint32_t>();
  out.duty = params["duty_cycle"].as<uint32_t>();
  if (raw.size() < IR_MIN_RAW || raw.size() > IR_MAX_RAW || out.frequency < IR_MIN_KHZ ||
      out.frequency > IR_MAX_KHZ || out.duty < IR_MIN_DUTY || out.duty > IR_MAX_DUTY)
    return false;
  out.count = 0;
  for (JsonVariantConst item : raw) {
    const uint32_t duration = item.as<uint32_t>();
    if (!item.is<uint32_t>() || duration < 100 || duration > ((out.count & 1) ? 1000000u : 65535u))
      return false;
    out.timings[out.count++] = duration;
  }
  return true;
}
}  // namespace infrared
