# OmniSpace CYD firmware 0.3.2

This is a laboratory room-node MVP. HA and Mosquitto run on the Raspberry Pi 4B / HA OS; the CYD runs only this firmware. No HA installation is performed by this project. Version 0.3.2 preserves the `qyzl.cyd.prototype/1` wire schema, implements Component Protocol Extension 1, and stores a user-set OTA password in NVS. Hello and state telemetry are non-retained so HA observes fresh device traffic; stale retained telemetry is ignored by the integration.

When no valid configuration exists, the CYD starts a temporary WPA2 setup access point and a local phone-friendly web form. The setup server and USB provisioning stay on Arduino's UI loop. Wi-Fi/TLS/MQTT run in a dedicated FreeRTOS task on core 0; shared display state is copied under a recursive mutex before rendering. This keeps socket connection waits out of the UI loop, but the firmware is still a prototype: MQTT work is synchronous inside its own task, and the protocol does not enforce an absolute command deadline.

The `cyd_gateway` environment builds firmware 0.3.2. The image is at `.pio/build/cyd_gateway/firmware.bin`; build success does not establish touchscreen behavior, stack/heap margin during TLS, MQTT interoperability, OTA behavior, or physical IR output. No firmware is uploaded by the build command.

## Build and upload

From this project directory:

```powershell
pio run -e cyd_gateway
pio run -e cyd_gateway -t upload --upload-port COMx
pio device monitor --port COMx --baud 115200
```

Replace COMx with the actual port. Build does not upload automatically. `cyd_gateway` is the default environment. Existing hardware diagnostics remain available with `pio run -e esp32dev`; upload that environment to restore the self-test firmware. Both environments share the OTA partition layout.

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

Use `status` or DIAG on the display to get `gateway_id` and current `boot_id`. The topic prefix is:

```text
qyzl/prototype/v1/gateway/<gateway_id>/
```

This deliberately differs from the final architecture draft. Every inbound JSON includes:

```json
{"schema":"qyzl.cyd.prototype/1","gateway_id":"cyd_REPLACE","boot_id":"REPLACE_CURRENT_BOOT","controller_id":"pi-controller-01","binding_token":"REPLACE_TOKEN"}
```

Add the following fields and send to the relevant topic. All controller/config/cmd messages MUST be non-retained. Use clean controller sessions; never replay offline controls.

| Topic suffix | Additional fields / effect |
| --- | --- |
| `controller` | `session_id` (8–64 characters), `sequence` (unsigned integer). Start a new session at 1 and increment every heartbeat, every 10 seconds. After 30 seconds without a heartbeat, commands are rejected. Changing session at sequence 1 resets command sequence and duplicate cache. |
| `config` | Same session_id, `config_revision` (positive integer), `room` (max 32 bytes). Revision must increase; repeat identical revision/name is accepted. Room config is RAM only, so resend after each node reboot. |
| `cmd` | Same session_id, unique `command_id` (max 64 bytes), increasing `command_seq`, current `config_revision`, `target`, `action`, `parameters`. |
| `hello` | Node publishes firmware, capabilities, boot ID and transport after connection. Non-retained. |
| `state` | Non-retained heartbeat every 10 seconds; includes uptime, memory, RSSI, reset reason, room, controller active, output level, and any component states. |
| `ack` | Non-retained result for a command; `executed` confirms the reported action result, not independent physical verification. |
| `config_ack` | Revision and validation error, with `persisted:false`. |
| `availability` | Retained online, with Broker LWT offline. Broker reachability and HA activity are separate. |

Example full command after heartbeat and configuration:

```json
{"schema":"qyzl.cyd.prototype/1","gateway_id":"cyd_REPLACE","boot_id":"REPLACE_CURRENT_BOOT","controller_id":"pi-controller-01","binding_token":"REPLACE_TOKEN","session_id":"session-0001","command_id":"led-0001","command_seq":1,"config_revision":1,"target":"onboard.rgb","action":"set_indicator","parameters":{"color":"green"}}
```

Supported fixed commands are `set_indicator` target `onboard.rgb` with `off/red/green/blue`, and `request_diagnostics` target `gateway`. IR components are declared through Component Protocol Extension 1; their commands are `ir.receive_start`, `ir.receive_stop`, and `ir.send_raw` on the advertised component targets. Captures are reported in the `ir.signal` component state; raw durations are bounded to the generic command parameter range. Duplicate IDs are cached for 32 commands in RAM; the same ID with different action/target/parameters/revision is rejected. Evicted old sequence numbers are rejected. No automatic retry is implemented; lost ACK means unknown result.

## Limits and hardware verification

- PubSubClient publishes at QoS 0; subscriptions request QoS 1. A successful publish return means local send, not Broker or HA acknowledgement. This is not the final QoS 1 protocol.
- Provisioning is manual, not short-code automatic pairing. Token/session checks assume trusted Broker ACL and credentials. Session transitions are not protected against a malicious authorized publisher. This laboratory firmware must not be used for safety-critical or unattended physical actuation.
- Commands use increasing session sequence, not time-based expiry. Controllers must send only fresh interactive commands. Absolute deadlines, signed pairing, offline event queues, persistent runtime config and OTA remain unimplemented.
- Synchronous TCP/TLS/MQTT connections can briefly pause touch/UI. Socket and TLS handshakes have timeouts, but this is not a fully nonblocking transport.
- English UI avoids claiming unprovided Chinese font support. Touch mapping is inherited from the self-test and needs physical calibration. The TFT library warning about its optional touch API is expected: this firmware drives the separate XPT2046 bus itself.
- Settings page currently shows provisioning instructions; it does not offer a Wi-Fi keyboard or factory reset touch control.
- IR receive capture and raw transmit are implemented. Zigbee, BLE scan, SD writes, audio playback, cloud dependency and external device adapters are not advertised.

Verify on board: screen orientation/colors, bottom touch tabs, serial configure/save/reboot, Wi-Fi reconnection, MQTT account rejection, controller expiry, duplicate ID and sequence rejection, invalid configuration, node restart with new boot ID, and 24-hour memory/restart stability. Compilation alone does not establish these results.
