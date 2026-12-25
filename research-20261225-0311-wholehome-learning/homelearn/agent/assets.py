"""Verified local Windows CPU inference assets. Network access is explicit and one-time."""

import shutil
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

from homelearn.models.weights import STORAGE, Artifact
from homelearn.runtime import digest, read, save, writing

QWEN = Artifact(
    "Qwen/Qwen3-1.7B-GGUF",
    "90862c4b9d2787eaed51d12237eafdfe7c5f6077",
    "Qwen3-1.7B-Q8_0.gguf",
    "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
)
RELEASE = "b13710"
ZIP = f"llama-{RELEASE}-bin-win-cpu-x64.zip"
SHA = "bcb60afc6f5d6ef4bb534fc150429d91862a2d1596aa6a7994a03464664593b8"
URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/{ZIP}"
BINDIR = STORAGE / RELEASE


def fetch_engine():
    dest = STORAGE / ZIP
    STORAGE.mkdir(exist_ok=True)
    if not dest.exists():
        with writing(dest) as tmp:
            with (
                urlopen(Request(URL, headers={"User-Agent": "HomeLearn/1"}), timeout=90) as src,
                tmp.open("wb") as out,
            ):
                shutil.copyfileobj(src, out)
            if digest(tmp) != SHA:
                raise ValueError("incorrect engine archive")
    if digest(dest) != SHA:
        raise ValueError("corrupt engine")
    hashes = {}
    with ZipFile(dest) as bundle:
        for item in bundle.infolist():
            name = Path(item.filename).name
            if item.is_dir() or (name != "llama-server.exe" and not name.lower().endswith(".dll")):
                continue
            dest_file = BINDIR / name
            with writing(dest_file) as tmp:
                with bundle.open(item) as src, tmp.open("wb") as out:
                    shutil.copyfileobj(src, out)
            hashes[name] = digest(dest_file)
    if "llama-server.exe" not in hashes:
        raise ValueError("server missing")
    save(BINDIR / "checks.json", hashes)
    return engine()


def engine():
    hashes = read(BINDIR / "checks.json")
    for name, expected in hashes.items():
        if digest(BINDIR / name) != expected:
            raise ValueError(f"engine file changed: {name}")
    return BINDIR / "llama-server.exe"


if __name__ == "__main__":
    print(fetch_engine(), flush=True)
    print(QWEN.fetch(), flush=True)
