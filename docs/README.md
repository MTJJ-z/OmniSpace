# 全域智联文档

| 想做什么 | 从这里开始 |
| --- | --- |
| 在 Windows 上试一次开门联动 | [首次运行](guides/quick-start.md) · [演示路线](../demo/README.md#演示路线) |
| 从设备卡片进入隔离客厅 | [环境准备](../ha-dev/docs/FIRST_ROOM.md) · [设备与空间](../ha-dev/docs/AIR.md) |
| 查看住宅模型和自动化示例 | [住宅编辑](../ha-dev/docs/MERCADO.md) · [桌面放置](../ha-dev/docs/TABLETOP.md) · [灯具联动](../ha-dev/docs/RELATION.md) |
| 接入一块真实的 CYD | [硬件联调](guides/hardware-setup.md) · [固件配置与升级](../firmware/cyd/README.md) |
| 修改 CYD 固件 | [源码导航](../firmware/cyd/README.md#源码导航) · [本机回归测试](../firmware/cyd/README.md#本机回归测试) |
| 理解 HA、MQTT 和网关的分工 | [系统架构](architecture/overview.md) · [MQTT 原型协议](architecture/mqtt-protocol.md) |
| 查看产品目标和验收条件 | [需求与路线图](product/roadmap.md) |
| 追溯主动式助手的设计取舍 | [需求对照与冲突分析](discussions/proactive-assistant.md) |
| 改代码或迁移旧工作区 | [开发与协作](../CONTRIBUTING.md) |

## 如何维护文档

组件的构建命令和参数跟随各自的 README。跨组件的流程放在 `guides/`，通信约定放在 `architecture/`。将尚未确定的建议保存在 `discussions/`，达成共识后再更新 `product/`。保留历史讨论引用的提交版本，便于复查当时的依据。
