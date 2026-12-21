# 第四期 · 湿度与门磁

2026-12-15，复用 HOUSE_UI.md 的环境。从集成根运行 `wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe`。标准输出与日志见 observations/core.json 和 core.log，后端与前端版本摘要在 environment、UI.sources。

在 HA 区域设置选择湿度传感器。房间 humidity_entity_id 和设备 humidity_entity_ids 引用同一个 observations 条目。有效范围为 0 到 100 %。在门或窗的 openings 行配置可选 contact_entity_id，使用所属一侧区域内相应类型或 opening 类的 binary_sensor。每个开合源只关联一个开口。true 表示开启，false 表示关闭，null 表示未知。结构 connected 仅说明存在连通门。双房面板打开时，来源变化自动回读，状态由 HA 实时推送。

将 examples/first_room/humidity.yaml 作为自动化列表示例，按实验实例调整区域与执行灯。事件 quanyu_zhilian_room_humidity 仅转发同一区域有效来源的连续有效变化。自动化仅引用 study 和 60% 阈值，未引用探头 ID。

|测试|实测及 observations/core.json 中的 observations 字段|
|---|---|
|两路复用|initial 显示 45% 和门关闭，first 记录 45→65，second 记录换源后 50→68。两次追踪 parent_id 均匹配观测 context_id，各有一次 OFF 和模拟状态回读|
|异常与恢复|offline 两值为空，recovery 恢复到 77% 和开启。switched 直接选 70% 高值与已关闭的新门磁。旧探头越阈未新增命令，isolated 显示新探头 50% 和新门磁开启。invalid 为不存在的门磁拒写|
|浏览器|ui_offline、ui_open 在双方点击同一扇门，分别均显示未知和开启。湿度缺测与 68% 一致，见 unknown.png、opened.png|

同轮回归 A–J、浏览器编辑、旧住宅。未接现场。

## 同期返修 · 打开面板时换源

旧版只订阅状态，详情页仍按初次读取的实体 ID 取值。双房面板现在监听 HA 区域、设备、实体注册表和模型保存成功通知。模型通知不含数据。订阅建立后补读一次，相关配置变化时先撤下旧读数，合并 100 毫秒内的通知，再通过原管理员 get 回读。状态变化沿用 HA 推送，无定时轮询。过期响应丢弃，断线时清空读数，重连时重新核对。回读失败提示刷新。

只切换房间温湿度和开口的观测引用，保留打开时的模型作为保存冲突检查依据。外部几何、成员等变化仍需主动刷新，刷新前请先保留草稿。

2026-12-16，在集成目录执行 `wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe --attach`。独立登录的两个浏览器页面和外部管理连接共同验证，详见 observations/live.json 的 observations.live_review、live_sample 和 live.png。全程未刷新或重开详情。

|动作|门详情实测|
|---|---|
|初始|B 温度 21°C、B 湿度 68%、B 门磁开启|
|仅换温度|A 温度 23°C，湿度、开合保持 B|
|再换湿度|A 湿度 38%，门磁仍为 B 开启|
|仅换门磁|A 门磁关闭|
|旧温度升至 30°C、旧湿度变为 56%、旧门磁关闭再开启|仍为 A 的 23°C、38%、关闭，额外控制命令为 0|

另一页 X 输入 0.61，换源后仍为 0.61，提交旧模型被拒且输入保留。J.guest_get_set 三项非管理员访问均被拒。A–J、原住宅、依附和跨房查询同轮运行通过。过程见 observations/live.log，36 项单元测试见 observations/live-unit.log。日志中有预期的权限拒绝、临时 Core 的自定义集成与关停警告、既有 SQLite 资源警告。测试使用回环 HA Core 与模拟 MQTT 设备，未验证现场。

共享登录的双标签初测在读数与冲突断言后出现一次无详情的浏览器 Object 异常。保留零异常断言，增加异常诊断后复跑通过，未能定位首次异常成因。该次结果见 observations/shared.json、shared.log。复现共享登录分支可从集成根在 WSL 下运行以下命令。

```bash
QYZL_SHARED_TAB=1 WSLENV=QYZL_SHARED_TAB/w:$WSLENV bash examples/first_room/verify.sh --two --ui --observe --attach
```
