# 第八期 · 在 HA 里编辑 Mercado Type A

## 隔离体验

从集成目录运行。复用 [首房环境](FIRST_ROOM.md) 的 WSL Python、Mosquitto 和 [双房浏览器](HOUSE_UI.md) 的 Windows Chrome、Node 与 Playwright。实例只监听回环地址，使用一次性配置和模拟 MQTT 设备。不要指向现场实例。

```powershell
Set-Location G:\qyzl-v1\ha-quanyu-zhilian
wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe --attach --mercado --experience
```

此入口先自动运行完整流程，再停在已保存的编辑版。用终端给出的一次性账户登录本机地址，结束时按 Ctrl+C。凭据只用于此次体验，勿转发或将体验终端重定向到归档日志。

1. 在原始 r4 或空白实例的「空间孪生」面板，点「从 Mercado r4 创建可编辑住宅」。其他已配置住宅不会出现此操作。编辑版的「查看只读原图」可查看原三维模型，「返回编辑」只读回已保存的数据。
2. 选「客厅」，在 HA 区域下拉框中选已有的 Study，保存映射。下拉框中的「未绑定」会解除映射，同时清除本房设备放置。设备、实体、HA 区域和自动化仍保留。
3. 选 New lamp，在放置方式中选择茶几，填入 X、Z 偏移 0.18、0.14，示意尺寸 0.18、0.32、0.18，朝向 0°，保存。桌上的书位于另一侧，请留出空间。
4. 选茶几，位置设为 0、0、−0.4，朝向 90°，保存后切到三维。点茶几网格，将位置改成 −0.15、0、−0.65，朝向 30°，保存并切回平面图。两视图共用右侧表单，渲染使用已保存姿态。
5. 选灯可进入 HA 详情或切换灯光。温度来源按钮打开当前 HA 实体。设备列表也可查看旧探头的独立读数。另一页修改模型后，当前页的过期提交会被拒绝，请先保留草稿再刷新。

## 模型和使用边界

管理员 get 在原图或空模型返回 editable_seed，创建只接受与种子相同的副本以及未变的 expected。编辑版 ID 为 quanyu.mercado.editable。get 返回的 original_model 从随包原图读取。查看原图不会执行 set。plan_geometry 保留原始几何、资源和来源，当前家具位置只写 items，当前设备依附只写 placements。两视图和 query 都读取同一版本。房间关联沿用 spaces 中的 ha.area_id，温度由 HA 区域选择。只有成功落盘回读后才通知其他页面核对来源。

原图不规则轮廓、附区、阳台、墙及开口保留。原始姿态可保留图纸描迹误差。新摆放按单个区域多边形检查，不支持跨附区拼接放置。平面显示占地外框，真实 GLB 保留圆角、书和花瓶等细节。家具尺寸按图纸或视觉估算展示，灯具为示意模型。未做完整网格碰撞、结构编辑、现场复尺或硬件验收。

## 重放完整验收

```powershell
wsl.exe -e bash -c 'mkdir -p dist && bash examples/first_room/verify.sh --two --ui --observe --attach --mercado >dist/replay.json 2>dist/replay.log'
python tests/mercado_overlay.py
```

第九期起独立登录复跑会更新 docs/mercado/tabletop 中的同名截图，保留第八期证据。叠合工具默认读取归档 core.json。所有坐标均为右手米制，Y 向上。平面图以 X 向右、Z 向下，位置为底面中心。绕 Y 正转时局部 X 朝负 Z 转动。客厅世界原点为 (−4.254410, 0, −1.526845)。局部偏移 (u,v) 经偏航 θ 变为 (u cos θ + v sin θ, −u sin θ + v cos θ)，再加茶几位置和 0.42 米的支撑高度。

## K–N 实测

2026-12-19（本机 UTC+8 日志），HA Core 2026.12.2、Python 3.14.11、Chromium 156.0.8078.4。详见 [完整输出](mercado/core.json) 内的 mercado 部分、[进程日志](mercado/core.log) 和 [41 项单测](mercado/unit.log)。sources 逐文件核对隔离实例的 38 个运行文件与工作区摘要，包含 r4 GLB。

|项目|预期与实测|证据|
|---|---|---|
|K|原图显式创建，初始无绑定。9 房间、25 墙、12 洞、3 窗、24 件家具逐项核对，原图和 plan_geometry 相等。平面共 14 个房间及附区轮廓，原图重新载入 24 组 GLB。|K、browser.outlines、[创建](mercado/created.png)、[原图](mercado/original.png)|
|L|灯偏移 (0.18,0.14)。第一次灯脚世界坐标应为 (−4.114410,0.42,−2.106845)，第二次为 (−4.178525427,0.42,−2.145601443)。实测后端、SVG 反算和三维世界坐标最大轴差小于 0.000001 米，小于预设 0.001 米。重开一致。|browser 的 first、second 两组和 reopen 的 plan、scene，含像素中心、逆矩阵、世界网格、角度、数量和误差。见[等尺度叠合图](mercado/overlay.html)|
|M|平面点灯发 ON，回报前仍 off。三维关灯发 OFF，回报前仍 on。两次均打开 light.qyzl_desk。温度从 A 的 23°C 换到 B 的 21°C，A 仍独立显示 24°C。解除区域映射后温度引用和设备退出该房间，HA 设备注册表未变。|commands、unbound、browser.previous、[换源](mercado/switch.png)、[解除](mercado/unbound.png)|
|N|旧页 X 草稿 −0.08 保留，提交冲突。越界 100 米与三个非管理员调用被拒。关页后另建连接查得灯依附原茶几，从卧室 3 经过道、主卧到阳台。重启后磁盘摘要不变，原图仍相等。|browser.conflict、guest、invalid、closed、restart、[重开平面](mercado/reopen-plan.png)、[重开三维](mercado/reopen-scene.png)|

**数据一致性通过。** 独立预期来自 r4 客厅锚点和手算偏移。两个姿态的灯与桌分别只有一个节点，桌面与灯脚高度差约 1.25×10⁻⁸ 米。此误差仅描述软件内部一致性。

**运行通过。** 回归覆盖 A–J、观测切换、原住宅、依附与跨房。首次创建按钮被侧栏遮挡已修正。双页首测出现无详情 Object 异常，独立登录及[共享登录复验](mercado/shared.json)均保留零异常断言通过，首次异常根因未确定。隔离环境未加载 recorder，原生页面请求 recorder/info 收到 unknown_command。预期权限拒绝、冲突拒绝及既有 SQLite 与 HA 关停警告见日志。

**视觉核对通过本期范围。** 平面以轮廓和占地表示，三维保留 r4 茶几、书、花瓶和软装。选中茶几时灯随桌移动，原位置未见第二份茶几或灯。灯的外形和尺寸为验收示意。此结论不扩大到住宅与生成参考图的整体视觉相似度。

续期断点为选择支撑物后如何让用户直接点选灯位，减少手填偏移。
