"""Reconcile the two read-only views against the recorded Core timeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright

TRACE = Path(__file__).resolve().parents[1] / "data/ambient.json"
ACTIVE = {"occupied": "有", "water": "开", "light": "亮"}


def cells(row):
    result = []
    for k in (*ACTIVE, "humidity"):
        f = row["facts"][k]
        if f["validity"] != "valid":
            result.append("?")
        elif k == "humidity":
            result.append(format(f["value"], "g"))
        else:
            result.append(ACTIVE[k] if f["value"] else "–")
    return result


class SignalCheck(Check):
    def wait(self, position, view="bench"):
        p = self.page
        expect(p.locator(".sigPage")).to_have_attribute("aria-busy", "false")
        expect(p.locator("#sigRange")).to_have_value(str(position))
        expect(p.locator(f"[data-sig-mode={view}]")).to_have_attribute("aria-pressed", "true")
        assert p.url.endswith(f"#lab/signals/{position}/{view}"), p.url

    def slider(self, n, view="bench"):
        self.page.locator("#sigRange").evaluate(
            """(el,n)=>{
          el.value=String(n)
          el.dispatchEvent(new Event("change",{bubbles:true}))
        }""",
            n,
        )
        self.wait(n, view)

    def playback(self, url):
        p = self.page
        p.goto(url + "/#lab")
        self.click("[data-exhibit=signals]")
        self.wait(7)
        trial = json.loads(TRACE.read_bytes())
        cuts = trial["cuts"]
        assert len(cuts) == 57
        for view in ("bench", "room"):
            if view == "room":
                self.click("[data-sig-mode=room]")
                self.wait(57, view)
            for i, r in enumerate(cuts):
                if i:
                    self.click('[data-sig-step="1"]')
                    self.wait(i + 1, view)
                else:
                    self.slider(1, view)
                    expect(p.locator('[data-sig-step="-1"]')).to_be_disabled()
                grid = p.locator(
                    ".sigColumn"
                ).evaluate_all("""els=>els.map(e=>[
                    Number(e.dataset.sigIndex),e.getAttribute('aria-pressed'),
                    [...e.querySelectorAll('i')].map(c=>c.textContent),e.querySelector('i').getBoundingClientRect().top])""")
                assert [k for k, sel, _, _ in grid if sel == "true"] == [i]
                assert len(set(top for *_, top in grid)) == 1
                assert [k for k, *_ in grid] == [
                    k for k, cut in enumerate(cuts) if cut["group"] == r["group"]
                ]
                for j, _, values, _ in grid:
                    wanted = cells(cuts[j]) if j <= i else ["·"] * 4
                    assert values == wanted, (i, j, values, wanted)
                if view == "room":
                    counts = [len(trial["epochs"][r["version"] - 1]["requested"]), r["count"]]
                    if 47 <= i <= 50:
                        expect(p.locator(".sigCurrent strong")).to_have_text("没有新增观测")
                    html = p.locator(".sigPage").inner_html()
                    for cue in (
                        "B001",
                        "takeover",
                        "kitchen",
                        "explicit",
                        "卧室任务",
                        "手动关机",
                    ):
                        assert cue not in html, (cue, i)
                else:
                    counts = [r["audit"]["tasks"], r["audit"]["commands"]]
                assert p.locator(".sigCounts b").all_text_contents() == [*map(str, counts), "未运行"]
                if view == "bench" and i in (20, 25, 34, 47, 48, 50, 56):
                    self.shot(f"bench-{i + 1}")
                if view == "room" and i in (26, 36, 48):
                    self.shot(f"room-{i + 1}")
            expect(p.locator('[data-sig-step="1"]')).to_be_disabled()
        self.note(
            "两种视角各走完 57 步，逐格核对当下、历史、未来空白、缺口、版本、只读范围和实验台计数"
        )

    def inspect(self, selector, *words, shot=None):
        self.click(selector)
        p = self.page
        dialog = p.locator("#sheet")
        expect(dialog).to_be_visible()
        for word in words:
            expect(dialog).to_contain_text(word)
        if shot:
            self.shot(shot)
        p.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

    def proof(self):
        p = self.page
        proof = "[data-sig=proof]"
        water = "[data-sig-fact=water]"
        self.inspect(proof, "浴室只读订阅", "采集端从未运行", "not_run")
        assert "B001" not in p.locator("#sheet").text_content()
        self.click("[data-sig-mode=bench]")
        self.wait(57)
        self.inspect(
            proof, "B001", "手动接管", "manual", "已启动任务", "本次制热响应", "未知", shot="takeover"
        )
        self.slider(48)
        self.inspect(proof, "本人明确开启", "22 ℃", "26 ℃")
        assert "命令通道" not in p.locator("#sheet").text_content()
        self.slider(49)
        self.inspect(proof, "命令通道", "heat · 26 ℃", "独立室温达标", "未知", shot="one-command")
        assert "手动接管" not in p.locator("#sheet").text_content()
        self.slider(47)
        self.inspect(proof, "卧室实验台")
        assert "B001" not in p.locator("#sheet").text_content()
        self.slider(21)
        self.inspect(
            "[data-sig-fact=humidity]", "84%", "注册身份摘要", "订阅收到", "数据库已提交", shot="sample"
        )
        self.slider(26)
        self.inspect(water, "采集缺口", "未知")
        self.slider(35)
        self.inspect(water, "没有获准的观测通道")
        self.slider(37)
        self.inspect(water, "尚无读数", "没有属于这次绑定的新样本")
        self.slider(38)
        self.inspect(water, "v4", "有效", "HA 状态变更")
        self.inspect(
            "[data-lab=manifest]", hashlib.sha256(TRACE.read_bytes()).hexdigest(), "system-read-only"
        )
        self.inspect(
            "[data-sig=withdrawal]",
            "训练读取已拦截",
            "全部撤回后剩余事件",
            "旧连接读取已拦截",
            shot="withdrawal",
        )
        self.note("跳回早期不泄露任务与接管，确认采样链、断连时旧值失效、移位再授权和撤权探针")

    def controls(self, url):
        p = self.page
        p.locator("#sigGroup").select_option("steam")
        self.wait(14)
        self.click('[data-sig-index="20"]')
        self.wait(21)
        p.locator("#sigRange").press("ArrowRight")
        self.wait(22)
        expect(p.locator("#sigRange")).to_be_focused()
        p.keyboard.press("ArrowLeft")
        self.wait(21)
        p.reload()
        self.wait(21)
        self.click("[data-sig-mode=room]")
        self.wait(21, "room")
        p.locator("#sigGroup").select_option("33")
        self.wait(34, "room")
        self.click("[data-sig=play]")
        self.wait(35, "room")
        self.click("[data-sig=play]")
        self.wait(35, "room")
        expect(p.locator("[data-sig=play]")).to_have_text("播放")
        self.slider(56, "room")
        self.click("[data-sig=play]")
        self.wait(57, "room")
        expect(p.locator("[data-sig=play]")).to_have_text("重播")
        self.click("[data-sig=play]")
        self.wait(1, "room")
        self.inspect("[data-sig-fact=light]", "订阅基线")
        expect(p.locator("[data-sig=play]")).to_have_text("播放")
        p.goto(url + "/#lab/signals/58/future")
        self.wait(1)
        self.note("片段、点列、键盘连续移动、刷新、暂停、重播、开证据自动暂停与非法位置回退")

    def race(self):
        p = self.page

        def hold(path, trigger, then):
            late = []
            pattern = "**/api/lab/signals/" + path
            p.route(pattern, lambda r: late.append(r), times=1)
            with p.expect_request(pattern):
                self.click(trigger)
            then()
            assert len(late) == 1
            with p.expect_response(pattern):
                late[0].continue_()
            p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

        self.slider(48)
        hold("bench/48", '[data-sig-step="1"]', lambda: self.slider(47))
        self.wait(47)
        assert p.locator(".sigCounts b").all_text_contents() == ["0", "0", "未运行"]
        hold(
            "withdrawal/0",
            "[data-sig=withdrawal]",
            lambda: self.inspect("[data-global=boundary]", "仅限隔离演示"),
        )
        expect(p.locator("#sheet")).to_be_hidden()

        def switch():
            self.click("[data-exhibit=cyd]")
            expect(p.locator("#cydPick")).to_be_visible()

        hold("room/46", "[data-sig-mode=room]", switch)
        expect(p.locator("#cydPick")).to_be_visible()
        assert "/cyd" in p.url
        self.click("[data-exhibit=signals]")
        self.wait(7)
        self.note("任务响应、撤权复验与跨页请求延迟返回时，不能覆盖当前画面或重开说明")

    def narrow(self):
        p = self.page
        self.slider(21)
        widths = (1200, 1100, 960, 946, 945, 785, 700, 690, 620, 556, 555, 495, 422, 390, 370, 350, 320)
        for w in widths:
            p.set_viewport_size({"width": w, "height": 800})
            ok = p.evaluate("""() => document.documentElement.scrollWidth<=innerWidth
            && [...document.querySelectorAll('.sigColumn, .labTabs button, .sigLabels button')]
                  .every(e=> e.scrollWidth<=e.clientWidth+1)
            && new Set([...document.querySelectorAll('.sigColumn i:first-of-type')].map(e=>e.getBoundingClientRect().top)).size===1""")
            assert ok, w
            if w in (960, 620, 390, 320):
                self.shot(f"signals-{w}")
        self.click('[data-sig-index="15"]')
        self.wait(16)
        self.click('[data-sig-step="-1"]')
        self.wait(15)
        self.inspect("[data-sig-fact=water]", "无水", "有效")
        self.click("[data-sig-mode=room]")
        self.wait(15, "room")
        self.slider(35, "room")
        self.shot("room-missing-320")
        self.click("[data-exhibit=bed]")
        expect(p.locator("[data-exhibit=bed]")).to_have_attribute("aria-pressed", "true")
        self.note(f"最窄 320 像素可播放、换页和核证。{len(widths)} 种宽度逐行对齐，无横向溢出")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/signals-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = SignalCheck(browser, args.out)
        writes = []
        trial.page.on(
            "request",
            lambda r: writes.append(r.url) if r.method != "GET" and r.url != url + "/api/new" else None,
        )
        try:
            trial.playback(url)
            trial.proof()
            trial.controls(url)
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
