"""Hold responses in disposable browser tabs to check ownership at render and submit time."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from export_browser import capture
from playwright.sync_api import expect, sync_playwright


class Cursor(Check):
    def release(self, held):
        route, response = held
        with self.page.expect_response(route.request.url):
            route.fulfill(response=response)
        self.page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

    def attempt(self, selector):
        # Try an ordinary click if the old control is still on screen, then
        # exercise a keyboard activation already queued on the same element.
        first = self.page.locator(selector).first
        if first.is_visible():
            first.click()
        elif first.count():
            first.evaluate("e=>e.click()")

    def local(self, url):
        p = self.page
        result = {}
        p.goto(url + "/#study/asking/play/1/96/trees/first/open,open,open/-")
        expect(p.locator("#askSlider")).to_have_value("96")
        held = capture(p, "**/api/asking/play", lambda: self.click('[data-t="0"]'))
        self.attempt("[data-ask-log]")
        self.release(held)
        expect(p.locator("#askSlider")).to_have_value("0")
        result["future_log"] = bool(p.locator("#sheet[open] .askLog").count())
        self.shot("ask-rewind", viewport=True)
        p.keyboard.press("Escape")
        p.goto(url + "/#replay")
        p.locator(".scopeSwitch").wait_for()
        held = capture(p, "**/api/action", lambda: self.click('.dateTabs [data-day="4"]'))
        self.attempt("[data-detail=edit]")
        self.release(held)
        expect(p.locator('.dateTabs [data-day="4"]')).to_have_attribute("aria-pressed", "true")
        result["old_form"] = bool(p.locator("#sheet[open] #changeNight").count())
        self.shot("night", viewport=True)
        if result["old_form"]:
            p.locator("#changeNight [name=exception]").check()
            self.click("#changeNight button.primary")
            expect(p.locator("#sheet")).to_be_hidden()
        current = self.state("replay")
        assert current["clock"]["day"] == 4
        result["cross_day_edit"] = current["settings"]["exception"]
        p.locator(".scopeSwitch").click()
        held = capture(p, "**/api/action", lambda: p.locator("#who").select_option("V"))
        result["wrong_heading"] = p.locator("#who").input_value() != "U"
        p.keyboard.press("Escape")
        self.release(held)
        expect(p.locator(".scopeSwitch")).to_contain_text("成员 V")
        result["reopened"] = bool(p.locator("#sheet[open]").count())
        result["residual_form"] = bool(p.locator("#sheet #who").count())
        p.keyboard.press("Escape")
        return result

    def tabs(self, url, has_channel):
        p = self.page
        q = self.open_page()
        if has_channel:
            p.evaluate("""()=>{
                window.notices=[]
                window.observer=new BroadcastChannel("omnispace:local-change")
                observer.onmessage=e=>notices.push(e.data)
            }""")
        else:
            assert p.evaluate("typeof BroadcastChannel") == "undefined"
        held = capture(p, "**/api/action", lambda: self.click('.dateTabs [data-day="1"]'))
        q.goto(url + "/#replay")
        q.locator(".scopeSwitch").click()
        expect(q.locator("#who")).to_have_value("V")
        q.locator("#who").select_option("U")
        expect(q.locator(".scopeSwitch")).to_contain_text("成员 U")
        if has_channel:
            p.wait_for_function("notices.length>0")
            assert set(p.evaluate("notices")) == {"changed"}
            p.evaluate("observer.close()")
        p.bring_to_front()
        self.release(held)
        expect(p.locator('.dateTabs [data-day="1"]')).to_have_attribute("aria-pressed", "true")
        owner = self.state("replay")["clock"]["member"]
        assert owner == "U"
        result = {"outdated_header": p.locator(".scopeSwitch").inner_text().strip() != "成员 " + owner}
        p.locator(".scopeSwitch").click()
        result["outdated_member"] = p.locator("#who").input_value() != owner
        self.shot("member", viewport=True)
        p.keyboard.press("Escape")
        q.close()
        held = capture(p, "**/api/record", lambda: self.click("[data-global=history]"))
        p.keyboard.press("Escape")
        self.click("[data-global=boundary]")
        self.release(held)
        result["history_overwrites"] = p.locator("#sheet-title").inner_text() != "数据与边界"
        p.keyboard.press("Escape")
        return result

    def grants(self, url):
        p = self.page
        p.goto(url + "/#bedroom")
        start = p.locator("[data-command=start]")
        settings = p.locator("[data-detail=settings]").first
        power = p.locator("[data-permission][aria-pressed=true]")
        form = p.locator("#sheet[open] #sceneForm")
        select = form.locator("[name=permission]")

        def apply(fields):
            with p.expect_response("**/api/action") as saving:
                form.locator("button").click()
            assert saving.value.request.post_data_json["payload"] == fields
            expect(form).to_have_count(0)
            expect(start).to_be_enabled()

        expect(power).to_have_attribute("data-permission", "observe")
        # The server writes the grant, but the other tab withdraws it before
        # this response arrives. Both the summary and the form must agree.
        held = capture(p, "**/api/action", lambda: self.click("[data-permission=auto]"))
        q = self.open_page()
        q.goto(url + "/#bedroom")
        expect(q.locator("[data-permission=auto]")).to_have_attribute("aria-pressed", "true")
        q.locator("[data-permission=observe]").click()
        expect(q.locator("[data-permission=observe]")).to_have_attribute("aria-pressed", "true")
        p.bring_to_front()
        self.release(held)
        expect(start).to_be_enabled()
        expect(power).to_have_attribute("data-permission", "observe")
        settings.click()
        expect(select).to_have_value("observe")
        self.shot("revoked", viewport=True)
        p.keyboard.press("Escape")
        q.close()

        cases = [("auto", "observe"), ("auto", "confirm"), ("confirm", "observe")]
        for minutes, (old, new) in enumerate(cases, 8):
            if self.state()["scenario"]["permission"] != old:
                settings.click()
                select.select_option(old)
                apply({"permission": old})
            expect(power).to_have_attribute("data-permission", old)
            held = capture(
                p, "**/api/action", lambda value=new: self.click(f"[data-permission={value}]")
            )
            assert held[1].json()["scenario"]["permission"] == new
            expect(settings).to_be_disabled()
            expect(start).to_be_disabled()
            settings.evaluate("e=>e.click()")
            start.evaluate("e=>e.click()")
            expect(form).to_have_count(0)
            self.release(held)
            expect(power).to_have_attribute("data-permission", new)
            settings.click()
            expect(select).to_have_value(new)
            form.locator("[name=minutes]").fill(str(minutes))
            apply({"minutes": minutes})
            state = self.state()
            assert state["scenario"]["permission"] == new and state["task"] is None
        with p.expect_response("**/api/action") as opening:
            self.cmd("start")
        task = opening.value.json()["task"]
        assert task["phase"] == "skip" and task["command"] is None
        self.note("撤回授权后，旧回包没有恢复授权。改时长只提交时长。仅观察时开启洗澡模式没有虚拟发令")

    def mismatch(self, url):
        p = self.page
        before = self.state("replay")

        def other(patch):
            def inject(route):
                data = route.request.post_data_json | patch
                route.fulfill(response=route.fetch(post_data=data))

            return inject

        def empty(route):
            route.fulfill(status=200, content_type="application/json", body="{}")

        p.goto(url + "/#study/asking/play/1/96/trees/first/open,open,open/-")
        expect(p.locator(".askRoot")).to_contain_text("10 分钟提醒")
        for handler in [other({"blocks": ["open"] * 3}), empty]:
            self.click("[data-ask=conditions]")
            p.locator("#askGate1").select_option("unknown")
            p.route("**/api/asking/play", handler, times=1)
            self.click("#askConditions button[type=submit]")
            expect(p.locator("[data-ask=retry]")).to_be_visible()
            expect(p.locator(".askRoot")).not_to_contain_text("10 分钟提醒")
            assert "open,unknown,open" in p.url
            self.click("[data-ask=retry]")
            expect(p.locator(".askContext")).to_contain_text("身份未知")
            expect(p.locator(".askRoot")).not_to_contain_text("10 分钟提醒")
        self.shot("unknown", viewport=True)
        self.click("[data-ask=reset]")
        expect(p.locator("#askSlider")).to_have_value("0")
        self.click('[data-t="144"]')
        expect(p.locator("#askSlider")).to_have_value("144")
        p.route("**/api/asking/play", other({"stop": None}), times=1)
        self.click("[data-ask=cancel]")
        expect(p.locator("[data-ask=retry]")).to_be_visible()
        assert p.url.endswith("/144")
        self.click("[data-ask=retry]")
        expect(p.locator("[data-path='0'] h2")).to_have_text("已撤销")

        p.goto(url + "/#study/rooms")
        self.click("[data-r-act=check]")
        p.locator(".rrSeen").wait_for()
        p.route("**/api/rooms/play/**", empty, times=1)
        self.click("[data-r-task=typical]")
        expect(p.locator("[data-r-act=retry]")).to_be_visible()
        expect(p.locator(".rrSeen,.rrHistoryRow")).to_have_count(0)
        self.click("[data-r-act=retry]")
        expect(p.locator(".rrHidden")).to_have_count(2)

        p.goto(url + "/#study/d2")
        self.click("[data-pick=remind]")
        p.locator(".trialPlayback").wait_for()
        p.route("**/api/d2/play", other({"prior": ["quiet"]}), times=1)
        self.click("[data-trial=advance]")
        expect(p.locator("[data-trial=retry]")).to_be_visible()
        expect(p.locator(".trialReply,[data-pick]")).to_have_count(0)
        assert "/play/1/remind/" in p.url
        self.shot("prior", viewport=True)
        self.click("[data-trial=retry]")
        expect(p.locator("#trialQuestion")).to_contain_text("已用过")
        expect(p.locator("[data-pick=remind]")).to_have_count(0)
        assert before == self.state("replay")
        self.note(
            "同一片段、时刻与策略下，错误的身份条件、撤销或名额历史都被拒绝。缺失响应时不再展示先前的核验答案"
        )

    def run(self, url, channel, probe):
        if not channel:
            self.ctx.add_init_script("delete window.BroadcastChannel")
        self.page.set_viewport_size({"width": 1150, "height": 860})
        issues = self.local(url)
        issues.update(self.tabs(url, channel))
        self.log["issues"] = issues
        self.log["broadcast_enabled"] = channel
        print(json.dumps(issues), flush=True)
        if not probe:
            assert not any(issues.values())
            if channel:
                self.mismatch(url)
            self.grants(url)
            self.note("未沿用旧依据、旧表单或已关闭的弹窗，另一页在等待期间切换的成员优先")
        assert not self.log["errors"], self.log["errors"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/cursor-browser")
    parser.add_argument(
        "--probe", action="store_true", help="Only record old-version symptoms for a comparison"
    )
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        for mode in ["broadcast", "no-broadcast"]:
            out = args.out / mode
            out.mkdir(parents=True, exist_ok=True)
            trial = Cursor(b, out)
            try:
                trial.run(url, mode == "broadcast", args.probe)
            except Exception:
                if not trial.page.is_closed():
                    trial.shot("failure")
                raise
            finally:
                trial.finish()
        b.close()


if __name__ == "__main__":
    main()
