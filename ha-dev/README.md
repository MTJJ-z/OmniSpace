# 全域智联 Home Assistant 集成 0.3.3

这是与 OmniSpace CYD 固件 `qyzl.cyd.prototype/1` 配套的集成。可选的 Component Protocol Extension 1 允许固件声明通用组件，集成据此创建实体并校验命令；旧固件继续使用原有固定实体。组件协议见 [`docs/COMPONENT_PROTOCOL.md`](docs/COMPONENT_PROTOCOL.md)。

[双击启动隔离客厅](start-living-room.cmd) · [设备卡、三维模型、客厅联动与故障体验](docs/AIR.md) · [连续操作录像](docs/air/first.webm)

## 安装

### 通过 HACS 安装

1. 在 HACS 的集成页面打开右上角菜单，选择“自定义存储库”。
2. 填入 `https://github.com/MTJJ-z/ha-quanyu-zhilian`，类别选择“集成”，然后添加。
3. 搜索并下载“全域智联”，重启 Home Assistant。

重启后，前往“设置 → 设备与服务 → 添加集成”，搜索“全域智联”。

已安装时，在 HACS 打开“全域智联”，更新或重新下载版本 `v0.3.3`，再重启 HA。
HACS 使用发布附件 `quanyu_zhilian.zip`，一次下载代码和完整本地红外库。
下载完成后可断开公网，红外查询和调用继续在局域网内运行。

### 手动安装

将 `custom_components/quanyu_zhilian` 复制到 HA OS 的 `/config/custom_components/quanyu_zhilian`，然后重启 Home Assistant。MQTT 集成必须已配置并连接到 CYD 使用的同一 Broker。工程不修改 HA Core 或 HA OS。

也可解压 `dist/quanyu_zhilian-0.3.3.zip`，将其中的 `custom_components` 目录合并到 `/config`。安装包包含集成源码、本地红外数据库和来源说明，不包含测试缓存或凭据。运行 `python build_release.py` 可重新生成手动安装包、HACS 安装包及 SHA256。

## 添加网关

1. 通过 USB 串口配置 CYD。`gateway_id` 可从屏幕 DIAG 页或串口 `status` 读取。
2. 在 Broker 中创建 CYD 独立账户及 topic ACL。此固件用人工预置账号和 token，不支持自动短码配对。
3. 在 HA 中添加“全域智联”集成，输入 gateway ID、固件内相同的 `controller_id` 和 `binding_token`，并选择房间 Area。
4. 集成订阅 hello/state/ack/config_ack/availability，完成控制器心跳与房间配置 ACK 后才开放控制实体。

网关 ID 格式为 `cyd_` 加 12 位小写十六进制字符。令牌需为 32 至 128 字节，且和固件配置完全一致。房间名限制为 32 UTF-8 字节；超长时集成会拒绝控制，不会截断名称。

## 实体

- 在线、控制就绪、固件、运行时间、RSSI、堆内存、重启原因、传输模式、最后通信及配置/命令结果。
- 板载 RGB 选择器和诊断请求按钮。命令只发送一次并等待回执；5 秒无回执报告 `RESULT_UNKNOWN`，不会自动重发。
- 通用组件实体由固件 hello 描述动态创建。无必填参数的命令作为按钮；带参数的命令通过 `quanyu_zhilian.execute` 服务调用。实体状态、属性、命令和参数校验由固件的通用组件描述驱动，不包含红外专用 HA 逻辑。
- RGB 状态的置信度是 `output_level_only`，代表固件设置的 GPIO 输出状态，不代表肉眼或外部设备反馈。

设备 Area 是房间权威来源。添加时可预选 Area；之后修改设备的 Area 会同步房间名称到 CYD。Area 名称无法通过 UTF-8 长度校验时，配置同步会停止并显示错误。

## 空间孪生

源码版已支持[无页面的首房配置、查询和 HA 自动化](docs/FIRST_ROOM.md)。书桌和灯的摆放关系随 v1 保存，设备归属与温度来源直接使用 HA Area。可用[独立样例](examples/first_room/)在临时 Core 和本地 Broker 复现，不需要 CYD 或浏览器。

加载当前源码版集成后，管理员可从 HA 侧栏进入「空间孪生」(`/quanyu-space-twin`)。首次打开会提示配置模型。管理员可通过 HA WebSocket 导入完整的 v1 模型 JSON，再刷新页面查看空间、点选设备并读取 HA 实时状态。导入请求、坐标约定和夹具见[空间模型契约](custom_components/quanyu_zhilian/data/spatial-model-contract.md)。

空间结构和设备锚点保存在 HA Store 中，实时状态仍由 HA 管理。三维视图用本地 Three.js 绘制几何代理，glTF 引用可存储，文件加载待实现。

## 安全边界和已知限制

- 该原型协议没有遥测签名。集成按 MQTT ACL 作为信任边界，并校验 schema、gateway ID、boot ID、消息序号和会话。必须给每台 CYD 单独账户并限制其 topic；禁止让不可信客户端发布到网关 topic。
- Broker retained 的 hello/state/ACK 会被忽略。CYD 0.1.4 起以非 retained 方式周期发送 hello/state，让配置探测能识别新鲜在线设备；旧 retained 状态仍不能让设备显示在线。
- HA 每 10 秒发送控制器心跳，超过 30 秒的遥测视为离线。Broker 在线状态和网关在线状态分开处理。
- HA MQTT API 的 QoS 1 发布调用不返回设备执行 ACK；集成只以固件 `ack` 为准。命令不 retained。当前固件没有设备侧绝对截止时间；集成不自动重发未知结果的命令。仅在可信本地网络测试红外收发。
- 固件当前 uplink 是 QoS 0，配置只保存在 RAM，重启后必须由集成重新同步。不能据此宣称控制达到端到端 QoS 1。
- 绑定令牌随出站 MQTT 消息发送，Broker ACL 和 TLS 保护链路是必要条件。实验固件明文 MQTT 仅限隔离环境实验；不得用于真实设备控制。
- 集成本身不记录 payload。HA MQTT 的 DEBUG 日志可能包含完整出站消息和令牌；避免在真实令牌环境启用该日志或将日志公开。诊断导出隐藏绑定令牌、网关 ID、控制器 ID 和初始 Area ID。
- 配置流程需要网关在线并在 25 秒内完成状态与配置 ACK。未知 schema 会被拒绝。
- Component Protocol Extension 版本为 1。后续增加兼容组件可仅升级固件；引入新实体平台或新参数类型时需要升级集成。没有凭据重配界面或自动发现；修改令牌/控制器 ID 暂需删除集成并按新固件配置重新添加。删除集成不会清除 CYD 的 NVS 或 Broker 账户。

## 开发验证

状态机测试（仅使用 Python 标准库）：

```powershell
python -m unittest discover -s tests -v
python -m compileall -q custom_components tests
```

完整 Home Assistant 运行时集成测试需在和树莓派相同 Core 版本的 HA 开发环境中执行。当前工作区没有树莓派已安装 Core 版本信息，`G:\HA\core-dev` 的 `2026.11.0.dev0` 是开发快照，不代表设备版本。

隔离 Core 2026.12.2 已验证源码加载、原生 MQTT 模拟实体、模型读写和房间自动化，见[测试记录](docs/FIRST_ROOM.md)。CYD 绑定配置流程、树莓派 Broker/CYD 端到端控制、上板断线恢复和长时间运行仍待现场验证。

HA 现场联调顺序：确认 Core 版本及 MQTT 配置 → 安装集成并重启 → 添加已配网 CYD → 查看 Area/控制就绪 → 选择绿灯并观察 GPIO/实物输出 → 断开节点及 Broker 检查 unavailable/结果未知 → 重启节点和 HA 检查重新握手。必须区分状态机测试通过、GPIO 回执和实物输出三种证据。
# Offline infrared library (0.3.0)

The installation now includes the full Flipper-IRDB snapshot at
`d126fb1b6f1e114c52b4a8c19839ea65e3a9c24d`: 8,901 profiles and 301,915 signals.
Search and inspect it entirely offline through `quanyu_zhilian.ir_search` and
`quanyu_zhilian.ir_inspect` in Developer Tools → Actions. Compatible raw records
can be sent once with `quanyu_zhilian.ir_send`. Stored coverage is broader than
the current CYD transmitter's format and timing support; unsupported entries
remain searchable and are explicitly rejected on send, never truncated.

Copy the integration's complete `data/` directory along with the Python files.
No Internet access or extra Python packages are needed on HAOS.
See [offline installation and examples](docs/OFFLINE_IR_LIBRARY.md), including
source revision, original licensing notice, and current transmission limits.

## 数字房屋 · 隔离软件验收

- [双房统一对象与 F–J](docs/TWO_ROOMS.md) · [HA 面板编辑](docs/HOUSE_UI.md) · [湿度与门磁](docs/OBSERVATIONS.md)
- [已有住宅参考接入](docs/REFERENCE.md) · [设备放置关系](docs/ATTACHMENT.md) · [跨房查询与复现](docs/QUERY.md)
- [全流程运行记录](docs/query/core.json) · [隔离 Core 日志](docs/query/core.log) · [组件测试](docs/query/unit.log)
- [Mercado 原图与可编辑住宅 K–N](docs/MERCADO.md) · [坐标叠合](docs/mercado/overlay.html) · [第八期完整回归](docs/mercado/core.json)
- [茶几桌面点选灯位](docs/TABLETOP.md)
- [HA 按房间与茶几关系开灯 O–Q](docs/RELATION.md)

运行环境为临时 HA Core、Mosquitto 和模拟实体，未发布或部署。原图保留只读三维入口，显式创建的副本可在平面和三维共用同一份摆放数据。
