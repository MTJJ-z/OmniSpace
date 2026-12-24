"""Cross-tab deletion and late-response checks. Use only disposable local sessions."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, serving
from export_browser import capture
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck

BOX = "omnispace:lab:v1"
ENTER = "#sessionEnded [data-global=reload]"
OPEN = "[data-command=start]"
HISTORY = "[data-global=history]"


class Session(ReplayCheck):
    def watch(self):
        self.creations = 0
        self.files = []
        self.ctx.on("request", self.count)
        self.page.on("download", lambda _file: self.files.append("download"))

    def count(self, request):
        if request.url.endswith("/api/new"):
            self.creations += 1

    def release(self, held):
        route, response = held
        with self.page.expect_response(route.request.url):
            route.fulfill(response=response)
        self.page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

    def retire(self, url):
        other = self.open_page()
        other.goto(url + "/#bedroom")
        other.locator("footer [data-global=boundary]").click()
        other.locator("[data-global=erase]").click()
        with other.expect_response("**/api/action") as item:
            other.locator("[data-global=clear]").click()
        assert item.value.json() == {"removed": True}
        other.locator(OPEN).wait_for()
        other.locator(HISTORY).click()
        expect(other.locator("#sheet [data-global=bedroomExport]")).to_be_visible()
        expect(other.locator("[data-history]")).to_have_count(0)
        other.keyboard.press("Escape")
        return other

    def ended(self):
        p = self.page
        expect(p.locator(ENTER)).to_be_visible()
        expect(p.locator(".watchRoot,#control,#scene,#sheet > *,#sheet[open]")).to_have_count(0)
        expect(p.locator(HISTORY)).to_be_disabled()
        expect(p.locator("footer [data-global=export]")).to_be_disabled()
        assert "Q1" not in p.locator("body").text_content()
        assert not self.files

    def resume(self, peer, start):
        self.ended()
        self.click(ENTER)
        self.page.locator(start).first.wait_for()
        assert self.creations == self.before + 1
        assert self.state()["revision"] == self.now()["revision"] == 0
        assert not self.state()["task"] and self.state()["scenario"]["permission"] == "observe"
        assert not self.now()["saved"] and not self.now()["memory"]["questions"]
        assert not self.now()["memory"]["preference"]
        # Confirm the other page is reading the *same* fresh session without
        # printing or persisting an identifier.
        with peer.expect_response("**/api/action") as event:
            peer.locator("[data-permission=confirm]").click()
        assert (
            self.state()["scenario"]["permission"]
            == event.value.json()["scenario"]["permission"]
            == "confirm"
        )
        peer.close()
        assert not self.files

    def history(self, url):
        p = self.page
        p.goto(url + "/#bedroom")
        with p.expect_response("**/api/action") as task:
            self.cmd("start")
        assert task.value.json()["task"]["phase"] == "skip"
        p.locator("[data-command=next]").wait_for()
        self.before = self.creations
        held = capture(p, "**/api/record", lambda: self.click(HISTORY))
        assert held[1].json()["state"]["bedroom"]["task"]
        peer = self.retire(url)
        self.release(held)
        self.ended()
        self.shot("retired", viewport=True)
        self.resume(peer, OPEN)
        self.note(
            "清除前已读出的历史即使迟到也不再显示。旧页不建会话，重新进入时与发起页共用一份新记录"
        )

    def queued(self, url):
        p = self.page
        p.goto(url + "/#bedroom")
        p.reload()
        self.before = self.creations
        held = capture(p, "**/api/action", lambda: self.click("[data-permission=auto]"))
        self.click("[data-permission=observe]")
        peer = self.retire(url)
        # Re-enter and act before the old write's HTTP 200 arrives.
        self.resume(peer, OPEN)
        self.release(held)
        assert self.state()["revision"] == 1
        assert self.state()["scenario"]["permission"] == "confirm"
        assert self.log["actions"][-1] == ["configure", 200]
        self.note("旧自动授权的迟到回包和排队的修改均未进入重新打开的会话")

    def private(self, url, delayed_storage=False):
        p = self.page
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        self.act(".reviewWeek")
        self.act("#consult .primary")
        self.detail("ask")
        self.act("[data-run=ask]")
        self.act("#consult .primary")
        self.detail("answer")
        p.locator("#answerForm [name=save]").check()
        self.act("#answerForm button")
        self.act("[data-detail=saveCut]")
        assert self.now()["memory"]["preference"]["value"] == "remind10"
        self.click("footer [data-global=export]")
        expect(p.locator(".fileReview pre")).to_contain_text("remind10")
        self.before = self.creations
        held = capture(p, "**/api/export", lambda: self.click("[data-global=saveReplay]"))
        peer = self.retire(url)
        if not delayed_storage:
            self.ended()
        self.release(held)
        self.ended()
        self.shot("no-download", viewport=True)
        self.resume(peer, ".scopeSwitch")
        self.note("明确保存的偏好、问题和个人判断已清除，迟到的导出没有触发下载")

    def simultaneous(self, url, no_locks):
        p = self.page
        if no_locks:
            self.ctx.add_init_script("Object.defineProperty(navigator,'locks',{value:undefined})")
        else:
            self.ctx.add_init_script("""{
                window.requested=false
                const enter=navigator.locks.request.bind(navigator.locks)
                navigator.locks.request=(...args)=>{window.requested=true;return enter(...args)}
            }""")
        held = []
        p.route("**/api/new", lambda r: held.append((r, r.fetch())), times=1)
        with p.expect_request("**/api/new"):
            p.goto(url + "/#bedroom")
        peer = self.open_page()
        peer.goto(url + "/#bedroom")
        if no_locks:
            peer.locator(OPEN).wait_for()
        else:
            peer.wait_for_function("window.requested")
        assert len(held) == 1 and held[0][1].status == 201
        self.release(held[0])
        for tab in p, peer:
            tab.locator(OPEN).wait_for()
        with peer.expect_response("**/api/action"):
            peer.locator("[data-permission=confirm]").click()
        with p.expect_response("**/api/record") as event:
            self.click(HISTORY)
        assert event.value.json()["state"]["bedroom"]["site"]["scenario"]["permission"] == "confirm"
        assert self.creations == (2 if no_locks else 1)
        peer.close()
        self.note("并发打开首屏，两页加入同一会话，已存在的记录未被迟到的新会话覆盖")

    def isolated(self, url):
        self.ctx.add_init_script("""Object.defineProperty(window,'localStorage',
            {get:()=>{throw new DOMException('Not allowed','SecurityError')}})""")
        p = self.page
        p.goto(url + "/#bedroom")
        self.click("[data-permission=confirm]")
        expect(p.locator("[data-permission=confirm]")).to_have_attribute("aria-pressed", "true")
        peer = self.retire(url)
        with p.expect_response("**/api/action") as task:
            self.cmd("start")
        result = task.value.json()["task"]
        assert result["phase"] == "confirm" and not result["command"]
        self.cmd("cancel")
        p.locator("[data-command=next]").wait_for()
        assert self.creations == 3
        peer.close()
        self.note("本地存储被禁用时按页隔离，另一页清除没有丢失本页配置，也没有复制授权")

    def switch_after_delete(self, url):
        p = self.page
        p.goto(url + "/#bedroom")
        self.cmd("start")
        p.locator("[data-command=next]").wait_for()
        self.click("footer [data-global=boundary]")
        self.click("[data-global=erase]")
        waiting = []
        p.route("**/api/action", lambda r: waiting.append(r), times=1)
        with p.expect_request("**/api/action"):
            self.click("[data-global=clear]")
        self.close()
        self.click('#nav [href="#replay"]')
        self.ready(fallback=True)
        self.click(HISTORY)
        p.locator("[data-history]").wait_for()
        assert len(waiting) == 1
        with p.expect_response("**/api/action") as receipt:
            waiting[0].continue_()
        assert receipt.value.json() == {"removed": True}
        expect(p.locator("#sheet")).to_be_hidden()
        self.ready(fallback=True)
        expect(p.locator("[data-history]")).to_have_count(0)
        assert self.creations == 2 and self.state()["task"] is None and self.now()["revision"] == 0
        self.shot("navigated", viewport=True)
        self.note("发起清除后在同页切到七晚回放。即使响应到达时用户已经打开过旧历史，仍清除全部旧内容")

    def disconnected(self, url):
        p = self.page
        p.goto(url + "/#bedroom")
        p.locator(OPEN).wait_for()
        with p.expect_response("**/api/action") as task:
            self.cmd("start")
        p.locator("[data-command=next]").wait_for()
        # Another client deletes the disposable session directly, without
        # any client-side storage event. The next read sees a real HTTP 410.
        result = self.ctx.request.post(
            url + "/api/action",
            headers={"X-Omni-Session": p.evaluate("key=>localStorage.getItem(key)", BOX)},
            data={
                "screen": "bedroom",
                "revision": task.value.json()["revision"],
                "action": "wipe",
                "payload": {},
            },
        )
        assert result.status == 200 and result.json() == {"removed": True}
        with p.expect_response("**/api/record") as gone:
            self.click(HISTORY)
        assert gone.value.status == 410
        self.ended()
        assert self.creations == 1
        self.click(ENTER)
        p.locator(OPEN).wait_for()
        assert self.creations == 2 and self.state()["revision"] == 0 and self.state()["task"] is None
        for error in self.log["errors"]:
            assert error == "Failed to load resource: the server responded with a status of 410 (Gone)"
        self.log["expected_410"] = self.log.pop("errors")
        self.log["errors"] = []
        self.note("只在服务端删除，历史查询收到 410 后收起旧任务，明确选择重新进入前不创建替代会话")

    def run(self, url, mode):
        self.watch()
        if mode in ("no-broadcast", "deferred"):
            self.ctx.add_init_script("delete window.BroadcastChannel")
        if mode == "deferred":
            self.ctx.add_init_script(
                "window.addEventListener('storage', e=>e.stopImmediatePropagation())"
            )
            self.private(url, True)
        elif mode in ("broadcast", "no-broadcast"):
            if mode == "no-broadcast":
                self.page.set_viewport_size({"width": 320, "height": 800})
            self.history(url)
            self.private(url)
            self.queued(url)
        elif mode in ("locks", "no-locks"):
            self.simultaneous(url, mode == "no-locks")
        elif mode == "separate":
            self.isolated(url)
        elif mode == "navigation":
            self.switch_after_delete(url)
        elif mode == "expired":
            self.disconnected(url)
        self.log["created"] = self.creations
        assert not self.files and not self.log["errors"], self.log["errors"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "runs/session-browser")
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        report = {}
        for mode in [
            "broadcast",
            "no-broadcast",
            "deferred",
            "navigation",
            "expired",
            "locks",
            "no-locks",
            "separate",
        ]:
            out = args.out / mode
            out.mkdir(parents=True, exist_ok=True)
            trial = Session(b, out)
            try:
                print("CASE", mode, flush=True)
                trial.run(url, mode)
                report[mode] = {"created": trial.creations, "checks": trial.log["assertions"]}
            except Exception:
                trial.shot("failure")
                raise
            finally:
                trial.finish()
        b.close()
        (args.out / "session-checks.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
