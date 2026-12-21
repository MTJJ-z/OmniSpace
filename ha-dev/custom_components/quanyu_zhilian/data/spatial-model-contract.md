# 全域空间孪生模型 v1

正式模型定义为 `spatial-model.schema.json`，当前开发场景为同目录的
`spatial-model.fixture.json`。Python 运行校验由 `spatial_model.py` 实施。
HA 持久化定义使用 HA Store key `quanyu_zhilian.spatial_model`，Store envelope
版本为 1，模型版本由 `schema_version` 标识。使用现有 HA 管理员会话连接 HA
WebSocket 后，可以发送以下命令。每条消息使用当前连接上未用过的 `id`。

- 读取发送 `{"id":1,"type":"quanyu_zhilian/spatial_model/get"}`。`result.model` 是叠境可独立消费的空间定义，`result.ha_snapshot` 是 HA 的瞬时投影。
- 导入发送 `{"id":2,"type":"quanyu_zhilian/spatial_model/set","model":{...}}`，其中 `model` 为按 Schema 编写的完整模型。导入校验通过后替换原模型，并回读核对。成功响应包含模型 ID、版本和对象数量。导入后刷新「空间孪生」页面读取新模型。

首次读取空 Store 时返回待配置的单楼层骨架，不自动创建存储文件。接入实际空间时将
`metadata.origin` 设为 `production`，并替换夹具中的坐标和 HA 引用。使用本地
HA 的实体及区域 ID。若引用的实体未加载，不会生成虚构状态。

`spaces` 是一棵以一个 `floor` 为根的树。`room`、`zone` 等非根节点通过父级挂载。
节点 `id` 跨系统稳定，`key` 是场景短码；`parent_id` 建立包含关系。
`ha.area_id` 引用 HA Area Registry，不复制或取代区域身份。

`objects` 当前只接受 `type=ha_device`，各自关联一个 `space_id`。它保留 HA
`entity_ids` 和可选的 `(domain, identifier)` `device_identifiers`。HA 设备、
实体及实体状态由 HA 注册表和状态机继续管理。无几何锚点的 HA 设备按 Area
即时枚举，无需手填到 objects。旧设备标识跨配置项不唯一时不猜测匹配对象。

源码版提供可选的 `items` 和 `placements`。物件用稳定 id 和 space_id 指向
房间，position 为底面中心，size 可省略，轴与房间一致。关系由 HA device_id
指向 on_item_id，offset_xz 为相对物件上表面中心的水平米制偏移。缺少位置、
尺寸或偏移时接触点未知。设备须与物件同区且无另一个 v1 锚点。
`ha_snapshot.house` 返回 rooms、devices、observations 与 placements 投影。
房间和设备按实体 ID 共用温度观测，来源取 HA Area 的 temperature_entity_id。
旧数据不迁移，回退旧版严格校验器前请恢复原模型。详见[首房配置与验证](../../../docs/FIRST_ROOM.md)。

所有空间与对象 transform 均相对 `parent_id` 或 `space_id` 的父空间定义。
坐标使用右手系、Y 向上、米为长度、弧度为角度；rotation 是 XYZ 欧拉角。
`size=[宽, 高, 深]` 使用局部轴、米且须为正数。`spaces.resource_id` 绑定
空间壳体/地面资源，`objects.resource_id` 绑定对象表示资源。`procedural`
资源的 URI 以 `quanyu-procedural://` 开头。`gltf` 资源的 URI 指向可读取的
glTF/GLB 文件。演示夹具的楼层壳体使用 `./assets/demo-home-v1.glb`；HA 面板和离线
演示均相对孪生视图脚本加载该资产。

持久模型只保存空间结构、几何参数、对象锚点及资源引用，不写入 HA 实时状态。
接口响应以 `response_version` 包装持久定义，并另带 `ha_snapshot` 中的 Area、
Device 关联和当前实体 state。不能把快照作为孪生定义保存或当作权威几何。

Schema 的严格字段、枚举、向量约束以及后端跨引用校验共同拒绝未知类型、
重复 ID、悬空父节点/资源/空间、循环层级、错误 Area 关联、非法单位和坐标。
版本升级新增 `schema_version`，先显式迁移再持久化；未知主版本拒绝加载，
保留原 Store 数据以便回滚。URI 与稳定 ID 一经对外发布不得原位复用。

演示构建将 `demo_fixture` 复制到 `site/quanyu/spatial-model.fixture.json`，并将
GLB、GLTFLoader 和 Three.js 几何工具随孪生资源复制到演示站点。Three.js 首先加载
模型中的 GLB 资源；资源失效或对象 ID 不完整时显示提示并回退到同一模型变换生成
的几何代理。GLB 节点的 `quanyu_space_id`、`quanyu_object_id` 和
`quanyu_entity_ids` extras 保存空间及 HA 身份映射。HA 状态继续由 HA 状态机提供，
不写入 GLB。几何代理仍用于失败回退和对象屏幕锚点。

当前 GLB 是用于交互验证的演示模型。它复用夹具中的五个房间尺寸、相对位置和 22 个
对象锚点；夹具已声明这些数据是模拟值。家具也只是示意几何，不代表现场勘测、
设备实物外形或空间注册结果。Blender 源场景和可复现构建命令见
`spatial-model-assets.md`。

双房扩展的统一节点、墙和门窗、独立设备几何、局部偏航及来源失效语义见 [双房契约](../../../docs/TWO_ROOMS.md)。

## Mercado 编辑版

仅在空模型或随包原图的管理员读取中提供 `editable_seed`。创建和后续整模写入均要求 `expected`，不允许覆盖其他已配置住宅。编辑版的 `original_model` 是只读响应字段，不参与写回。模型名、字段、坐标及隔离复验见 [第八期契约与验证](../../../docs/MERCADO.md)。按相同家具 ID 读取时，原图的参考节点采用世界坐标，编辑版以 `frame` 指向房间，`position` 为房间内底面中心，`basis` 标示来源。
