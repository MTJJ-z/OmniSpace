# 第二期 · 双房空间契约与运行记录

2026-12-15，隔离 Core 2026.12.2，HA 注册表、Store、自动化和回环 Mosquitto 实跑，灯和探头为 MQTT 模拟设备。无浏览器参与 F–I。运行源码摘要见 two-rooms/repeat.json 的 environment。首次跑发现移区复原后列表顺序漂移，按设备 ID 排序后两次通过。core.json 为格式整理前的复验，repeat.json 为整理后复验。

## 复现和维护

沿用 FIRST_ROOM.md 的 Linux 实验环境。从集成仓库根执行 `wsl.exe -e bash examples/first_room/verify.sh --two`，标准输出为 JSON，标准错误为过程日志。每次新建临时隔离配置，退出销毁。Windows 的静态回归在已有 demo/site、Node 可解析 playwright、已安装 Chromium 时运行 `python tests/check_preview.py`，可指定 PLAYWRIGHT_EXECUTABLE_PATH。预览证据写入 docs/two-rooms/preview。

在独立测试实例按 FIRST_ROOM.md 启用集成及 HA_TOKEN。先用 `python examples/first_room/house_cli.py --model-only > backup.json` 备份（UTF-8）。准备同楼层的 study 与 hall Area，按 HA 设备注册表把灯和主探头放进 study、备用探头放进 hall。在 study 选择温度源。复制 examples/first_room/two_rooms.json 为 lab.json，替换两个 REPLACE 占位为 study 内对应设备 ID。用 `python examples/first_room/house_cli.py --replace lab.json` 整份写入。用同一命令的 `--node room:study`、`--node room:hall`、`--node door`、`--node ha/<设备ID>` 查询。以最新 --model-only 导出为底稿改 items 的 position、yaw 或 openings 的 offset，再整份提交并重查。恢复用 --replace backup.json。旧 v1 无新增字段可直接回写，回退旧严格校验器前恢复备份。

## 数据约定

v1 的空间树与旧 objects 仍可读取。新增可选 walls、openings，统一读 ha_snapshot.house.nodes[id]，仅投影，不写回。房间 members 引用节点，普通物件 items 与设备 placements 共用 position、size、yaw。设备按 ha/ 加注册 ID 查询，实体、名称和归属从 HA 取。几何缺失返回 null，温度另按有效来源引用 observations。设备离开支持房间使依附失效，未依附设备坐标相对当前有效房间，重新校验边界。实体显式区域优先，否则取有效设备区域。失配时保留 selected_temperature_entity_id 诊断，断开房间温度引用并阻止对应触发。

右手米制，Y 向上，位置为底面中心，frame 指父坐标系。矩形房间以中心向 X/Z 各扩半宽、半深。墙沿首房指定边取全长、同高，双侧必须在同一父系共边且无旋转。门窗 offset 沿正 X 或正 Z，从墙中心量，sill 为底高。单侧外墙无虚构邻居。共墙给 adjacent，门给 connected，不推断门是否开启。桌面偏移按桌局部 X/Z 和绕 Y 弧度旋转，旧桌默认零角。支持设备到普通物件的一层依附，无法形成依附环。未覆盖任意多边形、部分共边、碰撞检测或现场标定。

## 分项证据与续期断点

|项|预期与实测|相对证据|
|---|---|---|
|F|两房可统一定位。灯和探头复用 HA 身份，椅子无几何仍可查，探头位置可改|two-rooms/repeat.json F、H|
|G|两侧共享 common 和 door，移除门后仍相邻且无连通，window 仅属于 hall 外墙|同文件 F、G.without_door|
|H|桌移至 (1,0,0.5)，转 π/2，偏移 (0.5,−0.2) 应变 (−0.2,−0.5)，灯实测 (0.8,0.75,0)。门移至 z=0.6，重启后全节点相等|同文件 H.edited、H.reloaded|
|I|10 种错误均被拒，磁盘摘要相同。探头离线无值，移区后越阈无额外命令|同文件 I、J.commands|
|J|两次非管理员读写测试均拒绝，换源前后各一次 ON，独立反馈，旧住宅可回读。预览 5 房 22 设备，切房相机改变，灯切换复原并打开详情。住宅 r4 加载 24 组、127314 三角形，九分区无页面错误|同文件 A–E、J，two-rooms/repeat.log、preview.log、preview/browser-runtime.json|

原 tests/_verify_twin_visual.cjs 保留。其旧 GLB 文案不适用于当前 legacy 分支，该分支实测 28 次绘制，书房 23 次。真实 GLB 验证另走 residential-approval，使用 tests/verify_residential_rework.cjs。静态预览与 Core 软件证据分开，未测试现场。36 项单元测试通过，旧红外测试有 SQLite 资源警告，HA 退出有 Marketplace 任务警告。下一步按第 9.1 节让现有 HA 面板直接使用 nodes，验证实际浏览器编辑与重启。
