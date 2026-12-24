"""Code bundled with an isolated HA trial and the accompanying result check."""

from hashlib import sha256
from pathlib import Path

COMPONENT = Path(__file__).resolve().parent / "bed_trial"
FILES = ("__init__.py", "gate.py", "receipt.py", "manifest.json", "services.yaml")


def source_digest(*, feedback=False):
    files = (*FILES, "trace.py") if feedback else FILES
    return {name: sha256((COMPONENT / name).read_bytes()).hexdigest() for name in files}
