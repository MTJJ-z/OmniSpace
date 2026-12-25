"""Record small checked aggregates or assemble a local portable package. No uploads."""

import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from homelearn.reports.tables import PRIMARY, REPEATS, STUDIES, collect, require
from homelearn.runtime import ROOT, RUNS, digest, read, signature, writing

RECORD = ROOT / "evidence" / "measurements"
LOCAL = RUNS / "measurements"
ARCHIVE = RUNS / "OmniSpace-15.zip"


def csv_bytes(rows):
    if not rows:
        raise ValueError("empty evidence table")
    keys = list(dict.fromkeys(k for r in rows for k in r))
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=keys)
    writer.writeheader()

    def cell(value):
        if isinstance(value, float):
            require(math.isfinite(value), "non-finite number")
            return round(value, 9)
        if value is not None and not isinstance(value, (int, str)):
            raise ValueError("expected flat evidence records")
        return value

    for row in rows:
        writer.writerow({k: cell(v) for k, v in row.items()})
    return stream.getvalue().encode("utf-8-sig")


def record(target, tables, meta):
    inventory = {}
    for name, rows in sorted(tables.items()):
        path = target / (name + ".csv")
        with writing(path) as tmp:
            tmp.write_bytes(csv_bytes(rows))
        inventory[path.name] = {"rows": len(rows), "sha256": digest(path)}
    state = {**meta, "tables": inventory}
    with writing(target / "manifest.json") as tmp:
        tmp.write_text(
            json.dumps(state, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf8",
            newline="\n",
        )
    return check(target)


def check(target):
    meta = read(target / "manifest.json")
    require(meta["synthetic"] and bool(meta["tables"]), "scope")
    require(set(meta["tables"]) == {p.name for p in target.glob("*.csv")}, "table inventory")
    for name, entry in meta["tables"].items():
        file = target / name
        require(digest(file) == entry["sha256"], "table hash " + name)
        with file.open(encoding="utf-8-sig", newline="") as stream:
            require(sum(1 for _ in csv.DictReader(stream)) == entry["rows"], "row count " + name)
    require(meta["recipes"] == digest(ROOT / "configs" / "recipes.json"), "feature recipes")
    require(
        set(meta["protocols"])
        == {"holdout-lock.json", "repeat-standard-lock.json", "repeat-alternate-lock.json"},
        "protocol inventory",
    )
    for name, h in meta["protocols"].items():
        require(h == signature(read(ROOT / "evidence" / name)), "frozen protocol " + name)
    return signature(meta)


def agent_records():
    source = RUNS / "agent"
    base = read(source / "recipes.json")
    novel = read(source / "novel.json")
    book = read(ROOT / "configs" / "recipes.json")
    require(novel["parent"] == signature(base), "Qwen follow-up")
    require(book["pilot"] == base["data"] and book["model"] == base["model"], "Qwen model")
    require(book["pilot"] == read(RUNS / "pilot" / "examples.json")["content"], "Qwen training data")
    yield source / "recipes.json"
    yield source / "novel.json"
    for task, calls in book["traces"].items():
        steps = base["tasks"][task]["rounds"]
        extra = novel["tasks"][task]
        expected = [v["record"] for v in steps] + [extra["record"]]
        require(expected == calls, "Qwen trace index")
        for name, step in zip(calls, (0, 1, 92), strict=True):
            path = source / "transcripts" / (name + ".json")
            item = read(path)
            payload = item["payload"]
            prompt = payload["messages"][-1]["content"]
            schema = payload["response_format"]["json_schema"]["schema"]
            uid = signature(
                [prompt, schema, base["data"], base["model"]["sha256"], base["binary_sha256"], step]
            )
            require(uid == name and item["api_spend"] == 0, "local Qwen call")
            yield path
        selection = book["tasks"][task]
        require(selection["checked"] == base["tasks"][task]["verification"]["chosen"], "chosen features")
        require(selection["checked_novel"] == extra["verification"]["chosen"], "chosen follow-up")


def contents(*, agent=False):
    for name in (
        "README.md",
        "RESULTS.md",
        ".gitignore",
        ".gitattributes",
        "replication/protocol.json",
        "analysis/population.json",
    ):
        yield ROOT / name
    for name in read(ROOT / "evidence" / "holdout-lock.json")["files"]:
        yield ROOT / name
    for folder in ("homelearn", "tests"):
        yield from sorted((ROOT / folder).rglob("*.py"))
    for ext in ("js", "css", "html"):
        yield from sorted((ROOT / "web").glob("*." + ext))
    yield from sorted((ROOT / "evidence").glob("*-lock.json"))
    yield RUNS / "explorer" / "portable.html"
    for cohort in (*PRIMARY, *REPEATS):
        base = RUNS / cohort
        for filename in ("audit.json", "examples.json", "channels.csv", "exploratory/personal.csv"):
            yield base / filename
        for task in STUDIES if cohort in PRIMARY else ("replicate",):
            folder = base / "studies" / task
            for filename in ("definition.json", "finished.json", "metrics.csv", "summary.json"):
                yield folder / filename
            if task in ("main", "features", "breadth"):
                yield folder / "contrasts.csv"
        if cohort in PRIMARY:
            for filename in (
                "outcomes.json",
                "population.json",
                "shift.json",
                "alerts.json",
                "branches.json",
                "branches.csv",
                "expanded.json",
                "supplement.json",
                "startup.json",
                "joint/summary.json",
            ):
                yield base / "exploratory" / filename
            yield base / "loops" / "common.json"
        else:
            yield base / "exploratory" / "per_query.json"
    if agent:
        yield from agent_records()


def entry(name):
    info = ZipInfo(name)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    return info


def validate_zip(path):
    with ZipFile(path) as package:
        require(package.testzip() is None, "ZIP CRC")
        expected = json.loads(package.read("checksums.json"))
        names = package.namelist()
        require(
            len(names) == len(set(names)) and set(names) == set(expected) | {"checksums.json"},
            "ZIP inventory",
        )
        for name, h in expected.items():
            require(hashlib.sha256(package.read(name)).hexdigest() == h, "ZIP member " + name)
        return len(expected)


def package(target, files, destination, *, base=ROOT):
    check(target)
    entries = {}
    for p in files:
        key = p.relative_to(base)
        # Keep summaries without raw inputs out of the replay cache on extraction.
        if key.parts[0] == "runs" and key.parts[1] != "explorer" and "extracts" not in key.parts:
            key = Path("reports", *key.parts[1:])
        if key.as_posix() in entries or not p.resolve().is_relative_to(base.resolve()):
            raise ValueError("duplicate or invalid input path")
        entries[key.as_posix()] = p
    for p in sorted(target.iterdir()):
        if p.suffix in (".json", ".csv"):
            entries["evidence/measurements/" + p.name] = p
    hashes = {}
    with writing(destination) as tmp:
        with ZipFile(tmp, "w") as bundle:
            for name, path in sorted(entries.items()):
                if path.is_symlink() or ".." in Path(name).parts:
                    raise ValueError("invalid archive path")
                payload = path.read_bytes()
                hashes[name] = hashlib.sha256(payload).hexdigest()
                bundle.writestr(entry(name), payload)
            bundle.writestr(entry("checksums.json"), json.dumps(hashes, indent=2))
        require(validate_zip(tmp) == len(entries), "archive size")
    print(destination, len(entries), "files verified", digest(destination), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["check", "collect", "record", "package", "verify-zip"])
    parser.add_argument(
        "--include-agent",
        action="store_true",
        help="Include verified synthetic Qwen prompts from a local run",
    )
    args = parser.parse_args()
    if args.stage == "check":
        print(RECORD, check(RECORD))
    elif args.stage == "verify-zip":
        print(ARCHIVE, validate_zip(ARCHIVE), "verified files")
    else:
        target = RECORD if args.stage == "record" else LOCAL
        print(target, record(target, *collect()), flush=True)
        if args.stage == "package":
            from homelearn.reports.example import export
            from homelearn.storage import settings

            example = export(settings("year"), "H0484", [27, 55, 244, 245, 261])
            files = [
                *contents(agent=args.include_agent),
                *sorted(example.glob("*.csv")),
                example / "selection.json",
            ]
            package(target, files, ARCHIVE)


if __name__ == "__main__":
    main()
