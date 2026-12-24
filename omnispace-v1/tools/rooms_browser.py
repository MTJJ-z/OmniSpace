"""Real DOM tests of the two-room study with an isolated server and context."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

PLAY = "**/api/rooms/play/**"
CHECK = "**/api/rooms/check/**"


class Trial(Check):
    def ready(self):
        expect(self.page.locator(".rrRoot")).to_have_attribute("aria-busy", "false")

    def step(self, selector):
        self.click(selector)
        self.ready()

    def pick(self, key, value):
        self.page.select_option("#rr" + key, value)
        self.ready()
        expect(self.page.locator("#rr" + key)).to_have_value(value)

    def grab(self, pattern, action):
        with self.page.expect_response(pattern) as response:
            action()
        r = response.value
        assert r.ok, (r.status, r.url)
        self.ready()
        return r.json()

    def start(self, url):
        p = self.page
        self.url = url
        self.writes = []

        def record(req):
            if req.method != "GET" and not req.url.endswith("/api/new"):
                self.writes.append((req.method, req.url))

        self.ctx.on("request", record)
        p.goto(url + "#study")
        expect(p.locator("[href='#study/rooms']")).to_be_visible()
        self.before = self.state("record")
        menu = self.state("rooms")
        self.menu = menu
        result = self.grab(PLAY, lambda: self.click("a[href='#study/rooms']"))
        self.original = result
        self.log["study"] = dict(first=menu["first_seed"], pilot=menu["pilot"], sha256=menu["scores"])
        assert result["arm"] == menu["graph"] and result["item"] == 1 and result["task"] == "on10s"
        assert "observed" not in result
        assert result["graph"]["edges"] == result["graph_after"]["edges"] + 1
        assert len(result["scores"]) == 17
        expect(p.locator(".rrRoot .rrFlow .rrRemoved")).to_have_count(1)
        expect(p.locator(".rrForecast .rrFigure").first).to_contain_text("完整图")
        self.shot("rooms-initial", viewport=True)
        answer = self.grab(CHECK, lambda: self.click("[data-r-act=check]"))
        assert answer.pop("observed") == 1 and result == answer
        expect(p.locator(".rrSeen")).to_contain_text("核验为开")
        self.step("[data-r-task=on2h]")
        expect(p.locator(".rrSeen")).to_have_count(0)
        absent = self.grab(CHECK, lambda: self.click("[data-r-act=check]"))
        assert absent["observed"] is None
        expect(p.locator(".rrSeen")).to_contain_text("无法核实")
        self.note("页面只在主动核对时取单一时刻的核验，缺少两小时标签不计为关")

    def hide_and_restore(self):
        p = self.page
        typical = self.grab(PLAY, lambda: self.click("[data-r-task=typical]"))
        for k in self.menu["masked"]:
            assert typical["rows"][k] is None
        assert all(list(v) == ["typical"] for v in typical["scores"].values())
        expect(p.locator(".rrHidden")).to_have_count(2)
        expect(p.locator("#rrChange option[value=off]")).to_have_count(0)
        self.step('[data-r-zone="1"]')
        expect(p.locator(".rrHidden")).to_have_count(2)
        shift = self.grab(PLAY, lambda: p.select_option("#rrScene", "shifted"))
        for key in ("rows", "scores", "graph", "masked", "graph_after"):
            assert shift[key] == typical[key]
        self.step('[data-r-zone="0"]')
        self.step("[data-r-task=on10s]")
        self.pick("Change", "occupied")
        expect(p.locator(".rrEdited")).to_contain_text("有人")
        expect(p.locator("[data-r-act=check]")).to_have_count(0)
        self.step("[data-r-act=undo]")
        self.pick("Scene", "blackout")
        expect(p.locator('[data-r-signal="0"] .rrLatest')).to_have_text("离线")
        self.pick("Scene", "move")
        expect(p.locator('[data-r-signal="5"]')).to_contain_text("旧绑定")
        self.click('[data-r-signal="5"]')
        expect(p.locator("dialog")).to_contain_text("旧绑定")
        p.keyboard.press("Escape")
        self.pick("Scene", "replacement")
        expect(p.locator('[data-r-signal="0"]')).to_contain_text("旧绑定")
        restored = self.grab(PLAY, lambda: p.select_option("#rrScene", "main"))
        assert restored == self.original
        self.note("典型任务换回路输出不变。临时改读数后禁用核验，掉线和登记变动均能恢复")

    def diagram(self):
        p = self.page
        self.pick("Model", "entity_gate")
        expect(p.locator(".rrGraphFoot")).to_contain_text("506 条边")
        self.step('[data-r-layer="0"]')
        self.click("[data-r-all]")
        expect(p.locator(".rrSheetList button")).to_have_count(22)
        self.click(".rrSheetList button:first-child")
        expect(p.locator("dialog")).to_contain_text("第 2 层")
        p.keyboard.press("Escape")
        self.click(".rrSink")
        expect(p.locator("dialog")).to_contain_text("自身信息")
        p.keyboard.press("Escape")
        self.click(".rrRemoved")
        self.step("dialog [data-r-cut=base]")
        expect(p.locator(".rrRemoved")).to_have_count(0)
        self.step("[data-r-act=swap]")
        expect(p.locator("#rrModel")).to_have_value("object_gate")
        self.step('[data-r-layer="2"]')
        self.pick("Cut", "second_room")
        before = p.url
        displayed = p.locator(".rrAnswer").inner_text()
        self.shot("object-after-group", viewport=True)
        p.reload()
        self.ready()
        assert p.url == before and p.locator(".rrAnswer").inner_text() == displayed
        self.pick("Cut", "through_climate")
        expect(p.locator(".rrSink")).to_contain_text("温")
        self.pick("Cut", "all")
        expect(p.locator(".rrFlow .rrRemoved")).to_have_count(5)
        expect(p.locator(".rrGraphFoot")).to_contain_text("· 0 条边")
        self.step("[data-r-act=restore]")
        expect(p.locator("#rrCut")).to_have_value("base")
        expect(p.locator(".rrGraphFoot")).not_to_contain_text("→")
        self.note("逐边恢复、两种节点粒度、移去 B 浴室、经过温度的路径和全断重算。重载网址保留设置")

    def review(self):
        p = self.page
        self.step("[data-r-page=results]")
        expect(p.locator(".rrOrder button")).to_have_count(17)
        self.step("[data-r-part=test_time]")
        self.pick("Load", "cycling")
        self.pick("Metric", "fn")
        self.pick("Target", "on2h")
        self.pick("Sub", "meter_only")
        self.step("[data-r-focus=trees]")
        expect(p.locator(".rrRight h2")).to_have_text("提升树")
        self.shot("timed-holdout")
        self.click("[data-r-act=details]")
        expect(p.locator("dialog .rrBins>div")).to_have_count(11)
        p.keyboard.press("Escape")
        self.click("[data-r-act=costs]")
        expect(p.locator("dialog")).to_contain_text("树节点")
        if not self.menu["pilot"]:
            expect(p.locator("dialog")).to_contain_text("相同样本交错计时")
            expect(p.locator("dialog")).to_contain_text("页面 · 四个时距")
            self.shot("costs", viewport=True)
        p.keyboard.press("Escape")
        if not self.menu["pilot"]:
            self.pick("Metric", "portable")
            listing = p.locator(".rrOrder button b").all_text_contents()
            assert len(listing) == 17 and all(k.endswith(" ms") for k in listing), listing
            self.pick("Load", "main")
            self.step("[data-r-part=test_new]")
            assert p.locator(".rrOrder button b").all_text_contents() == listing
            self.note("17 个候选均展示逐条页面耗时，切换家庭分区与观测条件不改变验证期耗时")
            self.pick("Metric", "fn")
        self.click("[data-r-act=compare]")
        expect(p.locator("dialog")).to_contain_text("整户 95%")
        p.keyboard.press("Escape")
        self.click("[data-r-act=method]")
        expect(p.locator("dialog")).to_contain_text(self.menu["scores"])
        p.keyboard.press("Escape")
        self.step("[data-r-page=masks]")
        expect(p.locator(".rrDiverge button")).to_have_count(22)
        self.step("[data-r-part=test_new]")
        self.pick("Slice", "winter")
        self.pick("Probe", "second_room")
        expect(p.locator(".rrRight")).to_contain_text("节点减少")
        if not self.menu["pilot"]:
            expect(p.locator(".rrRight")).to_contain_text("页面模型提速")
        self.click(".rrOpen summary")
        expect(p.locator(".rrOpen button")).to_have_count(5)
        self.pick("Audit", "trees")
        expect(p.locator(".rrInterventions")).to_contain_text("沿用旧房间归属")
        self.shot("reassessment")
        self.step("[data-r-example]")
        expect(p.locator("#rrCut")).to_have_value("second_room")
        expect(p.locator("#rrScene")).to_have_value("main")
        expect(p.locator("#rrChange")).to_have_value("full")
        expect(p.locator("#rrModel")).to_have_value(self.menu["graph"])
        self.note("比较两类留出、间歇供电、取暖缺测、两小时漏报、校准和成本。可带着成组遮挡回到演示")

    def narrow(self):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 844})
        p.goto(self.url + "#study/rooms/play/1/main/on10s/entity_gate/meter/full/2/0")
        expect(p.locator("#rrCut")).to_have_value("meter")
        self.step("[data-r-act=check]")
        p.locator(".rrDiagram").scroll_into_view_if_needed()
        self.shot("narrow", viewport=True)
        self.shot("narrow-page")
        tested = []
        for k in ("play", "results", "masks"):
            self.step(f"[data-r-page={k}]")
            if k == "play":
                self.pick("Model", "object_gate_varied")
                self.pick("Cut", "through_climate")
                self.pick("Scene", "shifted")
                self.pick("Item", "4")
            elif k == "results":
                self.step("[data-r-focus=object_gate_varied]")
                assert p.locator(".rrRight").bounding_box()["y"] < 260
            else:
                self.pick("Probe", "second_room")
                self.click(".rrOpen summary")
            for w in (320, 300, 344, 360, 390, 446, 478, 530, 720, 901, 921, 950, 1112, 1200, 1450):
                p.set_viewport_size({"width": w, "height": 750})
                page, clipped = p.evaluate("""()=>[document.documentElement.scrollWidth,
                    [...document.querySelectorAll('.rrRoot *:not(select):not(svg)')]
                        .filter(e=>e.clientWidth>0&&e.scrollWidth>e.clientWidth+2)
                        .map(e=>[e.tagName,e.className,e.scrollWidth-e.clientWidth,e.innerText?.slice(0,24)])]""")
                assert page <= w and not clipped, (k, w, page, clipped)
                tested.append([k, w])
                if w == 320:
                    self.shot(k + "-320")
        self.log["widths"] = tested
        self.note("三个页面各测 15 种宽度，300–1450 像素，无页面溢出或标签截断")

    def race(self):
        p = self.page
        p.goto(self.url + "#study/rooms/play/99/invalid/on10s/constructor/random/high")
        expect(p.locator("#rrItem")).to_have_value("1")
        expect(p.locator("#rrModel")).to_have_value(self.menu["graph"])
        self.step("[data-r-act=restore]")
        frame = "()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))"

        def hold(selector, pattern=PLAY):
            held = []
            p.route(pattern, lambda route: held.append(route), times=1)
            with p.expect_request(pattern):
                self.click(selector)
            expect(p.locator(".rrRoot")).to_have_attribute("aria-busy", "true")
            return held[0]

        def release(route, pattern=PLAY):
            with p.expect_response(pattern):
                route.continue_()
            p.evaluate(frame)

        old = hold("[data-r-act=check]", CHECK)
        self.step('[data-r-step="1"]')
        release(old, CHECK)
        self.ready()
        expect(p.locator("#rrItem")).to_have_value("2")
        expect(p.locator(".rrSeen")).to_have_count(0)
        old = hold('[data-r-step="1"]')
        self.step('[data-r-step="1"]')
        release(old)
        expect(p.locator("#rrItem")).to_have_value("4")
        old = hold("[data-r-task=on5m]")
        self.step("[data-r-task=typical]")
        release(old)
        expect(p.locator(".rrHidden")).to_have_count(2)
        old = hold("[data-r-task=on30m]")
        self.step("[data-r-page=results]")
        release(old)
        expect(p.locator(".rrOrder")).to_be_visible()
        self.step("[data-r-page=play]")
        old = hold("[data-r-task=on2h]")
        self.click(".rrRoot [href='#study']")
        expect(p.locator("a[href='#study/rooms']")).to_be_visible()
        release(old)
        assert p.url.endswith("#study")
        self.note("异常深链回落，迟到核验、连续换片、先后遮挡、异步切页和离开实验，均保留最后选择")
        assert not self.writes, self.writes
        assert self.state("record") == self.before
        self.note("无业务写入，无外部请求，模拟家庭状态和版本完全相同")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=ROOT / "runs/rooms-browser")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = Trial(b, args.out)
        try:
            trial.start(url)
            trial.hide_and_restore()
            trial.diagram()
            trial.review()
            trial.narrow()
            trial.race()
            assert not trial.log["errors"], trial.log["errors"]
        except Exception:
            if not trial.page.is_closed():
                trial.shot("failure")
            raise
        finally:
            trial.finish()
            b.close()


if __name__ == "__main__":
    main()
