#include "protocol/session.h"

#include <cassert>
#include <cstring>

namespace {
using namespace protocol;

int calls = 0;
CommandResult execute(const char *target, const char *action, JsonVariantConst params) {
  ++calls;
  assert(!strcmp(target, "ir.slot.1"));
  assert(!strcmp(action, "ir.slot.send"));
  if (params.size() != 0)
    return CommandResult::reject("INVALID_ARGUMENT");
  return CommandResult::transmitted();
}

void checkIdentity() {
  StaticJsonDocument<1024> doc;
  auto o = doc.to<JsonObject>();
  o["schema"] = "qyzl.cyd.prototype/1";
  o["gateway_id"] = "gw";
  o["boot_id"] = "boot";
  o["controller_id"] = "controller";
  o["binding_token"] = "token";
  const auto accepted = [&]() { return authenticated(o, "gw", "boot", "controller", "token"); };
  assert(accepted());
  for (const char *field : {"schema", "gateway_id", "boot_id", "controller_id", "binding_token"}) {
    const char *original = o[field];
    o[field] = "different";
    assert(!accepted());
    o[field] = nullptr;
    assert(!accepted());
    o[field] = original;
  }
  assert(accepted());
}

struct Scenario {
  Session session;
  StaticJsonDocument<4096> doc;
  JsonObject o = doc.to<JsonObject>();

  void expect(const char *channel, Event event, const char *error = "", bool active = true) {
    auto reply = session.handle(channel, o, active, execute);
    assert(reply.event == event);
    assert(!strcmp(reply.result.error, error));
    if (event == Event::Execute)
      assert(!strcmp(reply.result.confidence, "transmitted_only"));
  }

  void run();
};

void Scenario::run() {
  // First heartbeat must start a new session at 1. Replays cannot renew it.
  o["session_id"] = "short";
  o["sequence"] = 1;
  expect("controller", Event::Ignore);
  o["session_id"] = "session-A";
  o["sequence"] = 2;
  expect("controller", Event::Ignore);
  expect("cmd", Event::Reject, "CONTROLLER_OFFLINE");
  o["sequence"] = 1;
  expect("controller", Event::Heartbeat, "", false);
  expect("controller", Event::Ignore);
  o["sequence"] = 2;
  expect("controller", Event::Heartbeat);
  o["sequence"] = 1;
  expect("controller", Event::Ignore);
  o["sequence"] = -1;
  expect("controller", Event::Ignore);

  o["config_revision"] = 0;
  o["room"] = "Bedroom";
  expect("config", Event::Config, "INVALID_ARGUMENT");
  o["config_revision"] = 2;
  expect("config", Event::Ignore, "", false);
  assert(session.revision() == 0);
  expect("config", Event::Config);
  expect("config", Event::Config);
  o["room"] = "Kitchen";
  expect("config", Event::Config, "CONFIG_MISMATCH");
  o["config_revision"] = 1;
  expect("config", Event::Config, "CONFIG_MISMATCH");
  o["config_revision"] = 3;
  o["room"] = std::string(33, 'a');
  expect("config", Event::Config, "INVALID_ARGUMENT");
  assert(session.revision() == 2 && !strcmp(session.room(), "Bedroom"));

  o["command_id"] = "one";
  o["target"] = "ir.slot.1";
  o["action"] = "ir.slot.send";
  auto params = o.createNestedObject("parameters");
  expect("cmd", Event::Reject, "CONTROLLER_OFFLINE", false);
  o["session_id"] = "session-B";
  expect("cmd", Event::Reject, "CONTROLLER_OFFLINE");
  o["session_id"] = "session-A";
  expect("cmd", Event::Reject, "INVALID_ARGUMENT");
  o["command_seq"] = 0;
  expect("cmd", Event::Reject, "STALE_COMMAND");
  o["command_seq"] = 1;
  expect("cmd", Event::Reject, "CONFIG_MISMATCH");
  assert(calls == 0);
  o["config_revision"] = 2;
  expect("cmd", Event::Execute);
  expect("cmd", Event::Replay);
  o["command_seq"] = 2;
  o["target"] = "ir.slot.2";
  expect("cmd", Event::Reject, "INVALID_ARGUMENT");
  o["target"] = "ir.slot.1";
  params["extra"] = true;
  expect("cmd", Event::Reject, "INVALID_ARGUMENT");
  assert(calls == 1);

  // A rejected command must not consume either its ID or its sequence.
  o["command_id"] = "two";
  expect("cmd", Event::Reject, "INVALID_ARGUMENT");
  params.clear();
  expect("cmd", Event::Execute);
  assert(calls == 3);
  o["command_id"] = "one";
  o["command_seq"] = 1;
  expect("cmd", Event::Replay);

  // A full ring retains the oldest entry until the next successful execution.
  for (int n = 3; n <= 33; ++n) {
    o["command_id"] = std::to_string(n);
    o["command_seq"] = n;
    expect("cmd", Event::Execute);
  }
  o["command_id"] = "one";
  o["command_seq"] = 1;
  expect("cmd", Event::Reject, "STALE_COMMAND");
  o["command_id"] = "two";
  expect("cmd", Event::Replay);
  assert(calls == 34);

  o["session_id"] = "session-B";
  o["sequence"] = 2;
  expect("controller", Event::Ignore);
  assert(!strcmp(session.id(), "session-A"));
  o["sequence"] = 1;
  expect("controller", Event::Heartbeat);
  assert(session.revision() == 2 && !strcmp(session.room(), "Bedroom"));
  expect("cmd", Event::Execute);
  assert(calls == 35);
}
}  // namespace

void testSession() {
  checkIdentity();
  assert(protocol::heartbeatFresh(30099, 100));
  assert(!protocol::heartbeatFresh(30100, 100));
  assert(protocol::heartbeatFresh(29989, UINT32_MAX - 9));
  assert(!protocol::heartbeatFresh(29990, UINT32_MAX - 9));
  Scenario().run();
}
