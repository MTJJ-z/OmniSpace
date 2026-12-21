# 全域智联 Home Assistant Demo

在 Home Assistant 官方 Demo 上扩展空间控制。概览、设备与实体详情、自动化编辑器、能耗等入口继续使用 HA 原生界面。

## 预览

**使用演示 ZIP 时**按下面的步骤启动。刚克隆仓库或下载 GitHub 源码 ZIP 时，请先[从源码构建](#从源码构建)。

1. 在 Windows 中完整解压 ZIP，保留根目录下的 `start-demo.cmd`、`scripts/serve-static.ps1` 和 `site/`。
2. 双击 `start-demo.cmd`，保持启动窗口开启。脚本会用默认浏览器打开「空间与实体」页面。请使用新版 Edge、Chrome 或 Firefox。
3. 演示结束后关闭启动窗口，或在窗口里按 `Ctrl+C`。

页面和模拟数据随包提供。启动只使用 Windows 自带的 PowerShell，无需安装 Home Assistant、Node.js 或 Python。设备、网关和联动均在浏览器内模拟。

启动后进入「空间与实体」页。默认地址为 `http://127.0.0.1:4180/#/lovelace/spaces`。如果默认端口已被占用，以启动窗口显示的地址为准。点「空间孪生」标签或打开 `#/lovelace/model-preview` 可进入整页三维视图。官方概览、设备与实体详情以及网关诊断和联动路线继续保留。

「空间孪生」与 [HA 私有开发版](../ha-dev/docs/AIR.md)共用视图代码。它加载 `demo-home-living-review-v1.glb`，可以切换五个房间、旋转或俯视模型。模型缺失或加载失败时，页面会切回几何代理并显示原因。演示数据包含 22 个 HA 对象，模型预览隐藏设备标记。要打开实体详情，请回到「空间与实体」。

「真实户型审批稿」位于 `#/lovelace/residential-approval`，使用独立的 `mercado-type-a-p1-r4.glb`。可以选择房间、切换俯视，结合原始平面图和四张参考图核对布局。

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

首次执行会下载固定版本的 HA 前端到 `.frontend/` 并安装依赖。构建时保留主仓库中的 `ha-dev/` 与 `demo/` 同级。脚本应用 `patches/ha-demo.patch`、`overlay/` 和 `static/quanyu/`，从 `ha-dev/custom_components/quanyu_zhilian/` 复制空间视图、模型与两份 JSON 数据，并打包 `residential-reference/` 下的参考图。生成的 `site/` 包含运行时所需的这些资源。

修改后重新构建。省略 `-BuildOnly` 可以构建后直接启动服务，使用 `-Port 4181` 可以指定其他端口。

## 打包离线演示

构建成功后，在 `demo/` 中运行以下命令。请保留目录层级，启动脚本会从 `scripts/` 的上一级寻找 `site/`。

```powershell
tar.exe -a -cf OmniSpace-demo.zip start-demo.cmd scripts/serve-static.ps1 site
```

将压缩包解压到新目录，按[预览](#预览)步骤验证。无需分发 `.frontend/`、Node.js 或 Python。静态资源中的 Three.js 和许可证一并保留。
