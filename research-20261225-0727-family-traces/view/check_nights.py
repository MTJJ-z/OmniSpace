"""Check tablet, desktop and narrow offline views with an installed Chrome."""

import csv
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
TEMP = RUNS / "browser"
TEMP.mkdir(exist_ok=True, parents=True)
os.environ.update(TEMP=str(TEMP), TMP=str(TEMP), TMPDIR=str(TEMP))
URL = (RUNS / "five-nights.html").as_uri()
with (ROOT / "evidence/temperature_examples.csv").open(encoding="utf8") as stream:
    rows = [x for x in csv.DictReader(stream) if x["rule"] == "indoor_outdoor"]


def check(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    page.goto(URL)
    page.wait_for_selector("html[data-ready=true]", timeout=5000)
    assert page.locator("#trace tbody tr").count() == 5
    assert page.locator("#trace .owner:visible").count() == 0
    assert "成员" not in page.locator("#trace").inner_text()
    page.locator("#reveal").focus()
    page.keyboard.press("Enter")
    for i in range(2):
        choice = page.locator("#homes button").nth(i)
        choice.click()
        home = choice.inner_text()
        sample = [r for r in rows if r["home"] == home]
        assert len(sample) == 5
        assert page.locator("#trace tbody .owner").all_inner_texts() == [
            "成员 " + r["person"] for r in sample
        ]
        assert page.locator("#trace tbody td:nth-child(3)").all_inner_texts() == [
            r["clock"] for r in sample
        ]
        visible = page.locator("aside").inner_text()
        assert f"{float(sample[0]['true_outdoor_range']):.2f}°C" in visible
        if width in (1280, 390):
            page.screenshot(path=RUNS / f"nights-{home}-{width}.png", full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#only").click()
    assert page.locator("#trace .owner:visible").count() == 0
    assert "成员" not in page.locator("#trace").inner_text()
    page.locator("details summary").last.click()
    for i, days in enumerate((3, 5, 7)):
        page.locator("#span button").nth(i).click()
        assert f"连续 {days} 晚" in page.locator("#scope").inner_text()
        assert page.locator("#intervals tbody tr").count() == 3
        assert page.locator(".rail").count() == 4
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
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
        check(page, w, h)
        page.close()
        assert not errors, errors
    browser.close()
