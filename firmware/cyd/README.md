# OmniSpace CYD firmware 0.3.2

[中文联调指南](../../docs/guides/hardware-setup.md) · [MQTT 原型协议](../../docs/architecture/mqtt-protocol.md) · [系统架构](../../docs/architecture/overview.md)

This is a laboratory room-node MVP. HA and Mosquitto run on the Raspberry Pi 4B / HA OS; the CYD runs only this firmware. No HA installation is performed by this project. Version 0.3.2 preserves the `qyzl.cyd.prototype/1` wire schema, implements Component Protocol Extension 1, and stores a user-set OTA password in NVS. Hello and state telemetry are non-retained so HA observes fresh device traffic; stale retained telemetry is ignored by the integration.

When no valid configuration exists, the CYD starts a temporary WPA2 setup access point and a local phone-friendly web form. Wi-Fi, TLS and MQTT run in a FreeRTOS task on core 0. MQTT work is synchronous inside that task. The protocol does not enforce an absolute command deadline.

The `cyd_gateway` environment builds firmware 0.3.2. The image is at `.pio/build/cyd_gateway/firmware.bin`; build success does not establish touchscreen behavior, stack/heap margin during TLS, MQTT interoperability, OTA behavior, or physical IR output. No firmware is uploaded by the build command.

## Build and upload

From this project directory:

```powershell
pio run -e cyd_gateway
pio run -e cyd_gateway -t upload --upload-port COMx
pio device monitor --port COMx --baud 115200
```

Replace COMx with the actual port. Build does not upload automatically. `cyd_gateway` is the default environment. Existing hardware diagnostics remain available with `pio run -e esp32dev`; upload that environment to restore the self-test firmware. Both environments share the OTA partition layout.

Only the `esp32dev` self-test disables C++ exceptions to fit BLE and Wi-Fi diagnostics into the existing 1.5 MiB slot. Keep diagnostic code free of exception handling and check the image size after dependency updates. Gateway build flags are unchanged.

## 源码导航

[main.cpp](src/main.cpp) 只转发 Arduino 的 `setup()` 和 `loop()`。[platformio.ini](platformio.ini) 控制参与编译的源文件。默认的 `cyd_gateway` 排除自检模块，`esp32dev` 定义 `CYD_SELFTEST`，只编译入口、板级代码和自检模块。

| 要改什么 | 从哪里看 |
| --- | --- |
| 引脚、触摸总线和屏幕坐标 | [board](src/board/) 供两套程序共用。TFT 驱动参数在 [platformio.ini](platformio.ini) |
| 自检菜单、SD 卡、音频、Wi-Fi 和 BLE 扫描 | [diagnostics/selftest.cpp](src/diagnostics/selftest.cpp) 处理界面，[probes.cpp](src/diagnostics/probes.cpp) 执行检测 |
| 网关启动顺序、跨任务状态 | [gateway/gateway.cpp](src/gateway/gateway.cpp) 和 [status.cpp](src/gateway/status.cpp) |
| 配置字段校验、NVS 读写 | [config/validation.h](src/config/validation.h) 和 [settings.cpp](src/config/settings.cpp) |
| 手机配网页面、恢复热点、USB 命令 | [provisioning](src/provisioning/) |
| OTA 密码和升级路由 | [ota/updater.cpp](src/ota/updater.cpp) |
| Wi-Fi 重连、NTP、TLS、MQTT 订阅和定时上报 | [network/connection.cpp](src/network/connection.cpp) |
| MQTT 消息与回执、会话和去重 | [protocol/messages.cpp](src/protocol/messages.cpp) 处理收发，[session.cpp](src/protocol/session.cpp) 判断命令是否可执行 |
| 指示灯、红外学习、发射和 HA 控件 | [components](src/components/) 中的 `indicator`、`infrared`、`ir_transmit` 和 `ir_model` |
| 网关状态、诊断和设置页 | [ui/display.cpp](src/ui/display.cpp) |

Arduino 主循环处理串口、HTTP、OTA、触摸和绘制。网络任务独占 MQTT 客户端、控制器会话和红外收发。界面从 `status::read()` 和 `portal::read()` 取副本，释放锁后绘制。配网和红外共用 NVS，存储模块串行访问 `qyzl-cyd` 命名空间。网络配置保存后重启生效。

新增红外动作时，同时检查 [HA 能力声明](src/components/ir_model.cpp)、[参数校验](src/components/ir_values.h)、[命令处理](src/components/infrared.cpp)和[协议文档](../../docs/architecture/mqtt-protocol.md)。`ir_slots` 按原有的 8 个定长结构保存，修改字段布局前要安排旧数据迁移。

## 本机回归测试

在 `firmware/cyd/` 运行以下命令。第二步使用 Python 3 和支持 C++11 的 `g++`，也可通过 `CXX` 指定兼容编译器的路径。脚本复用网关安装的 ArduinoJson，所有编译产物都在 `.pio/`。

```powershell
pio run -e cyd_gateway -e esp32dev
python test/run.py
```

[会话测试](test/session.cpp)检查身份字段、心跳过期、房间版本、重复命令和缓存淘汰。[其余测试](test/native.cpp)覆盖配网字段、OTA 密码长度、触摸映射、红外参数和 HA 组件数据。硬件行为按[联调清单](../../docs/guides/hardware-setup.md#联调记录)验证。

## OTA status

The partition table now has `otadata` and two 1.5 MiB app slots, with 960 KiB left for unused SPIFFS storage. The first firmware using this table must be installed over USB/serial so the partition table is migrated. The OTA0 slot starts at `0x10000`, matching PlatformIO's serial upload offset. The setup server exposes `/update` only while station Wi-Fi is connected. Basic authentication uses username `cyd` and a user-set password stored in NVS; set it at `/ota-password` during first setup, then use the device's LAN IP and `http://<device-ip>/update`. The password remains after reboot. To recover a forgotten password, connect USB serial at 115200 and send `ota reset CONFIRM`, then set a new password at `/ota-password`. OTA writes the inactive app slot and reboots into it. Keep USB recovery available: this prototype does not verify signed firmware, provide a production trust chain, or prove automatic rollback after a faulty image. Do not expose this HTTP updater outside a trusted LAN.

## USB provisioning

The project monitor enables the `send_on_enter` filter and LF line endings, so typed input is sent when you press Enter. Start it with `pio device monitor --port COM8 --baud 115200`. The firmware accepts `help`, `status`, `reboot`, and `erase CONFIRM`. `status` never prints credentials. Erase affects only the `qyzl-cyd/config` NVS key.

Send configuration as one JSON line, at most 6144 characters. These are placeholders, not real credentials:

```json
{"op":"configure","ssid":"YOUR_2G4_WIFI","wifi_password":"YOUR_WIFI_PASSWORD","host":"192.168.1.10","ntp_server":"192.168.1.1","port":1883,"user":"cyd-node-01","password":"REPLACE_WITH_RANDOM_PASSWORD","controller_id":"pi-controller-01","binding_token":"REPLACE_WITH_AT_LEAST_32_RANDOM_CHARS","lab_plain":true}
```

Create the Broker account and per-node topic ACL first. The HA MQTT account must be authorized for the controller/config/cmd and telemetry topics. Configuration is saved in NVS, followed by a reboot. Do not put real provisioning JSON in source control, terminal recordings, screenshots or shared logs. NVS is not encrypted by this prototype; local physical access can expose credentials.

For TLS, set `lab_plain:false`, port to the Broker's TLS port, and add `ca` containing the CA PEM with newline escapes. Broker certificate hostname/IP must match `host`. The node does not use `setInsecure`. `ntp_server` must name an actual reachable time service; HA OS/Mosquitto is not assumed to be an NTP server. TLS connection waits for a plausible system time. Plain mode is strictly for onboard LED laboratory testing.

## Phone setup

With no valid configuration in NVS, the display shows a setup AP name and random password; the same values are printed to USB serial whenever the AP starts. Connect a phone to that AP and open `http://192.168.4.1/`. Wi-Fi is the only required section: leave every MQTT field empty to save Wi-Fi first. On reboot, the CYD starts AP+STA and its recovery page before calling `WiFi.begin()`. It keeps the AP available until the station connection succeeds, then shuts the AP down. The same setup form stays available at the CYD's LAN address, shown on the display and printed to USB serial, so MQTT and HA binding can be added later from a phone on the same LAN. If the saved network later becomes unavailable, the CYD starts its protected AP and local recovery page again; it shuts the AP down after reconnecting. The random AP password is stored separately in NVS and reused across setup/recovery AP starts; a full NVS erase generates a new password. To complete binding, fill all MQTT fields together; partial MQTT details are rejected. An empty Wi-Fi SSID on a later visit preserves the saved SSID, and an empty password preserves the saved password unless the clear-password checkbox is selected. The node writes the existing `qyzl-cyd/config` NVS value. The local form uses HTTP and is intended for a trusted home LAN, not remote provisioning. To re-enter the setup AP on an already bound unit, send `erase CONFIRM` over USB serial and reboot.

## Prototype MQTT protocol

See the [MQTT protocol reference](../../docs/architecture/mqtt-protocol.md) for topics, payloads, session rules, examples and command acknowledgements.

## Limits and hardware verification

- PubSubClient publishes at QoS 0; subscriptions request QoS 1. A successful publish return means local send, not Broker or HA acknowledgement. This is not the final QoS 1 protocol.
- Provisioning is manual, not short-code automatic pairing. Token/session checks assume trusted Broker ACL and credentials. Session transitions are not protected against a malicious authorized publisher. This laboratory firmware must not be used for safety-critical or unattended physical actuation.
- Commands use increasing session sequence, not time-based expiry. Controllers must send only fresh interactive commands. Absolute deadlines, signed pairing, offline event queues and persistent room configuration remain unimplemented.
- The local [OTA updater](#ota-status) is implemented. Verify upgrades and recovery on the target board before relying on it. This prototype does not verify firmware signatures.
- TCP/TLS/MQTT work runs on the network task. Synchronous connection attempts can delay other network work. Verify touchscreen responsiveness under load.
- English UI avoids claiming unprovided Chinese font support. Touch mapping is inherited from the self-test and needs physical calibration. The TFT library warning about its optional touch API is expected: this firmware drives the separate XPT2046 bus itself.
- Settings page currently shows provisioning instructions; it does not offer a Wi-Fi keyboard or factory reset touch control.
- IR supports learning, slot replay, raw waveforms and selected protocol encoders. The eight-slot blob alone occupies 16,512 bytes before NVS overhead. Check the save result and verify persistence after reboot, especially with a large TLS configuration. Long waveforms and many occupied slots can also push a telemetry message beyond the 4,096-byte payload limit.

Verify on board: screen orientation/colors, bottom touch tabs, serial configure/save/reboot, Wi-Fi reconnection, MQTT account rejection, controller expiry, duplicate ID and sequence rejection, invalid configuration, node restart with new boot ID, and 24-hour memory/restart stability. Compilation alone does not establish these results.
