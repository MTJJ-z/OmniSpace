"""Code bundled with an isolated HA trial and the accompanying result check."""

from hashlib import sha256
from pathlib import Path

from .bed_trial.gate import WINDOW

COMPONENT = Path(__file__).resolve().parent / "bed_trial"
FILES = ("__init__.py", "gate.py", "receipt.py", "manifest.json", "services.yaml")


def source_digest(*, feedback=False):
    files = (*FILES, "trace.py") if feedback else FILES
    return {name: sha256((COMPONENT / name).read_bytes()).hexdigest() for name in files}


def check_closure(row):
    """An expired observer and a sealed one must both reject a later read."""
    closure = row.get("closure")
    assert closure and set(closure) == {"seal", "at", "after"}
    last = row["events"][-1]
    assert last["at"] <= closure["at"] <= row["ended"]
    assert closure["after"] == {"result": "not_current"}
    seal = closure["seal"]
    if last["kind"] == "deadline":
        assert seal == {"result": "not_current"}
        proof = last["proof"]
        assert set(proof) == {"result", "at", "due"} and proof["result"] == "closed"
        first = next(x for x in row["reviews"] if x["result"] == "sent")
        assert proof["due"] == first["at"] + WINDOW
        assert proof["due"] <= row["deadline"] <= proof["at"] <= last["at"]
        assert not last["states"]
    else:
        assert set(seal) == {"result", "at"} and seal["result"] == "sealed"
        assert last["at"] <= seal["at"] <= closure["at"]
    for review in row["reviews"]:
        if review["result"] == "duplicate":
            assert set(review) == {"result", "at"}
