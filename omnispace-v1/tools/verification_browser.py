"""Review saved predictions in the same UI that produced them, with no external requests."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path

from browser import ROOT, serving
from playwright.sync_api import expect, sync_playwright
from replay_browser import ReplayCheck


def assert_fit(c, name):
    state = c.page.locator(".sheetContent").evaluate("""el=>({
        width:el.clientWidth, scroll:el.scrollWidth,
        rows: [...el.querySelectorAll('th,td')].filter(x=>x.scrollWidth>x.clientWidth+1).length
    })""")
    assert state["width"] + 1 >= state["scroll"] and not state["rows"], state
    c.log.setdefault("sheets", []).append({"name": name, **state})
    c.page.locator("#sheet").screenshot(path=c.out / (name + ".png"))


def status(c, name, expected):
    expect(c.page.locator(f'[data-verify="{name}"]')).to_have_attribute("data-status", expected)


def step(c, off):
    c.act(f'#sheet [data-step="{off}"]')
    expect(c.page.locator(".verification")).to_have_attribute("data-view", str(c.now()["revision"]))


def check_initial(c, url):
    p = c.page
    p.goto(url + "/#replay")
    c.ready(fallback=True)
    c.act('[data-detail="saveCut"]')
    saved = c.now()["saved"]
    c.detail("bookmarks")
    status(c, "typical", "verified")
    status(c, "on10s", "pending")
    status(c, "self30m", "pending")
    assert_fit(c, "pending")
    step(c, 10)
    status(c, "on10s", "verified")
    status(c, "bath5m", "pending")
    step(c, 300)
    status(c, "bath5m", "verified")
    status(c, "self30m", "pending")
    step(c, 1800)
    status(c, "self30m", "verified")
    expect(p.locator('[data-verify="self_minutes"]')).to_contain_text("30 分钟")
    c.shot("monday")
    assert_fit(c, "at-boundary")
    step(c, 7200)
    expect(p.locator(".vNow")).to_contain_text("已核对 9 项")
    c.click('[data-tab="all"]')
    expect(p.locator('[data-mean="duration2h"]')).to_be_visible()
    assert_fit(c, "errors")
    c.click('[data-tab="one"]')
    step(c, 0)
    status(c, "self30m", "pending")
    assert c.now()["saved"] == saved
    c.close()
    c.note("核对 10 秒、5 分钟、30 分钟和两小时，回到判断时刻不暴露后续结果，原始预测保持不变")


def sparse(c):
    p = c.page
    p.set_viewport_size({"width": 320, "height": 760})
    c.act('.dateTabs [data-day="4"]')
    c.act('[data-detail="saveCut"]')
    c.detail("bookmarks")
    step(c, 7200)
    status(c, "on10s", "verified")
    status(c, "self30m", "intervention")
    assert_fit(c, "friday-320")
    c.close()
    c.act('.dateTabs [data-day="6"]')
    c.act('[data-detail="saveCut"]')
    c.detail("bookmarks")
    step(c, 7200)
    status(c, "self30m", "untimed")
    status(c, "on2h", "untimed")
    assert_fit(c, "sunday-320")
    p.locator("#reviewChoice").select_option("0")
    status(c, "self30m", "verified")
    expect(p.locator("#reviewChoice")).to_be_focused()
    c.click('[data-tab="all"]')
    expect(p.locator('[data-mean="self30m"] td').first).to_have_text("1")
    expect(p.locator('[data-mean="on10s"] td').first).to_have_text("3")
    assert_fit(c, "averages-320")
    c.close()
    expect(p.locator(".watchPin.heating")).to_contain_text("未知")
    c.note("320 像素下核对周五与周日，十秒预测有三条样本，自行关闭只有一条")


def control(c):
    p = c.page
    c.act('.watchBar .tabs [data-day="7"]')
    c.act('.dateTabs [data-day="11"]')
    c.shot("control-320")
    estimate = p.locator(".chosenState .evalRow b").first
    assert estimate.evaluate(
        "el=>el.clientHeight<=Math.ceil(parseFloat(getComputedStyle(el).lineHeight))+1"
    ), estimate.inner_text()
    c.act('#consult [data-detail="saveCut"]')
    c.click(".checkLink")
    step(c, 7200)
    expect(p.locator('[data-verify="reopen2h"] td').last).to_contain_text("是")
    expect(p.locator('[data-verify="duration2h"] td').last).to_contain_text("50 分钟")
    expect(p.locator('[data-verify="on2h"] td').last).to_contain_text("否")
    p.set_viewport_size({"width": 390, "height": 844})
    assert_fit(c, "reopen-390")
    c.close()
    assert c.now()["diary"]["n"] == 7
    c.seek(2400)
    c.act('#archive [data-detail="saveCut"]')
    c.detail("bookmarks")
    step(c, 7200)
    status(c, "self_minutes", "timer")
    status(c, "duration2h", "short")
    c.close()
    c.note("对照夜首次自行关停和定时关停归因分开，最终开关为关，累计时长 50 分钟")


def masked(c):
    p = c.page
    c.act('.dateTabs [data-day="11"]')
    c.detail("models")
    p.locator('#adjustModels [name="model"]').select_option("object_gate")
    p.locator('#adjustModels [name="mask"]').select_option("related")
    p.locator('#adjustModels [name="edge"]').first.check()
    c.act("#adjustModels .primary")
    c.act('#archive [data-detail="saveCut"]')
    c.detail("bookmarks")
    step(c, 7200)
    c.click('[data-tab="all"]')
    expect(p.locator(".vGroup")).to_have_count(2)
    expect(p.locator(".vGroup").last).to_contain_text("动态门控")
    expect(p.locator(".vGroup").last).to_contain_text("断开")
    assert_fit(c, "two-models")
    c.close()
    c.detail("memory")
    c.select("#who", "V")
    c.close()
    expect(p.locator(".checkLink")).to_have_count(0)
    c.detail("bookmarks")
    expect(p.locator(".verification")).to_contain_text("还没有可核对")
    c.close()
    assert c.now()["control"]["commands"] == 0
    c.note("切换模型和遮挡后分组核对，切换到另一位成员没有个人预测，也没有控制指令")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/verification-browser")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        sync_playwright() as pw,
        serving(Path(tmp) / "qa.db") as url,
    ):
        executable = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or shutil.which("chromium")
        b = pw.chromium.launch(executable_path=executable, args=["--disable-webgl"])
        c = ReplayCheck(b, args.out)
        try:
            check_initial(c, url)
            sparse(c)
            control(c)
            masked(c)
            assert not c.log["errors"], c.log["errors"]
        finally:
            c.finish()
            b.close()


if __name__ == "__main__":
    main()
