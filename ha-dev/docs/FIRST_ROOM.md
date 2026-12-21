# HA 原生数字房屋 · 首房软件验收

2026-12-14 在 WSL Ubuntu 24.04、Python 3.14.11、Home Assistant Core 2026.12.2、Mosquitto 2.0.18 上完成两轮。使用当前工作区集成源码，版本字段仍为 0.3.3。测试运行真正的 HA 自动化、注册表、Store 和 MQTT，两个温度探头和台灯由脚本模拟。现场版本未知，本次没有安装发布包、连接现场或修改固件。

## 从零复现

本机在 PowerShell 运行以下两行。脚本复用 WSL 用户目录下的隔离依赖，创建临时 HA 配置和仅监听回环随机端口的 Broker。无需提供账号、令牌、设备、三维资源或浏览器。每次重建独立数据，退出时关闭进程并清理临时目录。标准错误输出进度与 HA 警告，标准输出为 JSON。

```powershell
Set-Location G:\qyzl-v1\ha-quanyu-zhilian
wsl.exe -e bash examples/first_room/verify.sh
```

其他 Linux 环境先提供 mosquitto、ffmpeg、libturbojpeg 和 uv，再从集成仓库根目录执行。依赖属于验收环境，正式集成未增加第三方库。当前环境的 FFmpeg 来自 imageio-ffmpeg 0.8.2。Core 以 `--skip-pip` 运行，避免启动时临时安装依赖。

```bash
uv venv --python 3.14.11 /tmp/qyzl-room-env
source /tmp/qyzl-room-env/bin/activate
uv pip install -r examples/first_room/requirements.txt
bash examples/first_room/verify.sh > /tmp/first-room.json
python -m unittest discover -s tests -v
```

[验收脚本](../examples/first_room/verify_core.py)通过 HA 首次设置建立临时管理员，走 MQTT 配置流程和 Discovery 创建实体。命令主题为 lab/lamp/set，台灯状态主题为 lab/qyzl_desk。HA 重启后，先关闭 WebSocket，再由模拟探头发温度，收到命令后才重新连接核验。脚本不调用 automation.trigger。可在 [core.json](first-room/core.json) 里对照 C.source.context_id、C.trace.context.parent_id 和 trigger/0 的事件，再查 action/0、mqtt_command、before_feedback 与 feedback。D.new_crossing 使用同一结构。

## 在另一套隔离 HA 里手动配置

1. 将本仓库 custom_components/quanyu_zhilian 放入测试 HA 的 custom_components。已有网关配置项可沿用。没有网关时，在 configuration.yaml 顶层加入空的 `quanyu_zhilian:` 加载共享后台，保留 frontend、http、automation。重启。通过 HA 的 MQTT 或其他集成接入一个可回读的灯和温度探头，使用真实 HA Device Registry 记录。
2. 在 HA 中创建楼层和区域，样例 Area ID 为 `study`。把设备放入该区域，编辑区域的“相关传感器”并选定温度实体。只在这里选一次。更换来源也只修改这里。无选择时温度引用为 null，不默认选第一个，也不平均。
3. 使用测试 HA 的管理员令牌，将其放入进程环境变量 HA_TOKEN。客户端只需 websocket-client，默认地址为本机回环，可传 `--url https://你的测试域名`。后台通过 [HA WebSocket](https://developers.home-assistant.io/docs/api/websocket/) 原有管理员命令 `quanyu_zhilian/spatial_model/get` 和 `set` 读写。先备份，set 将替换完整定义。已有住宅应在导出的模型上增补 items 和 placements，保留其余节点及资源。
4. 在设备页 URL 或 `config/device_registry/list` 中找到灯的 device_id。空白环境复制[样例](../examples/first_room/model.json)，替换 REPLACE_HA_LAMP_DEVICE_ID、区域 ID 及必要尺寸。更名沿用同一个物件 id。修改后更新 metadata.updated_at。测试时使用 demo_fixture 标识。
5. 将[规则](../examples/first_room/automations.yaml)合入测试 HA 已加载的自动化列表，把区域和目标灯 ID 换成测试值，重载自动化。源传感器不写进规则。临时样例默认 26°C，只有前值 ≤26 且后值 >26 才开灯。

```bash
python examples/first_room/house_cli.py --model-only > /tmp/before.json
cp examples/first_room/model.json /tmp/study.json
# 在 /tmp/study.json 完成上述替换，再执行下面两行
python examples/first_room/house_cli.py --replace /tmp/study.json
python examples/first_room/house_cli.py
```

### 读懂响应

- model.spaces 仍是一棵 v1 楼层树。房间边界为以地面中心为原点的局部矩形及高度。宽、高、深对应 X、Y、Z，房间相对父空间，右手系，米制，XYZ 欧拉角用弧度。世界点按楼层至房间的变换逐级相乘。样例两级变换均为单位变换，房间 X 范围 ±2.5 m、Z 范围 ±2 m。
- model.items 使用稳定 id、name 和 space_id，底面中心 position 和 size 都可省略。物件轴平行于房间轴。model.placements 表示一台 HA 设备放在一个普通物件上。offset_xz 相对上表面中心，接触点为 [x+dx, y+高, z+dz]。缺几何或偏移时不猜位置。只支持此关系，不建任意关系图。跨区、悬空、重复支撑、已占用旧锚点和越界偏移会拒写。设备后来移区，投影标出 valid=false，保留定义，需修正关系再保存。
- ha_snapshot.house.rooms["room:study"] 返回当前 Area 名称、楼层、设备、实体、普通物件 ID 和 temperature_entity_id。devices[设备 ID] 列出 HA 实体、via_device_id 和 temperature_entity_ids。房间和设备依实体 ID 指向 observations 的同一个条目。HA 设备名、区域名可更改，实体单独指定的区域优先于设备继承。模型不保存动态设备清单或观测。placements[设备 ID].room_position 是接触点。
- 时间取 HA last_updated 和 last_reported，代表状态更新及上报时间，不保证等于硬件采样时刻。无状态、恢复占位、无有效读数或单位不受支持时返回 available=false、value=null。不会把缺测当成零，也不自设过期时间。无心跳器件需在来源集成配置 availability 或过期策略。
- 后台只监听 HA 各 Area 明确选定的源，源变化时重建订阅。两次连续有效温度不同才发 quanyu_zhilian_room_temperature，继承 HA 上下文，携带原单位观测和转成摄氏的 previous_c、current_c。首次读数、离线恢复及单纯换源不产生越线。事件没有另建温度实体。HA 原生[按区域监听温度变化](https://www.home-assistant.io/triggers/temperature.changed/)会涵盖多个目标，本例只跟踪[区域代表传感器](https://www.home-assistant.io/docs/organizing/areas/)。
- HA 维护状态、[历史](https://www.home-assistant.io/integrations/history/)、统计、[能源与水电数据](https://www.home-assistant.io/docs/energy/)、权限、自动化和控制。物理位置与计量范围独立，全屋电表装在卧室也不能据此算作卧室用电。本期没有新增计量分摊、历史库或融合算法，也未启用 Recorder 验收。
- 保留原 v1 版本、objects、资源、快照及私有 Store key。旧文件不迁移、不自动覆写。旧严格校验器不认识可选新字段，回退前用当前 CLI 的 --replace 恢复备份。现有 3D 预览仍按原对象和几何渲染，本期不展示新增普通物件。

## 实测记录

[第一次完整记录](first-room/core.json)及[另一次从空环境复测](first-room/repeat.json)各有独立设备 ID 和运行追踪。环境字段含源码和自动化 SHA-256。下表引用第一份记录。

| 场景 | 结果与证据 |
| --- | --- |
| A | A.model 与 A.house 可查 Study、desk、两只探头、一盏灯及支撑关系。A 为代表源，尚无读数时 value=null。无 GLB、无浏览器。 |
| B | HA 进程 454 → 512。桌和灯改名，原 ID、关系和来源不变。接触点从 [-0.5,0.75,-0.2] 移至 [1,0.75,0.3] m。缺物件、假设备及临时移区三次拒写，逐次比较原文件摘要，重启后再校验。 |
| C | A 探头 24 → 28°C。HA 追踪 cf0729e8d4efef68fb678da714d35ef1 执行 light.turn_on。收到 MQTT ON 后仍为 off，发独立模拟状态报告后为 on。 |
| D | 离线返回 null，恢复到 30°C、清空来源、改选已为 29°C 的 B 都无误开。重复导入与重载两次，A 升到 31°C 时房间保持 B 的 21°C。B 再从 24 升到 28°C，追踪 2345e5fde7388031d85b26b2fb128bbc。两次越线共两条 ON。同一规则文件哈希不变。 |
| E | 真实普通账号读写均被拒。旧 6 空间 22 锚点模型与 10 空间住宅模型分别原样回读，未知版本均拒写且原文件摘要不变。原生 light.turn_off 经 MQTT 回读 off。最后复原首房。 |

[HA 日志](first-room/core.log)含普通账号两条预期拒绝，以及跳过自动装包、自定义集成和短时关停时 Marketplace 后台任务未完成的警告。[组件回归](first-room/unittest.log)36 项通过，原红外测试出现 SQLite 连接 ResourceWarning。两份旧数据及样例通过 JSON Schema 校验，修改的 Python 文件通过 Ruff。

另用本机 Chromium 和现有静态 demo/site 单独检查 E。五个房间均可切换，画布读到 22 个设备，主灯 off → on 并打开详情。tests/test_panel.cjs 通过。旧 _verify_twin_visual.cjs 等待旧版 GLB 提示超时，当前五房预览使用 legacy 几何路径，未把该断言记为成功。浏览器结果仅覆盖已有演示，未在现场 HA、CYD、真实电器或 MR 上联验。
