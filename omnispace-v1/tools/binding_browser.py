"""Exercise a full replacement, rewind, wire verification and read-only comparison."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, serving
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck


def assert_same_projection(old, current):
    # Moving the cursor is a write. Its concurrency token must advance.
    assert current["revision"] > old["revision"]
    assert old | {"revision": current["revision"]} == current


def timeline(c, url):
    page = c.page
    page.set_viewport_size({"width": 390, "height": 846})
    page.goto(url + "/#replay")
    c.ready(fallback=True)
    initial = c.now()
    first = initial["facts"]["heating"]["evidence"][0]
    c.seek(600)
    c.detail("edit")
    c.act('[data-run="replace"]')
    after = c.now()
    assert after["clock"]["version"] == 2 and after["observed"]["heating"] is None
    assert after["opening"] == initial["opening"]
    expect(page.locator(".watchPin.heating")).to_contain_text("未知")
    expect(page.locator(".nightEvents")).to_contain_text("更换为第 2 台")
    c.shot("replaced")
    c.seek(0)
    assert_same_projection(initial, c.now())
    expect(page.locator(".watchPin.heating")).to_contain_text("取暖中")
    c.seek(600)
    assert_same_projection(after, c.now())
    c.note("换机后从新拓扑重建，开播估计保持不变，回到 0 秒恢复完整的旧视图")
    c.detail("edit")
    form = page.locator("#changeNight")
    expect(form.locator('[name="shared"]')).to_have_value("unknown")
    form.locator('[name="heating"]').select_option("on")
    form.locator('[name="drying"]').select_option("off")
    c.act("#changeNight .primary")
    second = c.now()["facts"]["heating"]["evidence"][0]
    for field in ("registry", "lineage", "source_ref", "version"):
        assert first[field] != second[field]
    for field in ("object_id", "entity", "value"):
        assert first[field] == second[field]
    c.log["sources"] = [first, second]
    c.click('[data-branch="heat_only"]')
    expect(page.locator("#sheet")).to_contain_text("尚未核实新设备")
    c.shot("wiring-unknown")
    c.close()
    c.detail("edit")
    form.locator('[name="shared"]').select_option("separate")
    c.act("#changeNight .primary")
    c.click('[data-branch="heat_only"]')
    c.act('[data-run="request"]')
    assert "heat_only" in c.now()["branches"]
    assert c.now()["control"]["commands"] == 0
    c.seek(660)
    assert "heat_only" not in c.now()["branches"]
    c.note("同一地址更换注册身份，分路未知禁用分支，独立分路加当次请求只开放 60 秒条件预测")
    c.detail("edit")
    c.act('[data-run="restore"]')
    current = c.now()
    assert current["clock"]["version"] == 2 and current["observed"]["heating"] is None
    page.reload()
    c.ready(fallback=True)
    assert c.now() == current
    c.seek(0)
    assert_same_projection(initial, c.now())
    c.note("还原当前修改不会撤销换机，刷新后按时间选回对应设备")


def backdated_request(c):
    page = c.page
    c.seek(519)
    c.detail("edit")
    page.locator('#changeNight select[name="vent"]').select_option("off")
    c.act("#changeNight .primary")
    c.seek(500)
    c.click('[data-branch="heat_only"]')
    c.act('[data-run="request"]')
    assert "heat_only" in c.now()["branches"]
    c.seek(518)
    assert "heat_only" in c.now()["branches"]
    c.seek(519)
    state = c.now()
    assert "heat_only" not in state["branches"] and "heat_only" not in state["forecast"]["future"]
    c.click('[data-branch="heat_only"]')
    expect(page.locator("#sheet")).to_contain_text("请求后现场已变化")
    c.shot("changed-after-request")
    c.act('[data-run="request"]')
    assert "heat_only" in c.now()["branches"]
    c.seek(579)
    assert "heat_only" not in c.now()["branches"]
    assert c.now()["control"]["commands"] == 0
    c.note("先在 519 秒改现场，再在 500 秒发起假设请求，回到 519 秒必须重新核对")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/binding-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = ReplayCheck(b, args.out)
        try:
            timeline(c, url)
            backdated_request(c)
            assert not c.log["errors"], c.log["errors"]
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
