"""Check field masking, historical cutoffs and independent heater vetoes in Chromium."""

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

TRACE = Path(__file__).resolve().parents[1] / "data/types.json"
TAPE = json.loads(TRACE.read_bytes())
VERSIONS = {"full": 17, "class": 4, "unit": 9, "period": 17, "domain": 2}
LABEL = {"auto": "自动识别", "manual": "须人工指定", "reject": "排除"}
VERDICT = {
    "sent": "放行一次",
    "binding_changed": "绑定改变",
    "signal_type_changed": "类别不符",
    "duplicate": "已处理",
}
CLASS = {"door": "门磁", "motion": "运动", "moisture": "潮湿", "occupancy": "占用"}


class TypesCheck(Check):
    def ready(self, case, suffix=None):
        p = self.page
        expect(p.locator(".tyPanel")).to_have_attribute("aria-busy", "false")
        expect(p.locator(f'.tyTools [data-types="{case}"]')).to_have_attribute("aria-pressed", "true")
        if suffix:
            assert p.url.endswith(f"/types/{case}/{suffix}"), p.url
        assert "undefined" not in p.locator(".tyPanel").inner_text()

    def request(self, selector, view, step=0):
        p = self.page
        with p.expect_response(f"**/api/lab/types/{view}/{step}") as res:
            self.click(selector)
        assert res.value.status == 200
        self.ready(view, str(step + 1) if view == "stream" else None)
        doc = res.value.json()
        assert doc["sha256"] == hashlib.sha256(TRACE.read_bytes()).hexdigest()
        assert doc["role"] == ("test_owner" if view == "checks" else "system-read-only")
        names = {"fields": "inventory", "checks": "checks", "stream": "stream"}
        assert set(names.values()).intersection(doc) == {names[view]}
        return doc[names[view]]

    def entry(self, url):
        p = self.page
        p.goto(url + "#lab")
        items = self.request("[data-exhibit=types]", "fields")
        assert len(items) == 25
        self.ready("fields", "full/5")
        expect(p.locator(".tyHint")).to_contain_text("没有读数")
        self.shot("fields")
        self.click("[data-lab=manifest]")
        expect(p.locator("#sheet")).to_contain_text("sha256")
        p.keyboard.press("Escape")
        for index, text in [(4, "设定温度"), (14, "电池"), (25, "事件时间"), (5, "没有读数")]:
            self.click(f'[data-type-id="{index}"]')
            self.ready("fields", f"full/{index}")
            expect(p.locator(".tyHint")).to_contain_text(text)
            expect(p.locator("select[name=tyChannel]")).to_have_value(str(index))
        self.click('[data-type-channel="-1"]')
        expect(p.locator(".tyItem code")).to_have_text("climate.omni_bed_unit · temperature")
        self.click("[data-type-raw]")
        expect(p.locator("#sheet")).to_contain_text("climate.omni_bed_unit")
        expect(p.locator("#sheet")).not_to_contain_text("sensor.omni_bed_meter")
        p.keyboard.press("Escape")
        self.shot("setpoint")
        self.note("空调设定、当前值、温度计与电池不混淆。只显示当前通道的核对记录")
        for mask, count in VERSIONS.items():
            self.click(f'[data-type-mask="{mask}"]')
            expect(p.locator(".tyRate b")).to_have_text(f"{count} / 25")
            expect(p.locator(".tyRate span")).to_contain_text(
                f"其中 {count - int(mask in ('full', 'class', 'period'))} 个有值"
            )
            for j, (raw, item) in enumerate(zip(TAPE["inventory"], items, strict=True), 1):
                assert all(item[k] == v for k, v in raw.items())
                result = item["views"][mask]
                p.locator("select[name=tyChannel]").select_option(str(j))
                self.ready("fields", f"{mask}/{j}")
                assert (
                    p.locator(".tyItem code").text_content() == raw["entity"] + " · " + raw["attribute"]
                )
                fields = ("device_class", "state_class", "unit")
                shown = [
                    "已移除" if mask in (tag, "domain") else raw[key] or "未声明"
                    for key, tag in zip(fields, ("class", "period", "unit"), strict=True)
                ]
                shown.append("有回报" if raw["present"] else "缺测")
                assert p.locator(".tyItem dd").all_text_contents() == shown
                expect(p.locator(".tyHint h3")).to_contain_text(LABEL[result["resolution"]])
                if result["unit"]:
                    expect(p.locator(".tyHint h3")).to_contain_text("/ " + result["unit"])
                if j == 1:
                    expect(p.locator('[data-type-channel="-1"]')).to_be_disabled()
            expect(p.locator('[data-type-channel="1"]')).to_be_disabled()
        self.shot("masked")
        self.note("5 组遮挡逐一比对 25 个通道。复核命中数、可见字段、量纲、缺失情况与首尾导航")

    def timeline(self):
        p = self.page
        for n, value in enumerate(
            ("无人 · 有效", "未知 · 有缺口", "未知 · 缺测", "未知 · 缺测", "有人 · 有效")
        ):
            rows = self.request(
                '[data-advance="1"]' if n else ".tyTools [data-types=stream]", "stream", n
            )
            assert rows == TAPE["stream"][: n + 1]
            expect(p.locator(".tyHint h3")).to_have_text(value)
            expect(p.locator(".tyLog li")).to_have_count(n + 1)
            last = rows[-1]
            expect(p.locator(".tyItem dd")).to_have_text(
                [
                    "已停止" if last["closed"] else "读取中",
                    f"v{last['version']}",
                    f"{last['count']} 条",
                    f"{len(last['gaps'])} 次",
                ]
            )
            if n in (1, 4):
                self.shot(f"cut-{n + 1}")
            if n:
                target = -1 if n == 4 else 1
                expect(p.locator(f'[data-advance="{target}"]')).to_be_focused()
        rows = self.request('[data-cutoff="1"]', "stream", 1)
        assert rows == TAPE["stream"][:2]
        self.click("[data-type-raw]")
        expect(p.locator("#sheet")).to_contain_text("edit")
        expect(p.locator("#sheet")).not_to_contain_text("refresh")
        p.keyboard.press("Escape")
        self.note("只读订阅逐步回放，退回第 2 步没有后续结果。重新绑定后等待一次新采样")

    def review(self):
        p = self.page
        checks = self.request(".tyItem [data-types=checks]", "checks")
        assert checks == TAPE["checks"]
        expect(p.locator(".tyStats b")).to_have_text(["12 组", "3 条", "0 条"])
        for i, r in enumerate(checks, 1):
            self.click(f'[data-trial-id="{i}"]')
            self.ready("checks", str(i))
            assert r["task"] in p.locator(".tyCase h2").text_content()
            assert r["state"] == "off"
            assert p.locator(".tyCase dd").all_text_contents() == [
                CLASS[r["native"]],
                CLASS.get(r["override"], "未覆盖"),
                CLASS[r["seen"]],
                f"v{r['version']} → v{r['live']}",
                "跳过" if r["probe"] else "逐次确认",
                VERDICT[r["again"]],
            ]
            expect(p.locator(".tyHint h3")).to_have_text(
                f"{VERDICT[r['first']]} · 收到 {len(r['commands'])} 条"
            )
            if i in (9, 12, 15):
                self.shot(f"review-{i}")
        self.note("15 组逐一和隔离仪器记录核对。来源覆盖、版本变动和 3 组正对照的结果及再次复核一致")

    def race(self, url):
        p = self.page

        def defer(route, selector, newer):
            pattern = "**/api/lab/types/" + route
            pending = []
            p.route(pattern, lambda r: pending.append(r), times=1)
            with p.expect_request(pattern):
                self.click(selector)
            expect(p.locator(".tyPanel")).to_have_attribute("aria-busy", "true")
            newer()
            with p.expect_response(pattern):
                pending[0].continue_()
            p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

        self.request(".tyTools [data-types=stream]", "stream")
        defer("stream/1", '[data-advance="1"]', lambda: self.request('[data-advance="1"]', "stream", 2))
        self.ready("stream", "3")
        defer("stream/3", '[data-advance="1"]', lambda: self.request('[data-cutoff="0"]', "stream"))
        self.ready("stream", "1")
        expect(p.locator(".tyLog li")).to_have_count(1)
        defer(
            "checks/0",
            ".tyTools [data-types=checks]",
            lambda: self.request(".tyTools [data-types=fields]", "fields"),
        )
        self.ready("fields", "full/5")

        def leave():
            self.click("[data-exhibit=bed]")
            expect(p.locator(".coreTrial")).to_be_visible()

        defer("stream/0", ".tyTools [data-types=stream]", leave)
        expect(p.locator(".tyGrid")).to_have_count(0)
        assert p.url.endswith("/bed") or "/bed/" in p.url
        p.goto(url + "#lab/types/fields/constructor/0")
        self.ready("fields", "full/5")
        p.goto(url + "#lab/types/checks/99")
        self.ready("checks", "15")
        p.goto(url + "#lab/types/stream/9")
        self.ready("stream", "1")
        self.note("故意延迟 4 次请求。连按、回退、换组、离开都保持最新选择，越界链接恢复到安全位置")

    def narrow(self, url):
        p = self.page
        widths = (
            1440,
            1100,
            1061,
            960,
            921,
            920,
            901,
            900,
            785,
            741,
            740,
            620,
            501,
            500,
            491,
            490,
            390,
            350,
            320,
        )
        for case, suffix in [("fields", "period/13"), ("stream", "5"), ("checks", "12")]:
            p.goto(f"{url}#lab/types/{case}/{suffix}")
            # Navigation between two steps of the same view must also finish.
            if case == "stream":
                expect(p.locator(".tyLog li")).to_have_count(5)
            self.ready(case, suffix)
            for width in widths:
                p.set_viewport_size({"width": width, "height": 785})
                overflow = p.evaluate("""()=>[...document.querySelectorAll('html,.tyPanel button,.tyPanel dd,.tyPanel code,.tyTools button,.labTabs button')]
                    .filter(e=>e.scrollWidth>e.clientWidth+1)
                    .map(e=>[e.tagName,e.className,e.scrollWidth,e.clientWidth])""")
                assert not overflow, (case, width, overflow)
                if width in (901, 390, 320):
                    self.shot(f"{case}-{width}")
        self.click('[data-trial-id="14"]')
        expect(p.locator(".tyCase")).to_be_focused()
        expect(p.locator(".tyCase h2")).to_be_in_viewport()
        self.shot("focus", viewport=True)
        self.click("[data-ty-jump]")
        current = p.locator('[data-trial-id="14"]')
        expect(current).to_be_focused()
        expect(current).to_be_in_viewport()
        self.shot("return", viewport=True)
        p.reload()
        self.ready("checks", "14")
        self.click(".tyCase a")
        expect(p.locator(".ordPanel")).to_be_visible()
        self.note(
            f"三个视图分别验证 {len(widths)} 个屏宽。320 像素可定位结果、回到选中试验、刷新直达并跳转盲测"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/types-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "test.db") as url,
    ):
        exe = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=exe, args=["--disable-webgl"])
        trial = TypesCheck(browser, args.out)
        writes = []
        trial.page.on(
            "request",
            lambda r: writes.append(r.url) if r.method != "GET" and r.url != url + "/api/new" else None,
        )
        try:
            trial.entry(url)
            trial.timeline()
            trial.review()
            trial.race(url)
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
