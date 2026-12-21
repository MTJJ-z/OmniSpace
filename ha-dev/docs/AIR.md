# 第十一期 · 从设备进入客厅

双击 [start-living-room.cmd](../start-living-room.cmd)，等待终端显示本次地址和临时密码。启动器会请求系统默认浏览器打开该地址。若未自动打开，手动访问终端地址。用户名为 lab。进入 HA 侧栏「设备与空间」。窗口保留到体验结束，按 Ctrl+C 退出。无需导入模型、编辑规则或执行验收。依赖本机已经配置的 [WSL 隔离环境](FIRST_ROOM.md) 和 Windows Node，配置、账号与回环端口每次新建，不接入现有住宅。

[连续操作录像](air/first.webm) · [重启后录像](air/restart.webm) · [桌面客厅](air/dry.png) · [手机宽度](air/mobile-room.png)

## 全屏版同步复测

[设备列表](air/fullscreen/first-list.png) · [传感器](air/fullscreen/sensor.png) · [客厅](air/fullscreen/dry.png) · [手机布局](air/fullscreen/mobile-room.png) · [连续操作](air/fullscreen/first.webm) · [重启后](air/fullscreen/restart.webm) · [HA 实测与源码摘要](air/fullscreen/core.json)

在私有开发快照中运行 air.sh --verify。浏览器正常、离线、缺测、延迟、无回报、关页后联动及重启检查通过。下方初版记录保留供比较。

## 全屏客厅

在「我的设备」点「进入客厅」，也可从已定位设备进入。拖动、缩放，点模型标记或底部设备名打开 HA 原生实体弹窗。探头默认打开湿度，另可点温度数值。关闭弹窗保留视角。底部按客厅区域统计可用设备，不含未分配的备用探头。缺测与离线分开显示。

「模拟功率」汇总台灯和加湿器的 HA 功率实体。模拟器在灯开启时上报 8 W，雾化运行时上报 25 W，关闭时为 0 W。未回报启动不增加功率。任一负载离线、功率未知或计量不唯一时不显示总数。该值仅反映样例负载的瞬时功率，不代表住宅实测或累计用电。

## 两条路径

1. 点「客厅温湿度传感器」，拖动旋转或滚轮缩放。点击温度、湿度行可进 HA 原生详情。选「在客厅定位」后展开右上角「模拟设置」，点「让空气变干」，再收起设置。约 15 秒内，湿度从 48% 跌至 39%，加湿器收到指令，回报后出雾，升至 57% 后停机。点客厅中「雾」进入加湿器详情，关闭弹窗后点灯，可手动开关。备用探头尚未放置，可单独看。
2. 选「无回报」，观察湿度停在 39%，加湿器仍显示关闭。改选「延迟回报」，点加湿器进入详情，等待约 6 秒后才出现运行状态。还可试「加湿器离线」「探头缺测」。每次选择从 48% 重置环境，「重新开始」恢复待机。1 秒模拟 1 分钟，下降每步 3 个百分点，回报开启后每步上升 2 个百分点。

## 初版隔离验收（上方录像及下表画面为全屏改版前记录）

HA Core 2026.12.2，集成版本字段 0.3.3。模拟器与 HA 进程分开，前端读取 HA 注册表与状态。设备、环境和三维外观均为示例。测试没有覆盖现场物理增湿量、断电后重建整套实验环境或真实住宅装修还原。

| 项目 | 实测和复核入口 |
| --- | --- |
| R | [初始四卡](air/first-list.png) 中温湿度共用一个设备，两个独立实体。浏览器运行中经 MQTT 发现 [新探头及照度设备](air/added.png)，[备用探头](air/spare.png) 能单独查看、改名与恢复。 |
| S | [探头](air/sensor.png)、[加湿器](air/humidifier.png)、[灯](air/light-on.png) 均经真实指针旋转及缩放，台灯独立收发 ON 和 OFF。[无模型](air/unsupported.png) 如实提示。 |
| T | [浏览器结果](air/first.json) 的 picks 为三次实际点选坐标和返回身份。客厅共用 HA 区域来源。低于 40% 启动，高于 55% 停止。[停机画面](air/stopped.png) 保留阈值、指令及回报。 |
| U | [离线禁控](air/offline-detail.png)、[缺测](air/missing.png)、[等待反馈](air/pending.png)、[回报运行](air/delayed-on.png)、[无回报](air/silent.png)。浏览器段加湿器收到正常 ON/OFF、延迟 ON、无反馈 ON，离线和缺测零额外命令。复位 OFF 属于基线状态。 |
| V | [后端记录](air/core.json) 的 closed 包含独立触发、两次 HA 追踪、命令与回报。03:34:17.960 UTC 收到启动指令，03:34:18.961 收到运行反馈，随后增湿。03:34:28.064 收停机指令，03:34:29.066 回报停机。Core 进程 523 → 861，四个注册身份、三处坐标、模型及区域一致。[再开页面](air/restart.png) 仍为 57% 和关闭，零重放。 |

[浏览器与后台日志](air/core.log) · [重启浏览器核对](air/restart.json) · [44 项单测](air/unit.log) · [A–N、观测、住宅和椭圆拒写](air/regression.json) · [回归日志](air/regression.log) · [换灯 O–Q](air/relation.json) · [换灯日志](air/relation.log)

桌面 1440×960、窄屏 390×844，面板均无横向溢出，浏览器无页面异常。回归日志含预期访客拒绝、未加载 recorder、HA 自定义集成和关停警告，单测保留既有 SQLite 资源警告。首次点击事件未生效及备份服务混入列表已修正，归档为复验版本。

## 复现

在集成目录运行，前两条分别生成第十一期记录与第十期回归。浏览器依赖沿用 [HA 面板验收](HOUSE_UI.md)。浏览器自动测试输出到 dist/air。住宅旧脚本会按原约定写截图，复跑请用隔离副本。

~~~powershell
wsl.exe -e bash examples/first_room/air.sh --verify
wsl.exe -e bash examples/first_room/verify.sh --relation
wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe --attach --mercado
wsl.exe -e bash -c '~/qyzl-core-1214/env/bin/python -m unittest discover -s tests'
~~~

版本以 core.json 的 sha256 和 integration_sha256 为准。[模拟器](../examples/first_room/air_sim.py) 使用独立状态主题驱动，[自动化](../examples/first_room/air.yaml) 在 HA 执行。[布局](../examples/first_room/air_model.json) 经注册 ID 替换后保存到临时 HA。device_models 只引用外观，设备枚举来自注册表。新开一次体验需要使用新的临时凭据，三维客厅目前只适配本期样例。

## 续期 · 启动后直达面板

范围限于 Windows 本机首次进入隔离体验。退出条件为双击后等待 HA 就绪，再通过系统默认浏览器打开本次回环地址，登录凭据不进入网址、启动参数或归档。保留手动地址和终端退出能力。验收模式不唤起用户浏览器，测试捕获真实启动目标并用独立浏览器核对登录页和进程退出。

[启动与退出实测](air/launch.json) 已通过。运行 `wsl.exe -e python3 tests/air_launch.py` 可重测。测试用 Chromium 代替默认浏览器处理函数，访问当次生成的地址，看到密码输入框后触发中断并验证原端口已关闭。Windows 默认应用关联及用户桌面弹窗未实际调用。归档端口已失效。

续期断点为模型适配范围。当前独立示意模型支持三类设备，客厅为专用样例。将示例自动化绑定到其他住宅需要另行指定实际设备与授权。
