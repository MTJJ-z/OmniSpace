from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "项目资料/01_真实住宅户型_三房审批稿"
SOURCE = BASE / "floorplan-type-a-original.png"
COORD = BASE / "coordinate-data.json"
EVIDENCE = BASE / "runtime-coordinate-evidence.json"
OUTPUT = BASE / "coordinate-overlay.png"


def font(size: int):
    for candidate in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/arial.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def main() -> None:
    source = Image.open(SOURCE).convert("RGB")
    coordinate = json.loads(COORD.read_text(encoding="utf-8"))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    expected = coordinate["geometry_reference"]
    bbox = coordinate["source_image_plan_bbox_px"]
    min_x, max_x = -6.096, 6.096
    min_z, max_z = -4.572, 4.572

    def px(point, panel_offset=0):
        x, _, z = point
        sx = bbox["left"] + (x - min_x) / (max_x - min_x) * (bbox["right"] - bbox["left"])
        sy = bbox["bottom"] - (z - min_z) / (max_z - min_z) * (bbox["bottom"] - bbox["top"])
        return (int(round(sx + panel_offset)), int(round(sy)))

    width, height = source.size
    canvas = Image.new("RGB", (width * 2, height), "#f4f0e8")
    canvas.paste(source, (0, 0))
    right = Image.new("RGB", source.size, "#f8f5ef")
    canvas.paste(right, (width, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")
    title = font(28)
    label = font(18)
    small = font(14)
    draw.rectangle((0, 0, width * 2, 64), fill=(19, 37, 51, 235))
    draw.text((24, 17), "真实户型几何复核 · 左：原始图叠加源几何 / 右：同尺度正交顶视运行几何", fill="white", font=title)
    draw.rectangle((18, height - 82, width * 2 - 18, height - 18), fill=(19, 37, 51, 230))
    draw.text((32, height - 68), "橙色=源图结构化墙体与开口 · 蓝色=Three.js 运行墙体/开口 · 青色=窗洞 · 紫色=家具边界 · 几何来源 floorplan-type-a-original.png · 生成图仅作视觉参考", fill="white", font=small)
    draw.text((38, 78), "SOURCE / floorplan-type-a-original.png", fill=(202, 89, 32, 255), font=label)
    draw.text((width + 38, 78), "RUNTIME / orthographic top view", fill=(27, 105, 154, 255), font=label)

    for wall in expected["walls"]:
        draw.line([px([wall["start"][0], 0, wall["start"][1]]), px([wall["end"][0], 0, wall["end"][1]])], fill=(234, 120, 42, 210), width=5)
    for wall in evidence["geometry_validation"]["wall_checks"]:
        for segment in wall["actual_segments"]:
            draw.line([px([segment["start"][0], 0, segment["start"][1]], width), px([segment["end"][0], 0, segment["end"][1]], width)], fill=(32, 127, 184, 230), width=5)

    def mark_feature(item, color, offset=0):
        a, b = item["endpoints"]
        draw.line([px(a, offset), px(b, offset)], fill=color, width=9)
        center = [(a[0] + b[0]) / 2, 0, (a[2] + b[2]) / 2]
        draw.ellipse((*tuple(v - 7 for v in px(center, offset)), *tuple(v + 7 for v in px(center, offset))), fill=color)

    for item in expected["openings"]:
        mark_feature(item, (242, 145, 46, 235), 0)
    for item in expected["windows"]:
        mark_feature(item, (48, 192, 212, 235), 0)
    for item in evidence["geometry_validation"]["opening_checks"]:
        mark_feature({"endpoints": item["actual_endpoints"]}, (32, 127, 184, 235), width)
    for item in evidence["geometry_validation"]["window_checks"]:
        mark_feature({"endpoints": item["actual_endpoints"]}, (45, 183, 196, 235), width)

    for item in expected["furniture"]:
        x, _, z = item["center_world"]
        fw, fd = item["footprint_m"]
        corners = [[x - fw / 2, 0, z - fd / 2], [x + fw / 2, 0, z - fd / 2], [x + fw / 2, 0, z + fd / 2], [x - fw / 2, 0, z + fd / 2], [x - fw / 2, 0, z - fd / 2]]
        draw.line([px(point) for point in corners], fill=(157, 73, 169, 180), width=3)
    for item in evidence["geometry_validation"]["furniture_checks"]:
        if not item["actual_center_world"]:
            continue
        x, _, z = item["actual_center_world"]
        fw, fd = item["actual_footprint_m"]
        corners = [[x - fw / 2, 0, z - fd / 2], [x + fw / 2, 0, z - fd / 2], [x + fw / 2, 0, z + fd / 2], [x - fw / 2, 0, z + fd / 2], [x - fw / 2, 0, z - fd / 2]]
        draw.line([px(point, width) for point in corners], fill=(112, 52, 148, 220), width=3)

    expected_pass = sum(1 for wall in evidence["geometry_validation"]["wall_checks"] if wall["pass"])
    draw.text((38, 112), f"源几何：{len(expected['walls'])} 墙体线 / {len(expected['openings'])} 门洞 / {len(expected['windows'])} 窗洞 / 阳台", fill=(88, 54, 34, 255), font=small)
    draw.text((width + 38, 112), f"运行复核：墙体 {expected_pass}/{len(expected['walls'])} · 门洞 {sum(x['pass'] for x in evidence['geometry_validation']['opening_checks'])}/{len(expected['openings'])} · 窗洞 {sum(x['pass'] for x in evidence['geometry_validation']['window_checks'])}/{len(expected['windows'])} · 家具 {sum(x['pass'] for x in evidence['geometry_validation']['furniture_checks'])}/{len(expected['furniture'])}", fill=(30, 86, 120, 255), font=small)
    canvas.save(OUTPUT)


if __name__ == "__main__":
    main()
