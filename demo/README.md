# 全域智联 Home Assistant Demo

在 Home Assistant 官方 Demo 上扩展空间控制。概览、设备与实体详情、自动化编辑器、能耗等入口继续使用 HA 原生界面。

## 预览

**使用演示 ZIP 时**按下面的步骤启动。刚克隆仓库或下载 GitHub 源码 ZIP 时，请先[从源码构建](#从源码构建)。

1. 在 Windows 中完整解压 ZIP，保留根目录下的 `start-demo.cmd`、`scripts/serve-static.ps1` 和 `site/`。
2. 双击 `start-demo.cmd`，保持启动窗口开启。脚本会用默认浏览器打开「空间与实体」页面。请使用新版 Edge、Chrome 或 Firefox。
3. 演示结束后关闭启动窗口，或在窗口里按 `Ctrl+C`。

页面和模拟数据随包提供。启动只使用 Windows 自带的 PowerShell，无需安装 Home Assistant、Node.js 或 Python。设备、网关和联动均在浏览器内模拟。

默认地址为 `http://127.0.0.1:4180/#/lovelace/spaces`。如果默认端口已被占用，以启动窗口显示的地址为准。页面顶部可切换「网关与诊断」和「联动与活动」，侧栏的「概览」保留了 HA 官方演示内容。

## 演示路线

1. 选择「本地联动」，模拟断开外网，再模拟开门。门磁经 CYD-04 上报，HA 通过局域网调度 CYD-01，客厅主灯亮到 75%，空调切到 24°C 制冷。
2. 选择「单网关掉线」，让 CYD-01 离线，再运行夜间联动。查看客厅关灯的拦截回执和卧室 CYD-03 合帘的接收回执。窗帘位置随后逐步更新。夜间自动化配置允许关灯失败后继续合帘。
3. 恢复 CYD-01。选择「存量电视改造」，试发电源键并记录模拟现场响应。验收记录和实时设备状态分别显示，电视实时状态始终未知。
4. 点房间标签，让蓝色胶囊小人沿走廊移动。切换到「房间特写」，点击编号可打开 HA 原生实体详情。设备列表的箭头可查看全域智联设备所连接的 CYD。

场景验证中的外网状态、设备控制、网关回执和人工确认均在浏览器内模拟。当前实物原型与目标架构请以产品资料和 CYD 设计基线为准。演示的调度链路只执行预设的实体动作范围，原生自动化编辑器可查看和修改示例规则。

## 从源码构建

在 Windows 安装 Git、Node.js 24 和 Python 3，确认命令行可用 `git`、`node`、`npx` 和 `python`。从主仓库根目录打开 PowerShell。

```powershell
cd demo
.\scripts\run.ps1 -BuildOnly
.\start-demo.cmd
```

首次执行会下载固定版本的 HA 前端到 `.frontend/` 并安装依赖。脚本把 `patches/ha-demo.patch`、`overlay/` 和 `static/quanyu/` 应用到该副本，生成 `site/`。修改后重新构建。省略 `-BuildOnly` 可以构建后直接启动服务，使用 `-Port 4181` 可以指定其他端口。

## 打包离线演示

构建成功后，在 `demo/` 中运行以下命令。请保留目录层级，启动脚本会从 `scripts/` 的上一级寻找 `site/`。

```powershell
tar.exe -a -cf OmniSpace-demo.zip start-demo.cmd scripts/serve-static.ps1 site
```

将压缩包解压到新目录，按[预览](#预览)步骤验证。无需分发 `.frontend/`、Node.js 或 Python。静态资源中的 Three.js 和许可证一并保留。
