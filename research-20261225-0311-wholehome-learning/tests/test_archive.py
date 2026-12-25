from zipfile import ZipFile

import pytest

from homelearn.reports.archive import check, csv_bytes, package, record, validate_zip
from homelearn.reports.tables import crosscheck, paired_without_warnings
from homelearn.runtime import ROOT, digest, read, signature


def test_portable_package_matches_csv_and_detects_tampering(tmp_path):
    summary = tmp_path / "aggregate"
    small = {"raw": [{"name": "卧室", "missing": None, "degree": 25.125}, {"name": "客厅", "extra": 0}]}
    locks = {p.name: signature(read(p)) for p in (ROOT / "evidence").glob("*-lock.json")}
    meta = {"synthetic": True, "protocols": locks, "recipes": digest(ROOT / "configs" / "recipes.json")}
    first = record(summary, small, meta)
    assert first == check(summary)
    portable = tmp_path / "offline.html"
    portable.write_text("synthetic", encoding="utf8")
    destination = tmp_path / "export.zip"
    package(summary, [portable], destination, base=tmp_path)
    assert validate_zip(destination) == 3
    before = digest(destination)
    package(summary, [portable], destination, base=tmp_path)
    assert before == digest(destination)
    with ZipFile(destination, "a") as extra:
        extra.writestr("unexpected.txt", "addition")
    with pytest.raises(ValueError, match="ZIP inventory"):
        validate_zip(destination)
    file = summary / "raw.csv"
    row = file.read_bytes()
    assert row == csv_bytes(small["raw"])
    assert row.decode("utf-8-sig").splitlines()[1] == "卧室,,25.125,"
    file.write_bytes(row + b"\r\n")
    with pytest.raises(ValueError, match="table hash"):
        check(summary)


def test_tables_cannot_silently_turn_nested_or_nonfinite_values_into_strings():
    for rows in ([{"a": [1, 2]}], [{"b": float("nan")}], []):
        with pytest.raises(ValueError):
            csv_bytes(rows)


def test_warnings_remove_the_pair_and_keep_demand_from_silent_homes():
    def row(key, warning=0, **events):
        return {"key": key, "counts": {"natural": 5, "warning_homes": warning, **events}}

    tab = [row("a", actions=2, successful=1), row("b"), row("c", 1), row("d", actions=5)]
    simple = [row("a", actions=3, successful=3), row("b", actions=1), row("c"), row("d", 1)]
    first, second = paired_without_warnings("x", tab, simple)
    assert first["homes"] == second["homes"] == 2 and first["excluded"] == 2
    assert (first["accuracy"], first["coverage"]) == (0.5, 0.1)
    assert (second["accuracy"], second["coverage"]) == (0.75, 0.3)
    with pytest.raises(ValueError, match="panel"):
        list(paired_without_warnings("x", tab, simple[::-1]))
    with pytest.raises(ValueError, match="demand"):
        list(paired_without_warnings("x", tab[:1], [row("a", natural=8)]))
    with pytest.raises(ValueError, match="rates"):
        list(paired_without_warnings("x", [row("b")], [row("b")]))


def test_policy_effect_uses_the_same_panel_and_does_not_mix_counts_and_rates():
    common = {"cohort": "y", "panel": "full"}
    effect = {
        **common,
        "plan": "model",
        "metric": "unwanted",
        "arm": 0.2,
        "statistics": 0.1,
        "delta": 0.1,
    }
    rows = {
        "predictions": [{"cohort": "y", "task": "start", "model": "model"}],
        "prediction-pairs": [],
        "households": [],
        "coverage": [],
        "overlap": [],
        "joint": [],
        "service": [
            {**common, "plan": "statistics", "unwanted": 4, "unwanted_rate": 0.1},
            {**common, "plan": "model", "unwanted": 5, "unwanted_rate": 0.2},
        ],
        "service-pairs": [effect],
    }
    crosscheck(rows)
    effect["arm"] = 5
    with pytest.raises(ValueError, match="policy rate"):
        crosscheck(rows)
