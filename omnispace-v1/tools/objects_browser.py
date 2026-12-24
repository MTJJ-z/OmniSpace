"""Inspect real snapshot responses from a disposable local server, including late fetches."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, serving
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck


class Objects(ReplayCheck):
    def opening(self, url):
        p = self.page
        p.goto(url)
        expect(p.locator('[data-global="objects"]')).to_be_visible()
        counts = []
        p.on("request", lambda r: counts.append(r.url) if r.url.endswith("/api/graph") else None)
        self.inspect("room:master")
        read = p.locator('[data-feature="temperature"]')
        expect(read.locator("strong")).to_have_text("22 ℃")
        expect(p.locator('[data-feature="occupied"] strong')).to_have_text("无人")
        read.locator("summary").first.click()
        for text in (
            "观测",
            "启动基线",
            "sensor.master_thermometer",
            "实际采样",
            "发生",
            "到达",
            "可见",
            "120 秒",
        ):
            expect(p.locator("#sheet")).to_contain_text(text)
        self.capture("temperature")
        read.locator(".objSample .objLink").click()
        expect(p.locator("#objects")).to_have_value("ha/master-temp")
        expect(p.locator(".objFact")).to_contain_text("汇总判断")
        self.section("bindings")
        expect(p.locator(".objBinding")).to_contain_text("sensor / virtual / temp-01")
        self.click("[data-previous]")
        expect(p.locator("#objects")).to_have_value("room:master")
        self.section("links")
        expect(p.locator('.objLinks [data-object-id="room:bath2"]')).to_have_count(1)
        expect(p.locator(".objLinks")).to_contain_text("相邻 · 连通")
        self.click('.objLinks [data-object-id="ha/ac-01"]')
        expect(p.locator('[data-feature="mode"] strong')).to_have_text("已关机")
        expect(p.locator('[data-feature="setpoint"] strong')).to_have_text("未知")
        self.section("bindings")
        expect(p.locator("#sheet")).to_contain_text("设定制热")
        expect(p.locator("#sheet")).to_contain_text("能力不授予控制权限")
        expect(p.locator("#sheet")).to_contain_text("同源通道")
        self.capture("capability")
        self.find("客厅茶几", "furniture:living-table")
        expect(p.locator(".objEmpty")).to_contain_text("无观测绑定")
        self.capture("table")
        self.find("sensor.master_thermometer", "ha/master-temp")
        self.find("temp-01", "ha/master-temp")
        self.find("ac-01", "ha/ac-01")
        self.find("客厅茶几", "furniture:living-table")
        search = p.locator("#object-query")
        search.fill("unknown<&>地址")
        expect(p.locator(".objResults")).to_contain_text("没有匹配")
        search.press("Escape")
        expect(search).to_have_value("")
        expect(p.locator("#sheet")).to_be_visible()
        self.capture("table-keyboard")
        assert len(counts) == 1, counts
        self.click("[data-fresh]")
        expect(p.locator("#objects")).to_have_value("furniture:living-table")
        assert len(counts) == 2
        self.close()
        self.note("从房间到探头、空调、无实体家具，共用一个快照，手动刷新才重复查询")

    def find(self, text, key):
        search = self.page.locator("#object-query")
        search.fill(text)
        search.press("Enter")
        expect(self.page.locator("#objects")).to_have_value(key)
        expect(self.page.locator("#sheet code")).to_have_text(key)

    def inspect(self, key):
        self.click('[data-global="objects"]')
        expect(self.page.locator("#objects")).to_have_value(key)
        expect(self.page.locator("#sheet code")).to_have_text(key)

    def section(self, key):
        btn = self.page.locator(f'.objSections [data-section="{key}"]')
        btn.click()
        expect(btn).to_have_attribute("aria-pressed", "true")
        expect(btn).to_be_focused()

    def capture(self, name):
        p = self.page
        info = p.locator(".sheetContent").evaluate(
            "(el)=>({width:el.clientWidth,scroll:el.scrollWidth,viewport:innerWidth})"
        )
        self.log["captures"].append(dict(name=name, **info))
        assert info["width"] + 1 >= info["scroll"], (name, info)
        p.screenshot(path=self.out / (name + ".png"), animations="disabled")

    def conflicting(self):
        p = self.page
        p.set_viewport_size({"width": 320, "height": 755})
        self.click('[data-detail="settings"]')
        p.locator('select[name="quality"]').select_option("conflict")
        self.click("#sceneForm .primary")
        expect(p.locator("#sheet")).to_be_hidden()
        self.inspect("room:master")
        temp = p.locator('[data-feature="temperature"]')
        expect(temp.locator("strong")).to_have_text("未知")
        expect(temp).to_contain_text("读数冲突")
        self.capture("conflict-320")
        temp.locator("summary").first.click()
        expect(temp.locator(".objSample")).to_have_count(2)
        temp.locator(".objSample summary").first.click()
        self.capture("raw-320")
        temp.locator(".objSample .objLink").first.click()
        expect(p.locator(".objFact")).to_contain_text("读数冲突")
        self.section("bindings")
        expect(p.locator(".objBinding")).to_have_count(1)
        self.capture("source-320")
        self.close()
        self.note("双温度源冲突仍为未知，选择一个探头查看绑定不会隐去另一方")

    def late(self):
        p = self.page
        held = []

        def pause(route):
            held.append(route)

        with p.expect_request("**/api/graph"):
            p.route("**/api/graph", pause, times=1)
            self.click('[data-global="objects"]')
        expect(p.locator("#sheet")).to_contain_text("正在读取")
        self.close()
        self.click('[data-global="boundary"]')
        expect(p.locator("#sheet-title")).to_have_text("数据与边界")
        with p.expect_response("**/api/graph") as done:
            held.pop().continue_()
        assert done.value.json()["source"] == "bedroom"
        p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        expect(p.locator("#sheet-title")).to_have_text("数据与边界")
        expect(p.locator("#objects")).to_have_count(0)
        self.close()
        self.note("关闭查询后到达的快照不能覆盖另一个已打开的窗口")

    def rewind(self, url):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 840})
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        self.shot("week-entry")
        self.inspect("ha/bath-heater")
        expect(p.locator('[data-feature="heating"] strong')).to_have_text("开")
        expect(p.locator('[data-feature="light"] strong')).to_have_text("未知")
        expect(p.locator('[data-feature="heating"]')).to_contain_text("同源")
        self.capture("heater-390")
        self.section("bindings")
        expect(p.locator(".objChange")).to_have_count(0)
        self.close()
        self.seek(600)
        self.detail("edit")
        self.act('[data-run="replace"]')
        self.inspect("ha/bath-heater")
        expect(p.locator(".objSnapshot")).to_contain_text("拓扑 v2")
        expect(p.locator('[data-feature="heating"] strong')).to_have_text("未知")
        self.section("bindings")
        self.click(".objChange summary")
        expect(p.locator(".objChange")).to_contain_text("地址相同，设备已换")
        expect(p.locator(".objChange")).to_contain_text("channel-2/unit-2")
        self.capture("replacement-390")
        self.close()
        self.seek(599)
        p.set_viewport_size({"width": 320, "height": 720})
        self.shot("rewind-week")
        if not p.locator("#toast").is_hidden():
            raise AssertionError("回看更换前的时刻仍显示刚换机的消息")
        self.inspect("ha/bath-heater")
        expect(p.locator(".objSnapshot")).to_contain_text("拓扑 v1")
        self.section("bindings")
        expect(p.locator(".objChange")).to_have_count(0)
        expect(p.locator("#sheet")).not_to_contain_text("unit-2")
        self.capture("rewind-320")
        self.close()
        # Hold the seek until after the inspector has opened.
        held = []
        p.route("**/api/action", lambda route: held.append(route), times=1)
        with p.expect_request("**/api/action"):
            p.locator("#cursor").fill("600")
        self.click('[data-global="objects"]')
        expect(p.locator("[data-object-view]")).to_be_visible()
        expect(p.locator("[data-object-view]")).to_contain_text("正在读取")
        self.capture("pending-320")
        held.pop().continue_()
        expect(p.locator(".objSnapshot")).to_contain_text("拓扑 v2")
        expect(p.locator(".objSnapshot")).to_contain_text("21:10:00")
        self.close()
        assert self.now()["control"]["commands"] == 0
        self.note("回放第 600 秒换机，可对照前后注册身份，回到 599 秒没有后续更换信息")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/objects-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = Objects(b, args.out)
        try:
            c.opening(url)
            c.conflicting()
            c.late()
            c.rewind(url)
            assert not c.log["errors"], c.log["errors"]
        except Exception:
            c.page.screenshot(path=c.out / "failure.png")
            raise
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
