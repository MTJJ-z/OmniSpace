"""Deterministically hold one server reply while the user makes a second choice."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


def fast_takeover(check):
    page = check.page
    check.click('[data-permission="confirm"]')
    expect(page.locator('[data-permission="confirm"]')).to_have_attribute("aria-pressed", "true")
    check.cmd("start")
    expect(page.locator('[aria-label="暂停时钟"]')).to_be_visible()
    held = []

    def delay(route):
        if route.request.post_data_json["action"] == "confirm":
            held.append((route, route.fetch()))
        else:
            route.continue_()

    page.route("**/api/action", delay)
    with page.expect_request("**/api/action"):
        check.cmd("confirm")
    # The original control is still visible to the user while the reply is held.
    check.cmd("takeover")
    assert len(held) == 1
    route, answer = held.pop()
    assert answer.status == 200
    route.fulfill(response=answer)
    expect(page.locator("#control h2")).to_have_text("手动接管")
    page.unroute("**/api/action", delay)
    check.cmd("next")
    expect(page.locator('[data-command="start"]')).to_be_visible(timeout=4000)
    assert check.state()["speed"] == 0
    assert all(status == 200 for _, status in check.log["actions"])
    assert not [k for k, _ in check.log["actions"] if k == "speed"]
    check.note("确认回包暂缓时立即接管，不重启时钟或阻断下一次场景")


def hold_before_check(check):
    p = check.page
    check.click('[data-detail="settings"]')
    p.locator('#sceneForm [name="hold"]').check()
    p.locator('#sceneForm [name="permission"]').select_option("confirm")
    check.click("#sceneForm .primary")
    expect(p.locator("#sheet")).not_to_be_visible()
    check.cmd("start")
    check.cmd("confirm")
    expect(p.locator("#control h2")).to_have_text("待执行器复核")
    prepared = check.state()
    assert prepared["task"]["command"] is None and prepared["speed"] == 0
    check.click('[data-detail="change"]')
    check.cmd("enter")
    check.cmd("execute")
    expect(p.locator("#control h2")).to_have_text("已停止")
    assert check.state()["task"]["command"] is None
    check.note("逐次同意后在执行前停住，期间有人进入，独立复核阻断指令")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/fast-click")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = Check(b, args.out)
        try:
            c.page.goto(url)
            fast_takeover(c)
            hold_before_check(c)
            assert not c.log["errors"], c.log["errors"]
        finally:
            print(c.log.get("actions"))
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
