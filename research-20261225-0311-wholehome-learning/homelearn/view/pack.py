"""Export one household at a time. The hidden profile lives in a separate opt-in packet."""

import gzip
import json
from base64 import b64decode, b64encode

import numpy as np
import pyarrow.parquet as pq

from homelearn.contracts import DAY
from homelearn.loop import read_trace
from homelearn.observations import Timeline
from homelearn.prepare import path_at
from homelearn.runtime import RUNS, encode, read, save, signature, source_signature, writing
from homelearn.storage import Public, intact, inventory
from homelearn.studies.windows import History

SITE = RUNS / "explorer"
WAVE = ("bedroom.air.temp", "outside.station.temp", "bedroom.ac.watts", "bedroom.air.rh")
TRACE_FIELDS = (
    "version",
    "action",
    "target",
    "trial",
    "candidate",
    "candidate_target",
    "origin",
    "known_mode",
    "known_target",
    "reply",
    "next_version",
    "tested",
    "precision",
    "adoption",
    "kwh",
)


def encoded(payload):
    return b64encode(gzip.compress(encode(payload).encode("utf8"), compresslevel=3, mtime=0)).decode(
        "ascii"
    )


def decoded(string):
    return json.loads(gzip.decompress(b64decode(string)))


def packet(path, token, payload):
    with writing(path) as tmp:
        tmp.write_text(
            "window.receive(" + encode(token) + ",'" + encoded(payload) + "');", encoding="utf8"
        )


def sampled(data, at):
    snapshot = data.snapshot(at)
    rows = {}
    for name, ch in data.schema.items():
        values, age = snapshot.latest(name, with_age=True)
        rows[name] = [
            ch.unit,
            ch.scale,
            ch.every,
            np.where(np.isfinite(values), np.rint(values * ch.scale), -2147483648).astype("i4").tolist(),
            np.where(np.isfinite(age), age, -1).astype("i2").tolist(),
        ]
    return rows


def wave(data):
    return {
        k: np.where(np.isfinite(data.unpack(k)), np.rint(data.unpack(k) * data.schema[k].scale), -32768)
        .astype("i2")
        .reshape(-1, DAY)
        .tolist()
        for k in WAVE
    }


def compress_days(trace):
    return {
        "days": [
            [round(v, 5) if isinstance(v, float) else v for v in (row[k] for k in TRACE_FIELDS)]
            for row in trace["days"]
        ],
        "versions": trace["versions"],
        "journal": trace["journal"],
        "interventions": {
            str(r["day"]): {
                "tick": r["tick"],
                "temperature": [round(v, 2) for v in r["temperature"]],
                "power": r["power"],
                "mode": r["mode"],
                "target": r["target"],
            }
            for r in trace["interventions"]
        },
    }


def forecasts(base, key):
    table = pq.read_table(
        base / "studies" / "main" / "forecasts" / (key + ".parquet"), use_threads=False
    )
    by_task = {}
    for r in table.to_pylist():
        task = by_task.setdefault(
            r["task"],
            {"train": r["train_days"], "test": r["test_days"], "actual": r["actual"], "models": {}},
        )
        task["models"][r["model"]] = {
            "values": [round(v, 6) for v in r["prediction"]],
            "fallback": r["fallback"],
            "loss": r["loss"],
        }
    return by_task


def describe(cohort, key):
    folder = cohort.path / "sealed" / key
    profile = read(folder / "profile.json")["profile"]
    rows = pq.read_table(
        folder / "outcomes.parquet", columns=["mode", "target", "duration"], use_threads=False
    )
    # The alternate generator uses a different mapping. Never display a dormant archetype as causal.
    return {
        "key": key,
        "cohort": cohort.name,
        "climate": profile["climate"],
        "trait": profile["trait"] if cohort.generator == "standard" else "adaptive",
        "change": profile["change"],
        "shift": profile["shift"],
        "fickle": profile["fickle"],
        "wish": rows.to_pylist(),
    }


def one(job):
    cohort, index, plans, uid = job
    key = cohort.key(index)
    base = SITE / "data" / cohort.name
    path = base / (key + ".js")
    hidden = base / (key + ".truth.js")
    marker = cohort.path / "viewer" / (key + ".json")
    if marker.exists():
        old = read(marker)
        if old["id"] == uid and intact(base, old["files"]):
            return old, True
    source = Public.for_home(cohort, index)
    meta = source.describe()
    panel = History.load(path_at(cohort, index)).data
    data = Timeline.load(source)
    at = np.where(panel["tick"] >= 0, panel["tick"], panel["day"] * DAY + 114)
    document = {
        "key": key,
        "cohort": cohort.name,
        "home": meta["home"],
        "at": at.tolist(),
        "eligible": panel["eligibility"].tolist(),
        "labels": panel["label_status"].tolist(),
        "reached": panel["reach_state"].tolist(),
        "readings": sampled(data, at),
        "wave": wave(data),
        "predictions": forecasts(cohort.path, key),
        "plans": {},
    }
    index_data = {}
    for name, directory in plans.items():
        folder = cohort.path / "loops" / directory
        trace = read_trace(folder, key)
        document["plans"][name] = compress_days(trace)
        choices = [r for r in trace["days"] if r["reply"]]
        index_data[name] = {
            "choices": [[r["day"], r["reply"]] for r in choices],
            "actions": len(trace["interventions"]),
        }
    packet(path, cohort.name + "/" + key, document)
    packet(hidden, cohort.name + "/" + key + ".truth", describe(cohort, key))
    out = {"key": key, "id": uid, "files": inventory(base, [path, hidden]), "plans": index_data}
    save(marker, out)
    return out, False


def packet_identity(cohort, plans):
    return signature(
        [
            source_signature("view/pack.py"),
            read(cohort.path / "examples.json")["content"],
            read(cohort.path / "studies" / "main" / "finished.json")["forecasts"],
            {
                k: read(cohort.path / "loops" / name / "finished.json")["result"]
                for k, name in plans.items()
            },
        ]
    )
