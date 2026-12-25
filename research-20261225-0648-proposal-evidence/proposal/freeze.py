"""Lock source and model before scoring any independent households."""

import hashlib
from pathlib import Path

from homelearn.runtime import read, save, signature

from . import EVIDENCE, ROOT, RUNS, UPSTREAM

MANIFEST = EVIDENCE / "freeze.json"
MODULES = (
    "__init__",
    "learner",
    "policy",
    "metrics",
    "scoring",
    "panel",
    "train",
    "evaluate",
    "closed",
    "diagnostics",
    "freeze",
)


def normalized(path: Path):
    return hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()


def current():
    files = [ROOT / "proposal" / (name + ".py") for name in MODULES]
    files.append(EVIDENCE / "model.json")
    files.append(ROOT / "protocol.json")
    return {
        "study": {p.relative_to(ROOT).as_posix(): normalized(p) for p in files},
        "upstream": signature(
            [
                (p.relative_to(UPSTREAM).as_posix(), normalized(p))
                for p in sorted((UPSTREAM / "homelearn").rglob("*.py"))
            ]
        ),
    }


def check():
    expected = read(MANIFEST)
    if current() != expected:
        raise ValueError("model, study protocol or code differs from frozen version")
    return signature(expected)


if __name__ == "__main__":
    if not MANIFEST.exists():
        save(EVIDENCE / "model.json", read(RUNS / "fit/model.json"))
        save(MANIFEST, current())
    print(check())
