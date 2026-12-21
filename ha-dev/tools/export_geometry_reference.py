from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
fixture_path = ROOT / "ha-quanyu-zhilian/custom_components/quanyu_zhilian/data/residential-approval.fixture.json"
coordinate_path = ROOT / "项目资料/01_真实住宅户型_三房审批稿/coordinate-data.json"
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
coordinate = json.loads(coordinate_path.read_text(encoding="utf-8"))
plan = fixture["metadata"]["plan_geometry"]
coordinate["rooms"] = [
    {
        "id": space["id"],
        "label": next((room["label"] for room in coordinate.get("rooms", []) if room["id"] == space["id"]), space["name"]),
        "width_m": space["size"][0],
        "depth_m": space["size"][2],
        "world_center": space["transform"]["position"],
    }
    for space in fixture["spaces"]
    if space["type"] == "room"
]
coordinate.update({
    "source_image": "floorplan-type-a-original.png",
    "source_image_plan_bbox_px": {"left": 108, "top": 87, "right": 1635, "bottom": 1239},
    "visual_reference_images": [
        {"path": "generated-reference/whole-home.png", "role": "视觉参考 · 全屋家具关系"},
        {"path": "generated-reference/public-zone.png", "role": "视觉参考 · 客厅与厨房类别"},
        {"path": "generated-reference/bedrooms.png", "role": "视觉参考 · 床体、衣柜与卧室落位"},
        {"path": "generated-reference/service-rooms.png", "role": "视觉参考 · 厨卫洁具与服务空间"},
    ],
    "geometry_reference": {
        "basis": "独立于 Three.js 运行时的源图结构化几何；来自官方 A5.3 标注与 floorplan-type-a-original.png 对应点",
        "wall_height_m": plan["wall_height_m"],
        "wall_thickness_m": plan["wall_thickness_m"],
        "outer_boundary_world_xz": plan["outer_boundary_world_xz"],
        "walls": plan["walls"],
        "openings": plan["openings"],
        "windows": plan["windows"],
        "door_swings": plan["door_swings"],
        "balcony": plan["balcony"],
        "furniture": plan["furniture_reference"],
    },
})
coordinate_path.write_text(json.dumps(coordinate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
