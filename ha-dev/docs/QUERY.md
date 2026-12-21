# 第七期 · 跨房查询

本期范围和退出条件为在 HA 直接按本房、共墙相邻、结构门连通查询；同一对象去重，拆门后连通收缩，原住宅可多跳查询。权限仍为管理员。

`quanyu_zhilian/spatial_model/query` 要求 room_id，hops 默认为 0，via 默认为 connected，也可用 adjacent。kind 可按 type 或细分 kind 精确过滤。返回 paths（含起点的最短房间序列）、nodes（稳定 ID 去重）、observations（命中节点的观测引用对应值）。不包含未声明的连通关系，不依据门磁判断通行许可。没有录入开口的开放空间不会被自动推断互通。

按 FIRST_ROOM.md 配置测试管理员 HA_TOKEN。以下命令从集成根运行，前两条使用双房，后两条使用参考住宅。

```bash
python examples/first_room/house_cli.py --room room:study --via adjacent --hops 1 --kind item
python examples/first_room/house_cli.py --room room:study --hops 1 --kind ha_device
python examples/first_room/house_cli.py --room room:bed3 --hops 3 --kind door
python examples/first_room/house_cli.py --room room:living --kind sofa
```

在 HOUSE_UI.md 的环境中复跑 `wsl.exe -e bash examples/first_room/verify.sh --two --ui --observe --attach`。标准输出和日志存入各自实验目录，浏览器脚本会更新对应阶段的截图。

2026-12-15 通过。query/core.json 的 query.local 只含 desk，connected 包含双方对象且共门仅一条。拆门后 removed 只含 desk，adjacent 仍含 desk、chair。residential 从 bed3 经 hall、master 到 balcony 三跳可达，两跳不可达。J.guest_get_set 记录三个接口均拒绝普通用户。query/core.log 和 unit.log 分别为真实 Core 与 36 项组件检查。该次汇总运行包含 A–J、UI、observations、reference、attachment、query 及前后端源码摘要。

续期断点为已有住宅参考转可编辑资产前的产品裁决。参考数据包含视觉估算，原模型无现场 HA Area 绑定。保留只读投影，不自动创建区域、认领设备或将估算尺寸升级为实测。
