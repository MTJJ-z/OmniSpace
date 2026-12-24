"""Exercise the synthetic comparison without writing any timeline, memory or command."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

PLAY = "**/api/asking/play"
A = '[data-path="0"]'
B = '[data-path="1"]'


class AskCheck(Check):
    def ready(self, hour=None):
        p = self.page
        expect(p.locator(".askRoot")).to_have_attribute("aria-busy", "false")
        if hour is not None:
            expect(p.locator("#askSlider")).to_have_value(str(hour))
            expect(p.locator("#askTime")).to_contain_text(f"第 {hour // 24 + 1} 天")
            expect(p.locator("#askTime")).to_contain_text(f"+{hour} 小时" if hour else "起点")
            assert f"/{hour}/" in p.url

    def tick(self, selector, hour=None):
        with self.page.expect_response(PLAY) as response:
            self.click(selector)
        record = response.value.json()
        assert record["mode"] == "synthetic"
        self.ready(record["hour"] if hour is None else hour)
        return record

    def slide(self, hour):
        p = self.page
        with p.expect_response(PLAY) as response:
            p.locator("#askSlider").evaluate(
                """(el, h) => { el.value=h; el.focus(); el.dispatchEvent(new Event('change', {bubbles:true})) }""",
                hour,
            )
        self.ready(hour)
        expect(p.locator("#askSlider")).to_be_focused()
        return response.value.json()

    def pick(self, field, key, hour=None):
        p = self.page
        with p.expect_response(PLAY) as response:
            p.locator("#" + field).select_option(str(key))
        self.ready(hour)
        expect(p.locator("#" + field)).to_have_value(str(key))
        return response.value.json()

    def scene(self, one="open", two="open", three="open"):
        self.click("[data-ask=conditions]")
        p = self.page
        expect(p.locator("#askConditions")).to_be_visible()
        for i, k in enumerate((one, two, three)):
            p.locator(f"#askGate{i}").select_option(k)
        result = self.tick("#askConditions button[type=submit]")
        expect(p.locator("#sheet")).not_to_be_visible()
        return result

    def playback(self, url):
        p = self.page
        self.url = url
        self.writes = []
        p.on(
            "request",
            lambda r: (
                self.writes.append(r.url)
                if r.method != "GET" and not r.url.endswith(("/api/new", "/api/asking/play"))
                else None
            ),
        )
        p.goto(url + "/#study")
        expect(p.locator('a[href="#study/asking"]')).to_be_visible()
        self.before = self.state("record")
        self.shot("entrance")
        with p.expect_response("**/api/asking") as data:
            self.click('a[href="#study/asking"]')
        self.report = data.value.json()
        self.ready(0)
        expect(p.locator(A + " h2")).to_have_text("等待下次机会")
        expect(p.locator(B + " h2")).to_have_text("此刻可以问")
        expect(p.locator(A)).to_contain_text("尚未询问")
        expect(p.locator('[data-tick="-1"]')).to_be_disabled()
        self.shot("first-choice")
        self.tick("[data-tick=next]", 1)
        expect(p.locator(B + " h2")).to_have_text("已读，未答")
        expect(p.locator(B)).to_contain_text("不会被记成拒绝")
        self.tick('[data-t="72"]', 72)
        expect(p.locator(A + " h2")).to_have_text("此刻可以问")
        self.tick('[data-tick="1"]', 73)
        expect(p.locator(A + " h2")).to_have_text("已读，未答")
        early = self.slide(95)
        expect(p.locator(A)).not_to_contain_text("10 分钟提醒")
        assert not early["paths"][0]["memory"]
        p.keyboard.press("ArrowRight")
        self.ready(96)
        expect(p.locator("#askSlider")).to_be_focused()
        expect(p.locator(A)).to_contain_text("10 分钟提醒")
        expect(p.locator(A)).to_contain_text("尚未到期")
        self.shot("answered")
        assert self.slide(95) == early
        self.tick('[data-t="144"]', 144)
        expect(p.locator(A)).to_contain_text("当时有效")
        final = self.tick('[data-t="264"]', 264)
        assert final["paths"][0]["follow"]["advice"] == "suggest"
        expect(p.locator(A + " h2")).to_have_text("记录一次影子建议")
        expect(p.locator(B + " h2")).to_have_text("保持安静")
        expect(p.locator("[data-tick=next]")).to_be_disabled()
        self.shot("shadow")
        self.click('[data-ask-log="0"]')
        expect(p.locator(".askLog")).to_have_count(3)
        self.click(".askLog summary")
        expect(p.locator(".askLog").first).to_contain_text("上周手动折返")
        self.shot("inputs")
        p.keyboard.press("Escape")
        self.note("双分支各一次。+95 / +96 小时到达边界、键盘回看、+144 小时计分、独立评价与影子建议")
        self.click("[data-ask=protocol]")
        expect(p.locator("#sheet")).to_contain_text(self.report["sha256"]["selection"])
        p.keyboard.press("Escape")
        p.reload()
        self.ready(264)
        self.tick("[data-ask=reset]", 0)
        expect(p.locator(A)).to_contain_text("尚未询问")

    def interventions(self):
        p = self.page
        self.slide(96)
        self.tick("[data-ask=cancel]", 96)
        expect(p.locator("[data-ask=cancel]")).to_be_disabled()
        expect(p.locator(A + " h2")).to_have_text("已撤销")
        expect(p.locator(A)).not_to_contain_text("10 分钟提醒")
        self.shot("revoked")
        p.reload()
        self.ready(96)
        assert p.url.endswith("/96")
        assert self.slide(264)["paths"][0]["follow"]["advice"] == "quiet"
        self.tick("[data-ask=reset]", 0)
        self.slide(96)
        hidden = self.scene(two="unknown", three="no_app")
        for path in hidden["paths"]:
            assert path["memory"] is None and path["question"] is None and path["used"] is None
            assert all(e["values"] is None and "confirmed" not in e["choice"] for e in path["openings"])
        expect(p.locator(A)).to_contain_text("无法确认成员")
        expect(p.locator("[data-ask=cancel]")).to_be_disabled()
        self.click('[data-ask-log="1"]')
        expect(p.locator(".askLog details")).to_have_count(0)
        expect(p.locator("#sheet")).not_to_contain_text("10 分钟")
        p.keyboard.press("Escape")
        self.shot("hidden")
        assert self.slide(145)["member"] is None
        cases = ["no_app", "occupied", "conflict", "paused", "exception"]
        for k in cases:
            r = self.scene(k, "open", "open")
            assert r["paths"][1]["question"]["at"] == 72
        for k in ("no_consent", "revoked", "binding"):
            r = self.scene(k)
            assert all(not t["used"] and t["blocked"] == k for t in r["paths"])
        self.note(
            "试用每种现场条件。身份不明时两条分支都隐去答复与判断依据，暂停仅跳过本次，撤销与换绑会持续阻断"
        )
        self.tick("[data-ask=reset]", 0)
        for i in range(1, self.report["examples"] + 1):
            self.pick("askItem", i, 0)
            data = self.slide(264)
            assert data["item"] == i
            if i == 6:
                self.slide(144)
                expect(p.locator(A)).to_contain_text("无有效确认")
                self.slide(168)
                expect(p.locator(A)).to_contain_text("10 分钟提醒")
                expect(p.locator(A)).to_contain_text("无有效确认")
                self.shot("late-reply")
        self.pick("askItem", 1, 0)
        for k in p.locator("#askArm option").evaluate_all("els=>els.map(e=>e.value)"):
            self.pick("askArm", k, 0)
            twin = self.pick("askPeer", k, 0)
            assert twin["paths"][0] == twin["paths"][1]
        self.note("全部片段和策略可选。同策略时两个副本一致，超窗迟答可用于之后的核对，不回填早期得分")

    def inspection(self):
        p = self.page
        self.click("[data-ask-view=results]")
        expect(p.locator(".askTotals")).to_be_visible()
        expect(p.locator(".askCross").first).to_contain_text("含零")
        self.shot("new-households")
        for key, group in self.report["groups"].items():
            p.locator("#askGroup").select_option(key)
            for metric in ("usable", "yield_per_member", "disrupted_lower"):
                self.click(f'[data-ask-metric="{metric}"]')
                bars = p.locator("[data-ask-focus]").evaluate_all(
                    """els=>els.map(b=>[b.dataset.askFocus,b.querySelector('b').innerText,b.querySelector('em').style.width])"""
                )
                assert len(bars) == len(group["arms"]) - 1
                cap = float(p.locator(".askScale span").last.inner_text())
                for arm, text, width in bars:
                    rate = group["arms"][arm]["rates"][metric]
                    assert abs(float(text.removesuffix("%")) / 100 - rate) <= 0.0005001
                    assert abs(float(width.removesuffix("%")) * cap / 10000 - rate) < 1e-5
            for arm, v in group["arms"].items():
                if arm == "observe":
                    p.locator("#askFocus").select_option(arm)
                else:
                    self.click(f'[data-ask-focus="{arm}"]')
                expect(p.locator("#askFocus")).to_have_value(arm)
                nums = [int(t.replace(",", "")) for t in p.locator(".askTriple b").all_text_contents()]
                assert nums == [v["counts"][field] for field in ("attempts", "confirmed", "complaints")]
        self.note("五组逐策略核对询问、确认、负评计数和三种口径的可见百分比及条形长度")
        p.locator("#askGroup").select_option("test_reversal")
        self.click("[data-ask-focus=sudden]")
        self.click("[data-ask-metric=usable]")
        self.shot("reversal")
        p.locator("#askGroup").select_option("test_new")
        expect(p.locator("#askFocus")).to_have_value("trees")
        self.click("[data-ask=metrics]")
        expect(p.locator("#sheet")).to_contain_text("未送达")
        expect(p.locator("#sheet")).to_contain_text("单次本地判断")
        p.keyboard.press("Escape")
        self.click("[data-ask-view=heads]")
        for key in ("goal", "value", "delay10"):
            self.click("[data-ask-target=" + key + "]")
            method = self.report["selection"]["heads"][key]["best"]
            brier = self.report["groups"]["test_new"]["arms"]["trees"]["views"][method][key]["brier"]
            expect(p.locator(".askModel.picked b")).to_have_text(f"{brier:.4f}")
            self.click("[data-ask=metrics]")
            expect(p.locator("#sheet")).to_contain_text("作出判断时的准确率")
            p.keyboard.press("Escape")
        p.reload()
        expect(p.locator("[data-ask-target=delay10]")).to_have_attribute("aria-pressed", "true")
        self.shot("memory")
        self.note("方向逆转、复核失效、主动比较三种预测任务，刷新仍保留任务与选定策略")

    def narrow(self):
        p = self.page
        overlaps = """els=>{
        const b = els.map(e=>e.getBoundingClientRect());
        return b.flatMap((s,i) => b.slice(i+1).flatMap((r,j) =>
          Math.min(r.right,s.right)-Math.max(r.left,s.left)>1 &&
          Math.min(r.bottom,s.bottom)-Math.max(r.top,s.top)>1 ? [i+" "+(i+j+1)] : []))
        }"""
        for width in (1100, 960, 720, 621, 620, 390, 320):
            p.set_viewport_size({"width": width, "height": 860})
            for view in ("results", "heads", "play"):
                self.click("[data-ask-view=" + view + "]")
                expect(p.locator("[data-ask-view=" + view + "]")).to_have_attribute(
                    "aria-pressed", "true"
                )
                self.ready()
                assert p.locator("html").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
                issues = p.locator(".askRoot :is(button,input,select)").evaluate_all(overlaps)
                assert not issues, (width, view, issues)
                if width in (720, 390, 320):
                    self.shot(f"{view}-{width}")
        p.locator(".askClock").scroll_into_view_if_needed()
        mark = p.locator('[data-t="144"]')
        box = mark.bounding_box()
        p.mouse.move(box["x"] + 7, box["y"] + 10)
        p.mouse.down()
        shift = abs(mark.bounding_box()["x"] - box["x"])
        p.mouse.up()
        assert shift < 2, shift
        self.ready(144)
        self.click("[data-ask=conditions]")
        self.shot("conditions-320")
        p.locator("#askGate1").select_option("unknown")
        self.tick("#askConditions button[type=submit]", 144)
        self.tick('[data-t="72"]', 72)
        expect(p.locator(A)).to_contain_text("无法确认成员")
        self.tick("[data-ask=reset]", 0)
        self.note("七种宽度，三种视图，逐个控件检查溢出和交叠。320 像素点日期边缘、改条件、重置片段")
        p.set_viewport_size({"width": 1440, "height": 960})

    def race(self):
        p = self.page
        p.goto(self.url + "/#study/asking/play/999/-1/constructor/__proto__/wrong/NaN")
        self.ready(0)
        expect(p.locator("#askArm")).to_have_value("trees")
        assert p.url.endswith("play/1/0/trees/first/open,open,open/-")
        frame = "()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))"

        def hold(selector):
            saved = []
            p.route(PLAY, lambda route: saved.append(route), times=1)
            with p.expect_request(PLAY):
                self.click(selector)
            expect(p.locator(".askRoot")).to_have_attribute("aria-busy", "true")
            return saved[0]

        def release(route):
            with p.expect_response(PLAY):
                route.continue_()
            p.evaluate(frame)

        pending = hold('[data-t="72"]')
        self.tick('[data-t="144"]', 144)
        release(pending)
        self.ready(144)
        pending = hold('[data-t="264"]')
        self.tick("[data-ask=cancel]", 144)
        release(pending)
        self.ready(144)
        assert p.url.endswith("/144")
        expect(p.locator(A + " h2")).to_have_text("已撤销")
        self.tick("[data-ask=reset]", 0)
        pending = hold('[data-t="72"]')
        self.click("[data-ask-view=results]")
        release(pending)
        expect(p.locator(".askTotals")).to_be_visible()
        self.tick("[data-ask-view=play]", 72)
        pending = hold('[data-t="144"]')
        self.click('.askRoot a[href="#study"]')
        expect(p.locator('a[href="#study/asking"]')).to_be_visible()
        release(pending)
        assert p.url.endswith("#study")
        self.note("无效参数安全回落。三次乱序回包和跨页面迟到，保留最后操作及撤销时刻")

    def finish_checks(self):
        after = self.state("record")
        assert after["revision"] == self.before["revision"]
        assert after["state"] == self.before["state"]
        assert not self.writes, self.writes
        self.note("没有业务写请求或外部访问。前后模拟家庭状态、任务、记忆和版本全部一致")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=ROOT / "runs/asking-browser")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = AskCheck(b, args.out)
        try:
            trial.playback(url)
            trial.interventions()
            trial.inspection()
            trial.narrow()
            trial.race()
            trial.finish_checks()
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
