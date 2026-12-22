"""Draw the measured r4 table and device in one world XZ frame, without image fitting."""

import json
from math import degrees
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent / "evidence/mercado"
OUTPUT = Path(__file__).resolve().parents[1] / "dist/mercado"
TABLE = "furniture:living-table"


def hull(points):
    """Convex perimeter of the tabletop vertices, independent of GLB vertex order."""
    points = sorted(set(map(tuple, points)))

    def chain(seq):
        line = []
        for x, y in seq:
            while len(line) > 1:
                (a, b), (c, d) = line[-2:]
                if (c-a)*(y-b) > (d-b)*(x-a):
                    break
                line.pop()
            line.append((x, y))
        return line[:-1]

    return chain(points) + chain(reversed(points))


def card(report, key, title):
    plan, scene = report[key+"-plan"], report[key+"-scene"]
    lamp, = (i for i in scene["positions"] if i.startswith("ha/"))
    table = scene["details"]["Oval_oak_top"]
    foot = scene["details"]["foot"]
    gap = abs(table["y"] - foot["y"])
    assert gap < 0.001
    outline = hull(scene["details"]["topXZ"])
    assert len(outline) >= 8
    line = " ".join(f"{a},{b}" for a, b in outline)
    x, z = plan["positions"][TABLE]
    u, v = plan["positions"][lamp]
    a, _, b = scene["positions"][lamp]
    tx, _, tz = scene["positions"][TABLE]
    angle = -degrees(plan["angle"])
    err = max(abs(actual - expected)
              for obj in (lamp, TABLE)
              for actual, expected in zip(plan["positions"][obj], scene["positions"][obj][::2],
                                          strict=True))
    assert err < .001
    return f"""<article><h2>{title}</h2>
    <svg viewBox="-5.14 -3 1.6 1.6">
    <defs><pattern id="g{key}" width=".1" height=".1" patternUnits="userSpaceOnUse">
    <path d="M0 .1V0H.1" fill="none" stroke="#29455e" stroke-width=".003"/></pattern></defs>
    <rect x="-5.14" y="-3" width="1.6" height="1.6" fill="url(#g{key})"/>
    <g fill="none" stroke-width=".006" stroke="#ffc37a">
    <ellipse cx="{x}" cy="{z}" rx=".52" ry=".34" transform="rotate({angle} {x} {z})"/>
    <rect x="{u-.09}" y="{v-.09}" width=".18" height=".18" transform="rotate({angle} {u} {v})"/>
    <polygon points="{line}" stroke="#57d6cf" fill="#57d6cf22"/>
    <path d="M{tx} {tz}L{a} {b}" stroke="#57d6cf" stroke-dasharray=".01 .02"/>
    <circle cx="{a}" cy="{b}" r=".024" fill="#57d6cf" stroke="none"/>
    <circle cx="{tx}" cy="{tz}" r=".015" fill="white" stroke="none"/></g></svg>
    <p>灯脚 XZ　{a:.6f}　{b:.6f} m<br>平面与三维最大轴差　{err*1000:.6f} mm
    <br>灯底与桌面高度差　{gap*1000:.6f} mm</p></article>"""


def main():
    data = json.loads((EVIDENCE / "core.json").read_bytes())["mercado"]
    panels = "".join(card(src, key, title) for src, key, title in [
        (data["browser"], "first", "01　平面保存 · 90°"),
        (data["browser"], "second", "02　三维保存 · 30°"),
        (data["reopen"], "reopen", "03　重启回读 · 30°"),
    ])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "overlay.html").write_text("""<!doctype html><html lang="zh"><meta charset="utf-8">
    <title>Mercado · 茶几与台灯坐标复核</title>
    <style>body{background:#0b1c2a;color:#e4f6ff;margin:5%;font:16px/1.8 system-ui}
    main{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px}
    article{padding:18px;background:#10283c;border-radius:14px}h2{font-size:18px}
    svg{width:100%}p{font-variant-numeric:tabular-nums;color:#bcd2de}</style>
    <h1>客厅 · 茶几与台灯</h1><p>世界 X 向右，Z 向下。每格 0.1 米，三幅同尺度同原点。
    <span style="color:#ffc37a">橙色为二维实测中心与角度对应的尺寸框和灯位标记</span>，
    <span style="color:#57d6cf">青色为三维桌面网格投影轮廓和灯脚中心</span>。
    外圈为标称桌面，内圈为倒角后的实测顶面。坐标容差 1 mm，未做现场测量。</p>
    <main>""" + panels + "</main></html>", encoding="utf-8")


if __name__ == "__main__":
    main()
