#pragma once

#include <stdint.h>

namespace touch {
struct Point {
  uint16_t x;
  uint16_t y;
};

void begin();
bool read(Point &point, uint16_t &rawX, uint16_t &rawY);

// Same XPT2046 calibration and portrait orientation for both applications.
inline uint16_t scale(uint16_t sample, int32_t lastPixel, bool invert) {
  int32_t value = (int32_t(sample) - 250) * lastPixel / (3800 - 250);
  if (invert)
    value = lastPixel - value;
  return value < 0 ? 0 : value > lastPixel ? lastPixel : value;
}

inline Point project(uint16_t rawX, uint16_t rawY) {
  return {scale(rawY, 239, false), scale(rawX, 319, true)};
}

inline bool valid(uint16_t x, uint16_t y) { return x >= 40 && x <= 4050 && y >= 40 && y <= 4050; }
}  // namespace touch
