"""Check the bedroom HA archive in the Chinese demo. No live HA service exists on this path."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class Archive(Check):
    def act(self, tag=None, value=None):
        old = self.page.locator(".coreTrial").element_handle()
        if value:
            self.page.locator('select[name="coreCase"]').select_option(value)
        else:
            self.click(tag)
        old.wait_for_element_state("hidden")
        old.dispose()

    def detail(self, tag, info):
        self.click(tag)
        expect(self.page.locator("#sheet")).to_be_visible()
        expect(self.page.locator("#sheet")).to_contain_text(info)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#sheet")).to_be_hidden()

    def playback(self, url):
        p = self.page
        p.goto(url)
        self.click('a[href="#lab/bed"]')
        result = p.locator(".coreReport .labInterpret h3")
        expect(result).to_contain_text("室温已达标")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(4)
        self.shot("auto")
        self.detail("[data-lab=manifest]", "sha256")
        self.detail('[data-proof-core="0"]', "retained")
        self.detail('[data-proof-core="1"]', "transmitted_only")
        self.detail('[data-proof-core="2"]', "temperature_unit")
        self.detail('[data-proof-core="3"]', "unit_of_measurement")
        self.act("[data-core=first]")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(0)
        expect(result).to_have_text("形成计划")
        with p.expect_response("**/api/lab/bed/auto/1") as res:
            self.act("[data-core=next]")
        cut = res.value.json()
        assert "result" not in cut and len(cut["events"]) == 1
        assert cut["events"][0]["status"]["matched"] is None
        for i, label in enumerate(("收到命令", "红外回执", "空调回报", "独立测温"), start=1):
            if i > 1:
                self.act("[data-core=next]")
            expect(result).to_have_text(label)
            expect(p.locator(".coreLedger .hasProof")).to_have_count(i)
        self.act('[data-core-point="1"]')
        expect(p.locator(".coreLedger .hasProof")).to_have_count(1)
        self.act("[data-core=end]")
        self.note("从卧室进入 HA 实验。逐步回放四级证据，回拖后下一步报告没有泄漏到接口")
        self.act("[data-condition=gateway]")
        expect(result).to_contain_text("设备响应未知")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(2)
        self.shot("gateway")
        self.act("[data-condition=temperature_only]")
        expect(result).to_contain_text("设备响应未知")
        expect(p.locator(".coreLedger button").nth(3)).to_contain_text("26 ℃")
        expect(p.locator(".coreLedger button").nth(2)).to_contain_text("未知")
        self.shot("temperature-only")
        self.act(value="level")
        expect(result).to_contain_text("设备响应未知")
        expect(p.locator(".coreLedger button").nth(1)).to_contain_text("仅输出电平")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(1)
        self.act(value="device_only")
        expect(result).to_contain_text("室温结果未知")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(3)
        self.act(value="late_reply")
        expect(result).to_contain_text("设备响应未知")
        expect(p.locator(".coreLedger .hasProof")).to_have_count(1)
        self.detail('[data-proof-core="2"]', "跟踪到")
        self.detail('[data-proof-core="3"]', "late_read")
        self.shot("late")
        self.act("[data-core=first]")
        self.act("[data-core=next]")
        self.click('[data-proof-core="3"]')
        expect(p.locator("#sheet")).not_to_contain_text("late_read")
        self.page.keyboard.press("Escape")
        expect(p.locator("#sheet")).to_be_hidden()
        self.note("输出电平未当作发射。设备响应缺室温、到期后两项回报均未被判成功。")
        self.act("[data-condition=timeout]")
        expect(result).to_contain_text("等待超时")
        self.act(value="manual")
        expect(result).to_contain_text("接管")
        self.act(value="scope")
        expect(result).to_contain_text("越权")
        self.detail("[data-core=raw]", "out_of_scope")
        self.note("仅发射红外、仅室温达标、逐次超时、手动接管和越权与原始状态一致")

    def matrix(self, url):
        p = self.page
        data = self.state("lab")["bed"]
        options = p.locator('select[name="coreCase"] option').evaluate_all(
            "items=>items.map(i=>i.value)"
        )
        assert sorted(options) == sorted(data["steps"])
        for name, n in data["steps"].items():
            if p.locator('select[name="coreCase"]').input_value() != name:
                self.act(value=name)
            expected = self.state(f"lab/bed/{name}/{n - 1}")
            expect(p.locator(".coreTrial h2")).to_have_text(
                p.locator('select[name="coreCase"] option:checked').inner_text()
            )
            expect(p.locator(".coreTrack button")).to_have_count(n)
            expect(p.locator(".coreLedger button").first).to_contain_text(
                "未发令" if not expected["commands"] else "1 条 MQTT"
            )
            expect(p.locator(".coreReport .labInterpret h3")).not_to_have_text("已结束")
            assert p.url.endswith("/#lab/bed" + ("/" + name if name != "auto" else ""))
        self.note(f"全部 {len(options)} 组条件均可切换，逐组复核命令数、标题、步数与结束结论")
        if "move_return" in options:
            self.act(value="move_return")
            expect(p.locator(".coreReport")).to_contain_text("旧确认失效")
            self.shot("move-return")
            p.reload()
            expect(p.locator(".coreTrial h2")).to_contain_text("移回")
        self.act(value="temperature_only")
        for w in (1440, 1180, 1061, 992, 941, 940, 786, 785, 621, 620, 428, 390, 360, 320):
            p.set_viewport_size({"width": w, "height": 860})
            widths = p.evaluate("""async () => {
                await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))
                return [document.body,...document.querySelectorAll('nav,.labTabs,.coreSelector,.coreTrial,.labCases,.coreLedger button,.coreReport,.labTransport')].filter(
                x=>x.scrollWidth>x.clientWidth+2).map(x=>[x.className||x.tagName,x.scrollWidth,x.clientWidth])
            }""")
            assert not widths, (w, widths)
            if w in (390, 320):
                self.shot(f"core-{w}")
        self.act("[data-core=first]")
        self.act("[data-core=next]")
        self.detail('[data-proof-core="3"]', "独立")
        self.click("[data-exhibit=table]")
        expect(p.locator(".labDiagram")).to_be_visible()
        self.click("[data-exhibit=air]")
        expect(p.locator("#labSlide")).to_be_visible()
        self.click("[data-exhibit=bed]")
        expect(p.locator(".coreTrial")).to_be_visible()
        self.click('.labFoot a[href="#bedroom"]')
        expect(p.locator('a[href="#lab/bed"]')).to_be_visible()
        assert self.state("bedroom")["task"] is None
        assert not self.log.get("actions")
        self.note("14 个宽度下布局完整，手机可查来源和切换三种 HA 实验，回到卧室无新增操作")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=ROOT / "runs/bed-core-browser")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = Archive(b, args.out)
        try:
            trial.playback(url)
            trial.matrix(url)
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
