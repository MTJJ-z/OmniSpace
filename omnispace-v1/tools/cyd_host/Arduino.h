#pragma once

#include <chrono>
#include <cstdint>
#include <string>

#include <cstring>
#include <utility>

class String : public std::string {
 public:
  using std::string::string;
  String(std::string s) : std::string(std::move(s)) {}
  explicit String(int n) : std::string(std::to_string(n)) {}
  size_t write(uint8_t c) {
    push_back(static_cast<char>(c));
    return 1;
  }
  size_t write(const uint8_t *p, size_t n) {
    append(reinterpret_cast<const char *>(p), n);
    return n;
  }
};

constexpr int TFT_BL = 0, LOW = 0, HIGH = 1, OUTPUT = 1;
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline void dacWrite(int, int) {}

// For hosts predating the BSD-style function in glibc.
#if !defined(__GLIBC__) || !__GLIBC_PREREQ(2, 38)
inline size_t simulatedStrlcpy(char *out, const char *p, size_t size) {
  const size_t len = strlen(p);
  if (size) {
    const size_t count = len >= size ? size - 1 : len;
    memcpy(out, p, count);
    out[count] = '\0';
  }
  return len;
}
#define strlcpy simulatedStrlcpy
#endif
inline uint32_t millis() {
  using namespace std::chrono;
  static const auto start = steady_clock::now();
  return static_cast<uint32_t>(duration_cast<milliseconds>(steady_clock::now() - start).count());
}
