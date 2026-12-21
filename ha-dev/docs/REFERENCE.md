# 第五期 · 已有住宅查询

范围与退出条件为直接读取 Mercado Type A r4 的原有 plan_geometry，逐项核对 25 面墙、12 个门洞、3 扇窗、24 组家具的来源和坐标，校验双向引用、原面板加载、原定义不变。保留审批材料性质，不为参考物件分配 HA 身份。

按 OBSERVATIONS.md 复现。在实验 HA 保存 data/residential-approval.fixture.json 后，使用 house_cli.py --node room:hall、--node D2-bed3 或 --node furniture:living-sofa。保留原 ID 和 reference 修订号，frame 为 world。家具位置尺寸、朝向和 basis 取自原参考记录，墙和开口位置按端点中点及底高求出。成员由原空间引用给出。外门不产生新房间，柜门不连回自己。相邻仅据确切的两房隔墙或房间之间的门，长墙不做两两推断。几何有缺失或冲突时保留原始 v1 数据并标记 reference_error。

本期不把图纸参考自动转成可编辑的实测住宅，不更改原始资产。

2026-12-15 运行结果见 reference/repeat.json 的 reference.nodes、original_preserved 和 UI.residential。64 个对象全部匹配，走廊连至 bath1、bed2、bed3 和 master，外门 D1 只有厨房一侧。原住宅在 HA 实际加载 24 组家具并切房，原定义逐字段相等。reference/core.log 为首次参数冲突导致的数量断言失败，修复后完整复测通过。续期断点为双房面板的设备依附编辑。
