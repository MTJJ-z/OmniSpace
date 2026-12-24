"""Exercise paired replies through Chromium, including the JSON and room views."""

import argparse
import os
import shutil
import tempfile
from itertools import product
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class Probe(Check):
    def post(self, selector, action, keyboard=False):
        p = self.page
        with p.expect_response("**/api/action") as result:
            if keyboard:
                p.locator(selector).press("Enter")
            else:
                p.locator(selector).click()
        assert result.value.ok and result.value.request.post_data_json["action"] == action
        state = result.value.json()
        self.page.wait_for_function(
            """id=>!id || document.querySelector("#control .number")?.textContent===id""",
            arg=(state["task"] or {}).get("id"),
        )
        return state

    def setup(self, url):
        p = self.page
        p.goto(url)
        self.click('[href="#bedroom/probe"]')
        expect(p.locator("[data-probe-setup]")).to_be_visible()
        initial = self.state()
        assert (
            initial["revision"] == 0
            and initial["task"] is None
            and initial["scenario"]["permission"] == "observe"
        )
        self.shot("guide")
        configured = self.post("[data-probe-setup]", "configure", True)
        expect(p.locator("[data-permission=observe]")).to_be_focused()
        assert configured["task"] is None and configured["scenario"] == initial["scenario"] | {
            "response": "manual"
        }
        self.post("[data-permission=auto]", "configure")
        state = self.start()
        expect(p.locator("#probeTitle")).to_be_focused()
        self.note("实验链接只显示引导，手动反馈不改变授权，明确开启后才创建一次任务")
        return state

    def start(self):
        state = self.post("[data-command=start]", "start")
        expect(self.page.locator("#pairSource")).to_be_visible()
        assert state["speed"] == 0 and state["task"]["phase"] == "tracking"
        return state

    def another(self):
        self.post("[data-command=next]", "next")
        expect(self.page.locator("[data-command=start]")).to_be_visible()
        return self.start()

    def batch(self, channel, pattern, keyboard=False):
        p = self.page
        p.locator("#pairSource").select_option(channel)
        key = f"[data-arrival={pattern}]"
        s = self.post(key, "probe", keyboard)
        last = next(e for e in reversed(s["task"]["events"]) if e["kind"] == "probe")
        assert (last["channel"], last["pattern"]) == (channel, pattern)
        expect(p.locator("#probes .probeTrail b")).to_have_text(
            {"gateway": "红外网关", "meter": "独立温度计", "device": "空调"}[channel]
            + " · "
            + {"conflict": "同刻冲突", "late": "旧样本后到", "ordered": "顺序到达", "echo": "重复回报"}[
                pattern
            ]
        )
        lines = p.locator("#probes .arrivals tbody tr").all_inner_texts()
        assert len(lines) == 2
        for line, row in zip(lines, last["arrivals"], strict=True):
            for k in ("observed_at", "received_at"):
                assert fmt(row[k]) in line
        if s["active"]:
            expect(p.locator("#pairSource")).to_have_value(channel)
            if keyboard:
                expect(p.locator(key)).to_be_focused()
        return s, last

    def fresh(self, key):
        return self.post(f"[data-fresh={key}]", "advance" if key == "age" else key)

    def layout(self):
        problems = self.page.evaluate("""()=>Array.from(document.querySelectorAll(
        '#probes button,#probes .probeFact,.proofStep,.arrivals,.arrivals td,.probeGuide,.pairPick,#probeTitle'
        )).filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1).map(el=>[el.tagName,el.textContent,el.clientWidth,el.scrollWidth])""")
        assert not problems, problems

    def boundary(self):
        p = self.page
        s, _ = self.batch("device", "conflict", True)
        expect(p.locator('[data-proof="2"]')).to_contain_text("冲突")
        assert s["device_state"]["reason"] == "conflict"
        self.fresh("meter")
        expect(p.locator("#control .decision")).to_contain_text("室温已达标，空调回报冲突")
        for width in (
            1440,
            1280,
            1100,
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
            360,
            340,
            320,
            300,
        ):
            p.set_viewport_size({"width": width, "height": 850})
            self.layout()
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            self.log.setdefault("widths", []).append(width)
            if width in (1440, 861, 701, 390, 300):
                self.shot("conflict-" + str(width))
        self.click("#proof [data-detail=log]")
        p.locator("#sheet .arrivals").scroll_into_view_if_needed()
        self.layout()
        expect(p.locator("#sheet .arrivals")).to_contain_text("24 ℃")
        self.shot("timeline-300", viewport=True)
        p.keyboard.press("Escape")
        p.reload()
        expect(p.locator('[data-proof="2"]')).to_contain_text("冲突")
        self.fresh("report")
        expect(p.locator("#control h2")).to_have_text("已达标")
        expect(p.locator("#probes .pairButtons")).to_have_count(0)
        self.shot("restored-300")
        self.note("同刻相反回报不能与有效室温拼成完成，刷新后仍需最新采样，24 个屏宽核对所有控件")

    def matrix(self):
        p = self.page
        cases = []
        for channel, pattern in product(
            ("device", "gateway", "meter"), ("ordered", "late", "echo", "conflict")
        ):
            p.set_viewport_size({"width": 390 if len(cases) % 2 else 768, "height": 870})
            start = self.another()
            if channel == "meter":
                self.fresh("report")
            else:
                self.fresh("meter")
            s, last = self.batch(channel, pattern)
            self.layout()
            contested = pattern in ("late", "conflict")
            assert last["status"] == (pattern if contested else "current")
            if pattern == "echo":
                assert sum(e["accepted"] for e in last["arrivals"]) == 1
            if contested:
                proof = {"gateway": 1, "device": 2, "meter": 3}[channel]
                expect(p.locator(f'[data-proof="{proof}"]')).to_contain_text(
                    "乱序" if pattern == "late" else "冲突"
                )
            pending = contested or channel == "gateway"
            assert s["active"] == pending
            if pattern == "late":
                self.shot(channel + "-late")
            if channel == "gateway":
                assert not s["task"]["device"]
                if contested:
                    self.fresh("ir")
            if pending:
                s = self.fresh("meter" if channel == "meter" else "report")
            assert s["task"]["phase"] == "done"
            expect(p.locator("#control h2")).to_have_text("已达标")
            assert start["task"]["command"] == s["task"]["command"]
            assert sum(e["kind"] == "sent" for e in s["task"]["events"]) == 1
            cases.append(
                dict(
                    task=s["task"]["id"],
                    source=channel,
                    pattern=pattern,
                    initial_state=last["status"],
                    needed_more=pending,
                    outcome=s["task"]["phase"],
                )
            )
        self.log["cases"] = cases
        self.note(
            "三路各四种到达情况。乱序或冲突必须用新证据消解，重复报文只接纳一次，网关不能代替设备回报"
        )

    def stale(self):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 860})
        self.another()
        self.batch("device", "echo")
        self.fresh("age")
        expect(p.locator('[data-proof="2"]')).to_contain_text("制热 26 ℃")
        s = self.fresh("meter")
        assert s["device_state"]["reason"] == "stale"
        expect(p.locator('[data-proof="2"]')).to_contain_text("过期")
        self.click('[data-proof="2"]')
        expect(p.locator("#sheet")).to_contain_text("历史设备回报")
        expect(p.locator("#sheet")).to_contain_text("读数过期")
        self.shot("stale-390", viewport=True)
        p.keyboard.press("Escape")
        self.post("[data-command=cancel]", "cancel")
        expect(p.locator(".probeNext")).to_contain_text("此前的指令无法撤回")
        self.shot("cancelled-390")
        self.another()
        self.batch("device", "conflict")
        self.click("[data-detail=change]")
        self.post("[data-command=reboot]", "reboot")
        p.reload()
        expect(p.locator("#control h2")).to_have_text("重启后已停止")
        expect(p.locator("[data-fresh]")).to_have_count(0)
        ledger = self.state("record")["state"]["bedroom"]["lock"]
        assert len(set(ledger["sent"])) == len(ledger["sent"]) == 15
        self.log["ledger"] = ledger
        self.note(
            "有效期 120 秒与 121 秒，历史回报保留，取消或模拟重启后无续发，15 个任务一一对应 15 条虚拟命令"
        )


def fmt(stamp):
    seconds = (stamp + 8 * 3600) % 86400
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/probe-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "probe.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = Probe(browser, args.out)
        try:
            c.setup(url)
            c.boundary()
            c.matrix()
            c.stale()
            assert not c.log["errors"], c.log["errors"]
        finally:
            c.finish()
            browser.close()


if __name__ == "__main__":
    main()
