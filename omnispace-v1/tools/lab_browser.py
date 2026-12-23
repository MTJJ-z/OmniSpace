"""Check isolated experiment playback and narrow navigation against a disposable preview."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class LabCheck(Check):
    def act(self, selector, fill=None):
        old = self.page.locator(".labLayout>article").first.element_handle()
        if fill is None:
            self.click(selector)
        else:
            self.page.locator(selector).fill(str(fill))
        old.wait_for_element_state("hidden")
        old.dispose()

    def expect_result(self, text):
        expect(self.page.locator(".labDetail .labInterpret h3")).to_have_text(text)

    def sheet(self, button, content):
        self.click(f"[data-lab={button}]")
        expect(self.page.locator("#sheet")).to_be_visible()
        expect(self.page.locator("#sheet")).to_contain_text(content)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#sheet")).to_be_hidden()

    def humidity(self, url):
        p = self.page
        p.goto(url + "/#lab")
        self.expect_result("加湿器已关闭")
        self.shot("dry")
        self.sheet("manifest", "system-read-only")
        self.sheet("rule", "restart_commands")
        self.act("[data-lab=start]")
        self.expect_result("正在观测")
        expect(p.locator(".labStats")).to_contain_text("48%")
        expect(p.locator(".labHistory button")).to_have_count(1)
        self.act("#labSlide", 3)
        self.expect_result("尚未看到命令")
        self.act("[data-lab=next]")
        self.expect_result("等待设备回报")
        expect(p.locator(".labStats")).to_contain_text("上次功率")
        expect(p.locator(".labStats")).to_contain_text("上次开关")
        self.sheet("raw", "提交可见")
        self.act("[data-lab=next]")
        self.expect_result("开关已报开")
        self.act("[data-lab=next]")
        self.expect_result("加湿器已开启")
        expect(p.locator(".labStats")).to_contain_text("25 W")
        self.act("[data-lab=end]")
        self.expect_result("加湿器已关闭")
        self.act("[data-lab=back]")
        self.expect_result("开关已报关")
        self.act("[data-lab=back]")
        self.expect_result("等待设备回报")
        self.act('[data-jump="3"]')
        self.expect_result("尚未看到命令")
        self.note("客厅湿度、发令、开关、功率可逐步分辨。拖回较早时点不会看到后续命令")
        self.act("[data-trial=delay]")
        self.act('[data-jump="6"]')
        expect(p.locator(".labInterpret")).to_contain_text("6.")
        self.shot("delay")
        self.act("[data-trial=missing]")
        self.expect_result("湿度未知")
        expect(p.locator(".labStats")).to_contain_text("0 次")
        self.act("[data-trial=offline]")
        self.expect_result("开关不可用")
        expect(p.locator(".labStats")).to_contain_text("0 次")
        self.act("[data-trial=silent]")
        self.expect_result("结果未知")
        expect(p.locator(".labStats")).to_contain_text("1 次")
        expect(p.locator('.labChart rect[fill="url(#labGap)"]')).to_have_count(1)
        expect(p.locator(".labStats")).to_contain_text("上次开关")
        self.shot("silent")
        self.note("实测延迟回报、静默、缺测和离线。未知区间保留纹理，历史读数不当成结果")

    def table(self):
        p = self.page
        self.act("[data-exhibit=table]")
        rows = self.state("lab")["table"]["rows"]
        self.sheet("rule", "stale_observation")
        for i, row in enumerate(rows):
            self.act(f'[data-run="{i}"]')
            expect(p.locator(".labSteps")).to_contain_text(row["source"])
            expect(p.locator(".labDiagram text")).to_have_count(len(row["lights"]))
            if "delivery" in row:
                expect(p.locator(".labSteps")).to_contain_text(row["delivery"]["entity"])
            else:
                expect(p.locator(".labSteps")).to_contain_text("未发令")
            if i in (1, 3):
                self.shot(f"relation-{i + 1}")
        expect(p.locator(".labInterpret")).to_contain_text("重启后")
        self.sheet("relation", "reported_at")
        self.note("核对八次越阈值的摆放、温度来源、目标实体和设备报告，覆盖换灯、歧义与重启")

    def widths(self):
        p = self.page
        for exhibit in ("table", "air"):
            if exhibit == "air":
                self.act("[data-exhibit=air]")
            for w in (
                1440,
                1131,
                1130,
                961,
                960,
                941,
                940,
                820,
                786,
                785,
                621,
                620,
                428,
                427,
                390,
                360,
                320,
            ):
                p.set_viewport_size({"width": w, "height": 860})
                issues = p.evaluate("""async () => {
                    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
                    const nodes=[document.body,...document.querySelectorAll(
                    '.bar,nav,.labLayout,.card,.labStats,.labStats>div,.labSteps,.labTransport,.labHistory,.labRounds,.labShort')]
                    return nodes.filter(n=>n.scrollWidth>n.clientWidth+2).map(n=>[n.className||n.tagName,n.clientWidth,n.scrollWidth])
                }""")
                assert not issues, (exhibit, w, issues)
                if w in (390, 320):
                    self.shot(f"{exhibit}-{w}")
            if exhibit == "table":
                self.act('[data-run="3"]')
                self.sheet("relation", "ambiguous")
        self.sheet("raw", "available")
        self.click('nav a[href="#study"]')
        expect(p.locator(".studyRoot")).to_be_visible()
        self.click('nav a[href="#lab"]')
        self.expect_result("加湿器已关闭")
        self.note("两类记录在 17 种宽度下无横向溢出，320 像素可切换页面、步骤与证据")

    def race(self):
        p = self.page
        # Delay one read deliberately. A stale result must not repaint another tab.
        late = []
        p.route("**/api/lab/air/delay/*", lambda route: late.append(route))
        self.click("[data-trial=delay]")
        p.wait_for_function("()=>document.querySelector('#labSlide')!==null")
        self.act("[data-trial=offline]")
        self.expect_result("开关不可用")
        assert len(late) == 1
        with p.expect_response("**/api/lab/air/delay/*") as old:
            late[0].continue_()
        assert old.value.json()["scenario"] == "delay"
        p.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        expect(p.locator("[data-trial=offline]")).to_have_attribute("aria-pressed", "true")
        self.expect_result("开关不可用")
        assert not self.log.get("actions")
        assert self.state("bedroom")["task"] is None
        self.note("刻意让先请求的读数晚到，不得覆盖当前场景。全程未发出任何操作请求")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/lab-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = LabCheck(b, args.out)
        try:
            c.humidity(url)
            c.table()
            c.widths()
            c.race()
            assert not c.log["errors"], c.log["errors"]
        except Exception:
            if not c.page.is_closed():
                c.shot("failure")
            raise
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
