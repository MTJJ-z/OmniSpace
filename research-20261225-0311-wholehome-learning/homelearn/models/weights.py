"""Pinned Prior Labs TabPFN v2 checkpoints. Fetch explicitly, never during a benchmark."""

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
STORAGE = ROOT / ".weights"


@dataclass(frozen=True)
class Artifact:
    repo: str
    revision: str
    file: str
    sha256: str

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.file}"

    def checked(self, storage: Path = STORAGE) -> Path:
        path = storage / self.file
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}. Run python -m homelearn.models.weights first.")
        self.verify(path)
        return path

    def verify(self, path: Path):
        with path.open("rb") as fd:
            got = hashlib.file_digest(fd, "sha256").hexdigest()
        if got != self.sha256:
            raise ValueError(f"{path.name} does not match {self.repo}@{self.revision}")

    def fetch(self, storage: Path = STORAGE):
        storage.mkdir(parents=True, exist_ok=True)
        dest = storage / self.file
        if not dest.is_file():
            with tempfile.NamedTemporaryFile(dir=storage, delete=False) as fd:
                partial = Path(fd.name)
            try:
                req = Request(self.url, headers={"User-Agent": "OmniSpace-SyntheticResearch/1"})
                with urlopen(req, timeout=120) as src, partial.open("wb") as out:
                    shutil.copyfileobj(src, out)
                self.verify(partial)
                os.replace(partial, dest)
            finally:
                partial.unlink(missing_ok=True)
        return self.checked(storage)


V2 = {
    "classification": Artifact(
        "Prior-Labs/TabPFN-v2-clf",
        "275f19d2add9c2c0de38f9ebaded3856599fa2e7",
        "tabpfn-v2-classifier-v2_default.ckpt",
        "cf8c519c01eaf1613ee91239006d57b1c806ff5f23ac1aeb1315ba1015210e49",
    ),
    "regression": Artifact(
        "Prior-Labs/TabPFN-v2-reg",
        "02a44705ff7790b50cded404bc59adb94da456a1",
        "tabpfn-v2-regressor-v2_default.ckpt",
        "2ab5a07d5c41dfe6db9aa7ae106fc6de898326c2765be66505a07e2868c10736",
    ),
}

if __name__ == "__main__":
    for model in V2.values():
        print(model.fetch(), model.sha256, flush=True)
