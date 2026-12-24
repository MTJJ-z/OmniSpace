"""Verify the downloaded bytes and exercise delayed replies across two local tabs."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from browser import ROOT, serving
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck

PREVIEW = ".fileReview"
SAVE = "[data-global=saveReplay]"
FOOT = "footer [data-global=export]"


def capture(page, endpoint, operation):
    """Read a response from the local app but don't deliver it to this tab yet."""
    queued = []

    def hold(route):
        queued.append((route, route.fetch()))

    page.route(endpoint, hold, times=1)
    with page.expect_request(endpoint):
        operation()
    limit = time.monotonic() + 10
    while not queued and time.monotonic() < limit:
        page.wait_for_timeout(20)
    assert len(queued) == 1
    route, response = queued[0]
    assert response.status == 200
    return route, response


class Review(ReplayCheck):
    def preview(self):
        p = self.page
        button = p.locator(FOOT)
        expect(button).to_have_text("导出回放记录")
        button.click()
        expect(p.locator(SAVE)).to_be_visible()
        raw = p.locator(PREVIEW + " pre").text_content()
        doc = json.loads(raw)
        assert doc["simulated"] and doc["format"] == "omnispace-local/v2"
        assert set(doc["state"]) == {"replay"}
        current = self.now()
        assert doc["revision"] == current["revision"]
        subject = doc["state"]["replay"]
        for k, v in current["clock"].items():
            assert subject[k] == v
        assert not any(
            x in raw for x in ('"bedroom"', '"_path"', '"last_edit"', '"answer_at"', '"budget_changes"')
        )
        assert subject["control"]["commands"] == subject["control"]["sent"] == 0
        return subject

    def save(self, name):
        p = self.page
        raw = p.locator(PREVIEW + " pre").text_content()
        with p.expect_download() as event:
            self.click(SAVE)
        path = self.out / (name + ".json")
        event.value.save_as(path)
        assert path.read_bytes() == raw.encode()
        assert self.now()["revision"] == json.loads(raw)["revision"]
        self.close()
        expect(p.locator(PREVIEW)).to_have_count(0)

    def layout(self):
        p = self.page
        for width in (
            1440,
            1280,
            1040,
            961,
            960,
            912,
            861,
            860,
            768,
            720,
            701,
            700,
            600,
            540,
            480,
            414,
            411,
            410,
            390,
            375,
            360,
            340,
            320,
            300,
        ):
            p.set_viewport_size({"width": width, "height": 840})
            assert p.evaluate("""()=>document.documentElement.scrollWidth<=innerWidth+1 &&
             [...document.querySelectorAll('.fileReview, .sheetContent,.fileScope, .fileReview .evalRow, .fileReview button, footer')].every(el=>el.scrollWidth<=el.clientWidth+1)"""), (
                width
            )
            self.log.setdefault("widths", []).append(width)
            if width in (1440, 390, 300):
                self.shot(f"owner-{width}", viewport=True)
        self.click(".fileReview summary")
        expect(p.locator(PREVIEW + " pre")).to_be_visible()
        assert p.evaluate("""()=>document.querySelector('.sheetContent').scrollWidth<=innerWidth+1""")
        self.shot("json-300", viewport=True)

    def member(self, value):
        self.detail("memory")
        self.select("#who", value)
        expect(self.page.locator("#who")).to_have_value(value)
        self.close()

    def scoped(self, url):
        p = self.page
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        self.act(".reviewWeek")
        self.act("#consult .primary")
        self.detail("ask")
        self.act("[data-run=ask]")
        pending = self.preview()
        assert pending["memory"]["questions"][0]["open"]
        self.save("pending")
        self.act("#consult .primary")
        self.detail("answer")
        p.locator("#answerForm [name=save]").check()
        self.act("#answerForm button")
        self.act("[data-detail=saveCut]")
        active = self.preview()
        q = active["memory"]["questions"][0]
        assert q["reply"]["delay_seconds"] == 86400 and q["reply"]["confirmed"]
        assert active["memory"]["preference"]["origin"] == q["id"] == "Q1"
        assert len(active["cuts"]) == 1
        self.layout()
        self.save("owner")
        self.act('.dateTabs [data-day="7"]')
        assert self.preview() == pending
        self.close()
        self.note("下周一提问，次日补答并保存。下载与预览逐字节相符。回看提问时刻看不到后来回答")
        self.act('.dateTabs [data-day="9"]')
        self.act("[data-run=cancel]")
        self.detail("edit")
        p.locator("#changeNight [name=water]").select_option("on")
        self.act("#changeNight .primary")
        for who in ("V", "unknown"):
            self.member(who)
            view = self.preview()
            assert view["observed"]["water"] is True
            assert not view["cuts"] and not view["requests"]
            assert not any(x in json.dumps(view) for x in ("Q1", "remind10", "exception"))
            assert bool(view["memory"]) == (who == "V")
            self.shot(who + "-300", viewport=True)
            self.save(who)
        self.member("U")
        report = self.preview()
        assert any(e["change"].get("exception") for e in report["edits"])
        self.close()
        self.note("现场用水可共享，U 的回答、判断和当次例外不会出现在 V 或身份未知的下载中")

    def same_tab(self, url):
        p = self.page
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        self.detail("memory")
        p.locator('#preferenceForm [name="explicit"]').check()
        route, response = capture(p, "**/api/action", lambda: p.locator("#who").select_option("V"))
        assert route.request.post_data_json["action"] == "focus"
        self.click("#preferenceForm button")
        route.fulfill(response=response)
        expect(p.locator(".scopeSwitch")).to_contain_text("成员 V")
        expect(p.locator("#toast")).to_contain_text("本次操作没有提交")
        current = self.now()
        assert current["clock"]["member"] == "V" and not current["memory"]["preference"]
        assert all(op != "save" for op, _ in self.log["actions"])
        self.shot("queued-form", viewport=True)
        self.close()
        self.note("同页切换成员的响应被暂缓，旧表单排队时锁定原版本，切换后不提交")

    @staticmethod
    def switch_tab(tab, who):
        tab.locator(".scopeSwitch").click()
        with tab.expect_response("**/api/action"):
            tab.locator("#who").select_option(who)
        expect(tab.locator(".scopeSwitch")).to_contain_text("成员 " + who)
        tab.keyboard.press("Escape")

    def cross_tab(self, url, broadcast):
        p = self.page
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        p.set_viewport_size({"width": 390, "height": 850})
        self.detail("memory")
        p.locator("#preferenceForm [name=explicit]").check()
        expect(p.locator("#who")).to_have_value("U")
        q = self.open_page()
        q.goto(url + "/#replay")
        self.switch_tab(q, "V")
        p.bring_to_front()
        if not broadcast:
            with p.expect_response("**/api/replay"):
                p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(p.locator(".scopeSwitch")).to_contain_text("成员 V")
        expect(p.locator("#sheet")).to_be_hidden()
        expect(p.locator("#preferenceForm")).to_have_count(0)
        assert self.now()["memory"]["preference"] is None
        self.note("跨页更新使未提交的旧成员表单失效，另一成员没有被写入偏好")
        created = []
        p.on("download", lambda item: created.append(item.suggested_filename))
        for endpoint, member in [("export", "U"), ("revision", "V")][: 2 if broadcast else 1]:
            prior = self.preview()
            assert prior["member"] != member
            route, answer = capture(p, "**/api/" + endpoint, lambda: self.click(SAVE))
            self.switch_tab(q, member)
            if broadcast:
                expect(p.locator("#sheet")).to_contain_text("本次没有下载")
            route.fulfill(response=answer)
            expect(p.locator("#sheet")).to_contain_text("本次没有下载")
            self.shot(("sync" if broadcast else "fallback") + "-" + endpoint, viewport=True)
            assert not created
            self.click("#sheet [data-global=reload]")
            expect(p.locator(".scopeSwitch")).to_contain_text("成员 " + member)
            assert self.now()["clock"]["member"] == member
            self.log.setdefault("blocked", []).append(
                dict(
                    endpoint=endpoint,
                    earlier=prior["member"],
                    latest=member,
                    status=answer.status,
                    files=len(created),
                )
            )
        q.close()
        assert not created
        self.note("响应返回途中切换，旧记录即使已取得 HTTP 200 也不会下载")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/export-browser")
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "local.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        try:
            for name in ("scoped", "queued", "tabs", "fallback"):
                out = args.out / name
                out.mkdir(exist_ok=True, parents=True)
                c = Review(browser, out)
                try:
                    if name == "scoped":
                        c.scoped(url)
                    elif name == "queued":
                        c.same_tab(url)
                    else:
                        if name == "fallback":
                            c.ctx.add_init_script(
                                "Object.defineProperty(window,'BroadcastChannel',{value:undefined})"
                            )
                        c.cross_tab(url, name == "tabs")
                    assert not c.log["errors"], c.log["errors"]
                finally:
                    c.finish()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
