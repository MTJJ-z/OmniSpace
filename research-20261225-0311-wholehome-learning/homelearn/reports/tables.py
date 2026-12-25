"""Small tables derived from independently verified runs. Do not train, simulate or change approvals."""

from collections import defaultdict
from math import isclose

from homelearn.runtime import ROOT, RUNS, digest, read, signature

PRIMARY = ("year", "blind")
REPEATS = ("repeat-standard", "repeat-alternate")
STUDIES = ("main", "curves", "matched", "width", "challenge", "features", "breadth")
COUNTS = (
    "homes",
    "natural",
    "home_exposed",
    "home_adopted",
    "exposed",
    "adopted",
    "accept",
    "decline",
    "accept_update",
    "reject_update",
    "reject_original",
    "disable",
    "actions",
    "successful",
    "unwanted",
    "masked",
    "corrections",
    "manual_saved",
    "warning_homes",
)
RATES = (
    "first_median",
    "first_p90",
    "adoption",
    "update_adoption",
    "accuracy",
    "exact",
    "coverage",
    "unwanted",
    "savings_per_home",
    "delta_cost",
    "delta_kwh",
)


def extract(data, keys):
    return {k: data[k] for k in keys}


def require(ok, name):
    if not ok:
        raise ValueError("inconsistent evidence: " + name)


def crosscheck(tables):
    def lookup(table, keys):
        rows = tables[table]
        index = {tuple(r[k] for k in keys): r for r in rows}
        require(len(index) == len(rows) > 0, "duplicate or empty " + table)
        return index

    def same(left, right, label):
        require(isclose(left, right, abs_tol=1e-9, rel_tol=1e-9), label)

    predictions = lookup("predictions", ("cohort", "task", "model"))
    for r in tables["prediction-pairs"]:
        if r["group"] == "all" and r["metric"] == "loss":
            k = r["cohort"], r["task"]
            same(
                r["delta"],
                predictions[*k, r["model"]]["loss"] - predictions[*k, r["baseline"]]["loss"],
                "predictor pair",
            )
    for r in tables["households"]:
        k = r["cohort"], r["task"], r["model"]
        if r["group"] == "all" and k in predictions:
            same(r["loss"], predictions[k]["loss"], "household result")
    original = {
        (r["cohort"], r["task"], r["model"], r["alternative"]): r
        for r in tables.get("feature-pairs", [])
        if r["baseline"] == "core"
    }
    for r in tables.get("features", []):
        if r["features"] not in ("core", "whole"):
            prior = original[r["cohort"], r["task"], r["model"], r["features"]]
            same(r["delta"], prior["delta"], "same predictions across feature comparisons")
            require(r["homes"] == prior["homes"], "feature panel size")
    service = lookup("service", ("cohort", "panel", "plan"))
    for r in tables["service-pairs"]:
        k = r["cohort"], r["panel"]
        metric = "unwanted_rate" if r["metric"] == "unwanted" else r["metric"]
        same(r["arm"], service[*k, r["plan"]][metric], "policy rate")
        same(r["statistics"], service[*k, "statistics"][metric], "baseline rate")
        same(r["arm"] - r["statistics"], r["delta"], "paired effect")
    for r in tables["joint"]:
        require(
            r["actions"] == r["hits"] + r["unwanted"] + r["wrong_mode"] + r["wrong_temperature"],
            "command split",
        )
    for r in tables["coverage"]:
        check = service[r["cohort"], "full", "statistics"]
        require(check["natural"] == r["natural"] and check["successful"] == r["successful"], "coverage")
    for r in tables["overlap"]:
        for plan in ("statistics", "tabpfn"):
            require(
                r[plan + "_hits"] == service[r["cohort"], "full", plan]["successful"], "outcome overlap"
            )


def service_row(cohort, panel, plan, report):
    c, r, inside = (report[k] for k in ("counts", "ratios", "matched"))
    require(c["adopted"] == c["accept"] + c.get("accept_update", 0), "adoptions")
    require(
        c["exposed"]
        == c["adopted"] + sum(c.get(k, 0) for k in ("decline", "reject_update", "reject_original")),
        "choices",
    )
    for metric, numerator, denominator in (
        ("accuracy", "successful", "actions"),
        ("coverage", "successful", "natural"),
        ("adoption", "adopted", "exposed"),
        ("unwanted", "unwanted", "actions"),
    ):
        require(c.get(numerator, 0) / c[denominator] == r[metric], metric)
    return {
        "cohort": cohort,
        "panel": panel,
        "plan": plan,
        **{k: c.get(k, 0) for k in COUNTS},
        **{("unwanted_rate" if k == "unwanted" else k): r[k] for k in RATES},
        **{"matched_" + k: inside[k] for k in ("homes", "versions", "screen", "before", "after")},
        "after_minus_before_lo": inside["ci"][0],
        "after_minus_before_hi": inside["ci"][1],
    }


def dataset_tables(tables, base, validation):
    cohort = base.name
    data = read(base / "dataset.json")
    area = read(base / "channels.json")
    audit = read(base / "audit.json")
    counts = read(base / "examples.json")["counts"]
    require(data["content"] == area["data"] == validation["inputs"]["dataset"], "sampling")
    require(validation["inputs"]["days"] == audit["joined"] == audit["unique_days"], "calendar")
    require(all(v == 0 for k, v in audit.items() if k.startswith(("bad", "wrong"))), "audited labels")
    require(area["points"] == data["totals"]["scheduled"] - data["totals"]["lost"], "readings")
    tables["cohorts"].append(
        {
            "cohort": cohort,
            **extract(data["config"], ("generator", "homes", "days", "seed")),
            "channels": len(area["fields"]),
            "points": area["points"],
            **extract(data["totals"], ("frames", "events", "delayed", "offline", "lost", "scheduled")),
            **{"events_" + k: n for k, n in area["edges"].items()},
            "natural": audit["natural_starts"],
            **counts["tasks"],
            "no_start": counts["label_status"]["no_start"],
            **audit["timing"],
        }
    )
    if cohort in PRIMARY:
        tables["channels"].extend({"cohort": cohort, **r} for r in area["fields"])
    personal = read(base / "exploratory" / "personal.json")
    task = "main" if cohort in PRIMARY else "replicate"
    require(personal["source"] == validation["studies"][task]["id"], "personal methods")
    tables["households"].extend({"cohort": cohort, **r} for r in personal["metrics"])


def study_tables(tables, base, validation):
    cohort = base.name
    names = STUDIES if cohort in PRIMARY else ("replicate",)
    for name in names:
        folder = base / "studies" / name
        summary = read(folder / "summary.json")
        require(summary["id"] == validation["studies"][name]["id"], cohort + " " + name)
        if name in ("main", "replicate"):
            for r in summary["metrics"]:
                cells = {k: v for k, v in r.items() if k != "reliability"}
                tables["predictions"].append({"cohort": cohort, "study": name, **cells})
                if r["task"] == "start" and r["model"] in ("mean", "forest", "tabpfn"):
                    for i, (count, score, observed) in enumerate(r["reliability"]):
                        tables["calibration"].append(
                            {
                                "cohort": cohort,
                                "model": r["model"],
                                "bin_lower": i / 10,
                                "bin_upper": (i + 1) / 10,
                                "predictions": count,
                                "mean_score": score,
                                "actual_fraction": observed,
                            }
                        )
        if name in ("curves", "matched"):
            for r in summary["metrics"]:
                if r["task"] in ("start", "setpoint") and r["model"] in (
                    "mean",
                    "median",
                    "forest",
                    "tabpfn",
                ):
                    tables["history"].append(
                        {
                            "cohort": cohort,
                            "study": name,
                            **extract(
                                r,
                                (
                                    "task",
                                    "model",
                                    "n",
                                    "homes",
                                    "median_days",
                                    "loss",
                                    "accuracy",
                                    "fitted",
                                ),
                            ),
                        }
                    )
        if name == "main":
            for r in read(folder / "contrasts.json")["contrasts"]:
                if r["group"] in ("all", "constant", "varied", "without_warning"):
                    tables["prediction-pairs"].append({"cohort": cohort, **r})
        if name == "features":
            # Keep the original bootstrap draws distinct from the later whole-home comparison.
            pairs = read(folder / "contrasts.json")["contrasts"]
            tables["feature-pairs"].extend({"cohort": cohort, **r} for r in pairs)
        if name == "breadth":
            result = read(folder / "contrasts.json")
            require(result["id"] == summary["id"], "whole-home inputs")
            tables["features"].extend({"cohort": cohort, **r} for r in result["contrasts"])


def paired_without_warnings(cohort, tabpfn, statistics):
    """Drop a household on both sides, retaining households with no automated starts."""
    remaining = []
    seen = set()
    for tab, simple in zip(tabpfn, statistics, strict=True):
        key = tab["key"]
        require(key == simple["key"] and key not in seen, "warning exclusion panel")
        seen.add(key)
        pair = tab["counts"], simple["counts"]
        require(pair[0]["natural"] == pair[1]["natural"], "same underlying demand")
        if not any(row["warning_homes"] for row in pair):
            remaining.append(pair)
    for i, plan in enumerate(("tabpfn", "statistics")):
        counts = {
            k: sum(row[i].get(k, 0) for row in remaining) for k in ("successful", "actions", "natural")
        }
        require(counts["natural"] > 0 and counts["actions"] > 0, "no comparable execution rates")
        yield {
            "cohort": cohort,
            "plan": plan,
            "homes": len(remaining),
            "excluded": len(seen) - len(remaining),
            **counts,
            "accuracy": counts["successful"] / counts["actions"],
            "coverage": counts["successful"] / counts["natural"],
        }


def loop_tables(tables, base, verified):
    extra = base / "exploratory"
    cohort = base.name
    population = read(extra / "population.json")
    require(population["id"] == verified["offline"]["population"], "population diagnostic")
    tables["population"].extend({"cohort": cohort, **r} for r in population["metrics"])
    change = read(extra / "shift.json")
    require(signature(change) == verified["offline"]["preference_change"], "preference change")
    tables["preference-change"].extend({"cohort": cohort, **r} for r in change["metrics"])
    alerts = read(extra / "alerts.json")
    require(signature(alerts) == verified["offline"]["alerts"], "prior corrections")
    tables["alerts"].extend({"cohort": cohort, **r} for r in alerts["metrics"])
    joint = read(extra / "joint" / "summary.json")
    forks = read(extra / "branches.json")
    require(signature(forks) == verified["joint"]["branches"], "reply demonstration")
    for choice, arm in forks["paths"].items():
        tables["replies"].append(
            {
                "cohort": cohort,
                "home": forks["home"],
                "day": forks["day"],
                "choice": choice,
                "original": choice == forks["original"],
                "version": arm["next_version"],
                **extract(arm, ("days", "actions", "manual", "adjusted")),
                "next_review_day": arm["reviews"][0]["day"] if arm["reviews"] else None,
                "next_reply": arm["reviews"][0]["reply"] if arm["reviews"] else None,
            }
        )
    require(joint["predictions"] == verified["joint"]["forecasts"], "joint predictions")
    tables["joint"].extend({"cohort": cohort, **r} for r in joint["metrics"])
    for i in range(16):
        tables["starts"].append(
            {
                "cohort": cohort,
                "starts_in_first_15": i,
                "homes": joint["activation_histogram"].get(str(i), 0),
            }
        )
    shared = read(base / "loops" / "common.json")
    supplement = read(extra / "supplement.json")
    expanded = read(extra / "expanded.json")
    by_home = {
        k: read(base / "loops" / expanded["sources"][k] / "households.json")
        for k in ("tabpfn", "statistics")
    }
    tables["service-without-warnings"].extend(paired_without_warnings(cohort, **by_home))
    outcome = read(extra / "outcomes.json")
    require(
        expanded["dataset"]
        == supplement["dataset"]
        == outcome["data"]
        == verified["offline"]["inputs"]["dataset"],
        "paired service data",
    )
    require(expanded["replicated"] == len(shared["panel"]), "original panel")
    for panel, report in {"original": shared, **expanded["panels"]}.items():
        for plan, r in report["plans"].items():
            require(r["counts"]["homes"] == len(report["panel"]), "service homes")
            if panel == "full":
                checked = verified["service"][expanded["sources"][plan]]
                require(
                    checked["actions"] == r["counts"]["actions"]
                    and checked["offers"] == r["counts"]["exposed"],
                    "full panel",
                )
            tables["service"].append(service_row(cohort, panel, plan, r))
    for q in supplement["service"]:
        tables["service-pairs"].append({"cohort": cohort, "panel": "original", **q})
    tables["service-pairs"].extend({"cohort": cohort, **q} for q in expanded["pairs"])
    startup = read(extra / "startup.json")
    for r in startup["metrics"]:
        checked = verified["service"][r["method"]]
        require(
            checked["actions"] == r["actions"] and checked["offers"] == r["offers"], "startup policy"
        )
        tables["startup"].append({"cohort": cohort, **r})
    tables["startup-pairs"].extend({"cohort": cohort, **r} for r in startup["contrasts"])
    coverage = supplement["coverage"]
    require(sum(coverage["counts"].values()) == coverage["natural"], "service decomposition")
    tables["coverage"].append(
        {
            "cohort": cohort,
            "plan": "statistics",
            "natural": coverage["natural"],
            **coverage["counts"],
            **coverage["no_approval"],
            "unwanted": coverage["unwanted"],
        }
    )
    tables["overlap"].append({"cohort": cohort, **outcome["comparison"]})


def collect():
    tables = defaultdict(list)
    meta = {
        "synthetic": True,
        "protocols": {
            path.name: signature(read(path)) for path in sorted((ROOT / "evidence").glob("*-lock.json"))
        },
        "recipes": digest(ROOT / "configs" / "recipes.json"),
        "cohorts": {},
    }
    for name in (*PRIMARY, *REPEATS):
        base = RUNS / name
        phases = ("offline", "joint", "service", "viewer") if name in PRIMARY else ("offline",)
        verified = {phase: read(base / "verified" / (phase + ".json")) for phase in phases}
        validation = verified["offline"]
        dataset_tables(tables, base, validation)
        study_tables(tables, base, validation)
        if name in PRIMARY:
            loop_tables(tables, base, verified)
        else:
            verified["per_query"] = read(base / "exploratory" / "per_query.json")["summary"]
        meta["cohorts"][name] = verified
    meta["environment"] = read(RUNS / "year" / "studies" / "main" / "finished.json")["environment"]
    crosscheck(tables)
    return dict(tables), meta
