# 开发与协作

## 更新原有工作区

本次调整移动了几个开发入口。先保存主仓库和子模块里的本地改动，再按[下载完整源码](README.md#下载完整源码)更新。已有脚本、编辑器工程和 CI 配置要使用新路径。

| 原位置 | 新位置 |
| --- | --- |
| `discussion/README.md` | [主动式助手需求对照](docs/discussions/proactive-assistant.md) |
| `ha-quanyu-zhilian/` | [integrations/ha-quanyu-zhilian/](integrations/ha-quanyu-zhilian/) |
| `firmware/platformio.ini` | [firmware/cyd/platformio.ini](firmware/cyd/platformio.ini) |
| `demo/run.ps1` 等构建脚本 | [demo/scripts/](demo/scripts/) |
| `demo/ha-demo.patch` | [demo/patches/ha-demo.patch](demo/patches/ha-demo.patch) |

如果旧工作区已初始化过集成，先在旧路径检查 `git status`。确认子模块没有未保存的改动后，可以在拉取目录迁移前执行 `git submodule deinit -- ha-quanyu-zhilian`，拉取后再执行 `git submodule update --init --recursive`。遇到旧目录残留时先核对文件和本地提交，避免覆盖工作成果。

## 修改放在哪里

- **主仓库**维护文档、演示与固件。新目录使用小写英文，单词用连字符分隔。解释产品行为的文档以中文为主，技术名称和协议字段保留原文。
- **公开 HA 集成**在[独立仓库](https://github.com/MTJJ-z/ha-quanyu-zhilian)开发和发布。子模块通常检出固定提交。修改集成时先在独立仓库切换到开发分支，提交并发布后再更新主仓库引用。日常同步由[定时工作流](.github/workflows/sync-ha-integration.yml)完成。
- **私有 HA 快照**保存在 [ha-dev/](ha-dev/)，随主仓库手动更新。更改空间视图、模型或住宅数据时，同时验证隔离 HA 与浏览器 Demo。公开集成的同步流程不发布私有快照。
- **Demo**的界面定制在 `demo/overlay/` 和 `demo/static/`，户型参考图在 `demo/residential-reference/`。[构建脚本](demo/scripts/apply-overlay.py)将私有快照中的空间资源打入离线包。`.frontend/` 和 `site/` 都能重新生成。保留第三方许可证，发布包不加入 Git。
- **固件**用 PlatformIO 打开 `firmware/cyd/`。两个环境共用 [main.cpp](firmware/cyd/src/main.cpp)，网关由 `gateway/` 启动，硬件自检由 `diagnostics/` 启动。按[固件模块索引](firmware/cyd/README.md#源码导航)定位实现。改协议时一起核对[消息格式](docs/architecture/mqtt-protocol.md)和集成兼容性。

## 提交前验证

从主仓库根目录运行与改动相关的检查。本地运行不消耗 GitHub Actions 额度。

| 范围 | 本地命令 |
| --- | --- |
| 文档相对链接、标题和代码行号 | `python .github/scripts/check-docs.py` |
| 网关与硬件自检编译 | `pio run -d firmware/cyd -e cyd_gateway -e esp32dev` |
| 固件本机测试，先编译网关以准备依赖 | `python firmware/cyd/test/run.py` |
| Windows 演示构建 | `.\demo\scripts\run.ps1 -BuildOnly` |
| 离线 ZIP 解压和本地 HTTP 检查 | `.\.github\scripts\test-demo.ps1` |

[Repository checks](.github/workflows/checks.yml) 仅手动运行，推送和拉取请求都不会触发。默认分支收录此工作流后，有写入权限的协作者可以在 GitHub 的 **Actions → Repository checks → Run workflow** 中选择分支与检查项。默认的 `docs` 只检查文档，`firmware` 编译两套固件并运行本机测试，`demo` 在 Windows 上构建并验证演示包，`all` 运行全部三项。手动运行也会消耗仓库所有者的 Actions 额度。

演示包检查在构建成功后运行。界面改动另按[演示路线](demo/README.md#演示路线)复核交互。实物行为按[联调指南](docs/guides/hardware-setup.md)记录，注明使用的固件和集成版本。

Windows 下如果 Xtensa 编译器报 `CreateProcess: No such file or directory`，先用 `pio run -v` 查看命令长度。过深的工具链路径会让大量重复的头文件路径超出进程启动限制。可在当前终端把 `PLATFORMIO_CORE_DIR` 指向较短的可写目录，重新安装依赖后再编译。

文档、路径迁移和行为变更尽量分开提交。每次移动文件时，一起更新调用脚本、工作流和相对链接。提交前用 `git status --short` 和 `git diff --check HEAD` 检查改动，排除缓存、构建产物和凭据。
