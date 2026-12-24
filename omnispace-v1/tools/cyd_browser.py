"""Read-only view separation, history scrubbing, navigation and narrow-screen tests."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class GatewayCheck(Check):
    def act(self, target, step, view="ha"):
        p = self.page
        old = p.locator(".cydMonitor").element_handle()
        with p.expect_response(f"**/api/lab/cyd/{view}/{step}") as response:
            if target == "select":
                p.locator("#cydPick").select_option(str(step))
            elif target == "slide":
                p.locator("#cydSlide").fill(str(step))
            else:
                self.click(target)
        old.wait_for_element_state("hidden")
        old.dispose()
        block = response.value.json()
        assert len(block["readings"]) == step + 1 and ("trace" in block) == (view == "bench")
        if view == "bench":
            assert block["trace"][-1]["t"] == block["readings"][-1]["t"]
        expect(p.locator("#cydPick")).to_have_value(str(step))
        expect(p.locator("#cydSlide")).to_have_value(str(step))
        expect(p.locator(f"[data-cyd={view}]")).to_have_attribute("aria-pressed", "true")
        assert p.url.endswith(f"#lab/cyd/{step + 1}" + ("/bench" if view == "bench" else ""))
        return block

    def sheet(self, tag, key):
        self.click(tag)
        expect(self.page.locator("#sheet")).to_contain_text(key)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#sheet")).to_be_hidden()

    def playback(self, url):
        p = self.page
        p.goto(url + "/#lab")
        self.click("[data-exhibit=cyd]")
        expect(p.locator(".cydConclusion")).to_contain_text("只确认模拟发射")
        self.shot("cyd-ir")
        self.sheet("[data-lab=manifest]", "e9d22829")
        self.sheet("[data-cyd=read]", "transmitted_only")
        self.sheet('[data-cyd-item="2"]', "completed")
        first = self.act('[data-cyd-jump="9"]', 9)
        assert first["services"][-1]["outcome"] == "unknown"
        expect(p.locator(".cydEvidence")).not_to_contain_text("已扣留")
        self.shot("ha-unknown")
        bench = self.act("[data-cyd=bench]", 9, "bench")
        assert first["readings"] == bench["readings"] and first["services"] == bench["services"]
        expect(p.locator(".cydRows button").first).to_contain_text("回执已扣留")
        self.shot("bench-held")
        self.sheet('[data-cyd-item="2"]', '"held": true')
        self.act("[data-cyd=next]", 10, "bench")
        expect(p.locator(".cydRows button").first).to_contain_text("回执已迟发")
        expect(p.locator(".cydFacts")).to_contain_text("结果未知")
        self.sheet('[data-cyd-item="2"]', '"release": true')
        earlier = self.act("slide", 0, "bench")
        assert not earlier["services"] and not any(x["kind"] == "cmd" for x in earlier["trace"])
        expect(p.locator(".cydRows button")).to_have_count(0)
        self.note("两种视角分离。等待、扣留、迟发、回拖四个位置的可见证据均与请求对应")
        self.act("[data-cyd=ha]", 0)
        for view in ("ha", "bench"):
            if view == "bench":
                self.act("[data-cyd=bench]", 21, "bench")
            for i in range(1, 22) if view == "ha" else range(21):
                data = self.act("select", i, view)
                reads = data["readings"]
                for row, key in enumerate(("online", "ready")):
                    lane = p.locator(".cydLane").nth(row)
                    expect(lane.locator(".cydTrue")).to_have_count(
                        sum(r["states"][key] == "on" for r in reads)
                    )
                    expect(lane.locator(".cydFalse")).to_have_count(
                        sum(r["states"][key] == "off" for r in reads)
                    )
                if view == "ha":
                    values = [
                        len(data["services"]),
                        *(
                            sum(x["outcome"] == v for x in data["services"])
                            for v in ("blocked", "unknown")
                        ),
                    ]
                else:
                    commands = [e for e in data["trace"] if e["kind"] == "cmd"]
                    acks = [e for e in data["trace"] if e["kind"] == "ack" and not e["release"]]
                    values = [
                        len(commands),
                        *(max((e[k] for e in acks), default=0) for k in ("leds", "ir")),
                    ]
                assert [int(n) for n in p.locator(".cydStats b").all_text_contents()] == values
                if view == "bench" and i in (14, 17, 20):
                    self.shot(reads[-1]["label"])
        self.note("逐点比对两条状态轨和服务、拦截、未知、指示灯、发射、发令六项计数")
        p.reload()
        expect(p.locator(".cydConclusion")).to_contain_text("旧消息不能恢复控制")
        expect(p.locator("[data-cyd=bench]")).to_have_attribute("aria-pressed", "true")
        self.act("[data-cyd=next]", 21, "bench")
        expect(p.locator(".cydConclusion")).to_contain_text("完成新一轮握手")
        self.sheet("[data-cyd=log]", '"kind": "subscribed"')

    def narrow(self):
        p = self.page
        self.act("select", 9, "bench")
        widths = (
            1440,
            1240,
            1201,
            1200,
            1174,
            1090,
            1060,
            992,
            961,
            960,
            810,
            761,
            760,
            621,
            620,
            520,
            456,
            455,
            390,
            365,
            360,
            320,
        )
        for w in widths:
            p.set_viewport_size({"width": w, "height": 840})
            failed = p.evaluate("""async()=>{
                 await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))
                 return [document.body,...document.querySelectorAll(
                 'nav,.labTabs,.cydControl,.cydControl .labCases,.cydTrack,.cydLayout,.cydControls,.cydToggle,.cydHead,.cydDevice,.cydFacts button,.cydRows button,.cydBottom,.cydStats,.labFoot')]
                 .filter(n=>n.scrollWidth>n.clientWidth+1)
                 .map(n=>[n.className||n.tagName,n.scrollWidth,n.clientWidth])
            }""")
            assert not failed, (w, failed)
            if w in (390, 320):
                self.shot(f"cyd-{w}")
        self.act("[data-cyd=ha]", 9)
        self.act('[data-cyd-jump="20"]', 20)
        self.act("[data-cyd=next]", 21)
        self.act("slide", 0)
        self.act("select", 16)
        expect(p.locator(".cydConclusion")).to_contain_text("MQTT 连接中断")
        self.sheet("[data-cyd=read]", '"led": "unavailable"')
        self.act("select", 17)
        self.shot("recovered-320")
        p.get_by_role("link", name="对照卧室红外回报").click()
        expect(p.locator(".coreReport")).to_contain_text("设备响应未知")
        self.click("[data-exhibit=cyd]")
        expect(p.locator(".cydConclusion")).to_contain_text("只确认模拟发射")
        self.click("[data-exhibit=table]")
        expect(p.locator(".labDiagram")).to_be_visible()
        self.click("[data-exhibit=cyd]")
        expect(p.locator(".cydConclusion")).to_contain_text("只确认模拟发射")
        self.note(f"{len(widths)} 种宽度无横溢，320 像素切换步骤、证据、视角和实验成功")

    def race(self):
        p = self.page
        late = []
        p.route("**/api/lab/cyd/bench/3", lambda route: late.append(route))
        self.click("[data-cyd=bench]")
        self.act("[data-cyd=ha]", 3)
        assert len(late) == 1
        with p.expect_response("**/api/lab/cyd/bench/3"):
            late[0].continue_()
        p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        expect(p.locator("[data-cyd=ha]")).to_have_attribute("aria-pressed", "true")
        expect(p.locator(".cydEvidence")).to_contain_text("服务记录")
        assert p.url.endswith("#lab/cyd/4")
        assert self.state("bedroom")["task"] is None and not self.log.get("actions")
        self.note("晚到的实验台回包未覆盖 HA 视角。全程没有动作请求")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=ROOT / "runs/cyd-browser")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = GatewayCheck(b, args.out)
        try:
            trial.playback(url)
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
