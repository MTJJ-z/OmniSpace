"""Read-only browser inspection of a frozen, synthetic research cohort."""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import room_channels as c
from . import room_graph as g
from . import room_runtime as rt

DATA = Path(__file__).resolve().parents[1] / "data/rooms"
CHECKSUM = "73c3e19170473af77816c1894ab16b48a974c4544e97287ec5aa98b241d85419"
MODS = {
    "full": None,
    "occupied": (g.slot(0, "bath_occupied"), 1, c.OK),
    "empty": (g.slot(0, "bath_occupied"), 0, c.OK),
    "no_presence": (g.slot(0, "bath_occupied"), None, c.OFFLINE),
    "flow": (g.slot(0, "water"), 1, c.OK),
    "cold": (g.slot(0, "temperature"), 15, c.OK),
    "steam": (g.slot(0, "humidity"), 96, c.OK),
    "other": (g.slot(1, "water"), 1, c.OK),
    "stop_tv": (g.slot(2, "playing"), 0, c.OK),
    "low": (g.slot(0, "power"), 305, c.OK),
    "high": (g.slot(0, "power"), 1680, c.OK),
    "unknown": (g.slot(0, "heating"), None, c.CONFLICT),
    "off": (g.slot(0, "heating"), 0, c.OK),
}
PARTS = ("test_time", "test_new")
LOADS = ("main", "shifted", "cycling")


def variant(name):
    return name.removesuffix("_varied")


@lru_cache(maxsize=48)
def checked(path, sha):
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError("缺少本地实验文件") from exc
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("本地实验文件校验失败")
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def glimpse(obs, case, typical, edit):
    # Copy rows before a what-if edit. Neither an edited value nor a masked
    # evidence flag should ever affect another visitor or a restored snapshot.
    rows = [[item.copy() for item in row] for row in obs["cases"][case]["rows"]]
    if edit not in MODS:
        raise ValueError("无法模拟该观测")
    if MODS[edit] is not None:
        channel, value, status = MODS[edit]
        if typical and channel in c.MASKED:
            raise ValueError("典型任务不能编辑已遮住的通道")
        rows[channel][-1] = [value, 0 if status == c.OK else None, status]
    if typical:
        for j in c.MASKED:
            rows[j] = None
    layout = obs["cases"][case]["layout"]
    return rows, rt.Context.encode(layout, rows, typical=typical)


def detail(trace):
    if trace is None:
        return None
    graph = trace["graph"]

    def coefficients(values):
        return [[round(t, 8) for t in row] for row in values]

    return dict(
        unit=trace["unit"],
        nodes=graph.members,
        links=graph.links,
        edges=graph.edges,
        weights=[coefficients(matrix) for matrix in (trace["fixed"], *trace["layers"])],
    )


@dataclass(frozen=True)
class Archive:
    base: Path
    checksum: str
    pilot: bool = False

    def catalog(self):
        meta = checked(self.base / "manifest.json", self.checksum)
        if (
            meta["schema"] != c.SCHEMA
            or meta["pilot"] != self.pilot
            or tuple(meta["cuts"]) != g.CUTS
            or meta["files"]["report"] != meta["scores"]
        ):
            raise ValueError("实验版本不匹配")
        return meta

    def read(self, name):
        meta = self.catalog()
        if name not in meta["files"]:
            raise ValueError("没有该组资料")
        return checked(self.base / (name + ".json.gz"), meta["files"][name])

    def menu(self):
        m = self.catalog()
        return {k: v for k, v in m.items() if k != "files"} | dict(
            roles=c.ROLES,
            zones=c.ZONES,
            units=c.UNITS,
            tasks=c.TASKS,
            frames=c.OFFSETS,
            status=c.STATUS,
            masked=c.MASKED,
            relations=g.RELATIONS,
            graphs=[
                k
                for k in m["arms"]
                if variant(k) in g.NEURAL and variant(k) not in ("dense", "object_local")
            ],
            singles=g.SINGLES,
            groups=g.GROUPS,
            mods=MODS,
        )

    def timings(self):
        meta = self.catalog()
        if "timings" not in meta["files"]:
            return None
        doc = self.read("timings")
        if (
            doc["selection"] != meta["selection"]
            or doc["graph"] != meta["graph"]
            or doc["pilot"] != self.pilot
        ):
            raise ValueError("计时与模型版本不匹配")
        return doc

    def aggregate(self, part, load):
        if part not in PARTS or load not in LOADS:
            raise ValueError("未知的留出组或电路")
        r = self.read("report")
        cohort = r["groups"][part]
        return dict(
            homes=cohort["homes"],
            nights=cohort["nights"],
            seeds=r["seeds"],
            selection=r["selection"],
            cost=r["cost"],
            timings=self.timings(),
            part=part,
            load=load,
            results={k: cases[load] for k, cases in cohort["results"].items()},
            contrasts={k: cases[load] for k, cases in cohort["contrasts"].items()},
        )

    def masks(self, part):
        if part not in PARTS:
            raise ValueError("未知的留出组")
        r = self.read("report")
        h = r["groups"][part]
        arms = h["interventions"]
        return dict(
            part=part,
            homes=h["homes"],
            nights=h["nights"],
            seeds=r["seeds"],
            shadow=r["selection"]["shadow"],
            timing=(self.timings() or {}).get("shadow"),
            cost=r["cost"]["cut_latency"],
            interventions=arms,
            ablations=h["ablations"],
            diagnostics={k: {case: v["all"] for case, v in h["results"][k].items()} for k in arms},
        )

    def run(self, arm, ctx, cut=None):
        try:
            model = self.read("model-" + arm)
            if model["seed"] != self.catalog()["first_seed"] or model["name"] != variant(arm):
                raise ValueError("参数和模型不一致")
            return rt.infer(model, ctx, cut)
        except (ArithmeticError, KeyError, TypeError, ValueError, IndexError):
            # Compare only other intact arms. A missing model is never a zero.
            return None, None

    def play(self, mode, index, case, task, arm, cut, edit):
        menu = self.menu()
        if (
            mode not in ("play", "check")
            or index not in {str(j) for j in range(1, menu["rows"] + 1)}
            or arm not in menu["graphs"]
            or cut not in ("base", *g.CUTS)
            or case not in menu["cases"]
            or task not in c.TASKS
            or edit not in MODS
        ):
            raise ValueError("示例条件无效")
        if mode == "check" and edit != "full":
            raise ValueError("修改的观测没有对应实况")
        j = int(index) - 1
        example = self.read("observed")[j]
        rows, ctx = glimpse(example, case, task == "typical", edit)
        scores = {}
        original = None
        for k in menu["arms"]:
            value, trace = self.run(k, ctx)
            scores[k] = value
            if k == arm:
                original = detail(trace)
        masked, matrix = self.run(arm, ctx, cut) if cut != "base" else (None, None)
        result = dict(
            item=j + 1,
            case=case,
            task=task,
            arm=arm,
            cut=cut,
            edit=edit,
            layout=ctx.layout,
            original=example["original"],
            rows=rows,
            scores=scores,
            graph=original,
            masked=masked,
            graph_after=detail(matrix),
        )
        # No branch evaluation or truth read occurs on the prediction request.
        if mode == "check":
            result["observed"] = self.read("outcomes")[j][task]
        return result

    def route(self, parts):
        match parts:
            case []:
                return self.menu()
            case ["results", part, load]:
                return self.aggregate(part, load)
            case ["masks", part]:
                return self.masks(part)
            case ["parity"]:
                return self.read("parity")
            case [mode, index, case, task, arm, cut, edit]:
                return self.play(mode, index, case, task, arm, cut, edit)
            case _:
                raise ValueError("未知的实验选项")


ACTIVE = Archive(DATA, CHECKSUM)
