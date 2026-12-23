"""Run a real-minute confirmation with a second client submitting duplicate starts."""

import argparse
import os
import shutil
import tempfile
import time
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


def stress(check, url):
    page = check.page
    page.set_viewport_size({"width": 390, "height": 860})
    page.goto(url)
    check.click('[data-permission="confirm"]')
    expect(page.locator('[data-permission="confirm"]')).to_have_attribute("aria-pressed", "true")
    headers = {"X-Omni-Session": page.evaluate("localStorage.getItem('omnispace:lab:v1')")}
    check.cmd("start")
    expect(page.locator('[aria-label="暂停时钟"]')).to_be_visible()
    first = check.state()
    assert first["task"]["phase"] == "confirm" and first["speed"] == 1
    assert first["task"]["deadline"] - first["now"] == 60
    meta = check.log["clock"] = {"seconds": 60, "marks": []}
    revision = first["revision"]
    origin = time.monotonic()
    for i in range(1, 126):
        wait = max(0, (origin + i / 2 - time.monotonic()) * 1000)
        page.wait_for_timeout(wait)
        response = page.request.post(
            f"{url}/api/action",
            headers=headers,
            data={
                "screen": "bedroom",
                "revision": revision,
                "action": "start",
                "payload": {"autoplay": True},
            },
        )
        assert response.status == 200
        last = response.json()
        revision = last["revision"]
        assert last["task"]["command"] is None
        if i % 10 == 0 or i in (1, 119, 121, 125):
            meta["marks"].append(
                dict(
                    requests=i,
                    real=round(time.monotonic() - origin, 3),
                    elapsed=last["now"] - first["now"],
                    phase=last["task"]["phase"],
                )
            )
    assert last["now"] - first["now"] == 60
    assert last["task"]["phase"] == "expired"
    expect(page.locator("#control h2")).to_have_text("已过期")
    rejected = page.request.post(
        f"{url}/api/action",
        headers=headers,
        data={
            "screen": "bedroom",
            "revision": revision,
            "action": "confirm",
            "payload": {"task": first["task"]["id"], "member": "U"},
        },
    )
    meta["late_approval"] = rejected.status
    meta["commands"] = check.state("record")["state"]["bedroom"]["lock"]["sent"]
    print(meta, flush=True)
    assert rejected.status == 400 and not meta["commands"]
    check.shot("late-confirm")
    check.note("真实经过 62.5 秒，另一客户端重复触发 125 次，按时过期，迟到确认被拒，无发令")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/clock-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        check = Check(browser, args.out)
        try:
            stress(check, url)
            assert not check.log["errors"], check.log["errors"]
        finally:
            check.finish()
            browser.close()


if __name__ == "__main__":
    main()
