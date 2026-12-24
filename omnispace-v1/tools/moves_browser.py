"""Check all isolated room-change records, access paths and device evidence."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class MoveCheck(Check):
    def playback(self, url):
        p = self.page
        writes = []
        p.on(
            "request",
            lambda r: (
                writes.append(r.url) if r.method != "GET" and not r.url.endswith("/api/new") else None
            ),
        )
        p.goto(url + "/#lab/cyd/5")
        expect(p.locator("#cydPick")).to_have_value("4")
        with p.expect_response("**/api/lab/moves") as resp:
            self.click('a[href="#lab/cyd/moves"]')
        records = resp.value.json()
        rows = records["moves"]
        expect(p.locator(".moveSummary")).to_contain_text("60 / 60")
        expect(p.locator("[data-m-pick]")).to_have_count(20)
        self.shot("ha-first")
        for order in ("ha_first", "receipt_first", "natural"):
            self.click("[data-order=" + order + "]")
            subset = [r for r in rows if r["order"] == order]
            for i, r in enumerate(subset):
                selector = f'[data-m-pick="{i}"]'
                self.click(selector)
                expect(p.locator(selector)).to_have_attribute("aria-pressed", "true")
                n = rows.index(r) + 1
                assert p.url.endswith(f"#lab/cyd/moves/{n}")
                expect(p.locator("#moveDetail")).to_contain_text(f"第 {n} 次换房")
                expect(p.locator("#moveDetail")).to_contain_text(
                    r["room"] + " · 版本 " + str(r["revision"])
                )
                expect(p.locator("#moveDetail")).to_contain_text("全程 0 条")
                t = min(r["waiting"], r["received"])
                elapsed = f"{1000 * (r['ready'] - t):.3f} ms"
                expect(p.locator("#moveTime")).to_have_text(elapsed)
                lanes = p.locator("[data-m-event]").evaluate_all(
                    "(els)=>els.map(e=>[e.dataset.mEvent,e.querySelector('strong').textContent])"
                )
                keys = ["waiting", "blocked", "received", "held", "released", "ready"]
                assert sorted(k for k, _ in lanes) == sorted(keys)
                assert [k for k, _ in lanes] == sorted(keys, key=r.get)
                for k, v in lanes:
                    assert v == f"{1000 * (r[k] - t):.3f} ms"
            expect(p.locator('[data-m-step="1"]')).to_be_disabled()
            self.click('[data-m-step="-1"]')
            expect(p.locator("#moveNum")).to_have_text("本组 19 / 20")
        self.note("三组 60 次试验逐次核对时间顺序、相对毫秒、目标区域、配置版本与拦截记录")
        self.click("[data-m-raw]")
        expect(p.locator("#sheet")).to_contain_text('"outcome": "blocked"')
        self.shot("raw-record")
        p.keyboard.press("Escape")
        self.click("[data-lab=manifest]")
        expect(p.locator("#sheet")).to_contain_text(records["sha256"])
        p.keyboard.press("Escape")
        p.reload()
        expect(p.locator('[data-m-pick="18"]')).to_have_attribute("aria-pressed", "true")
        self.click("[data-order=receipt_first]")
        expect(p.locator('[data-m-pick="18"]')).to_have_attribute("aria-pressed", "true")
        expect(p.locator("#moveChart")).to_contain_text("实验台先扣留回执")
        self.shot("receipt-first")
        self.click(".moveSummary a")
        expect(p.locator("#cydPick")).to_have_value("4")
        p.goto(url + "/#lab/cyd/moves/61")
        expect(p.locator('[data-m-step="-1"]')).to_be_disabled()
        assert p.url.endswith("/moves/1")
        self.click("[data-exhibit=bed]")
        expect(p.locator("[data-exhibit=bed]")).to_have_attribute("aria-pressed", "true")
        p.goto(url + "/#lab/cyd/moves/60")
        expect(p.locator("#moveDetail")).to_contain_text("第 60 次")
        assert not writes, writes
        self.note("原始证据和校验值、刷新、保留组内序号、非法编号回退、切换实验。零业务写请求")

    def race(self):
        p = self.page
        late = []
        p.route("**/api/lab/moves", lambda route: late.append(route))
        p.evaluate("location.hash='#lab/cyd/4'")
        expect(p.locator("#cydSlide")).to_have_value("3")
        with p.expect_request("**/api/lab/moves"):
            self.click('a[href="#lab/cyd/moves"]')
        p.evaluate("location.hash='#lab/cyd/10/bench'")
        expect(p.locator("#cydSlide")).to_have_value("9")
        assert len(late) == 1
        with p.expect_response("**/api/lab/moves"):
            late[0].continue_()
        p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        expect(p.locator("[data-cyd=bench]")).to_have_attribute("aria-pressed", "true")
        assert p.url.endswith("#lab/cyd/10/bench")
        assert not self.log.get("actions")
        self.note("换房记录迟到时，保留新打开的网关回放位置和实验台视角")

    def narrow(self):
        p = self.page
        for w in (960, 720, 390, 320):
            p.set_viewport_size({"width": w, "height": 800})
            self.shot("moves-" + str(w))
        self.click('[data-m-pick="0"]')
        self.click('[data-m-step="1"]')
        expect(p.locator("#moveNum")).to_have_text("本组 2 / 20")
        self.click("[data-m-raw]")
        expect(p.locator("#sheet")).to_contain_text('"order": "natural"')
        p.keyboard.press("Escape")
        self.note("960、720、390、320 像素无横向溢出，最窄布局可操作")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=ROOT / "runs/moves-browser")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = MoveCheck(b, args.out)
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
