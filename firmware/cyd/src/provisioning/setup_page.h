#pragma once
#include <Arduino.h>

namespace portal {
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
}  // namespace portal
