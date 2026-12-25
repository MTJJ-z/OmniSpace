"""Exercise the offline aggregate curves at desktop and phone widths."""

import csv
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
TMP = RUNS / "browser"
TMP.mkdir(exist_ok=True, parents=True)
os.environ.update(TEMP=str(TMP), TMP=str(TMP), TMPDIR=str(TMP))


def check(page, width):
    page.set_viewport_size({"width": width, "height": 940})
    page.goto((RUNS / "curves.html").as_uri())
    page.wait_for_selector("#hourly path.recharts-line-curve", timeout=6000)
    page.wait_for_selector("#weather .recharts-bar-rectangle", timeout=6000)
    assert page.locator("path.recharts-line-curve").count() == 3
    assert page.locator("#weather .recharts-bar-rectangle").count() == 9
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for view in ["hourly", "weather"]:
        chart = page.locator("#" + view)
        chart.screenshot(path=RUNS / f"{view}-{width}.png")
        chart.locator("summary").click()
    with (ROOT / "evidence/hourly.csv").open(encoding="utf8") as f:
        table = list(csv.DictReader(f))
    for mode in ("heat", "cool"):
        page.locator(f'button[data-key="{mode}"]').click()
        rows = [r for r in table if r["mode"] == mode]
        for field, setting in (("_active_pct", "active"), ("_pct", "days")):
            page.locator(f'button[data-key="{setting}"]').click()
            values = page.locator("#hourly tbody td").all_text_contents()
            assert len(values) == 24 * 3
            for ix, row in enumerate(rows):
                for j, key in enumerate(("reference_pct", "original" + field, "revised" + field)):
                    assert abs(float(values[ix * 3 + j].rstrip("%")) - float(row[key])) < 0.0051
    for key in ("cold5_pct", "2015-2024", "hot5_pct", "2021-2024"):
        before = page.locator("#weather tbody").inner_text()
        page.locator(f'button[data-key="{key}"]').click()
        assert before != page.locator("#weather tbody").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not any(s in page.locator("main").inner_text() for s in ("NaN", "undefined"))
    print(width, "OK")


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    context = browser.new_context(offline=True)
    for width in (1040, 390):
        errors = []
        page = context.new_page()
        page.on("pageerror", lambda e, log=errors: log.append(str(e)))
        check(page, width)
        assert not errors, errors
        page.close()
    browser.close()
