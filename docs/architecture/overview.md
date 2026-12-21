# 系统架构

Home Assistant（HA）保存房间和实体的关系，自动化决定何时触发动作。全域智联集成负责校验网关状态、发送命令并等待回执。CYD 负责本房间的硬件操作。

```mermaid
flowchart TD
    U["用户"] --> HA["Home Assistant"]
    U -.-> A["主动式助手（规划中）"]
    A -.-> HA
    HA --> N["其他 HA 设备"]
    HA --> I["全域智联集成"]
    I <--> B["MQTT Broker"]
    B <--> G["各房间的 CYD 网关"]
    G --> D["指示灯、红外发射器等"]
```

[浏览器 Demo](../../demo/README.md)在浏览器里模拟事件、状态和回执，运行时不连接现场的 HA、Broker 或网关。图中虚线表示规划中的助手入口。

## 一条命令如何执行

1. **发现和绑定。** CYD 连接 Broker 后上报自身标识、启动标识和组件能力。集成从 HA 的区域（Area）取得房间信息。
2. **准备控制。** 集成发送会话心跳和房间配置。网关在线与控制就绪分别显示，收到配置回执后才能控制。
3. **执行和反馈。** 集成向目标网关发送带唯一标识的命令。网关检查会话、序号和配置版本后执行，返回结果。
4. **解释结果。** 集成等待回执超时会报告结果未知，不自动重发。红外发送的 `transmitted_only` 只证明网关报告已发射。要确认电器状态，需要设备回读或现场观察。

## 协议和实现

- [MQTT 原型协议](mqtt-protocol.md)记录消息主题、字段和示例。
- [组件协议扩展](https://github.com/MTJJ-z/ha-quanyu-zhilian/blob/main/docs/COMPONENT_PROTOCOL.md)由集成仓库维护。要核对当前固定版本，请在初始化子模块后查看 `integrations/ha-quanyu-zhilian/docs/COMPONENT_PROTOCOL.md`。
- [硬件联调](../guides/hardware-setup.md)从一块网关和板载指示灯开始验证。
