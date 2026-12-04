# OmniSpace · 全域智联

OmniSpace 的统一入口。这里可以找到各组件的源码、构建说明和发布入口。

| 目录 | 内容 |
| --- | --- |
| [ha-quanyu-zhilian/](ha-quanyu-zhilian/) | Home Assistant 集成、离线红外库和协议。源码与 HACS 发布由 [独立集成仓库](https://github.com/MTJJ-z/ha-quanyu-zhilian) 管理。 |
| [demo/](demo/) | 基于 Home Assistant 官方演示扩展的浏览器模拟。 |
| [firmware/](firmware/) | CYD 网关 PlatformIO 工程。 |

集成代码在独立仓库提交和发布。OmniSpace 用 Git 子模块记录所用的集成提交，GitHub Actions 每小时检查独立仓库的 `main` 并更新引用。[同步工作流](.github/workflows/sync-ha-integration.yml)也可以手动运行。

首次下载完整源码：

```bash
git clone --recurse-submodules https://github.com/MTJJ-z/OmniSpace.git
```

已有本地仓库时，先拉取主仓库，再取它记录的集成版本：

```bash
git pull
git submodule update --init --recursive
```
