"""Exercise a standalone file in a disposable offline Chrome context."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

RUNS = Path(__file__).resolve().parents[1] / "runs"
TEMP = RUNS / "browser"
TEMP.mkdir(exist_ok=True, parents=True)
os.environ.update(TEMP=str(TEMP), TMP=str(TEMP), TMPDIR=str(TEMP))
DATA = json.loads((RUNS / "diagnostics" / "scenes.json").read_text("utf8"))
extras = RUNS / "diagnostics" / "actions.json"
if extras.exists():
    DATA["scenes"].extend(json.loads(extras.read_text("utf8")))
URL = (RUNS / "replay.html").as_uri()


def check(page, width, height, errors):
    page.set_viewport_size({"width": width, "height": height})
    page.goto(URL)
    page.wait_for_selector("html[data-ready=true]", timeout=5000)
    if width in (1280, 390):
        page.screenshot(path=RUNS / f"replay-{width}.png", full_page=True)
    assert page.locator("#scenes button").count() == len(DATA["scenes"])
    assert len(DATA["scenes"]) in (6, 9, 12)
    for i, s in enumerate(DATA["scenes"]):
        page.locator("#scenes button").nth(i).click()
        assert not errors, (s["key"], errors)
        assert page.locator("#latest tr").count() == len(s["channels"])
        assert page.locator("#plot path.truth").count() == 3
        assert page.locator("#people li").count() == len(s["person"])
        assert int(page.locator("#seek").input_value()) == s["initial"]
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.evaluate(
            "[...document.querySelectorAll('button')].every(b=>b.getBoundingClientRect().height>=44)"
        )
        text = page.locator("main").inner_text()
        assert not any(x in text for x in ("NaN", "undefined", "null"))
        if s["key"] == "unplug":
            row = page.locator("#latest tr").first
            assert row.locator("td.real").inner_text() == "0 W"
            assert row.locator("td.value").inner_text() == "32 W"
            assert row.locator("small.age").inner_text() == "69 分钟前"
            assert " 至 " in page.locator("#plot .bound").last.text_content()
        if s["key"] == "pause":
            assert "全为 0 W" in page.locator("#plot").text_content()
        if s["key"] == "handoff":
            assert page.locator("#command").inner_text() == "成员 2 调至 26°C"
            assert page.locator("#latest tr").first.locator("td.value").inner_text() == "25°C"
            page.locator("#next").click()
            assert page.locator("#latest tr").first.locator("td.value").inner_text() == "26°C"
            page.locator("#reset").click()
        if s["key"] == "missed_stop":
            assert page.locator("#latest tr").first.locator("td.value").inner_text() == "27°C"
            assert page.locator("#latest tr").nth(1).locator("td.value").inner_text() == "关闭"
        if width in (1280, 390) and s["key"] in ("unplug", "pause", "handoff", "missed_stop"):
            page.screenshot(path=RUNS / f"{s['key']}-{width}.png", full_page=True)
        page.locator("#only").click()
        assert not page.locator("#people").is_visible()
        assert page.locator("#command").text_content() == ""
        assert not page.locator("#plot path.truth").count()
        assert not page.locator("#latest td.real").count()
        assert "成员" not in page.locator("main").inner_text()
        for a, t in [("Home", s["first"]), ("ArrowRight", s["first"] + 1), ("End", s["last"])]:
            page.locator("#seek").press(a)
            assert int(page.locator("#seek").input_value()) == t
            n = sum(
                s["first"] * 60 <= p[0] < (t + 1) * 60 for c in s["channels"][:3] for p in c["packets"]
            )
            assert n == page.locator("#plot circle").count()
            count = sum(
                s["first"] * 60 <= p[0] < (t + 1) * 60 for c in s["channels"] for p in c["packets"]
            )
            assert page.locator("#log tr").count() == max(1, count)
        page.locator("#reset").click()
        page.locator("#next").click()
        page.locator("#prev").click()
        assert int(page.locator("#seek").input_value()) == s["initial"]
        if s["key"] == "absent":
            assert "未安装" in page.locator("#latest tr").nth(2).inner_text()
        if s["key"] == "baton":
            page.reload()
            page.wait_for_selector("html[data-ready=true]")
            assert not page.locator("#people").is_visible()
            assert int(page.locator("#seek").input_value()) == s["initial"]
        page.locator("#both").click()
        page.locator("summary").click()
        assert page.locator("#log").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.locator("#plot").click(position={"x": 1, "y": 36})
        assert int(page.locator("#seek").input_value()) == s["first"]
    page.goto(URL + "#unknown/7777/invalid")
    page.wait_for_function(
        "location.hash.includes('unknown') && document.querySelector('#case').textContent.includes('01')"
    )
    assert int(page.locator("#seek").input_value()) == DATA["scenes"][0]["initial"]
    print("offline", width, height, "verified", flush=True)


with sync_playwright() as engine:
    browser = engine.chromium.launch(
        channel="chrome", headless=True, args=["--disable-background-networking"]
    )
    context = browser.new_context(offline=True, reduced_motion="reduce")
    for w, h in ((1280, 940), (390, 844), (320, 700), (768, 920), (844, 390)):
        errors = []
        page = context.new_page()
        page.on("pageerror", lambda e, log=errors: log.append(str(e)))
        page.on(
            "request", lambda q, log=errors: log.append(q.url) if not q.url.startswith("file:") else None
        )
        check(page, w, h, errors)
        page.close()
        assert not errors, errors
    browser.close()
