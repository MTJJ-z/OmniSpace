"""Build a file:// explorer. No server, customer identifiers, CDN or build tool required."""

import argparse
import re

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn.batch import process, single_writer
from homelearn.runtime import ROOT, RUNS, encode, read, save, signature, writing
from homelearn.storage import settings
from homelearn.view.pack import SITE, TRACE_FIELDS, one, packet_identity

WEB = ROOT / "web"
ARM_NAMES = ("main", "curves", "matched", "width", "features", "challenge", "breadth")


def plans_for(cohort):
    expanded = cohort.path / "exploratory" / "expanded.json"
    if expanded.is_file():
        return read(expanded)["sources"]
    return {name: name for name in read(ROOT / "configs" / "loops.json")}


def panels(cohort, plans):
    keys = {
        k: set(read(cohort.path / "loops" / plan / "definition.json")["panel"])
        for k, plan in plans.items()
    }
    return {
        cohort.key(i): {k: plans[k] for k, v in keys.items() if cohort.key(i) in v}
        for i in range(cohort.homes)
    }


def export_homes(cohort, workers=1, preview=0):
    plans = plans_for(cohort)
    choices = panels(cohort, plans)
    base = cohort.path / "viewer"
    uid = packet_identity(cohort, plans)
    with single_writer(base):
        order = sorted(range(cohort.homes), key=lambda i: (-len(choices[cohort.key(i)]), i))
        if preview:
            order = order[:preview]
        jobs = ((cohort, i, choices[cohort.key(i)], uid) for i in order)
        entries = {}
        files = []
        for rec, _ in process(one, jobs, workers):
            entries[rec["key"]] = rec["plans"]
            files.append(rec["files"])
        save(
            base / "bank.json",
            {
                "id": uid,
                "sources": plans,
                "homes": entries,
                "content": signature(files),
                "preview": len(order) < cohort.homes,
            },
        )


def compact(metric):
    keys = (
        "task",
        "model",
        "n",
        "features",
        "homes",
        "total",
        "loss",
        "accuracy",
        "fitted",
        "rounded_mae",
        "rounded_within_one",
        "exact_degree",
        "precision",
        "recall",
        "ece",
        "balanced",
        "median_days",
        "median_ms",
        "p95_ms",
        "constant",
        "fit_loss",
        "delta",
        "arm",
        "group",
        "lower",
        "upper",
    )
    return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in metric.items() if k in keys}


def overview(cohort):
    base = cohort.path
    dataset = read(base / "dataset.json")
    bank = read(base / "viewer" / "bank.json")
    common = read(base / "loops" / "common.json")
    sources = bank.get("sources", {name: name for name in common["plans"]})
    plans = {p: read(base / "loops" / directory / "summary.json") for p, directory in sources.items()}
    extra = base / "exploratory"
    extended = (
        read(extra / "expanded.json")
        if (extra / "expanded.json").exists() and sources == plans_for(cohort)
        else None
    )
    supplement = read(extra / "supplement.json")
    outcomes = (
        read(extra / "outcomes.json") if extended and (extra / "outcomes.json").is_file() else None
    )
    channels = read(base / "channels.json")
    if channels["data"] != dataset["content"] or supplement["dataset"] != dataset["content"]:
        raise ValueError("supplement mismatch")
    personal = read(extra / "personal.json")
    if personal["source"] != read(base / "studies" / "main" / "finished.json")["id"]:
        raise ValueError("stale household contrast")
    if outcomes and (
        outcomes["data"] != dataset["content"] or extended["dataset"] != dataset["content"]
    ):
        raise ValueError("stale paired outcome report")
    replication = RUNS / ("repeat-" + cohort.generator) / "exploratory" / "personal.json"
    studies = {}
    breadth = None
    for name in ARM_NAMES:
        folder = base / "studies" / name
        if not (folder / "summary.json").is_file():
            continue
        data = read(folder / "summary.json")
        if read(folder / "finished.json")["id"] != data["id"]:
            raise ValueError("outdated figure")
        studies[name] = [compact(m) for m in data["metrics"]]
        if name == "breadth":
            effects = read(folder / "contrasts.json")
            details = read(folder / "finished.json")
            if effects["id"] != data["id"] or sorted(dataset["channels"]) != details["observables"]:
                raise ValueError("inconsistent whole-home study")
            breadth = {"installed": details["installed"], "pairs": effects["contrasts"]}
    main = base / "studies" / "main"
    joint = read(extra / "joint" / "summary.json")
    personal_effect = read(extra / "population.json")
    change = read(extra / "shift.json")
    alerts = read(extra / "alerts.json")
    branches = read(extra / "branches.json")
    inputs = read(extra / "joint" / "definition.json")
    startup = read(extra / "startup.json")["metrics"]
    if (
        joint["id"] != signature(inputs)
        or inputs["starts"] != read(main / "finished.json")["forecasts"]
        or inputs["examples"] != read(base / "examples.json")["content"]
        or joint["homes"] != cohort.homes
        or personal_effect["definition"]["scores"] != read(main / "finished.json")["id"]
        or personal_effect["id"] != signature(personal_effect["definition"])
        or change["policy"] != plans["statistics"]["id"]
        or alerts["policy"] != plans["statistics"]["id"]
        or branches["policy"] != plans["statistics"]["id"]
        or any(row["homes"] != cohort.homes for row in startup)
        or startup[0]["actions"] != plans["statistics"]["counts"]["actions"]
    ):
        raise ValueError("inconsistent start and setpoint comparison")
    pairs = read(main / "summary.json")["pairs"]
    common_ids = [h for h in common["panel"] if h in bank["homes"]]
    # Select a legible update episode for replay, never for computing any aggregate.
    initial = next(
        (
            h
            for h in common_ids
            if any(choice == "accept_update" for _, choice in bank["homes"][h]["statistics"]["choices"])
        ),
        next(iter(bank["homes"])),
    )
    first_day = next(
        (d for d, c in bank["homes"][initial]["statistics"]["choices"] if c == "accept_update"), 14
    )
    per_home = {h: {p: len(m["choices"]) for p, m in logs.items()} for h, logs in bank["homes"].items()}
    return {
        "config": cohort.info(),
        "totals": dataset["totals"],
        "channels": len(dataset["channels"]),
        "directory": channels,
        "extra": supplement,
        "outcomes": outcomes,
        "joint": joint,
        "population": personal_effect["metrics"],
        "shift": change["metrics"],
        "alerts": alerts,
        "branches": branches,
        "breadth": breadth,
        "startup": startup,
        "personal": personal["metrics"],
        "replication": read(replication)["metrics"] if replication.is_file() else [],
        "extended": extended["pairs"] if extended else [],
        "source": dataset["content"],
        "bank": bank["content"],
        "preview": bank["preview"],
        "initial": initial,
        "firstDay": first_day,
        "audit": read(base / "audit.json"),
        "counts": read(base / "examples.json")["counts"],
        "common": common,
        "plans": plans,
        "homes": per_home,
        "scores": studies,
        "pairs": pairs,
        "contrasts": read(main / "contrasts.json")["contrasts"],
    }


def portable(groups, count):
    """A standalone file uses the full aggregates but only a few explicit replay examples."""
    if count < 1:
        raise ValueError("at least one home required in the standalone explorer")
    packets = {}
    reduced = {}
    for name, group in groups.items():
        ids = [group["initial"], *(k for k in group["common"]["panel"] if k != group["initial"])]
        chosen = {k: group["homes"][k] for k in ids[:count] if k in group["homes"]}
        reduced[name] = {**group, "homes": chosen, "preview": True}
        for key in chosen:
            for suffix in ("", ".truth"):
                token = f"{name}/{key}{suffix}"
                raw = (SITE / "data" / (token + ".js")).read_text(encoding="utf8")
                opening = "window.receive(" + encode(token) + ",'"
                payload = raw.removeprefix(opening).removesuffix("');")
                if not re.fullmatch("[a-zA-Z0-9+/]+=*", payload):
                    raise ValueError(f"bad export for {token}")
                packets[token] = payload
    return reduced, packets


def assemble(cohorts, *, complete=False, standalone=0):
    summaries = {cohort.name: overview(cohort) for cohort in cohorts}
    if complete:
        for record in summaries.values():
            if (
                record["preview"]
                or len(record["homes"]) != record["config"]["homes"]
                or set(record["scores"]) != set(ARM_NAMES)
                or not record["extended"]
                or not record["outcomes"]
                or not record["replication"]
                or any(set(v) != set(record["plans"]) for v in record["homes"].values())
            ):
                raise ValueError("incomplete dashboard")
    global_data = {
        "groups": summaries,
        "fields": TRACE_FIELDS,
        "rules": read(ROOT / "configs" / "loops.json"),
        "recipes": read(ROOT / "configs" / "recipes.json")["tasks"],
    }
    render_index(global_data, SITE / "index.html")
    if standalone:
        subset, packets = portable(summaries, standalone)
        render_index({**global_data, "groups": subset, "embedded": packets}, SITE / "portable.html")


def render_index(global_data, destination):
    html = (WEB / "index.html").read_text(encoding="utf8")
    # All assets are inlined except the lazy-loaded home packets.
    assets = {
        "STYLES": (WEB / "site.css").read_text(encoding="utf8"),
        "STATE": encode(global_data).replace("<", "\\u003c"),
        "SCRIPTS": "\n".join(
            (WEB / name).read_text(encoding="utf8")
            for name in ("common.js", "compare.js", "service.js", "home.js", "supplement.js", "app.js")
        ),
    }
    for key, text in assets.items():
        if html.count("<!--" + key + "-->") != 1:
            raise ValueError(key)
        html = html.replace("<!--" + key + "-->", text)
    with writing(destination) as tmp:
        tmp.write_text(html, encoding="utf8")
    print(destination, len(html), "characters", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument(
        "--preview", type=int, default=0, help="Limit local household packets during development"
    )
    parser.add_argument("--data-only", action="store_true")
    parser.add_argument("--html-only", action="store_true")
    parser.add_argument("--complete", action="store_true")
    parser.add_argument(
        "--standalone", type=int, default=0, help="Also embed N replays per group in one HTML"
    )
    args = parser.parse_args()
    groups = [settings(k) for k in args.cohorts]
    if not args.html_only:
        for cohort in groups:
            export_homes(cohort, args.workers, args.preview)
    if not args.data_only:
        assemble(groups, complete=args.complete, standalone=args.standalone)
