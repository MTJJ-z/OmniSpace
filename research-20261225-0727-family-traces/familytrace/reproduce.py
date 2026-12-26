"""Rebuild or verify this study in dependency order. No model calls or external data downloads."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from . import HOUSEHOLD, ORIGINAL, ROOT, RUNS

# Warm up the shared Numba cache before starting independent household panels.
PANELS = (
    ("run paired",),
    ("run replication",),
    ("experiment pilot", "followup pilot", "experiment check", "followup check", "fieldcheck run"),
    ("waterstudy run",),
)

GENERATION = (
    "report",
    "replay",
    "freshness",
    "aircheck run",
    "handover_audit run --workers {workers}",
    "integrated practice --workers {workers}",
    "jointreport practice",
    "integrated audit --workers {workers}",
    "jointreport audit",
    "rhythms",
    "rhythmreport run",
    "scenes",
    "extended",
    "variant probe --workers {workers}",
    "variantreport probe",
    "variant study --workers {workers}",
    "variantreport study",
    "actions extract",
    "receiptcheck --workers {workers}",
    "receiptreport build",
    "environment --workers {workers}",
    "thermoreport build",
    "calendarcheck run",
)

PARTITIONS = (
    "run development --verify",
    "run paired --verify",
    "run replication --verify",
    "experiment pilot --verify",
    "experiment check --verify",
    "integrated practice --verify",
    "integrated audit --verify",
    "variant probe --verify",
    "variant study --verify",
)

COMPACT = (
    "report --verify",
    "replay --verify",
    "followup verify",
    "fieldcheck verify",
    "waterstudy verify",
    "aircheck verify",
    "handover_audit verify",
    "jointreport verify",
    "rhythmreport verify",
    "variantreport verify",
    "actions verify",
    "receiptreport verify",
    "thermoreport verify",
    "calendarcheck verify",
)


def prepare(folder):
    """Use only upstream inputs, code, plans and pre-existing locks. No historical output caches."""
    study = folder / ROOT.name
    inputs = [
        ORIGINAL / "configs/year.json",
        *(ORIGINAL / "homelearn").rglob("*.py"),
        HOUSEHOLD / "protocol.json",
        HOUSEHOLD / "evidence/benchmarks.csv",
        *(HOUSEHOLD / "realism").glob("*.py"),
        *(ROOT / "familytrace").glob("*.py"),
        *(ROOT / "tests").glob("*.py"),
        *(ROOT / "view").glob("*.*"),
        ROOT / "pyproject.toml",
        ROOT / "requirements.txt",
        *(ROOT / "evidence").glob("*freeze.json"),
        ROOT / "evidence/incomplete.json",
        *(
            ROOT / name
            for name in (
                "protocol.json",
                "followup.json",
                "water.json",
                "integrated.json",
                "variation.json",
            )
        ),
    ]
    boundary = folder.resolve()
    for path in inputs:
        dest = folder / path.relative_to(ROOT.parent)
        if path.is_symlink() or boundary not in dest.resolve().parents:
            raise ValueError(f"unexpected input or output link: {path}")
        if dest.exists():
            if dest.read_bytes() != path.read_bytes():
                raise ValueError(f"changed input in existing reproduction: {dest}")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
    return study


def comparable(path):
    content = path.read_text("utf8")
    if path.suffix != ".json":
        return content
    obj = json.loads(content)
    # Older runs included unrelated packages and a different Git HEAD.
    if path.name == "manifest.json":
        for group in obj["groups"].values():
            del group["environment"]
    elif path.name == "followup.json":
        del obj["batch"]["environment"]
    return obj


def compare(reference, rebuilt):
    names = {p.name for p in reference.glob("*") if p.is_file()}
    actual = {p.name for p in rebuilt.glob("*") if p.is_file()}
    if not names or actual != names:
        raise ValueError(f"different evidence inventory: {sorted(actual ^ names)}")
    changed = [k for k in sorted(names) if comparable(reference / k) != comparable(rebuilt / k)]
    if changed:
        raise ValueError(f"different evidence: {changed}")
    print(f"{len(names)} evidence files agree, excluding run environment", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify", "packets", "rebuild"))
    cli.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    cli.add_argument("--list", action="store_true", help="Show the steps without running them.")
    args = cli.parse_args()
    work = ROOT
    if args.action == "rebuild" and not args.list:
        work = prepare(RUNS / "rebuilt")
        print(f"Isolated reproduction at {work}", flush=True)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS", "MKL_NUM_THREADS"):
        env[key] = "1"
    env["NUMBA_CACHE_DIR"] = str(work / "runs" / "numba")
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def execute(*argv):
        print("python -B -m", " ".join(argv), flush=True)
        if not args.list:
            subprocess.run([sys.executable, "-B", "-m", *argv], cwd=work, env=env, check=True)

    def run(steps):
        for step in steps:
            module, *params = step.format(workers=args.workers).split()
            execute("familytrace." + module, *params)

    if args.action == "rebuild":
        run(("run development",))
        with ThreadPoolExecutor(max_workers=1 if args.list else args.workers) as pool:
            list(pool.map(run, PANELS))
        run(GENERATION)
    if args.action in ("packets", "rebuild"):
        run(PARTITIONS)
    run(COMPACT)
    execute("pytest", "-o", "addopts=-p no:cacheprovider", "-q")
    if work != ROOT:
        compare(ROOT / "evidence", work / "evidence")


if __name__ == "__main__":
    main()
