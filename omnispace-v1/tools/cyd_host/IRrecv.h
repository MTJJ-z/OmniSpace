#pragma once

#include <cstdint>

constexpr uint32_t kRawTick = 2;
struct decode_results {
  int decode_type;
  bool overflow;
  uint16_t bits, rawlen;
  uint16_t *rawbuf;
};

class IRrecv {
 public:
  IRrecv(int, int, int, bool) {}
  void enableIRIn() {}
  void disableIRIn() {}
  void resume() {}
  bool decode(decode_results *) { return false; }
};
