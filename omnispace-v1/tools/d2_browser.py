"""Exercise the D2 simulator, clipped feedback, historical branches, and aggregate reports."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

PLAY = "**/api/d2/play"
QUIET = "[data-pick=quiet]"
REMIND = "[data-pick=remind]"


class Trial(Check):
    def ready(self, minute=None):
        p = self.page
        expect(p.locator(".trialRoot")).to_have_attribute("aria-busy", "false")
        if minute is not None:
            assert p.url.split("#study/d2/play/")[1].split("/")[2] == str(minute), p.url

    def act(self, selector, minute, option=None):
        p = self.page
        with p.expect_response(PLAY) as response:
            if option is None:
                self.click(selector)
            else:
                p.locator(selector).select_option(str(option))
        self.ready(minute)
        reply = response.value.json()
        assert reply["simulated"] and reply["commands"] == reply["sent"] == 0
        assert reply["minute"] == minute
        if minute < 0:
            assert not reply.keys() & {"record", "pair", "summary"}
        if minute < 4320:
            assert not reply.keys() & {"pair", "summary"}
        if "record" in reply:
            record = reply["record"]
            assert record["observed"]["through"] == min(minute, 120)
            assert all(e["minute"] <= minute for e in record["observed"]["events"])
            if record["feedback"]:
                assert record["feedback"]["hour"] * 60 <= minute
        return reply

    def gate(self, value):
        self.click("[data-trial=gate]")
        p = self.page
        p.locator("#trialGate").select_option(value)
        return self.act("#trialConditions button[type=submit]", -1)

    def popup(self, key, contains):
        self.click("[data-trial=" + key + "]")
        expect(self.page.locator("#sheet[open]")).to_contain_text(contains)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#sheet")).to_be_hidden()

    def start(self, url):
        self.url = url + "/#study/d2"
        p = self.page
        self.writes = []

        def track(req):
            if req.method != "GET" and not req.url.endswith(("/api/new", "/api/d2/play")):
                self.writes.append(req.url)

        p.on("request", track)
        p.goto(url + "/#study")
        expect(p.locator("a[href='#study/d2']")).to_be_visible()
        self.before = self.state("record")
        self.week_before = self.state("replay")
        self.shot("entrance")
        with p.expect_response("**/api/d2") as response:
            first = self.act("a[href='#study/d2']", -1)
        self.study = response.value.json()
        assert self.study["examples"] == 160 and self.study["selection"]["winner"] == "linear"
        assert first["item"] == 1 and len(first["signals"]) == 16
        self.shot("decision")
        self.popup("method", "验证与文件依据")
        self.popup("signals", "过去给过评价")
        opening = self.act("[data-trial=opening]", -5)
        assert not opening.keys() & {"signals", "advice", "gate", "choice"}
        expect(p.locator(REMIND)).to_have_count(0)
        expect(p.locator(".trialTime")).to_have_text("21:00")
        self.act("[data-trial=undo]", -1)
        expect(p.locator("#trialQuestion")).to_be_focused()
        self.act("[data-trial=advice]", -1)
        expect(p.locator(".trialStrategy").first).to_contain_text("-2.65")
        self.shot("model")
        for arm in self.study["arms"]:
            r = self.act("#trialPeer", -1, arm)
            assert r["advice"][1]["arm"] == arm
            assert "undefined" not in p.locator(".trialAdvice").inner_text()
        self.act("#trialPeer", -1, "agent")
        self.note("先等待，复查时才有现场依据，十种选择器、模型分数和等待门槛可见")

    def histories(self):
        p = self.page
        f = self.act(QUIET, 0)
        assert not f["record"]["matched"] and f["record"]["choice"] == "remind"
        expect(p.locator(".trialPlayback")).to_be_focused()
        expect(p.locator(".trialReply h3")).to_have_text("尚未回复")
        slider = p.locator("#trialMinute")
        slider.focus()
        for minute in [1, 2]:
            with p.expect_response(PLAY) as response:
                p.keyboard.press("ArrowRight")
            self.ready(minute)
            expect(slider).to_be_focused()
            t = response.value.json()["record"]["observed"]
            assert t["current"] == (minute < 2)
        self.act('[data-minute="120"]', 120)
        expect(p.locator(".trialPlayback")).to_contain_text("两小时观察已结束")
        f = self.act('[data-minute="4320"]', 4320)
        assert f["record"]["feedback"] is None and "pair" not in f
        self.popup("evidence", '"feedback": null')
        r = self.act("[data-trial=compare]", 4320)
        assert r["pair"]["reduction"] == 73 and r["pair"]["remind"]["elapsed"] == 2
        expect(p.locator(".trialPair h2")).to_have_text("少开 73 分钟")
        expect(p.locator(".trialPair")).to_be_focused()
        self.shot("counterexample")
        self.act("[data-trial=hide]", 4320)
        expect(p.locator(".trialPair")).to_have_count(0)
        self.act("[data-trial=undo]", -1)
        t = self.act(REMIND, 0)
        assert t["record"]["matched"]
        assert {**f["record"], "observed": None} == {**t["record"], "matched": False, "observed": None}
        self.note("键盘逐分回放。片段 001 改选不改历史已读未答，显式揭晓才有两条时长")
        for number, branch, title in [
            (2, "quiet", "未尝试提醒"),
            (3, "answered", "明确有用"),
            (11, "failed", "未送达"),
            (15, "answered", "明确打扰"),
        ]:
            self.act("#trialItem", -1, number)
            self.act(REMIND, 0)
            r = self.act('[data-minute="720"]', 720)
            assert r["record"]["branch"] == branch
            expect(p.locator(".trialReply h3")).to_have_text(title)
        self.act("#trialItem", -1, 4)
        self.act(QUIET, 0)
        self.act('[data-minute="30"]', 30)
        expect(p.locator(".trialEvents")).to_contain_text("21:31 重开")
        f = self.act('[data-minute="4320"]', 4320)
        assert f["record"]["observed"]["elapsed"] == 34
        expect(p.locator(".trialReply")).to_contain_text("72 小时后")
        self.act('[data-inc="-1"]', 4319)
        expect(p.locator(".trialTime")).to_contain_text("71 小时 59 分")
        expect(p.locator(".trialReply h3")).to_have_text("尚未回复")
        self.shot("not-yet")
        self.act('[data-inc="1"]', 4320)
        expect(p.locator(".trialReply h3")).to_have_text("明确有用")
        self.shot("at-deadline")
        self.note(
            "未尝试、未送达、已读未答、明确正负评价分开。关后重开计入，4319 分钟没有 4320 分钟的评价"
        )

    def four(self):
        p = self.page
        self.act("#trialItem", -1, 11)
        self.act(REMIND, 0)
        expect(p.locator(".trialReply h3")).to_have_text("未送达")
        self.act("[data-trial=advance]", -1)
        expect(p.locator(REMIND)).to_have_count(0)
        expect(p.locator("#trialQuestion")).to_contain_text("用过")
        self.click("[data-trial=gate]")
        gates = p.locator("#trialGate option").evaluate_all("els=>els.map(e=>e.value)")
        p.keyboard.press("Escape")
        assert len(gates) == 14
        for gate in gates[1:]:
            r = self.gate(gate)
            assert r["gate"] == gate and not r.keys() & {"signals", "advice", "record", "summary"}
            expect(p.locator("[data-pick],.trialReply,.trialStrategy,.trialAdvice")).to_have_count(0)
            if gate in ("known_member", "trial_consent", "same_binding"):
                assert r["selected"] is None
                expect(p.locator(".trialRounds")).not_to_contain_text("尝试提醒")
            if gate == "same_binding":
                self.shot("rebound")
        self.gate("paused")
        self.act("[data-trial=advance]", -1)
        expect(p.locator(REMIND)).to_have_count(0)
        self.act(QUIET, 0)
        self.act("[data-trial=advance]", -1)
        self.gate("known_member")
        expect(p.locator("[data-trial=finishBlocked]")).to_have_count(0)
        self.gate("occupied")
        r = self.act("[data-trial=finishBlocked]", 4320)
        assert [row["gate"] for row in r["summary"]["rows"]] == ["open", "paused", "open", "occupied"]
        assert "record" not in r
        assert r["summary"]["choices"][0] == {"arm": "you", "selected": 0, "reduction": 0}
        expect(p.locator(".trialTotal")).to_contain_text("浴室有人 · 不比较")
        self.shot("blocked")
        prior_url = p.url
        p.reload()
        self.ready(4320)
        assert prior_url == p.url
        self.act('[data-round="1"]', -1)
        expect(p.locator("#trialQuestion")).to_contain_text("暂停")
        expect(p.locator(".trialTotal")).to_have_count(0)
        expect(p.locator('[data-round="2"]')).to_be_disabled()
        self.act("[data-trial=restore]", -1)
        expect(p.locator(REMIND)).to_have_count(0)
        self.act('[data-round="0"]', -1)
        expect(p.locator(REMIND)).to_be_visible()
        self.note(
            "13 种现场变动都拦截，身份与绑定另隐藏已选轮次。一次失败仍耗用名额。回到前一次会清除以后的选择"
        )
        self.act("#trialItem", -1, 1)
        for i, key in enumerate([QUIET, QUIET, REMIND, QUIET]):
            f = self.act(key, 0)
            assert f["slot"] == i
            if i != 3:
                self.act("[data-trial=advance]", -1)
        r = self.act("[data-trial=compare]", 4320)
        assert r["summary"]["choices"][0]["selected"] == 2
        assert r["summary"]["choices"][0]["reduction"] == r["summary"]["rows"][2]["reduction"]
        self.shot("summary")
        self.act("[data-trial=hide]", 4320)
        expect(p.locator(".trialTotal,.trialPair")).to_have_count(0)
        self.act("[data-trial=random]", -1)
        assert p.locator("#trialItem").input_value() != "1"
        self.note("四次独立机会可选零次或一次。收起双分支后同步收起汇总，抽取另一组会重置名额")

    def view(self, name):
        self.click(".trialTabs [data-trial-view=" + name + "]")
        self.ready()
        expect(self.page.locator(".trialTabs [aria-pressed=true]")).to_have_attribute(
            "data-trial-view", name
        )

    def compare(self):
        p = self.page
        self.view("results")
        for cohort in self.study["cohorts"]:
            group = self.state("d2/" + cohort)
            p.locator("#trialGroup").select_option(cohort)
            self.ready()
            expect(p.locator("#trialGroup")).to_have_value(cohort)
            assert cohort in p.url
            for measure in ["naive", "truth", "outage", "effect"]:
                self.click("[data-trial-measure=" + measure + "]")
                expect(p.locator("[data-trial-measure=" + measure + "]")).to_be_focused()
                for arm in self.study["arms"]:
                    a = group["observed"]["arms"][arm]
                    truth = group["simulation"]["arms"][arm]["truth"]["mean"]
                    if measure == "outage":
                        x = " 至 ".join(f"{v:.1f}" for v in a["outage"]["reduction"])
                    else:
                        y = {
                            "naive": a["naive"],
                            "truth": truth,
                            "effect": a["estimates"]["effect"]["mean"],
                        }[measure]
                        x = f"{y:+.2f}" if y > 0 else f"{y:.2f}"
                    row = p.locator("[data-trial-choose=" + arm + "]")
                    assert row.locator("strong").inner_text() == x
                    assert row.locator(".trialCI").count() == (measure in ["effect", "outage"])
                    assert row.locator(".trialDot").count() == (measure != "outage")
                if cohort == "test_new" and measure in ["outage", "effect"]:
                    self.shot(measure)
                if cohort == "test_null" and measure == "naive":
                    self.shot("null")
            self.click("[data-trial-choose=linear]")
            expect(p.locator("#trialArm")).to_have_value("linear")
            if cohort == "test_open":
                expect(p.locator(".trialFocus")).to_contain_text("不能据此判断")
                self.shot("open")
            self.popup("help", "有效样本")
            self.view("feedback")
            for arm in self.study["arms"]:
                p.locator("#trialArm").select_option(arm)
                a = group["observed"]["arms"][arm]
                for r in a["ratings"]:
                    h = r["hours"]
                    self.click(f'[data-trial-hour="{h}"]')
                    values = p.locator(".trialLegend strong").all_inner_texts()
                    expected = [r[key] for key in ("helpful", "bothered", "unknown")]
                    assert values == [f"{x:,}" for x in expected], (values, expected)
                    w = p.locator(".trialStack i").evaluate_all(
                        "els=>els.map(e=>parseFloat(e.style.width))"
                    )
                    assert all(
                        abs(y - 100 * x / a["reached"]) < 0.001
                        for y, x in zip(w, expected, strict=True)
                    )
                    assert p.locator(".trialFinal").count() == (h == 72)
                    if cohort == "test_new" and arm == "linear" and h in [0, 72]:
                        self.shot("feedback-" + str(h))
                        self.popup("help", "模拟可送达" if h == 72 else "页面只统计到当前")
            self.view("results")
        self.note(
            "五个留出组、十个策略、四种图表和四个评价时限。直接核对 200 个数值和 200 组答复计数及条形比例"
        )

    def narrow(self):
        p = self.page
        p.goto(self.url + "/play/1/-/-1/-/open/linear/agent/0/1")
        self.ready(-1)
        geometry = """els=>{
          const nodes=els.map(e=>[e,e.getBoundingClientRect()]).filter(([e,b])=>b.width>0 && b.height>0)
          const problems=[]
          nodes.forEach(([e,b],i)=>{
            if(b.left<-.5 || b.right>innerWidth+.5 || e.scrollWidth>e.clientWidth+2)
              problems.push(['overflow',e.innerText.slice(0,20),e.scrollWidth,e.clientWidth])
            for(const [f,r] of nodes.slice(i+1)){
              if(Math.min(b.bottom,r.bottom)-Math.max(b.top,r.top)>1 &&
                 Math.min(b.right,r.right)-Math.max(b.left,r.left)>1)
                problems.push(['overlap',e.innerText.slice(0,20),f.innerText.slice(0,20)])
            }
          })
          return problems
        }"""
        widths = (
            1450,
            1280,
            1080,
            1040,
            1024,
            900,
            871,
            870,
            801,
            780,
            681,
            680,
            540,
            430,
            401,
            400,
            390,
            375,
            363,
            362,
            340,
            320,
            300,
        )
        self.log["widths"] = list(widths)
        for view in ("results", "feedback", "play", "pair"):
            if view == "pair":
                self.act(REMIND, 0)
                self.act('[data-minute="4320"]', 4320)
                self.act("[data-trial=compare]", 4320)
            else:
                self.view(view)
            if view == "results":
                self.click("[data-trial-measure=outage]")
            for w in widths:
                p.set_viewport_size({"width": w, "height": 844})
                assert p.locator("html").evaluate("n=>n.scrollWidth<=n.clientWidth+1"), (w, view)
                issues = p.locator(".trialRoot :is(button,select,input,a)").evaluate_all(geometry)
                assert not issues, (w, view, issues)
                if w in [390, 300]:
                    self.shot(f"{view}-{w}")
                if w == 390 and view == "play":
                    p.evaluate("scrollTo(0,0)")
                    box = p.locator(REMIND).bounding_box()
                    assert box["height"] >= 44 and box["y"] + box["height"] < 844
                    self.log["mobile_choice"] = box
                    self.shot("first-screen", viewport=True)
        self.click("[data-trial=gate]")
        expect(p.locator("#trialGate")).to_be_visible()
        self.shot("conditions-300", viewport=True)
        p.locator("#trialGate").select_option("trial_consent")
        self.act("#trialConditions button[type=submit]", -1)
        self.act("[data-trial=restore]", -1)
        self.act(REMIND, 0)
        self.note(
            "23 档宽度 × 4 个画面。控件可见、无溢出交叠。390×844 首屏能选择，300 像素可改现场、恢复及决定"
        )
        p.set_viewport_size({"width": 1440, "height": 960})

    def race(self):
        p = self.page
        p.goto(self.url + "/play/4/-/4320/quiet/open/linear/agent/1/1")
        self.ready(4320)
        self.popup("evidence", '"rating": 1')

        def hold(selector):
            calls = []
            p.route(PLAY, lambda r: calls.append(r), times=1)
            with p.expect_request(PLAY):
                self.click(selector)
            expect(p.locator(".trialRoot")).to_have_attribute("aria-busy", "true")
            return calls[0]

        def release(req):
            with p.expect_response(PLAY):
                req.continue_()
            p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

        pending = hold('[data-minute="0"]')
        p.evaluate("""document.querySelector('[data-trial=evidence]')?.click()""")
        expect(p.locator("#sheet[open],#sheet pre,.trialReply,.trialPair h2")).to_have_count(0)
        release(pending)
        self.ready(0)
        expect(p.locator(".trialReply h3")).to_have_text("尚未回复")
        expect(p.locator("#sheet[open],#sheet pre")).to_have_count(0)
        self.popup("evidence", '"feedback": null')
        self.shot("rewind")
        pending = hold('[data-minute="4320"]')
        self.act('[data-minute="30"]', 30)
        release(pending)
        self.ready(30)
        expect(p.locator(".trialReply h3")).to_have_text("尚未回复")
        self.note("请求被挂起时旧弹窗、旧详情和隐藏评价已移除，倒序返回的 72 小时答复没有覆盖当前时刻")

        # Deliberately supply a well-formed response from a different cursor.
        self.act('[data-minute="4320"]', 4320)

        def incorrect(route):
            details = route.request.post_data_json
            other = route.fetch(post_data={**details, "minute": 4320})
            route.fulfill(response=other)

        p.route(PLAY, incorrect, times=1)
        self.click('[data-minute="0"]')
        expect(p.locator("[data-trial=retry]")).to_be_visible()
        expect(p.locator(".trialReply,.trialPair,#sheet pre")).to_have_count(0)
        self.act("[data-trial=retry]", 0)
        pending = hold('[data-minute="4320"]')
        self.view("feedback")
        release(pending)
        expect(p.locator(".trialLegend")).to_be_visible()
        pending = hold("[data-trial-view=play]")
        self.click(".trialRoot a[href='#study']")
        expect(p.locator('a[href="#study/d2"]')).to_be_visible()
        release(pending)
        assert p.url.endswith("#study")
        self.note("游标错配时清空旧记录，重新核对才显示。切页、回到模型实测后不接受迟到回包")

        for path in [
            "999/-/4320/remind/open/constructor/__proto__/1/1",
            "1/remind/0/remind/open/linear/agent/0/0",
            "1/-/4319/quiet/open/linear/agent/1/1",
            "1/-/0/remind/paused/linear/agent/0/0",
            "1/-//quiet/open/linear/agent/0/1",
        ]:
            with p.expect_response(PLAY) as r:
                p.goto(self.url + "/play/" + path)
            self.ready(-1)
            assert "record" not in r.value.json()
        assert self.state("record") == self.before
        assert self.state("replay") == self.week_before
        assert not self.writes, self.writes
        self.note(
            "无效链接退回待选择。用户操作没有外部调用和业务写入，卧室、回放、任务和记忆均保持不变"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/d2-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = Trial(b, args.out)
        try:
            trial.start(url)
            trial.histories()
            trial.four()
            trial.compare()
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
