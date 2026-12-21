# MQTT 原型协议

本文记录 CYD 固件 `0.3.2` 使用的 `qyzl.cyd.prototype/1` 消息格式。先按[硬件联调指南](../guides/hardware-setup.md)完成绑定。下方示例中的标识和令牌均为占位值。

## 主题与消息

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

## 命令与组件

以下字段来自[命令分发](../../firmware/cyd/src/protocol/messages.cpp)和[红外组件声明](../../firmware/cyd/src/components/ir_model.cpp)。红外使用组件协议扩展 1，控制端按 `hello.components` 中的声明生成控件。

| `target` | `action` | `parameters` |
| --- | --- | --- |
| `onboard.rgb` | `set_indicator` | `color` 取 `off`、`red`、`green` 或 `blue` |
| `gateway` | `request_diagnostics` | `{}` |
| `ir.capture` | `ir.capture.set` | `enabled` 为布尔值。开启后最多学习 30 秒 |
| `ir.library` | `ir.slot.select` | `slot` 为字符串 `"1"` 至 `"8"`，选择学习和查看波形的槽位 |
| `ir.slot.N` | `ir.slot.send` | `{}`，例如 `ir.slot.1`。仅已保存信号的槽位显示为按钮 |
| `ir.signal` | `ir.send_raw` | `frequency_khz` 为 30–60，`duty_cycle` 为 20–50，`raw` 为 2–500 个交替的发射、间隔时长，单位为微秒 |
| `ir.signal` | `ir.send_parsed` | `protocol`、`address`、`command`、`bits`。字段范围随[协议编码](../../firmware/cyd/src/components/ir_transmit.cpp)而变，传入整数 `vendor_data` 会返回 `UNSUPPORTED_VENDOR_DATA` |

发送原始波形时，每段至少 100 微秒，发射段最多 65,535 微秒，间隔段最多 1,000,000 微秒。学习时每段接受 100–30,000 微秒，波形保存在当前槽位。查看 `component_states.ir_signal.attributes` 中的 `slot`、`capture_id` 和 `raw`。其中 `frequency_assumed: true` 表示使用预设的 38 kHz。

网关在内存中记录最近 32 条已执行命令。重发相同 ID 时，动作、目标、参数序列化结果和配置版本必须一致。匹配时只返回回执，不会再次操作硬件。记录被淘汰后，旧序号将被拒绝。切换会话会清空命令记录，保留当前房间版本。丢失回执时结果未知，控制端不应自动重试。

## 如何解读回执

网关的 `availability` 表示 Broker 连接状态。控制就绪还取决于会话心跳和房间配置。固件上行发布使用 QoS 0，订阅请求 QoS 1。重启后需要重新同步房间配置。

集成超时会将命令标为结果未知。红外发送回执 `transmitted_only` 也不能单独证明电器响应。参见[组件协议扩展](https://github.com/MTJJ-z/ha-quanyu-zhilian/blob/main/docs/COMPONENT_PROTOCOL.md)和[固件限制](../../firmware/cyd/README.md#limits-and-hardware-verification)。
