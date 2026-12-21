#include "session.h"

#include <cstring>
#include <cstdio>
#include <utility>

namespace protocol {
namespace {
Reply ignore() { return {Event::Ignore, CommandResult::ok()}; }
Reply reject(const char *error) { return {Event::Reject, CommandResult::reject(error)}; }
}  // namespace

bool authenticated(JsonObjectConst o, const char *gateway, const char *boot, const char *controller,
                   const char *token) {
  return o["schema"] == SCHEMA && o["gateway_id"] == gateway && o["boot_id"] == boot &&
         o["controller_id"] == controller && o["binding_token"] == token;
}

Reply Session::handle(const char *channel, JsonObjectConst message, bool active, Execute execute) {
  if (strcmp(channel, "controller") == 0)
    return heartbeat(message);
  const bool isCommand = strcmp(channel, "cmd") == 0;
  if (!active || id_.empty() || id_ != (message["session_id"] | ""))
    return isCommand ? reject("CONTROLLER_OFFLINE") : ignore();
  if (strcmp(channel, "config") == 0)
    return configure(message);
  return isCommand ? command(message, execute) : ignore();
}

Reply Session::heartbeat(JsonObjectConst o) {
  if (!o["session_id"].is<const char *>() || !o["sequence"].is<uint32_t>())
    return ignore();
  const char *next = o["session_id"];
  const uint32_t seq = o["sequence"];
  if (strlen(next) < 8 || strlen(next) > 64)
    return ignore();
  if (id_ != next) {
    if (seq != 1)
      return ignore();
    // Room configuration survives a session change. Command history does not.
    id_ = next;
    commandSeq_ = controllerSeq_ = 0;
    for (auto &entry : receipts_)
      entry = {};
    nextReceipt_ = 0;
  }
  if (seq <= controllerSeq_)
    return ignore();
  controllerSeq_ = seq;
  return {Event::Heartbeat, CommandResult::ok()};
}

Reply Session::configure(JsonObjectConst o) {
  if (!o["config_revision"].is<uint32_t>() || !o["room"].is<const char *>())
    return ignore();
  const uint32_t next = o["config_revision"];
  const char *name = o["room"];
  const char *error = "";
  if (strlen(name) > 32 || next == 0)
    error = "INVALID_ARGUMENT";
  else if (next < revision_ || (next == revision_ && room_ != name))
    error = "CONFIG_MISMATCH";
  else if (next > revision_) {
    revision_ = next;
    room_ = name;
  }
  return {Event::Config, {error, "output_level_only"}};
}

Reply Session::command(JsonObjectConst o, Execute execute) {
  const char *id = o["command_id"] | "";
  if (!*id || strlen(id) > 64)
    return ignore();
  if (!o["command_seq"].is<uint32_t>())
    return reject("INVALID_ARGUMENT");
  const uint32_t seq = o["command_seq"];
  const char *action = o["action"] | "";
  const char *target = o["target"] | "";
  const uint32_t revision = o["config_revision"].as<uint32_t>();
  // Keep the wire protocol's existing duplicate key, including JSON field order.
  std::string canonical(action);
  canonical += "|";
  canonical += target;
  canonical += "|";
  serializeJson(o["parameters"], canonical);
  char suffix[12];
  snprintf(suffix, sizeof(suffix), "|%lu", static_cast<unsigned long>(revision));
  canonical += suffix;

  // A retransmission must never reach hardware, even after its sequence has aged.
  for (const auto &entry : receipts_) {
    if (entry.id != id)
      continue;
    if (entry.canonical != canonical)
      return reject("INVALID_ARGUMENT");
    return {Event::Replay, CommandResult::ok()};
  }
  if (seq <= commandSeq_)
    return reject("STALE_COMMAND");
  if (!o["config_revision"].is<uint32_t>() || revision != revision_)
    return reject("CONFIG_MISMATCH");

  const auto outcome = execute(target, action, o["parameters"]);
  if (*outcome.error)
    return {Event::Reject, outcome};
  commandSeq_ = seq;
  receipts_[nextReceipt_] = {id, std::move(canonical)};
  nextReceipt_ = (nextReceipt_ + 1) % kReceiptCount;
  return {Event::Execute, outcome};
}
}  // namespace protocol
