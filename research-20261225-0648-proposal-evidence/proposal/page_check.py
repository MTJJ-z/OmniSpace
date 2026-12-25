"""Offline, headless check of file links, keyboard interaction and narrow screens."""

import os

from playwright.sync_api import expect, sync_playwright

from . import ROOT, RUNS


def check():
    out = RUNS / "browser"
    out.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(out)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel="chrome", headless=True, args=["--disable-background-networking"]
        )
        for width, height in [(1240, 940), (390, 845), (320, 780)]:
            page = browser.new_page(viewport=dict(width=width, height=height), offline=True)
            errors = []
            page.on("pageerror", lambda err, target=errors: target.append(str(err)))
            page.goto((ROOT / "replay.html").as_uri())
            expect(page.locator("#state")).to_have_text("可以询问", timeout=2500)
            expect(page.locator("#outcome")).to_contain_text("命中 6 次")
            page.screenshot(path=out / f"{width}.png", full_page=True)
            page.locator("#day").press("ArrowRight")
            expect(page.locator("#state")).to_have_text("事后复核")
            page.reload()
            expect(page.locator("#state")).to_have_text("事后复核")
            for i, day, hit in [(1, 5, 1), (2, 18, None), (3, 105, 0), (0, 5, 6)]:
                page.locator("#homes button").nth(i).click()
                expect(page.locator("#day")).to_have_value(str(day))
                expect(page.locator("#rows [aria-current]")).to_have_count(1)
                if hit is not None:
                    expect(page.locator("#outcome")).to_contain_text(f"命中 {hit} 次")
                else:
                    expect(page.locator("#state")).to_have_text("继续观察")
                page.locator("#next").click()
                page.locator("#prev").click()
                expect(page.locator("#day")).to_have_value(str(day))
                if page.evaluate("document.documentElement.scrollWidth>innerWidth"):
                    raise AssertionError(f"horizontal overflow {width}")
            if errors:
                raise AssertionError(errors)
            print(browser.version, width, "OK")
            page.close()
        browser.close()


if __name__ == "__main__":
    check()
