"""Check holdout evidence and rolling estimates in a fresh, offline Chromium session."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, serving
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck


class RareCheck(ReplayCheck):
    def panel(self):
        expect(self.page.locator(".rareMeasure")).to_be_visible()
        return self.state("study")["rare"]

    def scores(self, url):
        p = self.page
        p.goto(url + "/#study/rare")
        data = self.panel()
        rows = data["results"]["test_unseen"]["overall"]
        expect(p.locator(".rareRank button")).to_have_count(10)
        assert data["choice"]["selected"] == p.locator("#rareModel").input_value()
        self.shot("two-hour")
        self.click('[data-study="protocol"]')
        expect(p.locator("#sheet")).to_contain_text(data["locked"]["selection"])
        self.close()
        self.click('[data-study="rare-detail"]')
        expect(p.locator("#sheet")).to_contain_text("逐批证据")
        self.close()
        for split in ("test_time", "test_unseen"):
            self.click('[data-split="' + split + '"]')
            rows = data["results"][split]["overall"]
            for name, row in rows.items():
                self.click('[data-rare="' + name + '"]')
                expect(p.locator("#rareModel")).to_have_value(name)
                for mode in ("half", "raw_half", "review"):
                    p.locator("#rareMode").select_option(mode)
                    boxes = p.locator(".rareSummary strong").all_text_contents()
                    result = [int(s.replace(",", "")) for s in boxes]
                    assert result == [row[mode][k] for k in ("slots", "tp", "fp", "missed_evidence")], (
                        mode,
                        name,
                        result,
                    )
        self.note("两组家庭、10 种方法、3 个门槛或额度，60 组界面计数与归档一致")
        for metric in ("brier", "ap", "hit"):
            p.locator("#rareMetric").select_option(metric)
            key = data["order"][0]
            value = rows[key]
            expected = (
                f"{value['brier']:.5f}"
                if metric == "brier"
                else f"{(value['ap'] if metric == 'ap' else value['review']['verified_per_slot']):.2%}"
            )
            expect(p.locator(".rareRank button b").first).to_have_text(expected)
        self.click('[data-rare="compact"]')
        p.locator("#rareMode").select_option("half")
        expect(p.locator(".rareEmpty")).to_be_visible()
        self.shot("half")
        self.click('[data-view="state"]')
        expect(p.locator(".scoreRow")).to_have_count(15)
        self.click('[data-view="rare"]')
        expect(p.locator("#rareMode")).to_have_value("half")
        p.reload()
        expect(p.locator("#rareMode")).to_have_value("review")
        assert not self.log.get("actions")

    def timeline(self):
        p = self.page
        opening = self.panel()["current"]["rows"]["compact"]
        self.click('.rareLive a[href="#replay"]')
        self.ready(True)
        self.seek(600)
        self.detail("edit")
        p.locator('#changeNight [name="heating"]').select_option("off")
        self.act("#changeNight .primary")
        self.click('nav [href="#study"]')
        self.click('[data-view="rare"]')
        data = self.panel()["current"]
        current = data["rows"]["compact"]
        assert opening["openings"] == current["openings"]
        assert opening["now"] != current["now"]
        expect(p.locator(".rareCurrent strong")).to_have_text(f"{current['now']:.2%}")
        self.click('.rareLive a[href="#replay"]')
        self.ready(True)
        self.act('.dateTabs [data-day="6"]')
        self.click('nav [href="#study"]')
        self.click('[data-view="rare"]')
        expect(p.locator(".rareNights .picked")).to_have_count(1)
        expect(p.locator(".rareNights .pending")).to_have_count(0)
        self.shot("slots")
        self.note("开播十分钟后编辑取暖，当前估计改变，开播判断未改写。完整一周只占一个离线名额")
        for w in (
            1440,
            1250,
            1100,
            1051,
            1050,
            992,
            961,
            960,
            941,
            940,
            821,
            786,
            768,
            741,
            740,
            620,
            521,
            520,
            428,
            390,
            360,
            320,
        ):
            p.set_viewport_size(dict(width=w, height=860))
            fail = p.evaluate("""async () => {
              await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))
              return [document.body,...document.querySelectorAll('.rareGrid,.rareFit,.rareRank button,.rareCurrent,.rareNights li,.rareSummary,.reportBar,.reportBar .tabs,.filter')].filter(
                 x=>x.scrollWidth>x.clientWidth+2).map(x=>[x.className,x.scrollWidth,x.clientWidth])
            }""")
            assert not fail, (w, fail)
            if w in (390, 320):
                self.shot(f"rare-{w}")
        self.note("22 个宽度通过，320 像素可切换专题、候选与模型")
        self.click('.rareLive a[href="#replay"]')
        self.ready(True)
        self.detail("models")
        p.locator('#adjustModels [name="fail"]').check()
        self.act("#adjustModels .primary")
        self.click('nav [href="#study"]')
        self.click('[data-view="rare"]')
        expect(p.locator(".rareLive")).to_contain_text("当前模拟无法预测")
        assert self.panel()["current"] is None
        assert self.state("bedroom")["task"] is None
        self.note("降级时可读既有报告，当前无预测，不触发执行")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/rare-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "rare.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = RareCheck(browser, args.out)
        try:
            trial.scores(url)
            trial.timeline()
            assert not trial.log["errors"], trial.log["errors"]
        except Exception:
            if not trial.page.is_closed():
                trial.shot("failure")
            raise
        finally:
            trial.finish()
            browser.close()


if __name__ == "__main__":
    main()
