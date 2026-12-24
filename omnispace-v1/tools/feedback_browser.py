"""Compare visible playback, raw HTTP prefixes and independently captured trials."""

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parents[1]
RECORDS = json.loads((HERE / "data/feedback.json").read_bytes())["cases"]
PAIRS = json.loads((HERE / "data/feedback-contrast.json").read_bytes())
BASE = "#lab/bed/feedback"
SELECTOR = '[name="feedbackCase"]'
WIDTHS = (
    300,
    320,
    365,
    366,
    390,
    427,
    490,
    491,
    570,
    690,
    691,
    785,
    796,
    800,
    801,
    899,
    900,
    901,
    940,
    1000,
    1090,
    1091,
    1250,
    1440,
)


class FeedbackCheck(Check):
    def ready(self, step=None):
        p = self.page
        expect(p.locator(".fbPanel")).to_have_attribute("aria-busy", "false")
        if step is not None:
            expect(p.locator('[aria-current="step"]')).to_have_attribute("data-fb-step", str(step))
        else:
            expect(p.locator(".fbCompare")).to_be_visible()

    def act(self, selector, step, value=None):
        p = self.page
        with p.expect_response("**/api/lab/feedback/**") as req:
            if value is not None:
                p.locator(selector).select_option(value)
            else:
                self.click(selector)
        assert req.value.status == 200
        self.ready(step)
        return req.value.json()

    def enter(self, url):
        p = self.page
        p.goto(url + "#lab/bed")
        self.click('a[href="#lab/bed/feedback"]')
        self.ready(3)
        self.shot("late-temperature")
        self.click("[data-lab=manifest]")
        expect(p.locator("#sheet")).to_contain_text("sha256")
        p.keyboard.press("Escape")
        self.click("[data-fb=raw]")
        expect(p.locator("#sheet")).to_contain_text("sampled")
        expect(p.locator("#sheet")).not_to_contain_text("room_unknown")
        p.keyboard.press("Escape")
        self.click("[data-channel=cmd]")
        expect(p.locator(".fbTrace")).to_contain_text("授权与命令")
        self.click("[data-channel=temp]")
        expect(p.locator(".fbTrace")).to_contain_text("旧值迟到")
        d = self.act("[data-fb=next]", 4)
        assert len(d["notices"]) == 1 and not d["events"][-1]["states"] and "result" not in d
        self.act("[data-fb=next]", 5)
        expect(p.locator(".fbAudit")).to_contain_text("已拒绝")
        self.shot("unknown")
        prior = self.act("[data-fb=prev]", 4)
        assert "closure" not in prior
        self.act("[data-fb=first]", 0)
        expect(p.locator(".fbTrial")).to_have_count(0)
        selected = self.act("[data-fb=draw]", 0)
        assert selected["task"]["id"] != "B002"
        assert not set(selected).intersection({"name", "condition", "result", "deadline", "closure"})
        expect(p.locator(SELECTOR)).to_have_value("")
        self.note("随机抽取不返回任务分组或结果。到期只有本地提示，回退后终态、读数和提示随时间收起")

    def reconcile(self):
        p = self.page
        checked = 0
        for case in RECORDS:
            d = self.act(SELECTOR, 0, case["name"])
            for i in range(len(case["events"]) + 2):
                if i:
                    d = self.act("[data-fb=next]", i)
                assert d["task"] == case["task"] and d["events"] == case["events"][:i]
                assert d["step"] == i and p.url.endswith(f"/{case['name']}/{i}")
                assert (d.get("result") == case["result"]) == (i == len(case["events"]) + 1)
                assert len(d["commands"]) == int(i > 0)
                assert len(d["notices"]) == sum(e["at"] <= d["at"] for e in case["notices"])
                evidence = p.locator(".fbLedger strong").all_text_contents()
                if i:
                    s = d["events"][-1]["status"]
                    assert evidence[0] == "已发令"
                    assert (evidence[1] == "报告已发射") == (s["ir"] == "transmitted_only")
                    assert (evidence[2] != "未知") == bool(s["matched"])
                    expected = "未知" if s["temperature"] is None else f"{s['temperature']:g} ℃"
                    assert evidence[3] == expected
                else:
                    assert evidence == ["尚未发令", "待发令", "待发令", "待发令"]
                checked += 1
            expect(p.locator("[data-fb=next]")).to_be_disabled()
            if case["name"] in (
                "late_ir",
                "return_unit",
                "pause",
                "cause_temp",
                "early_manual",
                "fresh_unit",
                "collision_unit",
            ):
                self.shot(case["name"])
        self.note(
            f"{len(RECORDS)} 组共 {checked} 个时点。逐步对齐命令、红外、设备回报、独立温度与截止时间"
        )

    def compare(self):
        p = self.page
        d = self.act("[data-fb=compare]", None)
        a, b = PAIRS["original"], PAIRS["revised"]
        assert d["baseline"] == PAIRS["baseline"]
        assert [x["before"] for x in d["rows"]] == a["rows"]
        assert [x["after"] for x in d["rows"]] == b["rows"]
        expect(p.locator(".fbSummary dd").first).to_have_text("13 → 0")
        expect(p.locator(".fbSummary dd").nth(1)).to_have_text("14 → 0")
        for row in d["rows"]:
            self.click('[data-pair="' + row["name"] + '"]')
            expect(p.locator("[data-open-case]")).to_have_attribute("data-open-case", row["name"])
            cells = p.locator(".fbCompareCols section+section dd").all_text_contents()
            assert (cells[0] == "有回执") == bool(row["after"]["ir"])
            assert (cells[1] == "已匹配") == bool(row["after"]["matched"])
            assert (cells[2] == "达标") == bool(row["after"]["reached"])
            assert cells[3] == "无现场数据"
        self.click('[data-pair="late_temp"]')
        self.shot("comparison")
        p.reload()
        self.ready()
        expect(p.locator("[data-open-case]")).to_have_attribute("data-open-case", "late_temp")
        self.act("[data-open-case]", 0)
        expect(p.locator(SELECTOR)).to_have_value("late_temp")
        self.note("逐条对比 15 组单独运行的记录，刷新保留选择。跳转独立复验从决策时点开始")

    def race(self):
        p = self.page
        held = []
        pattern = "**/api/lab/feedback/late_temp/1"
        p.route(pattern, lambda route: held.append(route), times=1)
        with p.expect_request(pattern):
            self.click("[data-fb=next]")
        switched = self.act(SELECTOR, 0, "revoke")
        assert len(held) == 1
        with p.expect_response(pattern):
            held[0].continue_()
        p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        expect(p.locator(SELECTOR)).to_have_value("revoke")
        assert p.url.endswith("/revoke/0")
        assert switched["events"] == []
        self.ready(0)
        self.note("故意延迟温度试验的响应，切换到撤权后仍停在新记录的第一步")

    def narrow(self, url):
        p = self.page
        for path, step in (("late_unit/3", 3), ("compare/return_temp", None)):
            p.goto(url + BASE + "/" + path)
            self.ready(step)
            for width in WIDTHS:
                p.set_viewport_size({"width": width, "height": 890})
                bad = p.evaluate("""() => {
                    const box = el => el.getBoundingClientRect()
                    let errors=[]
                    const main=box(document.querySelector(".fbPanel"))
                    const story=document.querySelector(".fbStory")
                    if (story&&main.width<700 && box(story).width<main.width-1) errors.push("implicit grid")
                    if(document.documentElement.scrollWidth>innerWidth+1)errors.push("viewport")
                    for(const e of document.querySelectorAll(".fbPanel button,.fbScale,.fbRow,.fbCompareCols section,.fbTrack,.fbNav,.fbTrial,.fbStory,.fbSteps,.fbActions,.fbLedger,.fbTable")){
                        const bounds=box(e)
                        if(!bounds.width)continue
                        if(e.scrollWidth>e.clientWidth+2)errors.push([e.className,e.textContent.slice(0,24)])
                        if(e.matches(".fbScale"))for(const c of e.children){
                            if(box(c).right>bounds.right+1||box(c).left<bounds.left-1)errors.push("time axis")
                        }
                    }
                    return errors
                }""")
                assert not bad, (width, path, bad)
                if width in (320, 390, 901, 1440):
                    self.shot(path.split("/")[0] + "-" + str(width))
        p.set_viewport_size({"width": 320, "height": 760})
        self.click("[data-pair=early_manual]")
        self.act("[data-open-case]", 0)
        self.act("[data-fb=next]", 1)
        self.act("[data-fb=next]", 2)
        expect(p.locator(".labInterpret")).to_contain_text("已手动接管")
        self.click(".fbNav a")
        expect(p.locator(".coreTrial")).to_be_visible()
        self.note(
            f"回放与版本对照各 {len(WIDTHS)} 个宽度，检查视口、组件与时间线。320 像素切换试验和返回卧室"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/feedback-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = FeedbackCheck(browser, args.out)
        writes = []
        trial.page.on(
            "request",
            lambda r: writes.append(r.url) if r.method != "GET" and r.url != url + "/api/new" else None,
        )
        try:
            trial.enter(url)
            trial.reconcile()
            trial.compare()
            trial.race()
            trial.narrow(url)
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
