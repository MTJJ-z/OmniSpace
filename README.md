# OmniSpace · 全域智联

OmniSpace 的统一入口。这里可以找到各组件的源码、构建说明和发布入口。

| 目录 | 内容 |
| --- | --- |
| [ha-dev/](ha-dev/) | 私有开发快照。包含数字房屋、设备卡片、独立三维模型、客厅联动、测试与示例。 |
| [ha-quanyu-zhilian/](ha-quanyu-zhilian/) | Home Assistant 集成、离线红外库和协议。源码与 HACS 发布由 [独立集成仓库](https://github.com/MTJJ-z/ha-quanyu-zhilian) 管理。 |
| [demo/](demo/) | 基于 Home Assistant 官方演示扩展的浏览器模拟。 |
| [firmware/](firmware/) | CYD 网关 PlatformIO 工程。 |

## 体验当前开发版

从 [设备与空间说明](ha-dev/docs/AIR.md) 查看环境要求。配置好 WSL 中的隔离 HA Core、Mosquitto 和 Windows Node 后，运行 [start-living-room.cmd](ha-dev/start-living-room.cmd)。使用终端给出的临时账号进入「设备与空间」，从传感器详情定位到客厅，在模拟设置中让空气变干。示例使用模拟设备，不连接现场。

- [住宅编辑](ha-dev/docs/MERCADO.md)、[桌面放置](ha-dev/docs/TABLETOP.md)、[按茶几上的灯执行自动化](ha-dev/docs/RELATION.md)
- [浏览器演示](demo/README.md) 单独构建，引用本仓库 ha-dev 中的三维资源。浏览器模拟与 HA 隔离体验各自独立。
- 开发版文档内原工作区的集成路径对应本仓库的 ha-dev 目录。历史验收记录对应各次测试时的版本，文档中提供复跑方法。

## 公开版本与私有开发版

ha-dev 是本仓库独立保存的开发快照，需按开发进度手动更新。公开集成继续在独立仓库提交和发布。OmniSpace 用 Git 子模块记录所用的集成提交，GitHub Actions 每小时检查独立仓库的 `main` 并更新引用。[同步工作流](.github/workflows/sync-ha-integration.yml)也可以手动运行。

首次下载完整源码：

```bash
git clone --recurse-submodules https://github.com/MTJJ-z/OmniSpace.git
```

已有本地仓库时，先拉取主仓库，再取它记录的集成版本：

```bash
git pull
git submodule update --init --recursive
```
