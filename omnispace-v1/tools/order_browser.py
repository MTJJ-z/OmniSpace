"""Cross-check all measured trials, including delayed replies and blind replay."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

TRACE = Path(__file__).resolve().parents[1] / "data/order.json"
TAGS = {
    "sensor.omni_bed_meter": "meter",
    "binary_sensor.omni_bed_motion": "motion",
    "climate.omni_bed_unit": "unit",
}


class OrderCheck(Check):
    def wait(self, step):
        expect(self.page.locator(".ordPanel")).to_have_attribute("aria-busy", "false")
        expect(self.page.locator(f'[data-ord-step="{step}"]')).to_have_attribute("aria-pressed", "true")

    def apply(self, selector, step, value=None):
        p = self.page
        old = p.locator(".ordStory").element_handle()
        with p.expect_response("**/api/lab/order/**") as response:
            if value is None:
                self.click(selector)
            else:
                p.locator(selector).select_option(str(value))
        assert response.value.status == 200
        old.wait_for_element_state("hidden")
        old.dispose()
        self.wait(step)
        return response.value.json()

    def entry(self, url):
        p = self.page
        p.goto(url + "#lab/bed")
        self.click('a[href="#lab/bed/order"]')
        self.wait(1)
        self.shot("start")
        self.click("[data-lab=manifest]")
        expect(p.locator("#sheet")).to_contain_text("sha256")
        p.keyboard.press("Escape")
        first = self.apply('[data-ord-step="0"]', 0)
        assert "samples" not in first
        expect(p.locator(".ordTrace")).to_have_count(0)
        with p.expect_response("**/api/lab/order/B*/0") as response:
            self.click(".ordNav [data-ord=draw]")
        self.wait(0)
        hidden = response.value.json()
        assert not {"profile", "key", "first", "samples", "commands"}.intersection(hidden)
        assert hidden["task"] != first["task"]
        expect(p.locator(".ordBlind")).to_be_visible()
        expect(p.locator("[data-variant]")).to_have_count(0)
        self.shot("blind")
        prior = self.apply('[data-cut="1"]', 1)
        assert prior["task"] == hidden["task"] and not {"first", "commands", "profile"}.intersection(
            prior
        )
        self.click("[data-ord=raw]")
        expect(p.locator("#sheet")).to_contain_text("sampled")
        expect(p.locator("#sheet")).not_to_contain_text("commands")
        p.keyboard.press("Escape")
        first = self.apply("[data-guess=hold]", 2)
        assert "follow" not in first and first["task"] == prior["task"]
        label = "与复核不同" if first["commands"] else "与复核一致"
        expect(p.locator(".ordVerdict")).to_contain_text(label)
        final = self.apply('[data-cut="3"]', 3)
        assert first["commands"] == final["commands"]
        expect(p.locator(".ordVerdict h3")).to_contain_text("新增 0 条")
        self.apply('[data-ord-step="1"]', 1)
        expect(p.locator(".ordVerdict")).to_have_count(0)
        expect(p.locator(".ordBlind")).to_be_visible()
        self.apply("[data-ord=list]", 1)
        expect(p.locator("[data-variant=same]")).to_have_attribute("aria-pressed", "true")
        self.note("盲测隐藏条件，在采样、首次复核和刷新之间前进与回退，接口和画面证据都受限")

    def reconcile(self):
        recorded = json.loads(TRACE.read_bytes())["cases"]
        rows = {(r["cycle"], TAGS[r["key"]], r["profile"]): r for r in recorded}
        p = self.page
        self.apply("[data-guess=send]", 2)
        expect(p.locator(".ordVerdict")).to_contain_text("与复核不同")
        self.shot("blocked")
        self.apply('[data-cut="3"]', 3)
        variants = p.locator("[data-variant]").evaluate_all("els=>els.map(x=>x.dataset.variant)")
        covered = set()
        for cycle in range(1, 1 + max(r["cycle"] for r in recorded)):
            if cycle > 1:
                self.apply("[name=ordCycle]", 3, cycle)
            for sensor in TAGS.values():
                self.apply(f"[data-sensor={sensor}]", 3)
                for v in variants:
                    r = self.apply(f"[data-variant={v}]", 3)
                    ref = rows[cycle, sensor, v]
                    for key in ref:
                        assert r[key] == ref[key], (r["task"], key)
                    assert r["at"] == ref["follow"]["verified"]
                    covered.add(r["task"])
                    assert p.url.endswith(f"/order/{sensor}-{v}-{cycle}/3")
                    shown = p.locator(".ordFacts b").all_text_contents()
                    assert shown == ["22 ℃", "无人", "关机"], shown
                    expect(p.locator(".ordVerdict")).to_have_attribute(
                        "data-reason", ref["first"]["result"]
                    )
                    expect(p.locator(".ordVerdict")).to_contain_text(
                        f"接收器共收到 {len(ref['commands'])} 条"
                    )
                    expect(p.locator(".ordVerdict h3")).to_contain_text("新增 0 条")
                    data = p.locator(".ordTrace tbody tr:not(.ordMove)").evaluate_all(
                        "rs=>rs.map(r=>[r.cells[1].textContent,r.cells[3].textContent])"
                    )
                    start = min(s["sampled"] for s in r["samples"])
                    assert len(data) == len(r["samples"])
                    for actual, sample in zip(data, r["samples"], strict=True):
                        for val, k in zip(actual, ("sampled", "reported"), strict=True):
                            assert abs(float(val) - (sample[k] - start) * 1000) < 0.00051
                    if cycle == 1 and sensor == "meter" and v in ("late", "recovered", "restored"):
                        self.shot(v)
        assert len(covered) == len(recorded) == 120
        self.note(f"{len(covered)} 组按任务逐项比对原始记录、时间表、首次复核、独立接收数与刷新结果")

    def race(self):
        p = self.page

        def hold(path, trigger, then):
            late = []
            pattern = "**/api/lab/order/" + path
            p.route(pattern, lambda route: late.append(route), times=1)
            with p.expect_request(pattern):
                self.click(trigger)
            then()
            assert len(late) == 1
            with p.expect_response(pattern):
                late[0].continue_()
            p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

        self.apply("[data-variant=same]", 3)
        hold("unit-same-5/2", '[data-ord-step="2"]', lambda: self.apply('[data-ord-step="0"]', 0))
        expect(p.locator(".ordVerdict")).to_have_count(0)
        assert p.url.endswith("/order/unit-same-5/0")
        hold("unit-late-5/0", "[data-variant=late]", lambda: self.apply("[data-sensor=motion]", 0))
        assert p.url.endswith("/order/motion-late-5/0")
        expect(p.locator("[data-variant=late]")).to_have_attribute("aria-pressed", "true")

        def switch():
            self.click("[data-exhibit=cyd]")
            expect(p.locator("#cydPick")).to_be_visible()

        hold("motion-late-5/3", '[data-ord-step="3"]', switch)
        expect(p.locator("#cydPick")).to_be_visible()
        expect(p.locator(".ordPanel")).to_have_count(0)
        assert "/cyd" in p.url
        self.click("[data-exhibit=bed]")
        self.click('a[href="#lab/bed/order"]')
        self.wait(1)
        self.note("先回退、再改通道和换页，迟到的复核与采样请求均不能恢复旧画面")

    def narrow(self):
        p = self.page
        self.apply("[data-variant=restored]", 1)
        self.apply("[data-guess=send]", 2)
        expect(p.locator(".ordVerdict")).to_contain_text("与复核一致")
        self.apply('[data-cut="3"]', 3)
        widths = (1280, 1100, 963, 945, 941, 940, 786, 785, 690, 620, 560, 495, 390, 371, 370, 340, 320)
        for w in widths:
            p.set_viewport_size({"width": w, "height": 785})
            good = p.evaluate("""() => document.documentElement.scrollWidth<=innerWidth
            && [...document.querySelectorAll('.ordPanel button,.ordTrace td,.ordTrace th,.labTabs button')]
                  .every(e=>e.scrollWidth<=e.clientWidth+1)""")
            assert good, w
            if w in (941, 785, 390, 320):
                self.shot(f"order-{w}")
        self.click("[data-ord=groups]")
        expect(p.locator("[name=ordCycle]")).to_be_focused()
        self.apply("[name=ordCycle]", 3, 3)
        self.apply("[data-sensor=meter]", 3)
        self.apply("[data-variant=late]", 3)
        self.click("[data-ord=return]")
        expect(p.locator('[data-ord-step="3"]')).to_be_focused()
        expect(p.locator(".ordTrace")).to_be_in_viewport()
        self.shot("mobile-return", viewport=True)
        p.reload()
        self.wait(3)
        assert p.url.endswith("/meter-late-3/3")
        self.click("[data-ord=raw]")
        expect(p.locator("#sheet")).to_contain_text("late_sample")
        p.keyboard.press("Escape")
        self.click(".ordNav a")
        expect(p.locator(".coreTrial")).to_be_visible()
        self.note(
            f"{len(widths)} 个宽度无横溢。320 像素能切换条件，回到证据，刷新直达，再返回 46 组制热回放"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/order-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = OrderCheck(browser, args.out)
        writes = []
        trial.page.on(
            "request",
            lambda r: writes.append(r.url) if r.method != "GET" and r.url != url + "/api/new" else None,
        )
        try:
            trial.entry(url)
            trial.reconcile()
            trial.race()
            trial.narrow()
            assert not trial.log["errors"], trial.log["errors"]
            assert not writes, writes
            trial.note("除初始化会话外无写请求，全程只访问本机")
        except Exception:
            if not trial.page.is_closed():
                trial.shot("failure")
            raise
        finally:
            trial.finish()
            browser.close()


if __name__ == "__main__":
    main()
