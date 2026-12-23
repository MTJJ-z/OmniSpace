#include "updater.h"

#include <WebServer.h>
#include <WiFi.h>
#include <Update.h>
#include "config/settings.h"
#include "config/validation.h"

namespace ota {
namespace {
String otaPassword;
bool otaUploadAuthorized = false, otaUploadFailed = false;
bool validOtaPassword(const String &value) {
  return config::validOtaPasswordLength(value.length());
}

bool otaAuthorized(WebServer &setupServer) {
  return WiFi.status() == WL_CONNECTED && otaPassword.length() > 0 &&
         setupServer.authenticate("cyd", otaPassword.c_str());
}
}  // namespace

void begin() {
  otaPassword = config::otaPassword();
  if (!validOtaPassword(otaPassword))
    otaPassword = "";
  Serial.printf("OTA login: username=cyd password=%s\n",
                otaPassword.length() ? "configured" : "not-set (open /ota-password to set)");
}

bool hasPassword() { return otaPassword.length() != 0; }

bool savePassword(const String &value) {
  if (!validOtaPassword(value) || !config::saveOtaPassword(value))
    return false;
  otaPassword = value;
  return true;
}

void clearPassword() {
  config::clearOtaPassword();
  otaPassword = "";
}

void registerRoutes(WebServer &setupServer) {
  setupServer.on("/ota-password", HTTP_GET, [&setupServer] {
    if (otaPassword.length() && !otaAuthorized(setupServer)) {
      setupServer.requestAuthentication();
      return;
    }
    setupServer.send(
        200, "text/html; charset=utf-8",
        "<!doctype html><meta charset=utf-8><meta name=viewport "
        "content='width=device-width,initial-scale=1'>"
        "<title>OTA 密码</title><h1>修改 OTA 密码</h1><form method=post action=/ota-password>"
        "<p>账号：cyd。密码会保存，重启后保持不变。</p>"
        "<label>原密码 <input name=current type=password required "
        "autocomplete=current-password></label><br>"
        "<label>新密码 <input name=password type=password minlength=12 maxlength=63 required "
        "autocomplete=new-password></label><br>"
        "<label>确认新密码 <input name=confirm type=password minlength=12 maxlength=63 required "
        "autocomplete=new-password></label><br>"
        "<button type=submit>保存密码</button></form><a href=/update>返回升级页面</a>");
  });
  setupServer.on("/ota-password", HTTP_POST, [&setupServer] {
    if (otaPassword.length()) {
      if (!otaAuthorized(setupServer)) {
        setupServer.requestAuthentication();
        return;
      }
      if (setupServer.arg("current") != otaPassword) {
        setupServer.send(403, "text/plain; charset=utf-8", "原密码不正确。");
        return;
      }
    }
    String next = setupServer.arg("password");
    if (!validOtaPassword(next) || next != setupServer.arg("confirm")) {
      setupServer.send(400, "text/plain; charset=utf-8",
                       "新密码需为 12 至 63 字节，且两次输入一致。");
      return;
    }
    if (!savePassword(next)) {
      setupServer.send(500, "text/plain; charset=utf-8", "密码保存失败，请重试。");
      return;
    }
    setupServer.send(200, "text/html; charset=utf-8",
                     "<!doctype html><meta "
                     "charset=utf-8><h2>密码已保存，重启后仍有效</h2><p>下次登录使用新密码。</p><a "
                     "href=/update>固件升级</a>");
  });
  setupServer.on("/update", HTTP_GET, [&setupServer] {
    if (!otaPassword.length()) {
      setupServer.send(
          403, "text/html; charset=utf-8",
          "<!doctype html><meta charset=utf-8><h2>尚未设置 OTA 密码</h2><p>请先设置一个至少 12 "
          "位的 OTA 密码。</p><a href=/ota-password>设置 OTA 密码</a>");
      return;
    }
    if (!otaAuthorized(setupServer)) {
      setupServer.requestAuthentication();
      return;
    }
    setupServer.send(200, "text/html; charset=utf-8",
                     "<!doctype html><meta charset=utf-8><meta name=viewport "
                     "content='width=device-width,initial-scale=1'>"
                     "<title>CYD 固件升级</title><h1>CYD 固件升级</h1>"
                     "<form method=post action=/update enctype=multipart/form-data><input "
                     "type=file name=firmware accept='.bin' required>"
                     "<button type=submit>上传并重启</button></form><p><a href=/ota-password>修改 "
                     "OTA 密码</a></p>");
  });
  setupServer.on(
      "/update", HTTP_POST,
      [&setupServer] {
        if (!otaPassword.length()) {
          setupServer.send(403, "text/plain; charset=utf-8",
                           "尚未设置 OTA 密码，请先访问 /ota-password 设置。");
          return;
        }
        if (!otaAuthorized(setupServer)) {
          setupServer.requestAuthentication();
          return;
        }
        if (otaUploadFailed || Update.hasError()) {
          setupServer.send(500, "text/plain; charset=utf-8",
                           String("固件更新失败：") + Update.errorString());
          return;
        }
        setupServer.send(200, "text/plain; charset=utf-8", "固件写入完成，设备正在重启。");
        Serial.println("OTA image accepted; rebooting");
        Serial.flush();
        delay(300);
        ESP.restart();
      },
      [&setupServer] {
        HTTPUpload &upload = setupServer.upload();
        if (upload.status == UPLOAD_FILE_START) {
          if (!otaPassword.length()) {
            otaUploadAuthorized = false;
            otaUploadFailed = true;
            return;
          }
          otaUploadAuthorized = otaAuthorized(setupServer);
          otaUploadFailed = false;
          if (!otaUploadAuthorized) {
            setupServer.requestAuthentication();
            return;
          }
          if (!upload.filename.endsWith(".bin") || !Update.begin(UPDATE_SIZE_UNKNOWN, U_FLASH)) {
            otaUploadFailed = true;
            Serial.printf("OTA begin failed: %s\n", Update.errorString());
            return;
          }
          Serial.printf("OTA upload started: %s\n", upload.filename.c_str());
        } else if (upload.status == UPLOAD_FILE_WRITE && otaUploadAuthorized && !otaUploadFailed) {
          if (Update.write(upload.buf, upload.currentSize) != upload.currentSize) {
            otaUploadFailed = true;
            Serial.printf("OTA write failed: %s\n", Update.errorString());
          }
        } else if (upload.status == UPLOAD_FILE_END && otaUploadAuthorized && !otaUploadFailed) {
          if (!Update.end(true)) {
            otaUploadFailed = true;
            Serial.printf("OTA finalize failed: %s\n", Update.errorString());
          } else
            Serial.printf("OTA image staged: %u bytes\n", unsigned(upload.totalSize));
        } else if (upload.status == UPLOAD_FILE_ABORTED) {
          if (otaUploadAuthorized)
            Update.abort();
          otaUploadFailed = true;
        }
      });
}
}  // namespace ota
