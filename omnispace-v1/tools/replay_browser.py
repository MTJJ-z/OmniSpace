"""Seven nights, read-only H-07 and held-out study in an ephemeral local browser."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


class ReplayCheck(Check):
    def now(self):
        return self.state("replay")

    def changed(self, operation):
        # Wait for the old day control to be replaced, not for a fixed network delay.
        old = self.page.locator("#watchBar button").first.element_handle()
        operation()
        old.wait_for_element_state("hidden")
        old.dispose()

    def act(self, selector):
        self.changed(lambda: self.click(selector))

    def select(self, selector, name):
        self.changed(lambda: self.page.locator(selector).select_option(name))

    def seek(self, value):
        self.changed(lambda: self.page.locator("#cursor").fill(str(value)))

    def detail(self, name):
        self.click(f'[data-detail="{name}"]')
        expect(self.page.locator("#sheet")).to_be_visible()

    def close(self):
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#sheet")).to_be_hidden()

    def ready(self, fallback=False):
        if fallback:
            target = '#pairScene[data-scene="diagram"]'
        else:
            target = '#pairScene[data-scene="loaded"]'
        view = self.page.locator(target)
        view.wait_for(timeout=32000)
        if not fallback:
            n = int(view.get_attribute("data-furniture"))
            assert n == 8
            self.log["furniture"] = n

    def opening(self, url):
        p = self.page
        p.goto(url + "/#replay", wait_until="domcontentloaded")
        self.ready()
        first = self.now()
        assert first["clock"]["day"] == 0 and "self" not in [e["kind"] for e in first["events"]]
        expect(p.locator(".historyNight")).to_have_count(1)
        expect(p.locator("#consult")).to_contain_text("尚未确认")
        self.shot("seven")
        self.click(".watchPin.heating")
        expect(p.locator("#sheet")).to_contain_text("可见")
        self.click("#sheet [data-room-id]")
        expect(p.locator("#objects")).to_have_value("ha/bath-heater")
        self.close()
        self.act('[data-detail="saveCut"]')
        self.detail("bookmarks")
        expect(p.locator("#sheet")).to_contain_text("当时模型")
        self.close()
        self.click('[data-branch="remind"]')
        expect(p.locator('[data-branch="remind"]')).to_have_attribute("aria-pressed", "true")
        self.click('[data-branch="heat_only"]')
        expect(p.locator("#sheet")).to_contain_text("没有本人")
        self.act('[data-run="request"]')
        expect(p.locator('[data-branch="heat_only"]')).to_have_attribute("aria-pressed", "true")
        assert self.now()["control"]["commands"] == 0
        self.seek(60)
        expect(p.locator('[data-branch="quiet"]')).to_have_attribute("aria-pressed", "true")
        self.seek(1799)
        before = self.now()
        assert before["observed"]["heating"] is True and before["actual"]["within"] is None
        self.seek(1800)
        after = self.now()
        assert after["observed"]["heating"] is False and after["actual"]["within"] is True
        assert first["opening"] == before["opening"] == after["opening"]
        self.note("按秒截断、回看无后见信息、对象观测、保存与推演、60 秒请求失效、30 分钟含边界")
        self.act('.dateTabs [data-day="4"]')
        self.act('[data-move="toggle"]')
        self.click('[data-move="toggle"]')
        expect(p.locator('[data-move="toggle"]')).to_have_attribute("aria-label", "按时点播放")
        self.seek(30)
        assert self.now()["actual"]["action"] == "remind"
        self.seek(60)
        assert self.now()["actual"]["action"] == "request"
        self.seek(90)
        assert not self.now()["observed"]["heating"]
        self.act(".reviewWeek")
        expect(p.locator(".historyNight")).to_have_count(7)
        diary = self.now()["diary"]
        assert [diary[k] for k in ("on", "n", "self", "within", "timed", "prompted")] == [
            5,
            7,
            4,
            2,
            3,
            1,
        ]
        self.shot("seven-results")
        self.note("播放与暂停、周五已提示截断、周日耗时未知、三项小结 5/7、4/5、2/3")
        self.act("#consult .primary")
        expect(p.locator("#consult")).to_contain_text("询问偏好")

    def remember(self):
        p = self.page
        self.detail("memory")
        self.select("#questionLimit", "0")
        assert self.now()["memory"]["remaining"] == 0
        expect(p.locator('[data-detail="ask"]')).to_have_count(0)
        self.select("#questionLimit", "1")
        self.close()
        self.detail("ask")
        self.act('[data-run="ask"]')
        question = self.now()["memory"]
        assert not question["preference"] and question["remaining"] == 0
        self.act("#consult .primary")
        self.detail("answer")
        self.select("#who", "V")
        expect(p.locator("#sheet")).not_to_contain_text("Q1")
        self.select("#who", "unknown")
        expect(p.locator("#sheet")).to_contain_text("身份待核实")
        self.select("#who", "U")
        expect(p.locator("#sheet")).to_contain_text("Q1")
        p.locator("#answerForm [name=save]").check()
        self.shot("delayed")
        self.act("#answerForm button")
        assert self.now()["memory"]["preference"]["origin"] == "Q1"
        self.act("#consult .primary")
        expect(p.locator("#consult")).to_contain_text("4 分钟")
        expect(p.locator("#playclock")).to_contain_text("20:56:00")
        self.shot("waiting")
        self.seek(239)
        assert not self.now()["recommendations"]
        self.act("#consult .primary")
        expect(p.locator("#playclock")).to_contain_text("21:00:00")
        expect(p.locator("#consult")).to_contain_text("1 次影子建议")
        self.seek(7200)
        assert len(self.now()["recommendations"]) == 1
        self.note("预算禁问与用尽、次日答复归到 Q1、未知身份与成员隔离、20:56 等四分钟、仅一条建议")
        self.act('.dateTabs [data-day="10"]')
        expect(p.locator("#consult")).to_contain_text("8 分钟")
        self.act('[data-run="cancel"]')
        self.seek(480)
        silent = self.now()
        assert not silent["recommendations"] and silent["settings"]["exception"]
        assert silent["memory"]["preference"]["value"] == "remind10"
        self.detail("edit")
        self.act('[data-run="restore"]')
        assert len(self.now()["recommendations"]) == 1
        self.act('.dateTabs [data-day="10"]')
        self.detail("edit")
        p.locator('#changeNight [name="heating"]').select_option("conflict")
        self.act("#changeNight .primary")
        expect(p.locator(".watchPin.heating")).to_contain_text("冲突")
        self.seek(480)
        assert self.now()["recommendations"] == []
        self.detail("models")
        p.locator('#adjustModels [name="fail"]').check()
        self.act("#adjustModels .primary")
        expect(p.locator("#future")).to_contain_text("已降级")
        self.act('[data-option="restore"]')
        expect(p.locator("#future")).to_contain_text("从现在推演")
        self.detail("memory")
        self.act('[data-run="revoke"]')
        assert self.now()["memory"]["preference"] is None
        self.detail("edit")
        self.act('[data-run="replace"]')
        assert self.now()["clock"]["version"] == 2
        self.note("21:08 复查、当次取消及还原、冲突不建议、模型失效降级与恢复、撤销和绑定更换")
        self.detail("reset")
        self.act('[data-run="reset"]')
        assert self.now()["clock"]["version"] == 1

    def cases(self):
        p = self.page
        self.click('[data-caseid="helpful"]')
        expect(p.locator(".caseEvent")).to_have_count(1, timeout=15000)
        self.click('#sheet [data-cut="3"]')
        expect(p.locator(".caseEvent")).to_have_count(2, timeout=15000)
        expect(p.locator(".caseEvent").first).to_contain_text("尚未回复")
        self.click('#sheet [data-cut="5"]')
        expect(p.locator(".caseEvent").first).to_contain_text("有帮助", timeout=15000)
        expect(p.locator(".caseEvent").last).not_to_contain_text("有帮助")
        self.shot("h07")
        for option, text in (
            ("bothered", "造成打扰"),
            ("unanswered", "尚未回复"),
            ("read", "已读"),
            ("failed", "未送达"),
            ("not_sent", "未发送"),
            ("not_run", "未运行"),
            ("quiet", "主动静默"),
            ("gap", "断连"),
            ("revoked", "评价已撤销"),
        ):
            old = p.locator(".caseEvent").first.element_handle()
            p.locator("#caseChoice").select_option(option)
            old.wait_for_element_state("hidden")
            old.dispose()
            expect(p.locator(".caseEvent").first).to_contain_text(text)
        self.close()
        self.note("十种 H-07 分支、两个决策游标、延迟反馈只归给原提示，撤销后不再评分")

    def study(self):
        p = self.page
        first = self.now()
        self.click('.fNote a[href="#study"]')
        expect(p.locator(".scoreRow")).to_have_count(15, timeout=9000)
        record = self.state("study")
        self.shot("study")
        default = record["default"]
        expect(p.locator(".modelDetail")).to_contain_text(f"{record['models'][default]['test']:.5f}")
        self.click('[data-study="protocol"]')
        expect(p.locator("#sheet")).to_contain_text(record["selection"])
        self.close()
        self.click('[data-candidate="object_gate"]')
        self.click('[data-split="test_time"]')
        p.locator("#sort").select_option("runtime")
        p.locator("#task").select_option("duration2h")
        expect(p.locator(".taskStats")).to_contain_text("平均绝对误差")
        p.locator("#pair").select_option("object_gate - entity_gate")
        expect(p.locator(".pairCompare")).to_contain_text("240 户")
        self.click('[data-study="model"]')
        expect(p.locator("#sheet")).to_contain_text("罕见情况")
        self.close()
        self.click('[data-view="agent"]')
        self.click('[data-arm="active"]')
        self.click('[data-check="shadow"]')
        p.locator("#question").select_option("value")
        count = record["policies"]["test_time"]["active"]["methods"]["agent"]["value"]["n"]
        expect(
            p.locator(".wideTable").first.locator("tbody tr").first.locator("td").first
        ).to_have_text(str(count))
        self.shot("study-agent")
        self.click('[data-view="mask"]')
        expect(p.locator(".maskLine")).to_have_count(5)
        self.click('[data-kind="input"]')
        expect(p.locator(".maskLine")).to_have_count(8)
        p.locator("#axis").select_option("typical")
        p.locator("#algorithm").select_option("ordinal_trees")
        self.click('[data-drop="input:related"]')
        expect(p.locator(".maskDetail")).to_contain_text("0.000000")
        self.click('[data-kind="edge"]')
        expect(p.locator(".maskLine")).to_have_count(17)
        self.click('[data-drop="tv>living"]')
        self.shot("study-masks")
        self.click('[data-study="apply"]')
        self.ready()
        current = self.now()
        assert current["model"] == "object_gate" and current["edges"] == [0]
        assert current["forecast"]["gates"]["0"] == 0 and current["facts"] == first["facts"]
        self.note(
            "封存报告 15 个模型、按户区间、等预算策略、5 组与 17 条边及 8 组输入、应用遮挡后观测不变"
        )
        self.detail("models")
        p.locator('#relations input[value="0"]').uncheck()
        p.locator('#relations input[value="1"]').check()
        p.locator('#adjustModels select[name="head"]').select_option("frozen")
        self.act("#adjustModels .primary")
        assert self.now()["forecast"]["gates"]["1"] == 0
        self.detail("policy")
        expect(p.locator("#sheet")).to_contain_text("记忆与预测头")
        self.close()
        self.detail("future")
        expect(p.locator("#sheet")).to_contain_text("同源")
        self.close()
        self.note("手工调节图边和偏好头，分开显示状态、判断意图与依据")

    def narrow(self):
        p = self.page
        for width in (960, 912, 810, 786, 768, 520, 390, 320):
            p.set_viewport_size({"width": width, "height": 844})
            self.shot(f"seven-{width}")
        self.act(".reviewWeek")
        self.act("#consult .primary")
        self.detail("ask")
        self.act('[data-run="ask"]')
        self.act("#consult .primary")
        self.detail("answer")
        p.locator("#answerForm [name=save]").check()
        self.act("#answerForm button")
        self.act("#consult .primary")
        self.shot("waiting-320")
        self.act("#consult .primary")
        self.shot("due-320")
        self.detail("memory")
        self.click('[data-detail="forget"]')
        self.act('[data-run="forget"]')
        now = self.now()
        assert not now["memory"]["preference"] and not now["saved"]
        self.click('nav [href="#study"]')
        expect(p.locator(".scoreRow")).to_have_count(15)
        self.shot("study-320")
        self.click('[data-view="mask"]')
        self.shot("masks-320")
        self.click('[data-view="agent"]')
        self.shot("policy-320")
        self.click('[data-global="boundary"]')
        self.click('[data-global="erase"]')
        self.click('[data-global="clear"]')
        expect(p.locator("#toast")).to_have_text("本浏览器的本地模拟记录已清除", timeout=10000)
        expect(p.locator(".scoreRow")).to_have_count(15)
        assert not self.now()["saved"] and not self.now()["memory"]["questions"]
        self.note("平板与手机无页面横溢，320 像素完成两周问答、到点和清除，实测页可清除会话")

    def lightweight(self, url):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 844})
        p.goto(url + "/#replay")
        self.ready(fallback=True)
        self.click(".fallbackRoom")
        expect(p.locator("#sheet")).to_contain_text("查看观测")
        self.close()
        self.act('[data-day="2"]')
        expect(p.locator(".fallbackRoom").last).to_contain_text("关闭")
        self.shot("diagram")
        self.click('nav a[href="#bedroom"]')
        expect(p.locator(".floorplan")).to_be_visible(timeout=15000)
        self.note("禁用 WebGL，房间简图、实况按钮和卧室平面图保留交互")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/replay-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        for fallback in (False, True):
            options = ["--disable-webgl"] if fallback else ["--enable-unsafe-swiftshader"]
            b = pw.chromium.launch(executable_path=executable, args=options)
            dest = args.out / "fallback" if fallback else args.out
            dest.mkdir(exist_ok=True)
            c = ReplayCheck(b, dest)
            try:
                if fallback:
                    c.lightweight(url)
                else:
                    c.opening(url)
                    c.remember()
                    c.cases()
                    c.study()
                    c.narrow()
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
