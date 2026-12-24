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


def disputes(c):
    p = c.page
    title = p.locator("#control h2")

    def choose():
        c.click("[data-permission=confirm]")
        expect(p.locator("[data-permission=confirm]")).to_have_attribute("aria-pressed", "true")

    def begin():
        c.cmd("start")
        expect(title).to_have_text("等待确认")
        c.click('[aria-label="暂停时钟"]')
        expect(p.locator('[aria-label="播放时钟"]')).to_be_visible()
        c.click('[data-detail="change"]')
        c.cmd("disagree")
        expect(p.locator("#control")).to_contain_text("当前占用未知")
        assert c.state()["evidence"]["occupied"]["validity"] == "conflict"

    p.set_viewport_size({"width": 1280, "height": 880})
    c.cmd("next")
    choose()
    begin()
    c.shot("waiting")
    c.click("#control [data-fact=presence]")
    expect(p.locator("#sheet")).to_contain_text("同刻采样，读数相反")
    rows = p.locator(".presenceConflict tbody tr").evaluate_all(
        "els=>els.map(r=>[...r.cells].map(td=>td.textContent))"
    )
    assert len(rows) == 2 and [r[0] for r in rows] == ["有人", "无人"]
    assert rows[0][1] == rows[1][1] and rows[0][2] < rows[1][2]
    c.shot("conflict", viewport=True)
    p.keyboard.press("Escape")
    c.cmd("confirm")
    expect(title).to_have_text("已停止")
    expect(p.locator("#control")).to_contain_text("复查时占用读数冲突")
    assert c.state()["task"]["command"] is None
    c.shot("blocked")
    p.reload()
    expect(title).to_have_text("已停止")
    p.set_viewport_size({"width": 320, "height": 830})
    c.click("#control [data-fact=presence]")
    expect(p.locator("#sheet .presenceConflict tbody tr")).to_have_count(2)
    c.shot("conflict-320", viewport=True)
    p.keyboard.press("Escape")
    c.click('[data-detail="log"]')
    expect(p.locator("#sheet .events .presenceConflict")).to_be_visible()
    p.locator("#sheet .events .presenceConflict").scroll_into_view_if_needed()
    assert p.locator("#sheet .sheetContent").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    c.shot("record-320", viewport=True)
    p.keyboard.press("Escape")
    c.note("相同探头与采样时刻，两条相反占用读数。即使确认也不制热，刷新后可核对两条来源和任务快照")
    c.cmd("next")
    begin()
    c.click('[data-detail="change"]')
    c.shot("reread-320", viewport=True)
    c.cmd("leave")
    expect(p.locator("#control")).to_contain_text("主卧无人")
    assert c.state()["evidence"]["occupied"]["value"] is False
    c.cmd("confirm")
    expect(title).to_have_text("跟踪中")
    task = c.state()["task"]
    assert sum(e["kind"] == "sent" for e in task["events"]) == 1
    assert sum(e["kind"] == "ask" for e in task["events"]) == 1
    c.cmd("takeover")
    expect(title).to_have_text("手动接管")
    assert c.state()["task"]["command"] == task["command"]
    c.note("320 像素再测为无人后，原确认窗口内只询问一次且只发一条。手动接管不重开")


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
            disputes(c)
            assert not c.log["errors"], c.log["errors"]
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
