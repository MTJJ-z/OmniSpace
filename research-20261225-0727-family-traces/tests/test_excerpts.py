"""The audit replay must be reproducible without committing packet or truth records."""

from homelearn.runtime import read, signature

from familytrace import RUNS
from familytrace.extended import EXTRA
from familytrace.integrated import cases
from familytrace.report import EVIDENCE
from familytrace.run import files
from familytrace.scenes import SCENES


def test_example_lineage_and_non_public_output():
    x = read(EVIDENCE / "excerpts.json")
    assert x["source"] == files(("extended", "scenes"))
    assert x["batch"] == read(EVIDENCE / "integrated.json")["summary"]["tag"]
    assert x["rows"] == len(SCENES) + len(EXTRA)
    assert set(x["anchors"]) == set(EXTRA)
    years = {c.key: c.days for c in cases("audit")}
    for anchor in x["anchors"].values():
        assert 0 < anchor["minute"] < years[anchor["home"]] * 1440
    # Runs are optional on a checkout. If present, check the full file, including all messages.
    path = RUNS / "diagnostics" / "scenes.json"
    if path.is_file():
        data = read(path)
        assert signature(data) == x["checksum"]
        assert [s["key"] for s in data["scenes"]] == [*SCENES, *EXTRA]
        expected = read(EVIDENCE / "events.json")["anchors"] | x["anchors"]
        for scene in data["scenes"]:
            assert expected[scene["key"]] == {"home": scene["home"], "minute": scene["anchor"]}
            length = scene["last"] + 1 - scene["first"]
            for signal in scene["channels"]:
                assert len(signal["truth"]) == length
                times = [p[0] for p in signal["packets"]]
                assert times == sorted(times)
                assert all(t < 60 * (scene["last"] + 1) for t in times)
                assert signal["installed"] or not times
