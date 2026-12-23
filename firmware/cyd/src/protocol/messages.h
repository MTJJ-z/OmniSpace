#pragma once

#include <Arduino.h>
#include "session.h"

namespace protocol {
// The network task owns this object and its synchronous publish callback.
class Messages {
 public:
  using Publish = bool (*)(const char *suffix, const char *payload);
  explicit Messages(Publish publish) : publish_(publish) {}
  void receive(const char *channel, uint8_t *payload, unsigned int length);
  void sendState(bool hello = false);

 private:
  void envelope(JsonDocument &document);
  bool send(const char *suffix, JsonDocument &document);
  void ack(const char *id, const Reply &reply);

  Session session_;
  uint32_t messageSeq_ = 0;
  Publish publish_;
};
}  // namespace protocol
