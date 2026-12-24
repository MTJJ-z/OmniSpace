"""End-to-end product checks against a disposable server and Chromium profile."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def serving(path, port=0):
    proc = subprocess.Popen(
        [sys.executable, "start.py", "--db", str(path), "--port", str(port)],
        stdout=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    )
    try:
        line = proc.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
        if not match:
            raise RuntimeError(line)
        yield match[0]
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdout.close()


class Check:
    def __init__(self, browser, output):
        self.out = output
        self.log = {"chromium": browser.version, "errors": [], "assertions": [], "captures": []}
        self.ctx = browser.new_context(
            viewport={"width": 1440, "height": 960},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            reduced_motion="reduce",
        )
        self.ctx.route("**/*", self.route)
        self.ctx.on("response", self.response)
        self.page = self.open_page()

    def response(self, response):
        if response.url.endswith("/api/action"):
            action = response.request.post_data_json["action"]
            self.log.setdefault("actions", []).append([action, response.status])
            if response.status >= 400:
                issue = f"{action} failed with HTTP {response.status}"
                self.log["errors"].append(issue)
                print(issue, flush=True)

    def route(self, route):
        url = route.request.url
        if url.startswith(("http://127.0.0.1:", "blob:", "data:")):
            route.continue_()
        else:
            self.log["errors"].append("unexpected network request")
            route.abort()

    def open_page(self):
        p = self.ctx.new_page()
        p.set_default_timeout(18000)
        p.on("pageerror", lambda err: self.log["errors"].append(str(err)))
        p.on(
            "console",
            lambda msg: self.log["errors"].append(msg.text[:190]) if msg.type == "error" else None,
        )
        return p

    def note(self, text):
        self.log["assertions"].append(text)
        print("PASS", text, flush=True)

    def shot(self, name, *, viewport=False):
        p = self.page
        layout = p.evaluate("""() => ({width:document.documentElement.clientWidth,
        scroll:document.documentElement.scrollWidth, height:document.body.scrollHeight})""")
        if viewport:
            layout["viewport_height"] = p.viewport_size["height"]
        self.log["captures"].append(dict(name=name, **layout))
        p.screenshot(path=self.out / (name + ".png"), full_page=not viewport, animations="disabled")
        assert layout["width"] + 1 >= layout["scroll"], (name, layout)
        print(name, layout, flush=True)

    def click(self, selector):
        self.page.locator(selector).first.click()

    def cmd(self, key):
        self.click(f'[data-command="{key}"]')

    def state(self, screen="bedroom"):
        return self.page.evaluate(
            """async screen=>
        (await fetch('/api/'+screen,{headers:{'X-Omni-Session':localStorage.getItem('omnispace:lab:v1')}})).json()""",
            screen,
        )

    def load(self, url):
        self.page.goto(url, wait_until="domcontentloaded")
        self.page.locator('#scene[data-scene="loaded"][data-furniture="3"]').wait_for(timeout=30000)

    def step1(self, url):
        self.load(url)
        p = self.page
        self.shot("bedroom")
        self.click(".pin.meter")
        expect(p.locator("#sheet")).to_contain_text("sensor.master_thermometer")
        p.keyboard.press("Escape")
        self.click('[data-view="map"]')
        self.shot("plan")
        self.click('[data-room-id="room:living"]')
        p.locator("#objects").select_option("furniture:living-table")
        expect(p.locator("#sheet code")).to_have_text("furniture:living-table")
        expect(p.locator("#sheet")).to_contain_text("无观测绑定")
        p.keyboard.press("Escape")
        self.click('[data-view="3d"]')
        canvas = p.locator("#scene canvas")
        initial = canvas.screenshot()
        canvas.focus()
        p.keyboard.press("ArrowRight")
        expect(canvas).to_be_visible()
        assert canvas.screenshot() != initial
        self.click('[data-camera="reset"]')
        self.note("r4 模型加载、转动、平面图、无实体家具、观测身份")
        self.cmd("start")
        expect(p.locator("#control h2")).to_have_text("保持现状")
        assert self.state()["task"]["command"] is None
        self.cmd("next")
        self.click('[data-permission="auto"]')
        expect(p.locator('[data-permission="auto"]')).to_have_attribute("aria-pressed", "true")
        self.cmd("start")
        expect(p.locator("#control h2")).to_have_text("跟踪中")
        expect(p.locator(".proof")).to_contain_text("红外已发射")
        expect(p.locator(".proof")).to_contain_text("制热 26 ℃")
        p.locator('[aria-label="暂停时钟"]').click()
        self.shot("heating")
        for _ in range(3):
            if not self.state()["active"]:
                break
            self.click('[data-seconds="300"]')
        expect(p.locator("#control h2")).to_have_text("已达标")
        t = self.state()["task"]
        assert t["command"]["setpoint"] == 26 and t["device"]["matched"] and t["ambient"]["reached"]
        assert sum(e["kind"] == "sent" for e in t["events"]) == 1
        self.shot("reached")
        self.click('[data-detail="log"]')
        expect(p.locator("#sheet")).to_contain_text("独立温度计确认")
        self.shot("evidence")
        p.keyboard.press("Escape")
        self.note("默认只观察，自动制热仅一条，设备与温度分别取证")
        self.cmd("next")
        self.click('[data-permission="confirm"]')
        expect(p.locator('[data-permission="confirm"]')).to_have_attribute("aria-pressed", "true")
        self.cmd("start")
        expect(p.locator("#control h2")).to_have_text("等待确认")
        self.shot("confirm")
        self.click('[data-detail="change"]')
        self.cmd("enter")
        self.cmd("confirm")
        expect(p.locator("#control h2")).to_have_text("已停止")
        assert self.state()["task"]["command"] is None
        self.cmd("next")
        self.cmd("start")
        self.cmd("cancel")
        expect(p.locator("#control h2")).to_have_text("本次取消")
        self.cmd("next")
        self.cmd("start")
        self.cmd("confirm")
        self.cmd("takeover")
        expect(p.locator("#control h2")).to_have_text("手动接管")
        self.note("确认前有人进入，执行器阻断；这次不用；下一次重新授权；手动接管")
        self.cmd("next")
        self.click('[data-detail="settings"]')
        p.locator('select[name="device"]').select_option("ambiguous")
        p.locator('select[name="room"]').select_option("")
        self.click("#sceneForm .primary")
        self.cmd("start")
        self.cmd("choose")
        expect(p.locator("#control h2")).to_have_text("需要指定空调")
        self.click('[data-node="ha/ac-01"]')
        expect(p.locator("#control h2")).to_have_text("等待确认")
        self.click('[data-seconds="60"]')
        expect(p.locator("#control h2")).to_have_text("已过期")
        self.note("目标歧义、逐次确认超时、旧计划失效")
        self.cmd("next")
        self.click('[data-detail="settings"]')
        p.locator('select[name="device"]').select_option("verified")
        p.locator('select[name="room"]').select_option("room:master")
        p.locator('select[name="permission"]').select_option("auto")
        self.click("#sceneForm .primary")
        expect(p.locator("#sheet")).not_to_be_visible()
        p.locator('[name="response"]').select_option("manual")
        expect(p.locator('[name="response"]')).to_have_value("manual")
        self.cmd("start")
        expect(p.locator("#control h2")).to_have_text("跟踪中")
        self.before = self.state()["task"]["command"]
        assert self.before is not None
        self.page.close()

    def restarted(self, url):
        self.page = p = self.open_page()
        self.load(url)
        expect(p.locator("#control h2")).to_have_text("重启后已停止")
        assert self.state()["task"]["command"] == self.before
        with p.expect_download() as waiting:
            self.click('footer [data-global="export"]')
        waiting.value.save_as(self.out / "browser-record.json")
        export = json.loads((self.out / "browser-record.json").read_bytes())
        ids = export["state"]["bedroom"]["lock"]["sent"]
        assert len(ids) == len(set(ids))
        self.note("关闭浏览器、全新 Python 服务进程恢复、导出核对无重放")
        self.cmd("next")
        expect(p.locator('[data-command="start"]')).to_be_visible()
        for width in (912, 768, 390, 320):
            p.set_viewport_size({"width": width, "height": 844})
            self.shot(f"bedroom-{width}")
        self.cmd("start")
        self.click('[data-detail="change"]')
        self.shot("controls-320")
        self.cmd("ir")
        self.click('[data-detail="change"]')
        self.cmd("report")
        self.click('[data-detail="change"]')
        self.click("#meterForm .primary")
        expect(p.locator("#control h2")).to_have_text("已达标")
        self.shot("reached-320")
        self.click('[data-global="boundary"]')
        self.click('[data-global="erase"]')
        self.click('[data-global="clear"]')
        expect(p.locator('[data-command="start"]')).to_be_visible(timeout=25000)
        assert self.state()["task"] is None and not self.state()["history"]
        self.note("窄屏操作、手动注入四级证据、清除本地记录")

    def finish(self):
        (self.out / "browser.json").write_text(
            json.dumps(self.log, ensure_ascii=False, indent=2), encoding="utf8"
        )
        self.ctx.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=executable, args=["--enable-unsafe-swiftshader"])
        db = Path(tmp) / "test.db"
        check = Check(browser, args.out)
        try:
            with serving(db) as url:
                check.step1(url)
            with serving(db, int(url.rsplit(":", 1)[-1])) as restarted:
                check.restarted(restarted)
            assert not check.log["errors"], check.log["errors"]
        except Exception:
            if not check.page.is_closed():
                check.shot("failure")
            raise
        finally:
            check.finish()
            browser.close()


if __name__ == "__main__":
    main()
