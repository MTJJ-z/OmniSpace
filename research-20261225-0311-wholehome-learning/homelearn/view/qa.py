"""Exercise the generated explorer using a local browser with no web server."""

import argparse
import csv
from pathlib import Path

from playwright.sync_api import sync_playwright

from homelearn.runtime import RUNS, read
from homelearn.view.pack import SITE

READY = "document.documentElement.dataset.ready"
TASKS = ("setpoint", "start", "mode", "duration", "reach")


def stable(page):
    page.wait_for_function(f"{READY} && {READY} !== 'loading'", timeout=15000)
    assert page.evaluate(READY) == "ready", page.locator("#notice").inner_text()
    assert page.locator("h1").count() == 1
    assert page.evaluate(
        "new Set([...document.querySelectorAll('[id]')].map(x=>x.id)).size===document.querySelectorAll('[id]').length"
    )
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), page.url
    assert not any(
        s in page.locator("body").inner_text() for s in ("NaN", "undefined", "[object Object]")
    ), page.url


def click(page, key, value):
    page.locator(f'button[data-set="{key}"][data-value="{value}"]').first.click()
    stable(page)


def select(page, key, value):
    page.locator(f'select[data-pick="{key}"]').first.select_option(value)
    stable(page)


def export(page, key):
    with page.expect_download() as event:
        click(page, "export", key)
    dl = event.value
    assert dl.suggested_filename.endswith(".csv")
    with Path(dl.path()).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def matrix(page, cohort):
    select(page, "cohort", cohort)
    result = read(RUNS / cohort / "studies" / "main" / "summary.json")
    for task in TASKS:
        click(page, "task", task)
        want = {m["model"]: m["loss"] for m in result["metrics"] if m["task"] == task}
        rows = export(page, "rank")
        assert {r["model"] for r in rows} == set(want)
        assert all(abs(float(row["loss"]) - want[row["model"]]) < 1e-6 for row in rows)
        displayed = page.locator(".barrow.focus strong").inner_text()
        assert abs(float(displayed) - want["tabpfn"]) <= 0.005001
        assert page.locator("#intervals .ci").count() == 2
        if task in ("setpoint", "start"):
            page.locator("#personal-history summary").click()
            personal = export(page, "population")
            assert {r["domain"] for r in personal} == {"matched", "shifted"}
            assert page.locator("#personal-history tbody tr").count() == 6
            page.locator("#joint summary").click()
            expected = read(RUNS / cohort / "exploratory" / "joint" / "summary.json")
            compare = export(page, "joint")
            assert len(compare) == len(expected["metrics"])
            assert [int(r["hits"]) for r in compare] == [r["hits"] for r in expected["metrics"]]
            assert page.locator("#joint tbody tr").count() == 8
            full = RUNS / cohort / "studies" / "breadth" / "contrasts.json"
            if full.exists():
                page.locator("#breadth summary").click()
                assert page.locator("#breadth tbody tr").count() == 3
                assert len(export(page, "breadth")) == len(read(full)["contrasts"])
        else:
            assert page.locator("#joint").count() == 0
        if task == "setpoint" and page.locator('button[data-set="curve"]').count():
            click(page, "curve", "matched")
            assert page.locator('[data-plot="curve"] .curve').count() == 3
            page.locator('details:has(button[data-value="curve"]) summary').first.click()
            rows = export(page, "curve")
            assert {int(r["n"]) for r in rows} >= {15, 100}
            assert len({int(r["homes"]) for r in rows}) == 1
            click(page, "curve", "curves")
    click(page, "task", "setpoint")


def playback(page, standalone, requests):
    click(page, "tab", "home")
    assert not page.locator(".truth-box").count()
    assert not any(".truth.js" in req for req in requests)
    for room in ("outside", "living", "kitchen", "study", "entry", "balcony", "bath", "home", "bedroom"):
        click(page, "room", room)
        fields = export(page, "sensors")
        assert fields and all(r["channel"].startswith(room + ".") for r in fields)
        assert len(fields) == page.locator(".inspector tbody tr").count()
    slider = page.locator("#day-range")
    slider.press("Home")
    stable(page)
    assert slider.input_value() == "1"
    slider.press("ArrowRight")
    stable(page)
    assert slider.input_value() == "2"
    slider.press("End")
    stable(page)
    assert slider.input_value() == slider.get_attribute("max")
    page.locator(".jump button").first.click()
    stable(page)
    date = slider.input_value()
    link = page.url
    page.reload()
    stable(page)
    assert page.url == link and slider.input_value() == date
    event = page.locator('select[data-pick="day"] option:not([value=""])').first
    tick = event.get_attribute("value")
    select(page, "day", tick)
    assert slider.input_value() == str(int(tick) + 1)
    assert page.locator('[data-plot="intraday"] path.alt').count() == 1
    click(page, "truth", "1")
    assert page.locator(".truth-box").count() == 1
    if not standalone:
        assert len([r for r in requests if r.endswith(".truth.js")]) == 1
    before = page.locator('select[data-pick="home"]').input_value()
    another = page.locator(
        f'select[data-pick="home"] option:not([value="{before}"])'
    ).first.get_attribute("value")
    select(page, "home", another)
    assert page.locator(".truth-box").count() == 0
    assert another in page.locator(".hero").inner_text()
    assert page.evaluate("secret===null && currentHome===state.cohort+'/'+state.home")
    select(page, "plan", "tabpfn")
    select(page, "plan", "statistics")
    click(page, "tab", "service")
    branch_source = read(
        RUNS / page.locator('select[data-pick="cohort"]').input_value() / "exploratory" / "branches.json"
    )
    for choice, data in branch_source["paths"].items():
        click(page, "reply", choice)
        assert page.locator("#reply-count").inner_text() == str(data["actions"])
        assert page.locator(".reply-strip span").count() == data["days"]
        rows = export(page, "reply")
        assert len(rows) == len(data["daily"]) and int(rows[0]["day"]) == branch_source["day"] + 1
    page.locator("#startup summary").click()
    trials = export(page, "startup")
    assert len(trials) == 6 and {int(t["support"]) for t in trials} == {15, 30, 60}
    assert page.locator("#startup tbody tr").count() == len(trials)
    for detail in ("shift", "alerts"):
        page.locator(f"#{detail} summary").click()
        assert len(export(page, detail)) == page.locator(f"#{detail} tbody tr").count() == 4
    assert page.locator("#policy-table tbody").first.locator("tr").count() == 7
    select(page, "plan", "tabpfn")
    click(page, "panel", "common")
    assert page.locator("#policy-table details").count() == 2
    page.locator("#policy-table details summary").first.click()
    assert page.locator("#policy-table details tbody tr").first.is_visible()
    select(page, "plan", "statistics")
    for panel in ("all", "common"):
        click(page, "panel", panel)
        page.locator("#policy-table details summary").first.click()
        rows = export(page, "plans")
        assert len(rows) == 7 and all(0 <= float(r["coverage"]) <= 1 for r in rows)
    click(page, "tab", "method")
    assert len(export(page, "fields")) == 244
    search = page.locator("#field-search")
    search.fill("浴霸")
    subset = export(page, "fields")
    assert len(subset) > 0 and all(x["channel"].startswith("bath.heater.") for x in subset)
    search.fill("nonexistent.room")
    assert page.locator("#field-size").inner_text() == "0 项"
    assert page.locator('[data-value="fields"]').is_disabled()
    search.fill("home.pv")
    assert int(export(page, "fields")[0]["homes"]) < 256
    page.locator("details summary").first.click()
    stable(page)
    click(page, "reset", "yes")
    assert page.evaluate('state.task==="setpoint" && state.tab==="compare" && !state.truth')
    if standalone:
        assert not any(".js" in u for u in requests)


def sizes(page):
    folder = RUNS / "screens"
    folder.mkdir(exist_ok=True)
    for width, height, suffix in [
        (1440, 1000, ""),
        (390, 844, "-mobile"),
        (844, 390, None),
        (350, 740, None),
    ]:
        page.set_viewport_size({"width": width, "height": height})
        for tab in ("compare", "home", "service", "method"):
            click(page, "tab", tab)
            if suffix is not None:
                page.screenshot(path=folder / (tab + suffix + ".png"))
            if tab in ("compare", "home"):
                assert page.locator("svg.plot").count() >= 1
                assert page.evaluate(
                    "[...document.querySelectorAll('svg.plot')].every(el=>!el.innerHTML.includes('NaN'))"
                )


def missing(page):
    # Simulate a missing file without altering any generated data on disk.
    page.goto((SITE / "index.html").as_uri() + "#cohort=year&tab=compare&day=not-a-number&room=bogus")
    page.reload()
    stable(page)
    page.evaluate("""() => {
      const old=document.head.append.bind(document.head);
      document.head.append=(node)=>{
        document.head.append=old;
        node.onerror();
      };
    }""")
    page.locator('nav button[data-value="home"]').click()
    page.wait_for_function(f"{READY}==='error'")
    assert page.locator("#notice .warning").count() == 1
    click(page, "retry", "yes")
    assert page.locator(".floor").count() == 1


def check(browser, path, standalone):
    page = browser.new_page(
        viewport={"width": 1440, "height": 1000}, locale="zh-CN", accept_downloads=True
    )
    page.set_default_timeout(6000)
    requests = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: requests.append(req.url))
    page.goto(path.as_uri())
    stable(page)
    for cohort in ("year", "blind"):
        matrix(page, cohort)
    playback(page, standalone, requests)
    if not standalone:
        sizes(page)
        missing(page)
    assert not errors, errors
    assert not any(u.startswith(("http:", "https:")) for u in requests)
    print(path.name, "OK", len(requests), "local requests, no external requests", flush=True)
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", default="chrome")
    args = parser.parse_args()
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel=args.browser, headless=True, args=["--disable-gpu"])
        print("Browser", browser.version, flush=True)
        check(browser, SITE / "index.html", False)
        check(browser, SITE / "portable.html", True)
        browser.close()
