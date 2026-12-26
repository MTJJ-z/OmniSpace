"""Cold runs must succeed without copying prior packets, tables or fitted outputs."""

import json

import pytest

from familytrace import ROOT
from familytrace.reproduce import compare, prepare


def test_clean_inputs_and_resume(tmp_path):
    work = prepare(tmp_path)
    assert not (work / "runs").exists()
    expected = {p.name for p in (ROOT / "evidence").glob("*freeze.json")} | {"incomplete.json"}
    assert {p.name for p in (work / "evidence").iterdir()} == expected
    assert not any(tmp_path.rglob("*.parquet"))
    assert prepare(tmp_path) == work
    (work / "protocol.json").write_text("changed", encoding="utf8")
    with pytest.raises(ValueError, match="changed input"):
        prepare(tmp_path)


def test_rebuilt_files_must_match_even_when_origins_differ(tmp_path):
    a, b = [tmp_path / k for k in ("reference", "new")]
    for folder in (a, b):
        folder.mkdir()
        batch = dict(environment={"git": folder.name}, result_set="first")
        (folder / "followup.json").write_text(json.dumps({"batch": batch}), encoding="utf8")
        (folder / "rows.csv").write_bytes(b"n\n12\n")
    compare(a, b)
    (b / "rows.csv").write_bytes(b"n\n12\r\n")
    compare(a, b)
    (b / "rows.csv").write_bytes(b"n\n13\n")
    with pytest.raises(ValueError, match="rows.csv"):
        compare(a, b)
    (b / "new.csv").write_bytes(b"n\n")
    with pytest.raises(ValueError, match="inventory"):
        compare(a, b)
