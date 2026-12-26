import re

from view.nights import build, data


def test_examples_derived_from_audit_and_offline_scripts():
    x = data()
    sample, contrast = x["samples"]
    for row in (sample, contrast):
        assert len(set(t["actor"] for t in row["nights"])) > 1
        for key, limit in (("indoor", 2), ("outdoor", 4)):
            values = [t[key] for t in row["nights"]]
            assert max(values) - min(values) <= limit
    assert sample["inside"] <= 2 and sample["outside"] <= 4
    assert contrast["outside"] > 4
    markup = build()
    assert "/*evidence*/" not in markup and "/*script*/" not in markup
    assert all(row["home"] in markup for row in x["samples"])
    assert not re.search(r"(?:src|href)\s*=|fetch\(", markup)
