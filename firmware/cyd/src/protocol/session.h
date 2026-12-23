#pragma once

#include <ArduinoJson.h>
#include <string>
#include <stdint.h>

namespace protocol {
constexpr char SCHEMA[] = "qyzl.cyd.prototype/1";
constexpr size_t kMaxPayload = 4096;

inline bool heartbeatFresh(uint32_t now, uint32_t last) { return uint32_t(now - last) < 30000; }

bool authenticated(JsonObjectConst message, const char *gateway, const char *boot,
                   const char *controller, const char *token);

struct CommandResult {
  const char *error;
  const char *confidence;
  static CommandResult ok() { return {"", "output_level_only"}; }
  static CommandResult transmitted() { return {"", "transmitted_only"}; }
  static CommandResult reject(const char *error) { return {error, "output_level_only"}; }
};

using Execute = CommandResult (*)(const char *target, const char *action,
                                  JsonVariantConst parameters);

enum class Event { Ignore, Heartbeat, Config, Reject, Replay, Execute };
struct Reply {
  Event event;
  CommandResult result;
};

// Owned by the network task. The callback runs only for new, eligible commands.
class Session {
 public:
  Reply handle(const char *channel, JsonObjectConst message, bool active, Execute execute);
  const char *id() const { return id_.c_str(); }
  const char *room() const { return room_.c_str(); }
  uint32_t revision() const { return revision_; }

 private:
  Reply heartbeat(JsonObjectConst message);
  Reply configure(JsonObjectConst message);
  Reply command(JsonObjectConst message, Execute execute);

  struct Receipt {
    std::string id;
    std::string canonical;
  };
  static constexpr size_t kReceiptCount = 32;
  Receipt receipts_[kReceiptCount];
  size_t nextReceipt_ = 0;
  std::string id_;
  std::string room_ = "Unassigned";
  uint32_t controllerSeq_ = 0;
  uint32_t commandSeq_ = 0;
  uint32_t revision_ = 0;
};
}  // namespace protocol
