#pragma once

#include <ArduinoJson.h>
#include <cstring>

namespace config {
inline bool validOtaPasswordLength(size_t length) { return length >= 12 && length <= 63; }
inline bool hasBrokerConfig(JsonObjectConst o) {
  return strlen(o["host"] | "") || strlen(o["ntp_server"] | "") || strlen(o["user"] | "") ||
         strlen(o["password"] | "") || strlen(o["controller_id"] | "") ||
         strlen(o["binding_token"] | "") || strlen(o["ca"] | "");
}
inline bool validConfig(JsonObjectConst o) {
  if (!o["ssid"].is<const char *>() || strlen(o["ssid"]) == 0 || strlen(o["ssid"]) > 32 ||
      !o["wifi_password"].is<const char *>() || strlen(o["wifi_password"]) > 63)
    return false;
  if (!hasBrokerConfig(o))
    return true;
  if (!o["host"].is<const char *>() || !o["user"].is<const char *>() ||
      !o["password"].is<const char *>() || !o["ntp_server"].is<const char *>() ||
      !o["controller_id"].is<const char *>() || !o["binding_token"].is<const char *>() ||
      !o["port"].is<unsigned int>() || !o["lab_plain"].is<bool>())
    return false;
  const size_t tokenLength = strlen(o["binding_token"]);
  return strlen(o["host"]) > 0 && strlen(o["host"]) <= 128 && strlen(o["ntp_server"]) > 0 &&
         strlen(o["ntp_server"]) <= 128 && strlen(o["user"]) > 0 && strlen(o["user"]) <= 128 &&
         strlen(o["password"]) >= 12 && strlen(o["password"]) <= 128 &&
         strlen(o["controller_id"]) > 0 && strlen(o["controller_id"]) <= 128 && tokenLength >= 32 &&
         tokenLength <= 128 && o["port"].as<unsigned int>() > 0 &&
         o["port"].as<unsigned int>() <= 65535 &&
         (o["lab_plain"].as<bool>() ||
          (o["ca"].is<const char *>() && strlen(o["ca"]) > 100 && strlen(o["ca"]) <= 4096));
}
}  // namespace config
