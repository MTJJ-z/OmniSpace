"""Re-run locked ha-dev exercises in a temporary working copy. Linux only."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .freeze_lab import build
from .isolated import GUARD, HERE, ROOT, require_lab


def environment(home: Path) -> dict:
    env = {
        key: os.environ[key]
        for key in (
            "PATH",
            "VIRTUAL_ENV",
            "LD_LIBRARY_PATH",
            "NODE_PATH",
            "LANG",
            "LC_ALL",
            "PLAYWRIGHT_EXECUTABLE_PATH",
            "PLAYWRIGHT_BROWSERS_PATH",
            "TZ",
        )
        if key in os.environ
    }
    env.update(
        HOME=str(home),
        TMPDIR=str(home),
        PYTHONPATH=str(GUARD),
        Q_NO_VIDEO="1",
        Q_REDUCE_MOTION="1",
        Q_SCALE="0.7",
        Q_BROWSER_SECOND="3",
        NO_PROXY="127.0.0.1,localhost",
        no_proxy="127.0.0.1,localhost",
        QYZL_LAB=str(home / "empty"),
    )
    return env


def run(out):
    require_lab()
    if shutil.which("wslpath") and shutil.which("node.exe"):
        raise RuntimeError("请用原生 Linux、Linux Node 与本机 Chromium 做这项复验")
    if not shutil.which("node"):
        raise RuntimeError("复跑浏览器基线需要 Node 和 Playwright")
    out = out.resolve()
    with tempfile.TemporaryDirectory(prefix="omnispace-baselines-") as tmp:
        home = Path(tmp)
        env = environment(home)
        node_path = subprocess.check_output(
            ["node", "-p", 'require.resolve("playwright/package.json")'], cwd=ROOT, env=env, text=True
        ).strip()
        env["NODE_PATH"] = str(Path(node_path).parents[1])
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        repo = home / "ha-dev"
        # The original air test writes its screenshots to dist/air. Isolate those as well.
        for name in ("examples/first_room", "custom_components/quanyu_zhilian"):
            shutil.copytree(
                HERE.parents[1] / name,
                repo / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.blend*", "*.pyc"),
            )
        (repo / "tests").mkdir()
        shutil.copy2(HERE.parents[1] / "tests/air_browser.cjs", repo / "tests/air_browser.cjs")

        def test(name, command, folder):
            print("BEGIN", name, flush=True)
            dest = out / (name + ".json")
            try:
                with dest.open("xb") as f:
                    # HA startup may report optional internet integrations and temporary URLs.
                    # Do not copy full child logs or disposable credentials into deliverables.
                    proc = subprocess.run(
                        [sys.executable, *command],
                        cwd=folder,
                        env=env,
                        stdout=f,
                        stderr=subprocess.PIPE,
                        check=False,
                    )
                if proc.returncode:
                    trace = proc.stderr.decode(errors="replace").splitlines()
                    locations = [
                        line.strip().split(", line ")[1].split(",")[0]
                        for line in trace
                        if '  File "' in line and ", line " in line
                    ]
                    raise RuntimeError(
                        f"实验 {name} 异常退出 {proc.returncode}，回溯行号 {locations[-7:]}"
                    )
                json.loads(dest.read_bytes())
                print("PASS", name, flush=True)
            finally:
                pics = repo / "dist/air"
                if name == "air" and pics.exists():
                    shutil.copytree(pics, out / "browser")
            return dest

        rel = test("relation", ["examples/first_room/verify_core.py", "--relation"], repo)
        air = test("air", ["examples/first_room/air_lab.py", "--verify"], repo)
        capture = out / "capture.json"
        subprocess.run(
            [sys.executable, "-m", "tools.ha_capture", "--out", str(capture)],
            env=env,
            cwd=ROOT,
            check=True,
        )
        value = build(rel, air, capture)
        with (out / "lab.json").open("x", encoding="utf8") as f:
            json.dump(value, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
        print(
            "PASS",
            "Core",
            value["core"],
            "commands",
            value["table"]["commands"],
            "restart",
            value["air"]["restart_commands"],
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("runs/ha-baselines"))
    args = parser.parse_args()
    run(args.out)


if __name__ == "__main__":
    main()
