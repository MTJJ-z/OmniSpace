"""Verify the paired end-only reads independently of the longer playback."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from .feedback_protocol import CONTROLS, TRIALS, label, terminal
from .verify_order import exact, keys, num

HERE = Path(__file__).resolve().parent
BASE = "b930b2c63bb5ca72196c40f871f76052bcfed04a"
DRIVER = HERE / "result_pairs.py"
SOURCES = (
    "ha_bed.py",
    "bed_observe.py",
    "virtual_bed.py",
    "isolated.py",
    "bed_trial/__init__.py",
    "bed_trial/gate.py",
    "bed_trial/trace.py",
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prompts():
    return {
        label(k, c): (k, c)
        for k, c in TRIALS
        if k in ("valid", "move", "late", "early_manual", "pause", "cancel", "revoke")
        or k in ("return", "collision")
        and c != "ir"
    }


def check_run(run, old, folder):
    keys(run, "core python sources rows loopback commands real_devices external_messages")
    conditions = prompts()
    exact(run, loopback=["pending"], commands=len(conditions), real_devices=0, external_messages=0)
    paths = set(SOURCES) if old else {*SOURCES, "bed_trial/receipt.py"}
    assert set(run["sources"]) == paths
    if folder is not None:
        assert {p: digest(folder / p) for p in paths} == run["sources"]
    assert len(run["rows"]) == len(conditions) and {r["case"] for r in run["rows"]} == set(conditions)
    for row in run["rows"]:
        keys(
            row,
            "case result ir recheck before after repeat_read sample reached matched commands retries",
        )
        kind, channel = conditions[row["case"]]
        exact(row, commands=1, retries=0)
        assert num(row["before"]) > 0
        if kind in ("move", "return"):
            exact(row, after=row["before"] + (1 if kind == "move" else 2))
        elif kind not in CONTROLS:
            exact(row, after=row["before"])
        expected = {
            "early_manual": "takeover",
            "cancel": "cancel",
            "revoke": "revoke",
            "pause": "paused",
        }.get(kind, "duplicate")
        exact(row, recheck=expected)
        if old:
            exact(
                row,
                result="done",
                ir="transmitted_only",
                repeat_read=kind != "pause",
                matched=True,
                reached=True,
            )
            continue
        exact(row, repeat_read=False)
        if kind in ("late", "collision"):
            exact(row, sample="late" if kind == "late" else "conflict")
        if kind in CONTROLS:
            assert row["after"] is None
        status = terminal(kind, channel)
        if status in ("room_unknown", "response_unknown"):
            # The short run never waits for the deadline. Missing evidence must remain pending.
            status = None
        checkable = kind in ("valid", "late", "collision")
        exact(
            row,
            result=status,
            reached=True if checkable and channel != "temp" else None,
            matched=True if checkable and channel != "unit" else None,
            ir="transmitted_only" if checkable and channel != "ir" else None,
        )


def verify(data, baseline=None):
    if not __debug__:
        raise RuntimeError("核验记录须启用断言")
    keys(data, "baseline driver original revised")
    exact(data, baseline=BASE, driver=digest(DRIVER))
    a, b = data["original"], data["revised"]
    exact(b, core=a["core"], python=a["python"])
    check_run(a, True, None if baseline is None else baseline / "tools")
    check_run(b, False, HERE)
    assert [r["case"] for r in a["rows"]] == [r["case"] for r in b["rows"]]

    conditions = prompts()

    def count(run):
        rows = {r["case"]: r for r in run["rows"]}
        return {
            "cases": len(rows),
            "unjustified": sum(
                r["result"] == "done" and terminal(*conditions[k]) != "done" for k, r in rows.items()
            ),
            "late_ir": rows["late_ir"]["ir"] is not None,
            "repeat_read": sum(r["repeat_read"] for r in rows.values()),
            "issued": sum(r["commands"] for r in rows.values()),
            "retries": sum(r["retries"] for r in rows.values()),
        }

    return {k: count(data[k]) for k in ("original", "revised")}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("report", type=Path)
    cli.add_argument(
        "--create", nargs=2, type=Path, metavar=("M21", "CURRENT"), help="将两份独立报告核对后打包"
    )
    cli.add_argument("--baseline", type=Path, help="M21 的 omnispace-v1 目录")
    args = cli.parse_args()
    if args.create:
        if not args.baseline or args.report.exists():
            cli.error("需要独立的 M21 基线和新输出路径")
        a, b = (json.loads(f.read_bytes()) for f in args.create)
        payload = {"baseline": BASE, "driver": digest(DRIVER), "original": a, "revised": b}
        verify(payload, args.baseline)
        with args.report.open("x", encoding="utf-8") as fp:
            json.dump(payload, fp, allow_nan=False, indent=2)
            fp.write("\n")
    result = verify(json.loads(args.report.read_bytes()), args.baseline)
    print(json.dumps(result | dict(sha256=digest(args.report)), indent=2))


if __name__ == "__main__":
    main()
