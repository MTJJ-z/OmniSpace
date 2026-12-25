import numpy as np
import pyarrow as pa
import pytest

from homelearn.channels import Channel
from homelearn.contracts import DAY
from homelearn.observations import Timeline
from homelearn.view import build
from homelearn.view.pack import decoded, encoded, packet, sampled


def test_packet_asof_ages_and_missing():
    tick = np.arange(DAY)
    received = tick.copy()
    received[1] += 3
    data = Timeline(
        {"living.air.temp": Channel("°C", 10, 1)},
        pa.table(
            {"tick": tick, "received": received, "living.air.temp": [271, 301, *([None] * (DAY - 2))]}
        ),
    )
    record = sampled(data, np.arange(4))["living.air.temp"]
    assert record[:3] == ["°C", 10, 1]
    assert record[3][:3] == [271] * 3
    assert record[4] == [0, 1, 2, -1]
    assert decoded(encoded(record)) == record
    assert encoded(record) == encoded(record)


def test_standalone_preserves_population_and_explicit_replay_selection(monkeypatch, tmp_path):
    monkeypatch.setattr(build, "SITE", tmp_path)
    group = {
        "initial": "H02",
        "common": {"panel": ["H01", "H02"]},
        "homes": {"H01": {}, "H02": {}},
        "totals": {"frames": 42},
    }
    for suffix in ("", ".truth"):
        token = "year/H02" + suffix
        packet(tmp_path / "data" / (token + ".js"), token, {"key": token})
    settings, files = build.portable({"year": group}, 1)
    assert set(files) == {"year/H02", "year/H02.truth"}
    assert list(settings["year"]["homes"]) == ["H02"]
    assert settings["year"]["totals"] == group["totals"]
    assert len(group["homes"]) == 2
    assert decoded(files["year/H02"]) == {"key": "year/H02"}
    with pytest.raises(ValueError):
        build.portable({"year": group}, 0)
    packet(tmp_path / "data/year/H02.js", "wrong", {})
    with pytest.raises(ValueError, match="bad export"):
        build.portable({"year": group}, 1)


def test_export_escapes_embedded_markup(tmp_path):
    dest = tmp_path / "example.html"
    build.render_index({"danger": "</script><script>malformed</script>"}, dest)
    assert "<script>malformed" not in dest.read_text(encoding="utf8")
