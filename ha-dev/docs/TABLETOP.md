# 第九期 · 在桌面点选灯位

范围限定为已有 Mercado 编辑版中已选择支撑物的 HA 设备。以局部坐标显示家具占地，点选预填偏移，保留原有数值输入和显式保存，不修改其他住宅和原图。

退出条件为在真实 HA 的旋转茶几上点选，独立对照预期局部偏移及世界位置。点击不得自动写入，椭圆外点击不得改变有效草稿，保存后二维、三维和关页重启查询一致，原有 K–N 全流程回归通过。

## 操作和验收

用 [Mercado 隔离入口](MERCADO.md) 进入编辑版，选 New lamp 和茶几。右侧小图以茶几自身为基准，向右为 X，向下为 Z。按厘米取整，点击「保存更改」后生效。也可在原偏移框中精确输入。

2026-12-19（本地运行日志）通过。Chromium 点击 (0.18, 0.14) 得到同值，再点矩形包络内、椭圆外的 (0.48, 0.30)，提示越界并保留上次输入。两次点击后管理接口读回整模均未产生新的摆放。保存并旋转至 90°、30°，重开后灯脚世界坐标仍为 (−4.178525427, 0.42, −2.145601443) 米。完整回归通过，未触及现场。

[点选截图](mercado/tabletop/picked.png) · [越界截图](mercado/tabletop/outside.png) · [第九期输出](mercado/tabletop/core.json) · [日志](mercado/tabletop/core.log)

复跑同第八期，查 mercado.browser.picker、first-plan、second-scene、closed、restart 和 reopen。第九期输出的 mercado.sources 对应首次点选实现，第八期归档保留点选上线前版本。

## 第 11 节返修通过

[隔离 Core 回归及源码摘要](mercado/tabletop/oval.json) · [运行日志](mercado/tabletop/oval.log) · [手填拒写](mercado/tabletop/oval-rejected.png) · [43 项单测](mercado/tabletop/oval-unit.log)

复跑沿用第八期命令。仅 r4 的 furniture:living-table 使用椭圆。点选及手填 (0.18,0.14) 米均保存成功。(0.48,0.30) 点选保留原输入，手填和 30° 时直接 HA 写入均拒绝，当前模型与磁盘摘要保持有效。详见 mercado.browser.picker、manualRejected、mercado.ellipse、closed、restart 和 sources。A–N 通过。

单测 OvalTests 覆盖轴端和斜边界、同尺寸矩形角点及旧文件读取、纠正和重启。旧越界记录保留原始偏移，投影为无效，须纠正后才能保存。检查的是放置中心，未对估算底座或杂物做碰撞判定。
