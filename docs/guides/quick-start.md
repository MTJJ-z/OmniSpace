# 首次运行

## 拿到的是演示包

在 Windows 上解压整个演示包，双击 `start-demo.cmd`。进入「空间与实体」后选择「本地联动」，模拟断开外网再开门。客厅主灯应变为 75%，空调显示 24 ℃ 制冷。这里的设备和反馈都由浏览器模拟。

如果提示缺少页面，先检查是否有 `site/index.html`。GitHub 的源码 ZIP 不含构建产物，需按下节构建。[查看完整演示路线](../../demo/README.md#演示路线)。

## 拿到的是源码

1. 按[仓库首页](../../README.md#下载完整源码)获取源码。构建浏览器 Demo 需要同一份工作区里的 `demo/` 和 `ha-dev/`，可以跳过公开 HA 子模块。
2. 在 Windows 上准备 Git、Node.js 24、Python 3 和 PowerShell。首次构建需要联网下载 HA 前端和依赖。
3. 按 [Demo 构建步骤](../../demo/README.md#从源码构建)生成站点并启动。以后可以直接双击启动，改动源码后再重建。

## 体验隔离客厅

要在 HA 界面里从设备详情进入三维客厅，先查看[隔离环境准备](../../ha-dev/docs/FIRST_ROOM.md)和[设备与空间说明](../../ha-dev/docs/AIR.md)。在 Windows 启动 [ha-dev/start-living-room.cmd](../../ha-dev/start-living-room.cmd)，使用本次终端显示的临时账号登录，打开「设备与空间」。在客厅模拟空气变干，观察传感器与加湿器的联动。结束时在启动窗口按 `Ctrl+C`。

## 准备接入真实设备

从[硬件联调](hardware-setup.md)开始。先验证一块网关的在线状态、控制就绪和板载指示灯，再增加设备。浏览器演示不参与这条链路。
