# OmniSpace · 全域智联

OmniSpace 用 Home Assistant（HA）管理家庭设备，通过 MQTT 连接各房间的 CYD 网关。可以先在浏览器里试跑跨房间联动，再用实物网关验证通信和控制效果。

**[浏览器演示](demo/README.md) · [隔离客厅实验](ha-dev/docs/AIR.md) · [实物联调](docs/guides/hardware-setup.md) · [编译 CYD 固件](firmware/cyd/README.md#build-and-upload) · [文档导航](docs/README.md)**

## 现在可以做什么

| 模块 | 进度与使用范围 |
| --- | --- |
| [浏览器 Demo](demo/) | 查看空间孪生与真实户型审批稿，模拟入户联动、单网关离线和红外验收。离线包可独立运行。 |
| [HA 私有开发快照](ha-dev/) | 在隔离的 HA Core 中体验数字房屋、设备卡片、独立三维模型和客厅联动。包含测试与示例。 |
| [HA 公开集成](integrations/ha-quanyu-zhilian/) | 负责网关接入、房间与实体管理、命令回执和本地红外库。通过 HACS 独立发布。 |
| [CYD 固件](firmware/cyd/) | 实验室原型，已有 MQTT、板载指示灯、红外收发和 OTA 代码。设备响应和升级结果需要实机验证。 |
| [主动式助手](docs/product/roadmap.md) | 需求讨论中。首个候选场景是用户开启洗澡模式后，按授权准备卧室。 |

**实物测试请保持有人在场。** 当前 CYD 原型不用于无人值守控制。红外发射回执只能说明网关报告已发射，无法证明空调已经开机。

## 体验隔离客厅

从 [设备与空间说明](ha-dev/docs/AIR.md) 查看环境要求。配置好 WSL 中的隔离 HA Core、Mosquitto 和 Windows Node 后，运行 [start-living-room.cmd](ha-dev/start-living-room.cmd)。使用终端给出的临时账号进入「设备与空间」，从传感器详情定位到客厅，在模拟设置中让空气变干。示例使用模拟设备，不连接现场。

- [住宅编辑](ha-dev/docs/MERCADO.md)、[桌面放置](ha-dev/docs/TABLETOP.md)、[按茶几上的灯执行自动化](ha-dev/docs/RELATION.md)
- [浏览器演示](demo/README.md)在构建时复用 `ha-dev/` 的空间视图和模型。运行离线演示包时不需要启动 HA 或 WSL。
- 私有快照中的历史文档沿用原工作区路径，复跑时以本仓库的 `ha-dev/` 为集成目录。

## 下载完整源码

只看演示包可以跳过这一步。开发时请连同 HA 子模块一起克隆。

```bash
git clone --recurse-submodules https://github.com/MTJJ-z/OmniSpace.git
cd OmniSpace
```

已有仓库时，先保存本地改动，再更新主仓库和它记录的集成版本。

```bash
git pull
git submodule update --init --recursive
```

`ha-dev/` 随本仓库保存，由开发者手动更新。公开集成和 HACS 版本由[独立仓库](https://github.com/MTJJ-z/ha-quanyu-zhilian)维护。[同步工作流](.github/workflows/sync-ha-integration.yml)每小时检查公开集成的 `main` 分支，仅在主仓库 `main` 更新子模块引用，也可手动触发。它不会覆盖私有快照。

## 继续阅读

- [首次运行](docs/guides/quick-start.md)按演示包、源码、隔离客厅和实物给出操作步骤。
- [系统架构](docs/architecture/overview.md)说明一条命令如何送达设备、如何判断结果。
- [开发与协作](CONTRIBUTING.md)列出目录迁移、构建检查和提交约定。
