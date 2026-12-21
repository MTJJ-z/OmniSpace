# Blender 空间模型资产

`frontend/spatial/assets/demo-home-v1.glb` 是由 `data/spatial-model.fixture.json`
生成的离线演示模型；对应的 Blender 可编辑源场景为
`data/spatial-model-source.blend`。模型含五个房间、演示家具及 22 个设备表示。
它保留 fixture 中的房间和对象 ID，并在 GLB 节点 extras 中记录
`quanyu_space_id`、`quanyu_object_id` 与 `quanyu_entity_ids`。

## 坐标与真实性

空间模型、HA fixture 和 Three.js 统一使用右手系、Y 轴向上、米制长度、弧度角度和
父级局部 XYZ 变换。Blender 内部使用 Z-up；导出器执行 glTF Y-up 转换。构建脚本把
fixture 的 `[x, y, z]` 与 `[宽, 高, 深]` 明确换算到 Blender 轴，GLB 再由导出器还原为
fixture 坐标。

尺寸、布局和设备锚点直接取自现有开发 fixture。fixture 将它们标为模拟数据，没有
现场测量记录；家具和设备外形也是用于演示的简化几何，不能用于现场尺寸、资产清点
或配准结论。Blender 场景包含分色地板板条、带靠垫的沙发、电视柜与屏幕、书桌和书架、
分层床铺和床头柜、玄关收纳及厨房橱柜与电器外形。它是为演示视角整理的低多边形
模型，不是现场扫描或测绘成果。

## 重建

使用 Blender 5.x 的 glTF 2.0 导出器，从仓库根目录运行：

```powershell
& 'G:\blender-1\blender.exe' --background --python tools/build_spatial_model.py -- `
  --fixture custom_components/quanyu_zhilian/data/spatial-model.fixture.json `
  --blend custom_components/quanyu_zhilian/data/spatial-model-source.blend `
  --glb custom_components/quanyu_zhilian/frontend/spatial/assets/demo-home-v1.glb
```

Blender MCP 也可在连接的 Blender 场景中运行同一脚本的 `build(fixture, blend, glb)`
函数。脚本不引入外部模型或纹理；GLB 只包含紧凑的内嵌网格和材质。可编辑 `.blend`
作为源文件保存于集成数据目录，但发布包只包含运行时需要的 GLB。


## 客厅精修版

浏览器演示加载 `demo-home-living-review-v1.glb`，可编辑源文件为
`spatial-model-living-review.blend`。客厅家具来自最初「空间与实体」演示的实际网格，
包含原来的靠枕、盆栽和桌面陈设。Blender 精修了沙发轮廓，并把茶几改为独立桌面和桌腿。
原全屋场景提供其余房间及 22 个 HA 对象。

从集成目录运行 `node tools/export_threejs_twin_draft.cjs` 可从运行在 4180 端口的演示
导出客厅网格。脚本需要 Playwright。随后用 Blender 打开全屋基础场景并运行精修脚本：

~~~powershell
$component = "custom_components/quanyu_zhilian"
& "G:/blender-1/blender.exe" --background "$component/data/spatial-model-source.blend" --python tools/refine_living_draft_in_blender.py -- --draft "$component/data/threejs-twin-draft-v1.json" --blend "$component/data/spatial-model-living-review.blend" --glb "$component/frontend/spatial/assets/demo-home-living-review-v1.glb"
~~~

## 许可

GLB 与 `.blend` 是本项目原创演示资产，不包含第三方模型或贴图。本仓库当前没有顶层
许可证文件，因此这些资产用于本仓库的开发、测试与演示，不附带单独转授权。
随包的 `GLTFLoader.js` 和 `BufferGeometryUtils.js` 来自 Three.js r149 示例目录，按
Three.js 的 MIT 许可证分发；许可证文本见同目录 `THREE-LICENSE.txt`。
