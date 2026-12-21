# 第十期 · 客厅越过 26°C 时，只开茶几上的灯

[HA 规则](../examples/first_room/relation.yaml) · [隔离测试](../examples/first_room/relation_lab.py) · [逐次追踪](relation/core.json) · [日志](relation/core.log) · [旧规则与浏览器回归](relation/regression.json) · [回归日志](relation/regression.log) · [单测](relation/unit.log)

沿用[首房环境](FIRST_ROOM.md)及 [Mercado 浏览器环境](MERCADO.md)。在集成目录分别执行，第一条无需页面。临时配置目录退出即清理，不向家庭实例安装规则。

~~~powershell
wsl.exe -e bash examples/first_room/verify.sh --relation
wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe --attach --mercado
wsl.exe -e bash -c '~/qyzl-core-1214/env/bin/python -m unittest discover -s tests'
~~~

HA Core 2026.12.2、回环 Mosquitto、模拟设备。首轮引导后以同一份 relation.yaml 替换临时首房示例，避免两条示例同时开灯。实验复用已创建的 HA 区域 study 绑定住宅客厅。区域、来源、观测上下文取自事件。管理员响应服务 resolve_support_light 重新读取已保存模型，检查当前观测和有效依附，按灯实体计数。只在恰好一个且在线时返回目标。HA 自动化执行 light.turn_on。响应与开灯为连续两步，期间并发修改未做事务锁定。

| 项目 | 预期与实测 |
| --- | --- |
| O | relation.runs 第 1、2 次按 A、B 分别从 23 升至 29，命中 light.qyzl_desk、light.second。旧灯仍在同区域。茶几平移 5 cm、改名并旋转 0.52 rad，保留原物件 ID。切换到已高温 B、旧 A 升至 31 都未增加命令。 |
| P | 第 3–6 次分别为 no_light、ambiguous（2）、unavailable、unbound_room，均停在 action/1。另见 switch、foreign、missing 的服务诊断。B 离线、恢复首值 29 均未误发，第 7 次重新越阈仅新灯收到一次。 |
| Q | 关系实验全程无页面。重新启动 Core 后整模相同，未重放高温，第 8 次越阈仍只发给新灯。规则前后摘要相同。每次对照 query.nodes、温度观测上下文与 trace.context.parent_id、action/2 目标、commands 和独立状态回报 before_feedback、feedback。解绑时查询不再有该观测，按 HA 状态上下文核对。 |

共 4 条 ON，旧灯 1 条、新灯 3 条。命令到达时为 off，模拟器另报状态后为 on。A–N 及桌面返修回归退出码 0，43 项单测通过。首次回归因运行中格式化源码触发摘要保护而弃用，归档为固定源码重跑。日志含自定义集成、跳过 pip、市场启动任务退出及既有红外 SQLite 资源警告。没有现场、固件、发布或住宅实测结论。

续期断点在单层支撑、唯一灯。多灯保持拒绝，若需分组或优先级应先明确使用意图。
