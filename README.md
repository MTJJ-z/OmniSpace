# OmniSpace · 全域智联

OmniSpace 用 Home Assistant（HA）管理家庭设备，通过 MQTT 连接各房间的 CYD 网关。可以先在浏览器里试跑跨房间联动，再用实物网关验证通信和控制效果。

**[体验浏览器演示](demo/README.md) · [接入 Home Assistant](docs/guides/hardware-setup.md) · [编译 CYD 固件](firmware/cyd/README.md#build-and-upload) · [文档导航](docs/README.md)**

## 现在可以做什么

| 模块 | 进度与使用范围 |
| --- | --- |
| [浏览器 Demo](demo/) | 3D 空间、入户联动、单网关离线和红外验收均在浏览器内模拟。 |
| [HA 集成](integrations/ha-quanyu-zhilian/) | 负责网关接入、房间与实体管理、命令回执和本地红外库。通过 HACS 独立发布。 |
| [CYD 固件](firmware/cyd/) | 实验室原型，已有 MQTT、板载指示灯、红外收发和 OTA 代码。设备响应和升级结果需要实机验证。 |
| [主动式助手](docs/product/roadmap.md) | 需求讨论中。首个候选场景是用户开启洗澡模式后，按授权准备卧室。 |

**实物测试请保持有人在场。** 当前 CYD 原型不用于无人值守控制。红外发射回执只能说明网关报告已发射，无法证明空调已经开机。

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

HA 集成的代码和 HACS 版本由[独立仓库](https://github.com/MTJJ-z/ha-quanyu-zhilian)维护。[同步工作流](.github/workflows/sync-ha-integration.yml)每小时检查集成的 `main` 分支，仅在主仓库 `main` 更新引用，也可手动触发。

## 继续阅读

- [首次运行](docs/guides/quick-start.md)按演示包、源码和实物三种情况给出操作步骤。
- [系统架构](docs/architecture/overview.md)说明一条命令如何送达设备、如何判断结果。
- [开发与协作](CONTRIBUTING.md)列出目录迁移、构建检查和提交约定。
