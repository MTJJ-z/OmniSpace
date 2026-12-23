"""Stale thermometer evidence must not be promoted by a later virtual AC echo."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, Check, serving
from playwright.sync_api import expect, sync_playwright


def receipts(c):
    p = c.page
    title = p.locator("#control h2")
    proof = p.locator('[data-proof="3"]')
    gateway = p.locator('[data-proof="1"]')
    device = p.locator('[data-proof="2"]')
    p.set_viewport_size({"width": 390, "height": 844})
    c.cmd("start")
    expect(title).to_have_text("保持现状")
    for item in (gateway, device, proof):
        expect(item).to_contain_text("未请求")
    c.cmd("next")
    c.click('[data-permission="auto"]')
    expect(p.locator('[data-permission="auto"]')).to_have_attribute("aria-pressed", "true")
    with p.expect_response("**/api/action"):
        p.locator('#control [name="response"]').select_option("manual")
    c.cmd("start")
    expect(title).to_have_text("跟踪中")
    assert c.state()["speed"] == 0
    for action, label in (("level", "仅输出电平"), ("ir", "红外已发射")):
        c.click('[data-detail="change"]')
        c.cmd(action)
        expect(gateway).to_contain_text(label)
        expect(device).to_contain_text("设备响应未知")
    c.click('[data-detail="change"]')
    c.click("#meterForm .primary")
    expect(proof).to_contain_text("26 ℃ · 已达标")
    expect(p.locator("#control")).to_contain_text("空调是否响应仍未知")
    c.shot("ambient-only")
    for _ in range(2):
        with p.expect_response("**/api/action"):
            c.click('[data-seconds="60"]')
    expect(proof).to_contain_text("已达标")
    c.click('[data-detail="change"]')
    c.cmd("report")
    expect(device).to_contain_text("制热 26 ℃")
    expect(proof).to_contain_text("读数过期 · 未知")
    expect(title).to_have_text("跟踪中")
    expect(p.locator("#control")).to_contain_text("室温结果未知")
    c.click('[data-proof="3"]')
    expect(p.locator("#sheet")).to_contain_text("上次独立测量")
    expect(p.locator("#sheet")).to_contain_text("26 ℃")
    expect(p.locator("#sheet summary")).to_have_text("历史测量记录")
    c.shot("last-measurement")
    c.click("#sheet summary")
    expect(p.locator("#sheet pre")).to_contain_text("ha/master-temp")
    p.keyboard.press("Escape")
    for _ in range(3):
        with p.expect_response("**/api/action"):
            c.click('[data-seconds="300"]')
    expect(title).to_have_text("跟踪到期")
    expect(p.locator("#control")).to_contain_text("室温结果未知")
    expect(p.locator("#control")).to_contain_text("已记录 1 次")
    expect(proof).not_to_contain_text("已达标")
    p.reload()
    expect(proof).to_contain_text("读数过期 · 未知")
    for width in (320, 360, 390, 768, 1440):
        p.set_viewport_size({"width": width, "height": 844})
        c.shot(f"expired-{width}")
    record = c.state("record")["state"]["bedroom"]
    t = record["task"]
    assert record["lock"]["sent"] == ["S002"] and t["ambient"]["reached"]
    assert t["environment"]["status"] == "unknown" and t["environment"]["reason"] == "stale"
    assert t["device"]["matched"] and not t["notice"]["delivered"]
    assert sum(e["kind"] == "notice" for e in t["events"]) == 1
    c.log["end"] = {
        "phase": t["phase"],
        "measurement": t["ambient"]["value"],
        "environment": t["environment"],
        "notice": t["notice"],
    }
    c.note("未发令与无回报分开，红外回报不能证明设备响应，室温达标不能证明空调执行")
    c.note("120 秒到界时读数有效，随后失效，详情保留历史值。跟踪到期只留一条本地记录")
    c.cmd("next")
    c.cmd("start")
    c.click('[data-detail="change"]')
    c.cmd("report")
    c.click('[data-detail="change"]')
    c.click("#meterForm .primary")
    expect(title).to_have_text("已达标")
    expect(proof).to_contain_text("26 ℃ · 已达标")
    assert c.state()["task"]["environment"]["status"] == "reached"
    c.note("下一次任务用新的设备和独立温度回报确认达标")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/proof-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = Check(b, args.out)
        try:
            c.page.goto(url)
            receipts(c)
            assert not c.log["errors"], c.log["errors"]
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
