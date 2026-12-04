#if !defined(CYD_SELFTEST)
#include <Arduino.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Update.h>
#include <IRrecv.h>
#include <IRsend.h>
#include <IRutils.h>
#include <esp_system.h>
#include <time.h>
#include <mutex>

// IR capture is raw timing data; device state is never inferred from transmission.
constexpr char VERSION[] = "0.3.2";
constexpr char SCHEMA[] = "qyzl.cyd.prototype/1";
constexpr uint8_t RED=4, GREEN=16, BLUE=17, BACKLIGHT=21;
constexpr uint8_t IR_SEND_PIN=22, IR_RECV_PIN=27;
constexpr uint16_t IR_MAX_RAW=500;
bool irRc5Toggle=false, irRc6Toggle=false;
constexpr uint8_t IR_SLOT_COUNT=8;
constexpr uint32_t IR_CAPTURE_TIMEOUT_MS=30000;
IRsend irsend(IR_SEND_PIN);
IRrecv irrecv(IR_RECV_PIN, 1024, 50, true);
decode_results irResults;
bool irCaptureActive=false;
uint32_t irCaptureDeadline=0, irCaptureSequence=0;
bool haveIrCapture=false;
String lastIrProtocol="UNKNOWN";
uint16_t lastIrBits=0, lastIrCount=0;
uint32_t lastIrRaw[IR_MAX_RAW]{};
struct IrSlot {
  bool occupied=false;
  char name[32]{};
  char protocol[24]{};
  uint16_t bits=0, count=0;
  uint32_t raw[IR_MAX_RAW]{};
};
IrSlot irSlots[IR_SLOT_COUNT];
uint8_t selectedIrSlot=0;
TFT_eSPI screen;
Preferences prefs;
WiFiClient plain;
WiFiClientSecure secure;
PubSubClient mqtt;
WebServer setupServer(80);
DNSServer setupDns;
struct Config {
  String ssid, wifiPassword, host, ntp, user, password, controller, token, ca;
  uint16_t port=8883;
  bool labPlain=false;
} cfg;
String gatewayId, bootId, prefix, session, lastResult="Not configured";
String room="Unassigned", indicator="off";
String wifiAddress="Offline";
String setupSsid, setupPassword, otaPassword;
SemaphoreHandle_t stateMutex;
std::recursive_mutex portalMutex;
struct RecursiveLock {
  void lock() { xSemaphoreTakeRecursive(stateMutex, portMAX_DELAY); }
  void unlock() { xSemaphoreGiveRecursive(stateMutex); }
} stateLock;
uint32_t revision=0, messageSeq=0, controllerSeq=0, commandSeq=0, heartbeatAt=0;
uint32_t wifiAttempt=0, mqttAttempt=0, retryMs=1000, stateAt=0, uiAt=0;
uint32_t helloAt=0;
bool configured=false, mqttConfigured=false, haveHeartbeat=false, uiDirty=true;
bool setupPortalActive=false, setupApMode=false, setupRoutesReady=false, waitingForBindingNotice=false;
bool otaUploadAuthorized=false, otaUploadFailed=false;
uint8_t page=0;
String rowCache[6];
String serialLine;
bool serialOverflow=false, touchLatched=false;
uint32_t touchAt=0;
struct Receipt { String id, canonical, result; } receipts[32];
struct UiSnapshot {
  String room, wifiAddress, indicator, lastResult, gatewayId, bootId, transport, targetSsid;
  uint32_t uptime, revision, freeHeap;
  int rssi, resetReason, wifiStatus;
  bool wifiConnected, brokerConnected, controllerActive, configured, mqttConfigured;
};
uint8_t receiptIndex=0;

bool wifiConnected=false, brokerConnected=false;
bool active() { return haveHeartbeat && uint32_t(millis()-heartbeatAt)<30000 && brokerConnected; }
void led(const String &color) {
  std::lock_guard<RecursiveLock> guard(stateLock);
  digitalWrite(RED, color=="red"?LOW:HIGH);
  digitalWrite(GREEN, color=="green"?LOW:HIGH);
  digitalWrite(BLUE, color=="blue"?LOW:HIGH);
  indicator=color;
}
void result(const String &s) {
  std::lock_guard<RecursiveLock> guard(stateLock);
  lastResult=s;
}
void loadIrLibrary() {
  const size_t expected=sizeof(irSlots);
  if(prefs.getBytesLength("ir_slots")==expected)
    prefs.getBytes("ir_slots",irSlots,expected);
}
bool saveIrLibrary() {
  return prefs.putBytes("ir_slots",irSlots,sizeof(irSlots))==sizeof(irSlots);
}
String irSlotName(uint8_t slot) {
  return String("红外槽位 ")+String(slot+1);
}
bool hasBrokerConfig(JsonObject o) {
  return strlen(o["host"] | "") || strlen(o["ntp_server"] | "") ||
      strlen(o["user"] | "") || strlen(o["password"] | "") ||
      strlen(o["controller_id"] | "") || strlen(o["binding_token"] | "") ||
      strlen(o["ca"] | "");
}
bool validConfig(JsonObject o) {
  if (!o["ssid"].is<const char*>() || strlen(o["ssid"])==0 || strlen(o["ssid"])>32 ||
      !o["wifi_password"].is<const char*>() || strlen(o["wifi_password"])>63) return false;
  if (!hasBrokerConfig(o)) return true;
  if (!o["host"].is<const char*>() || !o["user"].is<const char*>() ||
      !o["password"].is<const char*>() || !o["ntp_server"].is<const char*>() ||
      !o["controller_id"].is<const char*>() || !o["binding_token"].is<const char*>() ||
      !o["port"].is<unsigned int>() || !o["lab_plain"].is<bool>()) return false;
  const String token=o["binding_token"].as<String>();
  return strlen(o["host"])>0 &&
      strlen(o["host"])<=128 && strlen(o["ntp_server"])>0 && strlen(o["ntp_server"])<=128 &&
      strlen(o["user"])>0 && strlen(o["user"])<=128 && strlen(o["password"])>=12 && strlen(o["password"])<=128 &&
      strlen(o["controller_id"])>0 && strlen(o["controller_id"])<=128 && token.length()>=32 && token.length()<=128 &&
      o["port"].as<unsigned int>()>0 && o["port"].as<unsigned int>()<=65535 &&
      (o["lab_plain"].as<bool>() || (o["ca"].is<const char*>() && strlen(o["ca"])>100 && strlen(o["ca"])<=4096));
}
const char SETUP_PAGE[] PROGMEM = R"html(
<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8">
<title>全域智联 CYD 配网</title><style>body{font:16px system-ui,sans-serif;max-width:520px;margin:24px auto;padding:0 16px;color:#18212b}h1{font-size:22px}p{line-height:1.5;color:#52606d}label{display:block;margin:14px 0 5px}input,select,textarea{box-sizing:border-box;width:100%;padding:10px;border:1px solid #aab4c0;border-radius:4px;font:inherit}input[type=checkbox]{width:auto}textarea{min-height:120px}button{margin:20px 0;padding:12px 18px;background:#087f73;color:white;border:0;border-radius:4px;font:inherit}</style>
<h1>全域智联 CYD 配网</h1><p>首次配置先填写 Wi-Fi 并保存。MQTT 与 HA 绑定信息可以留空，之后再补充。</p>
<form method="post" action="/save"><label>家庭 Wi-Fi 名称（首次必填；已保存后留空可保留）</label><input name="ssid" maxlength="32">
<label>Wi-Fi 密码（留空保留已存密码）</label><input name="wifi_password" type="password" maxlength="63" autocomplete="new-password"><label><input name="clear_wifi_password" type="checkbox" value="1"> 清除已存 Wi-Fi 密码（用于开放网络）</label>
<label>MQTT Broker 地址</label><input name="host" maxlength="128"><label>局域网 NTP 地址（TLS 校时需要）</label><input name="ntp_server" maxlength="128">
<label>MQTT 端口</label><input name="port" type="number" min="1" max="65535" value="1883"><label>MQTT 用户名</label><input name="user" maxlength="128">
<label>MQTT 密码（至少 12 位）</label><input name="password" type="password" minlength="12" maxlength="128"><label>HA 控制器 ID</label><input name="controller_id" maxlength="128">
<label>绑定令牌（32 至 128 个字符）</label><input name="binding_token" minlength="32" maxlength="128"><label>传输模式</label><select name="transport"><option value="tls">TLS（需要 CA 证书）</option><option value="plain">实验室明文 MQTT</option></select>
<label>CA 证书 PEM（TLS 必填）</label><textarea name="ca" maxlength="4096" autocomplete="off"></textarea>
<label>OTA 升级密码（首次设置 12 至 63 字节；留空保留）</label><input name="ota_password" type="password" minlength="12" maxlength="63" autocomplete="new-password">
<button type="submit">保存已填写的设置</button></form><p><a href="/ota-password">修改 OTA 密码</a></p></html>)html";
bool validOtaPassword(const String &value) {
  return value.length()>=12 && value.length()<=63;
}
bool saveOtaPassword(const String &value) {
  if(!validOtaPassword(value) || prefs.putString("ota_pwd",value)!=value.length())return false;
  otaPassword=value;return true;
}
bool otaAuthorized() {
  return WiFi.status()==WL_CONNECTED && otaPassword.length()>0 && setupServer.authenticate("cyd",otaPassword.c_str());
}
void registerOtaRoutes() {
  setupServer.on("/ota-password",HTTP_GET,[]{
    if(otaPassword.length() && !otaAuthorized()){setupServer.requestAuthentication();return;}
    setupServer.send(200,"text/html; charset=utf-8",
      "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
      "<title>OTA 密码</title><h1>修改 OTA 密码</h1><form method=post action=/ota-password>"
      "<p>账号：cyd。密码会保存，重启后保持不变。</p>"
      "<label>原密码 <input name=current type=password required autocomplete=current-password></label><br>"
      "<label>新密码 <input name=password type=password minlength=12 maxlength=63 required autocomplete=new-password></label><br>"
      "<label>确认新密码 <input name=confirm type=password minlength=12 maxlength=63 required autocomplete=new-password></label><br>"
      "<button type=submit>保存密码</button></form><a href=/update>返回升级页面</a>");
  });
  setupServer.on("/ota-password",HTTP_POST,[]{
    if(otaPassword.length()) {
      if(!otaAuthorized()){setupServer.requestAuthentication();return;}
      if(setupServer.arg("current")!=otaPassword){setupServer.send(403,"text/plain; charset=utf-8","原密码不正确。");return;}
    }
    String next=setupServer.arg("password");
    if(!validOtaPassword(next) || next!=setupServer.arg("confirm")){setupServer.send(400,"text/plain; charset=utf-8","新密码需为 12 至 63 字节，且两次输入一致。");return;}
    if(!saveOtaPassword(next)){setupServer.send(500,"text/plain; charset=utf-8","密码保存失败，请重试。");return;}
    setupServer.send(200,"text/html; charset=utf-8","<!doctype html><meta charset=utf-8><h2>密码已保存，重启后仍有效</h2><p>下次登录使用新密码。</p><a href=/update>固件升级</a>");
  });
  setupServer.on("/update",HTTP_GET,[]{
    if(!otaPassword.length()){setupServer.send(403,"text/html; charset=utf-8","<!doctype html><meta charset=utf-8><h2>尚未设置 OTA 密码</h2><p>请先设置一个至少 12 位的 OTA 密码。</p><a href=/ota-password>设置 OTA 密码</a>");return;}
    if(!otaAuthorized()){setupServer.requestAuthentication();return;}
    setupServer.send(200,"text/html; charset=utf-8",
      "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
      "<title>CYD 固件升级</title><h1>CYD 固件升级</h1>"
      "<form method=post action=/update enctype=multipart/form-data><input type=file name=firmware accept='.bin' required>"
      "<button type=submit>上传并重启</button></form><p><a href=/ota-password>修改 OTA 密码</a></p>");
  });
  setupServer.on("/update",HTTP_POST,[]{
    if(!otaPassword.length()){setupServer.send(403,"text/plain; charset=utf-8","尚未设置 OTA 密码，请先访问 /ota-password 设置。");return;}
    if(!otaAuthorized()){setupServer.requestAuthentication();return;}
    if(otaUploadFailed || Update.hasError()) {
      setupServer.send(500,"text/plain; charset=utf-8",String("固件更新失败：")+Update.errorString());
      return;
    }
    setupServer.send(200,"text/plain; charset=utf-8","固件写入完成，设备正在重启。");
    Serial.println("OTA image accepted; rebooting");Serial.flush();delay(300);ESP.restart();
  },[]{
    HTTPUpload &upload=setupServer.upload();
    if(upload.status==UPLOAD_FILE_START) {
      if(!otaPassword.length()){otaUploadAuthorized=false;otaUploadFailed=true;return;}
      otaUploadAuthorized=otaAuthorized();otaUploadFailed=false;
      if(!otaUploadAuthorized){setupServer.requestAuthentication();return;}
      if(!upload.filename.endsWith(".bin") || !Update.begin(UPDATE_SIZE_UNKNOWN,U_FLASH)) {
        otaUploadFailed=true;Serial.printf("OTA begin failed: %s\n",Update.errorString());return;
      }
      Serial.printf("OTA upload started: %s\n",upload.filename.c_str());
    } else if(upload.status==UPLOAD_FILE_WRITE && otaUploadAuthorized && !otaUploadFailed) {
      if(Update.write(upload.buf,upload.currentSize)!=upload.currentSize) {
        otaUploadFailed=true;Serial.printf("OTA write failed: %s\n",Update.errorString());
      }
    } else if(upload.status==UPLOAD_FILE_END && otaUploadAuthorized && !otaUploadFailed) {
      if(!Update.end(true)){otaUploadFailed=true;Serial.printf("OTA finalize failed: %s\n",Update.errorString());}
      else Serial.printf("OTA image staged: %u bytes\n",unsigned(upload.totalSize));
    } else if(upload.status==UPLOAD_FILE_ABORTED) {
      if(otaUploadAuthorized)Update.abort();otaUploadFailed=true;
    }
  });
}
void setupApStart(bool keepStation) {
  if(setupApMode)return;
  uint64_t mac=ESP.getEfuseMac();char ssid[33],password[13];
  snprintf(ssid,sizeof(ssid),"OmniSpace-%04x%08x",unsigned((mac>>32)&0xffff),unsigned(mac));
  setupSsid=ssid;
  setupPassword=prefs.getString("ap_pwd","");
  if(setupPassword.length()<8 || setupPassword.length()>63) {
    snprintf(password,sizeof(password),"%04lx%08lx",(unsigned long)(esp_random()&0xffff),(unsigned long)esp_random());
    setupPassword=password;
    if(prefs.putString("ap_pwd",setupPassword)!=setupPassword.length())
      Serial.println("WARN setup AP password could not be persisted");
  }
  WiFi.mode(keepStation?WIFI_AP_STA:WIFI_AP);
  if(!WiFi.softAP(setupSsid.c_str(),setupPassword.c_str())) {result("Setup AP start failed");return;}
  delay(100);
  IPAddress ip(192,168,4,1);setupDns.start(53,"*",ip);setupApMode=true;
  Serial.printf("Setup AP: SSID=%s password=%s URL=http://192.168.4.1/\n",setupSsid.c_str(),setupPassword.c_str());
}
void setupApStop() {
  if(!setupApMode)return;
  setupDns.stop();WiFi.softAPdisconnect(false);setupApMode=false;
  setupSsid="";setupPassword="";
}
void setupPortalStart(bool accessPoint=true,bool keepStation=false) {
  std::lock_guard<std::recursive_mutex> guard(portalMutex);
  if(!setupRoutesReady) {
    setupServer.on("/",HTTP_GET,[]{
      if(mqttConfigured && WiFi.status()==WL_CONNECTED && !setupApMode) {
        setupServer.send(200,"text/html; charset=utf-8",
          "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
          "<title>全域智联 CYD</title><h1>全域智联 CYD</h1><a href=/update>固件升级</a><p><a href=/ota-password>修改 OTA 密码</a></p>");
      } else setupServer.send_P(200,"text/html; charset=utf-8",SETUP_PAGE);
    });
    registerOtaRoutes();
    setupServer.on("/save",HTTP_POST,[]{
    if(mqttConfigured && WiFi.status()==WL_CONNECTED && !setupApMode) {setupServer.send(403,"text/plain; charset=utf-8","已绑定设备请进入恢复 AP 后再修改配置。");return;}
    DynamicJsonDocument d(8192);JsonObject o=d.to<JsonObject>();
    o["ssid"]=setupServer.arg("ssid").length()?setupServer.arg("ssid"):cfg.ssid;
    const bool clearWifiPassword=setupServer.hasArg("clear_wifi_password");
    o["wifi_password"]=setupServer.arg("wifi_password").length()?setupServer.arg("wifi_password"):(clearWifiPassword?"":cfg.wifiPassword);
    o["host"]=setupServer.arg("host");o["ntp_server"]=setupServer.arg("ntp_server");
    o["port"]=setupServer.arg("port").toInt();o["user"]=setupServer.arg("user");
    o["password"]=setupServer.arg("password");o["controller_id"]=setupServer.arg("controller_id");
    o["binding_token"]=setupServer.arg("binding_token");o["lab_plain"]=setupServer.arg("transport")=="plain";
    o["ca"]=setupServer.arg("ca");
    if(!validConfig(o)) {setupServer.send(400,"text/plain; charset=utf-8","配置无效：Wi-Fi 必须有效；如填写 MQTT 信息，需补齐 Broker、NTP、账号、密码、控制器 ID 和绑定令牌，并检查 TLS CA。");return;}
    String nextOtaPassword=setupServer.arg("ota_password");
    if(nextOtaPassword.length() && otaPassword.length()) {setupServer.send(403,"text/plain; charset=utf-8","已有 OTA 密码，请通过修改 OTA 密码页面验证原密码后修改。");return;}
    if(nextOtaPassword.length() && !validOtaPassword(nextOtaPassword)){setupServer.send(400,"text/plain; charset=utf-8","OTA 密码需为 12 至 63 字节。");return;}
    if(nextOtaPassword.length() && !saveOtaPassword(nextOtaPassword)){setupServer.send(500,"text/plain; charset=utf-8","OTA 密码保存失败。");return;}
    String saved;serializeJson(d,saved);
    if(prefs.putString("config",saved)!=saved.length()) {setupServer.send(500,"text/plain; charset=utf-8","保存失败，请检查设备存储。");return;}
    Serial.printf("AP config saved: ssid=%s mode=%s bytes=%u; rebooting\n",o["ssid"].as<const char*>(),hasBrokerConfig(o)?"wifi+mqtt":"wifi-only",unsigned(saved.length()));
    setupServer.send(200,"text/html; charset=utf-8",hasBrokerConfig(o)?"<!doctype html><meta charset=utf-8><h2>Wi-Fi 与 HA 绑定配置已保存，设备正在重启</h2>":"<!doctype html><meta charset=utf-8><h2>Wi-Fi 配置已保存，设备正在重启</h2><p>HA 绑定尚未配置。设备接入家庭 Wi-Fi 后，请在同一局域网访问屏幕或串口显示的设备地址继续配置。</p>");
    delay(500);ESP.restart();
    });
    setupServer.onNotFound([](){setupServer.send_P(200,"text/html; charset=utf-8",SETUP_PAGE);});
    setupRoutesReady=true;
  }
  if(accessPoint)setupApStart(keepStation);
  setupServer.begin();setupPortalActive=true;
  result(accessPoint?"Setup AP ready - open 192.168.4.1":"Wi-Fi setup page starting");
}
void setupPortalStop() {
  std::lock_guard<std::recursive_mutex> guard(portalMutex);
  if(setupPortalActive){setupServer.stop();setupPortalActive=false;}
  setupApStop();
}
void setupPortalTick() {
  std::lock_guard<std::recursive_mutex> guard(portalMutex);
  if(setupPortalActive){if(setupApMode)setupDns.processNextRequest();setupServer.handleClient();}
}
void readConfig(JsonObject o) {
  cfg.ssid=o["ssid"].as<String>(); cfg.wifiPassword=o["wifi_password"].as<String>();
  cfg.host=o["host"].as<String>(); cfg.ntp=o["ntp_server"].as<String>();
  cfg.user=o["user"].as<String>(); cfg.password=o["password"].as<String>();
  cfg.controller=o["controller_id"].as<String>(); cfg.token=o["binding_token"].as<String>();
  cfg.ca=o["ca"] | ""; cfg.port=o["port"] | 1883; cfg.labPlain=o["lab_plain"] | false;
  configured=true;mqttConfigured=hasBrokerConfig(o);
}
void envelope(JsonDocument &d) {
  d["schema"]=SCHEMA; d["gateway_id"]=gatewayId; d["boot_id"]=bootId;
  d["sequence"]=++messageSeq; d["uptime_ms"]=millis();
}
bool publish(const char *suffix, JsonDocument &d, bool retained=false) {
  String out; serializeJson(d,out);
  if (d.overflowed() || out.length()>4096 || !mqtt.publish((prefix+suffix).c_str(),out.c_str(),retained)) {
    result("Publish failed"); return false;
  }
  return true;
}
void state(bool hello=false) {
  std::lock_guard<RecursiveLock> guard(stateLock);
  DynamicJsonDocument d(8192); envelope(d);
  d["firmware"]=VERSION; d["room"]=room; d["config_revision"]=revision;
  d["controller_online"]=active(); d["wifi_rssi"]=WiFi.RSSI();
  d["free_heap"]=ESP.getFreeHeap(); d["min_free_heap"]=ESP.getMinFreeHeap();
  d["reset_reason"]=int(esp_reset_reason()); d["indicator"]=indicator;
  d["state_confidence"]="output_level_only";
  d["last_result"]=lastResult; d["transport"]=cfg.labPlain?"lab_plain":"tls";
  {
    JsonObject states=d.createNestedObject("component_states");
    JsonObject captureState=states.createNestedObject("ir_capture");
    captureState["value"]=irCaptureActive;
    JsonObject selectedState=states.createNestedObject("ir_selected_slot");
    selectedState["value"]=String(selectedIrSlot+1);
    if(haveIrCapture) {
      JsonObject signal=states.createNestedObject("ir_signal");
    signal["value"]=lastIrProtocol;
    JsonObject attributes=signal.createNestedObject("attributes");
    attributes["capture_id"]=irCaptureSequence;
    attributes["slot"]=selectedIrSlot+1;
    attributes["name"]=irSlotName(selectedIrSlot);
    attributes["bits"]=lastIrBits;
    attributes["frequency_khz"]=38;
    attributes["frequency_assumed"]=true;
    JsonArray raw=attributes.createNestedArray("raw");
    for(uint16_t i=0;i<lastIrCount;i++) raw.add(lastIrRaw[i]);
    }
  }
  if (hello) {
    JsonArray capabilities=d.createNestedArray("capabilities");
    capabilities.add("onboard.rgb.set"); capabilities.add("diagnostics.read");
    capabilities.add("onboard.ir.capture"); capabilities.add("onboard.ir.send_raw");
    capabilities.add("onboard.ir.send_parsed");
    d["component_model"]=1;
    JsonArray components=d.createNestedArray("components");
    JsonObject capture=components.createNestedObject();
    capture["id"]="ir.capture"; capture["platform"]="switch";
    capture["name"]="红外学习模式"; capture["state_key"]="ir_capture";
    JsonArray captureCommands=capture.createNestedArray("commands");
    JsonObject captureSet=captureCommands.createNestedObject();
    captureSet["id"]="set"; captureSet["action"]="ir.capture.set";
    captureSet["name"]="设置学习模式";
    JsonArray captureParams=captureSet.createNestedArray("parameters");
    JsonObject enabled=captureParams.createNestedObject();
    enabled["name"]="enabled"; enabled["type"]="boolean";
    JsonObject captureControl=capture.createNestedObject("control");
    captureControl["command_id"]="set"; captureControl["value_parameter"]="enabled";
    JsonObject selector=components.createNestedObject();
    selector["id"]="ir.library"; selector["platform"]="select";
    selector["name"]="红外码槽位"; selector["state_key"]="ir_selected_slot";
    JsonArray options=selector.createNestedArray("options");
    for(uint8_t i=0;i<IR_SLOT_COUNT;i++) options.add(String(i+1));
    JsonArray selectCommands=selector.createNestedArray("commands");
    JsonObject selectSet=selectCommands.createNestedObject();
    selectSet["id"]="set"; selectSet["action"]="ir.slot.select";
    selectSet["name"]="选择码槽位";
    JsonArray selectParams=selectSet.createNestedArray("parameters");
    JsonObject slotParam=selectParams.createNestedObject();
    slotParam["name"]="slot"; slotParam["type"]="string";
    JsonObject selectControl=selector.createNestedObject("control");
    selectControl["command_id"]="set"; selectControl["value_parameter"]="slot";
    JsonObject signal=components.createNestedObject();
    signal["id"]="ir.signal"; signal["platform"]="sensor";
    signal["name"]="最近红外信号"; signal["state_key"]="ir_signal";
    signal["icon"]="mdi:remote";
    JsonArray signalCommands=signal.createNestedArray("commands");
    JsonObject send=signalCommands.createNestedObject();
    send["id"]="send_raw"; send["action"]="ir.send_raw";
    send["name"]="发送原始波形";
    JsonArray params=send.createNestedArray("parameters");
    JsonObject rawParam=params.createNestedObject();
    rawParam["name"]="raw"; rawParam["type"]="integer_array";
    rawParam["min_items"]=2; rawParam["max_items"]=IR_MAX_RAW;
    JsonObject frequencyParam=params.createNestedObject();
    frequencyParam["name"]="frequency_khz"; frequencyParam["type"]="integer";
    frequencyParam["min"]=30; frequencyParam["max"]=60;
    JsonObject dutyParam=params.createNestedObject();
    dutyParam["name"]="duty_cycle"; dutyParam["type"]="integer";
    dutyParam["min"]=20; dutyParam["max"]=50;
    JsonObject parsedSend=signalCommands.createNestedObject();
    parsedSend["id"]="send_parsed"; parsedSend["action"]="ir.send_parsed";
    parsedSend["name"]="发送解析协议码";
    JsonArray parsedParams=parsedSend.createNestedArray("parameters");
    JsonObject protocolParam=parsedParams.createNestedObject();
    protocolParam["name"]="protocol"; protocolParam["type"]="string";
    JsonObject addressParam=parsedParams.createNestedObject();
    addressParam["name"]="address"; addressParam["type"]="integer";
    addressParam["min"]=0; addressParam["max"]=65535;
    JsonObject commandParam=parsedParams.createNestedObject();
    commandParam["name"]="command"; commandParam["type"]="integer";
    commandParam["min"]=0; commandParam["max"]=65535;
    JsonObject bitsParam=parsedParams.createNestedObject();
    bitsParam["name"]="bits"; bitsParam["type"]="integer";
    bitsParam["min"]=1; bitsParam["max"]=64;
    JsonObject vendorParam=parsedParams.createNestedObject();
    vendorParam["name"]="vendor_data"; vendorParam["type"]="integer";
    vendorParam["required"]=false; vendorParam["min"]=0;
    vendorParam["max"]=4294967295ULL;
    for(uint8_t i=0;i<IR_SLOT_COUNT;i++) {
      if(!irSlots[i].occupied) continue;
      JsonObject saved=components.createNestedObject();
      saved["id"]=String("ir.slot.")+String(i+1);
      saved["platform"]="button";
      saved["name"]=irSlots[i].name;
      saved["state_key"]=String("ir_slot_")+String(i+1);
      saved["icon"]="mdi:remote";
      JsonObject savedSend=saved.createNestedArray("commands").createNestedObject();
      savedSend["id"]="send"; savedSend["action"]="ir.slot.send";
      savedSend["name"]="发送"; savedSend.createNestedArray("parameters");
    }
    d["pairing"]="manual_preprovisioned"; d["publish_qos"]=0;
  }
  publish(hello?"hello":"state",d,false);
}
void ack(const String &id, const String &status, const char *error="", const char *confidence="output_level_only") {
  StaticJsonDocument<768> d; envelope(d); d["command_id"]=id;
  d["result"]=status; d["error_code"]=error;
  d["session_id"]=session; d["indicator"]=indicator;
  d["confidence"]=confidence; publish("ack",d);
}
bool captureIrStart() {
  // disableIRIn() releases the ESP32 timer.  Calling resume() before
  // enableIRIn() would dereference that released timer and panic on the
  // first learning attempt after boot.
  irCaptureDeadline=millis()+IR_CAPTURE_TIMEOUT_MS;
  if(irCaptureActive) return true;
  irCaptureActive=true;
  irrecv.enableIRIn(); result("IR capture active");return true;
}
void captureIrStop() {
  if(!irCaptureActive) return;
  irCaptureActive=false;irrecv.disableIRIn();result("IR capture stopped");
}
void irTick() {
  if(!irCaptureActive) return;
  if(int32_t(millis()-irCaptureDeadline)>=0) { captureIrStop();state();return; }
  if(!irrecv.decode(&irResults)) return;
  const uint16_t count=irResults.rawlen>1?min<uint16_t>(irResults.rawlen-1,IR_MAX_RAW):0;
  if(irResults.overflow || irResults.rawlen>IR_MAX_RAW+1) {
    result("IR capture too long; signal not saved");
  } else if(count>=2) {
    bool valid=true;
    for(uint16_t i=0;i<count;i++) {
      uint32_t duration=uint32_t(irResults.rawbuf[i+1])*kRawTick;
      if(duration<100 || duration>30000) {valid=false;break;}
    }
    if(!valid) {
      result("IR timing outside supported range; signal not saved");
      irrecv.resume();return;
    }
    lastIrProtocol=typeToString(irResults.decode_type);
    lastIrBits=irResults.bits;
    lastIrCount=count;
    for(uint16_t i=0;i<count;i++)
      lastIrRaw[i]=uint32_t(irResults.rawbuf[i+1])*kRawTick;
    IrSlot &slot=irSlots[selectedIrSlot];
    slot.occupied=true;
    if(!slot.name[0]) strlcpy(slot.name,irSlotName(selectedIrSlot).c_str(),sizeof(slot.name));
    strlcpy(slot.protocol,lastIrProtocol.c_str(),sizeof(slot.protocol));
    slot.bits=lastIrBits; slot.count=count;
    memcpy(slot.raw,lastIrRaw,count*sizeof(lastIrRaw[0]));
    ++irCaptureSequence;
    haveIrCapture=true;
    result(saveIrLibrary()?"IR code saved to slot "+String(selectedIrSlot+1):"IR code captured; library save failed");
    state(true);
  }
  irrecv.resume();
}
bool authenticated(JsonObject o) {
  return o["schema"].is<const char*>() && o["schema"].as<String>()==SCHEMA &&
      o["gateway_id"].as<String>()==gatewayId && o["boot_id"].as<String>()==bootId &&
      o["controller_id"].as<String>()==cfg.controller &&
      o["binding_token"].is<const char*>() && o["binding_token"].as<String>()==cfg.token;
}
void receive(char *topic, uint8_t *payload, unsigned int length) {
  std::lock_guard<RecursiveLock> guard(stateLock);
  if(length>4096) {result("Message too large");return;}
  DynamicJsonDocument d(12288);
  if(deserializeJson(d,payload,length)) {result("Invalid JSON");return;}
  JsonObject o=d.as<JsonObject>();
  if(!authenticated(o)) {result("Rejected unauthenticated message");return;}
  String channel=String(topic).substring(prefix.length());
  if(channel=="controller") {
    if(!o["session_id"].is<const char*>() || !o["sequence"].is<uint32_t>()) return;
    String next=o["session_id"].as<String>(); uint32_t seq=o["sequence"];
    if(next.length()<8 || next.length()>64) return;
      // Session switches are authenticated by the provisioned token and Broker ACL.
    if(next!=session) {
      if(seq!=1) return;
      session=next; controllerSeq=0; commandSeq=0; haveHeartbeat=false;
      for(auto &receipt:receipts) receipt={"","",""};
    }
    if(seq<=controllerSeq) return;
    session=next; controllerSeq=seq; heartbeatAt=millis(); haveHeartbeat=true;
    return;
  }
  if(!active() || o["session_id"].as<String>()!=session) {
    if(channel=="cmd") ack(o["command_id"] | "", "rejected","CONTROLLER_OFFLINE");
    return;
  }
  if(channel=="config") {
    if(!o["config_revision"].is<uint32_t>() || !o["room"].is<const char*>()) return;
    uint32_t next=o["config_revision"]; String nextRoom=o["room"].as<String>();
    const char *error="";
    if(nextRoom.length()>32 || next==0) error="INVALID_ARGUMENT";
    else if(next<revision || (next==revision && nextRoom!=room)) error="CONFIG_MISMATCH";
    else if(next>revision) {revision=next;room=nextRoom;}
    StaticJsonDocument<512> reply; envelope(reply); reply["config_revision"]=revision;
    reply["error_code"]=error; reply["persisted"]=false; publish("config_ack",reply);
    return;
  }
  if(channel!="cmd") return;
  String id=o["command_id"] | "";
  if(id.length()==0 || id.length()>64) return;
  if(!o["command_seq"].is<uint32_t>()) {
    ack(id,"rejected","INVALID_ARGUMENT");return;
  }
  uint32_t sequence=o["command_seq"];
  String action=o["action"] | "", target=o["target"] | "";
  String params;serializeJson(o["parameters"],params);
  String canonical=action+"|"+target+"|"+params+"|"+String(o["config_revision"].as<uint32_t>());
  for(auto &r:receipts) if(r.id==id) {
    if(r.canonical!=canonical) ack(id,"rejected","INVALID_ARGUMENT");
    else ack(id,r.result.c_str());
    return;
  }
  if(sequence==0 || sequence<=commandSeq) {ack(id,"rejected","STALE_COMMAND");return;}
  if(!o["config_revision"].is<uint32_t>() || o["config_revision"].as<uint32_t>()!=revision) {
    ack(id,"rejected","CONFIG_MISMATCH");return;
  }
  const char *confidence="output_level_only";
  if(action=="set_indicator" && target=="onboard.rgb") {
    String color=o["parameters"]["color"] | "";
    if(color!="off" && color!="red" && color!="green" && color!="blue") {ack(id,"rejected","INVALID_ARGUMENT");return;}
    led(color);
  } else if(action=="request_diagnostics" && target=="gateway") {}
  else if(target=="ir.capture" && action=="ir.capture.set" &&
      o["parameters"].is<JsonObject>() && o["parameters"].size()==1 &&
      o["parameters"]["enabled"].is<bool>()) {
    if(o["parameters"]["enabled"].as<bool>()) captureIrStart();
    else captureIrStop();
  }
  else if(target=="ir.library" && action=="ir.slot.select" &&
      o["parameters"].is<JsonObject>() && o["parameters"].size()==1 &&
      o["parameters"]["slot"].is<const char*>()) {
    int slot=o["parameters"]["slot"].as<String>().toInt();
    if(slot<1 || slot>IR_SLOT_COUNT) {ack(id,"rejected","INVALID_ARGUMENT");return;}
    selectedIrSlot=slot-1;
    haveIrCapture=irSlots[selectedIrSlot].occupied;
    if(haveIrCapture) {
      IrSlot &saved=irSlots[selectedIrSlot];
      lastIrProtocol=saved.protocol; lastIrBits=saved.bits; lastIrCount=saved.count;
      memcpy(lastIrRaw,saved.raw,lastIrCount*sizeof(lastIrRaw[0]));
    }
  }
  else if(target.startsWith("ir.slot.") && action=="ir.slot.send" &&
      o["parameters"].is<JsonObject>() && o["parameters"].size()==0) {
    const int slot=target.substring(8).toInt()-1;
    if(slot<0 || slot>=IR_SLOT_COUNT || !irSlots[slot].occupied || irSlots[slot].count<2) {
      ack(id,"rejected","NO_SAVED_CODE");return;
    }
    captureIrStop();
    uint16_t timings[IR_MAX_RAW];
    for(uint16_t i=0;i<irSlots[slot].count;i++) timings[i]=irSlots[slot].raw[i];
    irsend.sendRaw(timings,irSlots[slot].count,38);
    confidence="transmitted_only";result("IR slot transmitted; device state unknown");
  }
  else if(target=="ir.signal" && action=="ir.send_raw") {
    if(!o["parameters"].is<JsonObject>() || o["parameters"].size()!=3 ||
        !o["parameters"]["frequency_khz"].is<uint32_t>() ||
        !o["parameters"]["duty_cycle"].is<uint32_t>()) {
      ack(id,"rejected","INVALID_ARGUMENT");return;
    }
    JsonArrayConst raw=o["parameters"]["raw"].as<JsonArrayConst>();
    uint32_t frequency=o["parameters"]["frequency_khz"] | 38;
    uint32_t duty=o["parameters"]["duty_cycle"] | 50;
    if(raw.size()<2 || raw.size()>IR_MAX_RAW || frequency<30 || frequency>60 || duty<20 || duty>50) {ack(id,"rejected","INVALID_ARGUMENT");return;}
    uint32_t timings[IR_MAX_RAW];uint16_t i=0;
    for(JsonVariantConst item:raw) {
      const uint32_t duration=item.as<uint32_t>();
      if(!item.is<uint32_t>() || duration<100 ||
          ((i & 1) ? duration>1000000 : duration>65535)) {ack(id,"rejected","INVALID_ARGUMENT");return;}
      timings[i++]=duration;
    }
    captureIrStop();
    irsend.enableIROut(frequency, duty);
    for(uint16_t n=0;n<i;n++) {
      if(n & 1) irsend.space(timings[n]);
      else irsend.mark(static_cast<uint16_t>(timings[n]));
    }
    if(i & 1) irsend.space(0);
    confidence="transmitted_only";result("IR waveform transmitted; device state unknown");
  }
  else if(target=="ir.signal" && action=="ir.send_parsed") {
    JsonObjectConst parameters=o["parameters"].as<JsonObjectConst>();
    if(!parameters || (parameters.size()!=4 && parameters.size()!=5) ||
        !parameters["protocol"].is<const char*>() ||
        !parameters["address"].is<uint32_t>() ||
        !parameters["command"].is<uint32_t>() ||
        !parameters["bits"].is<uint32_t>() ||
        (parameters.containsKey("vendor_data") && !parameters["vendor_data"].is<uint32_t>())) {
      ack(id,"rejected","INVALID_ARGUMENT");return;
    }
    if(parameters.containsKey("vendor_data")) {ack(id,"rejected","UNSUPPORTED_VENDOR_DATA");return;}
    const String protocol=parameters["protocol"].as<String>();
    const uint32_t address=parameters["address"].as<uint32_t>();
    const uint32_t code=parameters["command"].as<uint32_t>();
    const uint16_t bits=parameters["bits"].as<uint32_t>();
    bool sent=false;
    captureIrStop();
    if(protocol=="NEC" && bits==32 && address<=0xFF && code<=0xFF)
      sent=irsend.send(NEC,irsend.encodeNEC(address,code),bits);
    else if(protocol=="NECEXT" && bits==32 && address<=0xFFFF && code<=0xFFFF) {
      const uint32_t wire=(reverseBits(address & 0xFF,8)<<24) |
          (reverseBits((address>>8) & 0xFF,8)<<16) |
          (reverseBits(code & 0xFF,8)<<8) | reverseBits((code>>8) & 0xFF,8);
      sent=irsend.send(NEC,wire,bits);
    }
    else if(protocol=="NEC42" && bits==42 && address<=0x1FFF && code<=0xFF) {
      const uint64_t wire=(reverseBits(address,13)<<29) |
          (reverseBits((~address) & 0x1FFF,13)<<16) |
          (static_cast<uint64_t>(reverseBits(code,8))<<8) |
          reverseBits((~code) & 0xFF,8);
      sent=irsend.send(NEC,wire,bits);
    }
    else if(protocol=="NEC42EXT" && bits==42 && address<=0x3FFFFFF && code<=0xFFFF) {
      const uint64_t wire=(reverseBits(address,26)<<16) | reverseBits(code,16);
      sent=irsend.send(NEC,wire,bits);
    }
    else if(protocol=="SAMSUNG" && bits==32 && address<=0xFF && code<=0xFF)
      sent=irsend.send(SAMSUNG,irsend.encodeSAMSUNG(address,code),bits);
    else if(protocol=="SONY" && (bits==12 || bits==15 || bits==20) && address<=0x1FFF && code<=0x7F)
      sent=irsend.send(SONY,irsend.encodeSony(bits,code,address,address >> 5),bits,2);
    else if(protocol=="RC5" && bits==14 && address<=0x1F && code<=0x3F)
      sent=irsend.send(RC5,irsend.encodeRC5(address,code,irRc5Toggle),12), irRc5Toggle=!irRc5Toggle;
    else if(protocol=="RC5X" && bits==14 && address<=0x1F && code<=0x7F)
      sent=irsend.send(RC5X,irsend.encodeRC5X(address,code,irRc5Toggle),13), irRc5Toggle=!irRc5Toggle;
    else if(protocol=="RC6" && bits==21 && address<=0xFF && code<=0xFF)
      sent=irsend.send(RC6,
          irRc6Toggle ? irsend.toggleRC6(irsend.encodeRC6(address,code),20) : irsend.encodeRC6(address,code),20), irRc6Toggle=!irRc6Toggle;
    else if(protocol=="PIONEER" && bits==33 && address<=0xFF && code<=0xFF) {
      const uint32_t frame=(reverseBits(address,8)<<24) |
          (reverseBits((~address)&0xFF,8)<<16) |
          (reverseBits(code,8)<<8) | reverseBits((~code)&0xFF,8);
      sent=irsend.send(PIONEER,frame,32);
    }
    if(!sent) {ack(id,"rejected","UNSUPPORTED_PROTOCOL_OR_FIELDS");return;}
    confidence="transmitted_only";result("IR protocol command transmitted; device state unknown");
  } else {ack(id,"rejected","UNSUPPORTED_CAPABILITY");return;}
  commandSeq=sequence;
  receipts[receiptIndex]={id,canonical,"executed"}; receiptIndex=(receiptIndex+1)%32;
  if(action!="ir.slot.send" && action!="ir.send_raw" && action!="ir.send_parsed") result("Executed "+action);
  ack(id,"executed","",confidence);
  state();
}
void serialTick() {
  uint16_t budget=128;
  while(Serial.available() && budget--) {
    char c=Serial.read(); if(c=='\r')continue;
    if(c!='\n') {
      if(serialLine.length()<6144 && !serialOverflow)serialLine+=c;
      else {serialLine="";serialOverflow=true;} continue;
    }
    if(serialOverflow) {Serial.println("ERR input too long");serialOverflow=false;serialLine="";continue;}
    if(serialLine=="status") {
      UiSnapshot snapshot;
      {
        std::lock_guard<RecursiveLock> guard(stateLock);
        snapshot.gatewayId=gatewayId; snapshot.bootId=bootId;
        snapshot.wifiConnected=wifiConnected; snapshot.brokerConnected=brokerConnected;
        snapshot.controllerActive=active();
      }
      Serial.printf("id=%s boot=%s firmware=%s wifi=%d wifi_status=%d target_ssid=%s ip=%s broker=%d active=%d config_valid=%d config_mode=%s uptime_ms=%lu\n",
          snapshot.gatewayId.c_str(),snapshot.bootId.c_str(),VERSION,
          snapshot.wifiConnected,int(WiFi.status()),cfg.ssid.c_str(),WiFi.localIP().toString().c_str(),
          snapshot.brokerConnected,snapshot.controllerActive,
          configured,mqttConfigured?"wifi+mqtt":(configured?"wifi-only":"none"),millis());
    } else if(serialLine=="reboot") {Serial.println("Rebooting");Serial.flush();ESP.restart();}
    else if(serialLine=="help") Serial.println("status | reboot | ota reset CONFIRM | JSON {op:configure,...} | erase CONFIRM");
    else if(serialLine=="ota reset CONFIRM") {
      prefs.remove("ota_pwd"); otaPassword="";
      Serial.println("OTA password cleared; open /ota-password to set a new password");
    }
    else if(serialLine=="erase CONFIRM") {
      prefs.remove("config"); Serial.println("Config erased; rebooting");Serial.flush();ESP.restart();
    } else {
      DynamicJsonDocument d(8192);
      if(deserializeJson(d,serialLine) || d["op"].as<String>()!="configure" || !validConfig(d.as<JsonObject>()))
        Serial.println("ERR invalid config; no change");
      else {
        d.remove("op");String saved;serializeJson(d,saved);
        if(prefs.putString("config",saved)!=saved.length()) Serial.println("ERR storage failed");
        else {Serial.println("Config saved; rebooting");Serial.flush();ESP.restart();}
      }
    }
    serialLine="";
  }
}
void networkTick() {
  if(!configured)return;
  uint32_t now=millis();
  if(WiFi.status()!=WL_CONNECTED) {
    {
      std::lock_guard<RecursiveLock> guard(stateLock);
      wifiConnected=false; wifiAddress="Offline"; brokerConnected=false; haveHeartbeat=false;
    }
    waitingForBindingNotice=false;
    if(mqtt.connected())mqtt.disconnect();
    {
      std::lock_guard<std::recursive_mutex> guard(portalMutex);
      if(!setupPortalActive)setupPortalStart(true,true);
      else if(!setupApMode)setupApStart(true);
    }
    if(uint32_t(now-wifiAttempt)>=15000) {wifiAttempt=now;WiFi.begin(cfg.ssid.c_str(),cfg.wifiPassword.c_str());}
    return;
  }
  {
    std::lock_guard<RecursiveLock> guard(stateLock);
    wifiConnected=true; wifiAddress=WiFi.localIP().toString();
  }
  {
    std::lock_guard<std::recursive_mutex> guard(portalMutex);
    setupApStop();
  }
  if(!mqttConfigured) {
    if(!waitingForBindingNotice) {
      result("Wi-Fi connected; open http://"+WiFi.localIP().toString()+"/");
      Serial.printf("Wi-Fi connected; setup URL: http://%s/\n",WiFi.localIP().toString().c_str());
      waitingForBindingNotice=true;
    }
    return;
  }
  // TLS certificate validation needs a plausible local/system clock.
  if(!cfg.labPlain && time(nullptr)<1700000000) {result("TLS waiting for local NTP");return;}
  if(!mqtt.connected()) {
    {
      std::lock_guard<RecursiveLock> guard(stateLock);
      brokerConnected=false; haveHeartbeat=false;
    }
    if(uint32_t(now-mqttAttempt)<retryMs)return;
    mqttAttempt=now;
    bool ok=mqtt.connect(gatewayId.c_str(),cfg.user.c_str(),cfg.password.c_str(),
        (prefix+"availability").c_str(),1,true,"offline",true);
    if(ok) {
      {
        std::lock_guard<RecursiveLock> guard(stateLock);
        brokerConnected=true;
      }
      retryMs=1000;
      bool subscribed=mqtt.subscribe((prefix+"controller").c_str(),1) &&
          mqtt.subscribe((prefix+"config").c_str(),1) && mqtt.subscribe((prefix+"cmd").c_str(),1);
      if(!subscribed) {mqtt.disconnect();result("Subscribe failed");return;}
      mqtt.publish((prefix+"availability").c_str(),"online",true);
      result(cfg.labPlain?"LAB MODE - local testing":"Waiting for controller");state(true);state();stateAt=helloAt=now;
    } else {retryMs=min(retryMs*2,uint32_t(30000));result("Broker connection failed");}
    return;
  }
  mqtt.loop();
  irTick();
  if(!mqtt.connected()) {
    std::lock_guard<RecursiveLock> guard(stateLock);
    brokerConnected=false; haveHeartbeat=false;
    return;
  }
  if(uint32_t(now-stateAt)>=10000) {stateAt=now;state();}
  if(uint32_t(now-helloAt)>=30000) {helloAt=now;state(true);}
}
void touchClock(bool high) {digitalWrite(25,high);delayMicroseconds(2);}
uint16_t touchRaw(uint8_t cmd) {
  digitalWrite(33,LOW);
  for(int8_t b=7;b>=0;b--) {digitalWrite(32,(cmd>>b)&1);touchClock(false);touchClock(true);}
  uint16_t value=0;
  for(uint8_t b=0;b<16;b++){touchClock(false);touchClock(true);value=(value<<1)|digitalRead(39);}
  digitalWrite(33,HIGH);return(value>>3)&4095;
}
void touchTick() {
  if(digitalRead(36)==HIGH){touchLatched=false;return;}
  if(touchLatched || uint32_t(millis()-touchAt)<20)return;
  touchAt=millis();uint16_t x=touchRaw(0xD0),y=touchRaw(0x90);
  if(x<40 || x>4050 || y<40 || y>4050)return;
  touchLatched=true;
  int px=constrain(map(y,250,3800,0,239),0,239);
  int py=constrain(319-map(x,250,3800,0,319),0,319);
  if(py>=264){uint8_t next=min(px/80,2);if(next!=page){page=next;uiDirty=true;}}
}
void row(uint8_t n,const char *name,const String &value) {
  if(rowCache[n]==value)return;
  rowCache[n]=value;
  int y=52+n*34;screen.fillRect(8,y,224,32,0x0841);
  screen.setTextSize(1);screen.setTextColor(0x8C71,0x0841);screen.setCursor(10,y);screen.print(name);
  screen.setTextColor(TFT_WHITE,0x0841);screen.setCursor(10,y+13);screen.print(value.substring(0,36));
}
void uiTick() {
  if(!uiDirty && uint32_t(millis()-uiAt)<1000)return;
  uiAt=millis();
  UiSnapshot snapshot;
  bool portalActive, apMode;
  String apName, apPassword;
  {
    std::lock_guard<std::recursive_mutex> guard(portalMutex);
    portalActive=setupPortalActive;apMode=setupApMode;
    apName=setupSsid;apPassword=setupPassword;
  }
  {
    std::lock_guard<RecursiveLock> guard(stateLock);
    snapshot.room=room; snapshot.wifiAddress=wifiAddress; snapshot.indicator=indicator;
    snapshot.lastResult=lastResult; snapshot.gatewayId=gatewayId; snapshot.bootId=bootId;
    snapshot.transport=!mqttConfigured?"Wi-Fi only / HA pending":(cfg.labPlain?"LAB PLAIN / onboard only":"TLS / CA verification");
    snapshot.uptime=millis()/1000; snapshot.revision=revision; snapshot.freeHeap=ESP.getFreeHeap();
    snapshot.rssi=wifiConnected?WiFi.RSSI():0; snapshot.resetReason=int(esp_reset_reason());
    snapshot.wifiConnected=wifiConnected; snapshot.brokerConnected=brokerConnected;
    snapshot.controllerActive=active(); snapshot.configured=configured; snapshot.mqttConfigured=mqttConfigured;
  }
  if(uiDirty) {
    for(auto &cached:rowCache)cached="\x01";
    screen.fillScreen(0x0841);screen.setTextSize(2);screen.setTextColor(TFT_WHITE,0x0841);
    screen.setCursor(10,8);screen.print("OmniSpace CYD");
    screen.setTextSize(1);screen.setCursor(10,33);screen.print(String("ROOM GATEWAY  /  v")+VERSION);
    const char *tabs[]={"STATUS","DIAG","SETUP"};
    for(int i=0;i<3;i++) {screen.fillRect(i*80,264,79,56,i==page?0x2965:0x10A2);
      screen.setCursor(i*80+16,284);screen.print(tabs[i]);}
    uiDirty=false;
  }
  if(page==0) {
    row(0,"ROOM",snapshot.room);row(1,"WI-FI",snapshot.wifiConnected?snapshot.wifiAddress:"Offline");
    row(2,"BROKER",snapshot.brokerConnected?"Connected":"Offline");
    row(3,"HA CONTROLLER",snapshot.controllerActive?"Active":"Unavailable");
    row(4,"INDICATOR",snapshot.indicator);row(5,"LAST RESULT",snapshot.lastResult);
  } else if(page==1) {
    row(0,"GATEWAY ID",snapshot.gatewayId);row(1,"BOOT ID",snapshot.bootId);
    row(2,"UPTIME / HEAP",String(snapshot.uptime)+"s / "+snapshot.freeHeap);
    row(3,"RSSI / RESET",String(snapshot.rssi)+"dBm / "+snapshot.resetReason);
    row(4,"CONFIG REVISION",String(snapshot.revision));row(5,"CAPABILITIES","RGB output / diagnostics");
  } else {
    if(portalActive) {
      if(apMode) {
        row(0,"SETUP AP",apName);row(1,"AP PASSWORD",apPassword);
        row(2,"CONFIG PAGE","http://192.168.4.1");
      } else {
        row(0,"WI-FI",snapshot.wifiConnected?snapshot.wifiAddress:"Connecting...");
        row(1,"CONFIG PAGE",snapshot.wifiConnected?String("http://")+snapshot.wifiAddress+"/":"Waiting for Wi-Fi");
        row(2,"SETUP MODE","Home network only");
      }
      row(3,"RSSI",snapshot.wifiConnected?String(snapshot.rssi)+" dBm":"Not connected");
      row(4,"HA BINDING",snapshot.mqttConfigured?"Configured":"Optional - configure later");
      row(5,"SERIAL","115200 baud recovery");
    } else {
      row(0,"CONFIGURATION",snapshot.configured?"Saved in NVS":"Use USB serial to configure");
      row(1,"SERIAL", "115200 baud; newline JSON");row(2,"TRANSPORT",snapshot.transport);
      row(3,"PROVISIONING","Phone AP setup available");row(4,"HA LOCATION","Raspberry Pi 4B / HA OS");
      row(5,"SUPPORT","USB update; no IR/Zigbee/OTA");
    }
  }
}
void networkTask(void *) {
  for(;;) {
    networkTick();
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}
void setup() {
  Serial.begin(115200);serialLine.reserve(6144);
  delay(50);
  Serial.printf("Reset reason=%d\n",int(esp_reset_reason()));
  stateMutex=xSemaphoreCreateRecursiveMutex();
  if(!stateMutex) {Serial.println("ERR state mutex allocation failed");for(;;)delay(1000);}
  for(uint8_t p:{RED,GREEN,BLUE,BACKLIGHT,uint8_t(IR_SEND_PIN),uint8_t(26),uint8_t(25),uint8_t(32),uint8_t(33)})pinMode(p,OUTPUT);
  led("off");digitalWrite(BACKLIGHT,HIGH);dacWrite(26,128);
  irsend.begin();irrecv.enableIRIn();irrecv.disableIRIn();
  pinMode(39,INPUT);pinMode(36,INPUT);digitalWrite(33,HIGH);digitalWrite(25,HIGH);
  screen.init();screen.setRotation(0);
  uint64_t mac=ESP.getEfuseMac();char id[32],boot[20];
  snprintf(id,sizeof(id),"cyd_%04x%08x",unsigned((mac>>32)&0xffff),unsigned(mac));gatewayId=id;
  snprintf(boot,sizeof(boot),"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());bootId=boot;
  prefix="qyzl/prototype/v1/gateway/"+gatewayId+"/";
  prefs.begin("qyzl-cyd",false);loadIrLibrary();String saved=prefs.getString("config","");
  otaPassword=prefs.getString("ota_pwd","");
  if(!validOtaPassword(otaPassword)) otaPassword="";
  Serial.printf("OTA login: username=cyd password=%s\n",otaPassword.length()?"configured":"not-set (open /ota-password to set)");
  DynamicJsonDocument d(8192);
  if(saved.length() && !deserializeJson(d,saved) && validConfig(d.as<JsonObject>())) {
    readConfig(d.as<JsonObject>());
    WiFi.setAutoReconnect(true);
    setupPortalStart(true,true);
    WiFi.begin(cfg.ssid.c_str(),cfg.wifiPassword.c_str());
    if(mqttConfigured) {
      // Provision an actual LAN NTP server; the MQTT Broker is not a time service.
      configTime(0,0,cfg.ntp.c_str());
      if(cfg.labPlain)mqtt.setClient(plain);
      else {secure.setCACert(cfg.ca.c_str());secure.setHandshakeTimeout(3);mqtt.setClient(secure);}
      mqtt.setServer(cfg.host.c_str(),cfg.port);mqtt.setCallback(receive);
      if(!mqtt.setBufferSize(4608)){configured=false;result("MQTT allocation failed");}
      mqtt.setSocketTimeout(2);mqtt.setKeepAlive(15);result("Connecting to Wi-Fi");
    } else result("Wi-Fi saved; HA binding can be added later");
  } else setupPortalStart();
    Serial.printf("OmniSpace CYD prototype %s. Send help; input is not echoed.\n",VERSION);
  uiTick();
  if(xTaskCreatePinnedToCore(networkTask,"cyd_network",12288,nullptr,2,nullptr,0)!=pdPASS)
    result("Network task allocation failed");
}
void loop() {serialTick();setupPortalTick();touchTick();uiTick();delay(2);}
#endif
