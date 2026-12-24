"""Write-once, staged protocol. The guard protects against mistakes, not a local attacker."""

from __future__ import annotations

from pathlib import Path

from ..asking.ledger import arrays, fingerprint, read, save_arrays, write
from ..d2 import ledger as original
from ..d2.population import Observed, Oracle, check_log, check_oracle
from . import policy, population, score

STAGES = ("seal", "plan", "estimate", "reveal")
TABLES = {"stream": population.Stream, "log": Observed, "hidden": Oracle, "choices": policy.Plans}
PROJECT = Path(__file__).resolve().parents[2]
FILES = (
    "__init__.py",
    "__main__.py",
    "README.md",
    "population.py",
    "policy.py",
    "score.py",
    "audit.py",
    "run.py",
)
PROTOCOL = "ff131ee804101c95c7aaee3d5ed0bba90ca96bd66c2eb914695a95d0cf35f663"


def version(pilot):
    previous = original.stamp(pilot)
    files = {
        f"experiments/eligible/{name}": fingerprint(Path(__file__).parent / name) for name in FILES
    }
    if files["experiments/eligible/README.md"] != PROTOCOL:
        raise ValueError("预先提交的协议变更")
    seeds = population.PILOT if pilot else population.FORMAL
    models = {str(s): population.Cohort(s, "new").model for s in seeds}
    return dict(
        experiment="eligible-reviews/1",
        pilot=pilot,
        protocol=PROTOCOL,
        runtime=previous["runtime"],
        code=previous["code"] | files,
        weights={str(m): policy.model_hash(m) for m in models.values()},
        pairs=models,
        groups=list(population.GROUPS),
    )


class Study:
    def __init__(self, root, pilot=False):
        self.root = Path(root)
        if self.root.is_symlink():
            raise ValueError("实验目录不能是符号链接")
        self.pilot = pilot
        self.seeds = population.PILOT if pilot else population.FORMAL
        self.index = {}
        self.stage = None

    def _names(self, stage):
        def generate(keys):
            return {
                self.name(seed, g, k) for seed in self.seeds for g in population.GROUPS for k in keys
            }

        if stage == "seal":
            return generate(("stream", "log", "hidden"))
        if stage == "plan":
            return generate(("choices",))
        if stage == "estimate":
            return {"observed.json", "decision.json"}
        if stage == "reveal":
            return {"simulation.json"}
        raise ValueError("分区无效")

    @staticmethod
    def name(seed, group, kind):
        return f"data/{seed}/{group}/{kind}.npz"

    def open(self, stage):
        if stage not in (*STAGES, "verify"):
            raise ValueError("阶段无效")
        self.stage = None
        self.index = {}
        stamp = self.root / "version.json"
        if stage == "seal":
            if self.root.exists() and not stamp.exists() and any(self.root.iterdir()):
                raise ValueError("请使用空目录")
            write(stamp, version(self.pilot))
        if not stamp.is_file() or read(stamp) != version(self.pilot):
            raise ValueError("协议、输入源、版本或运行环境不匹配")
        self.previous = fingerprint(stamp)
        for name in STAGES:
            if name == stage:
                break
            path = self.root / f"locked-{name}.json"
            if not path.is_file():
                raise ValueError("必须依序执行，缺少 " + name)
            row = read(path)
            if (
                row["stage"] != name
                or row["parent"] != self.previous
                or set(row["files"]) != self._names(name)
            ):
                raise ValueError("前一阶段记录不同步")
            self.index.update(row["files"])
            self.previous = fingerprint(path)
        self.stage = stage

    def finish(self, files):
        if set(files) != self._names(self.stage):
            raise ValueError("分区不完整")
        if read(self.root / "version.json") != version(self.pilot):
            raise ValueError("运行时实现有变化")
        return write(
            self.root / f"locked-{self.stage}.json",
            dict(stage=self.stage, parent=self.previous, files=files),
        )

    def load(self, seed, group, kind):
        name = self.name(seed, group, kind)
        allowed = {
            "plan": ("stream",),
            "estimate": ("stream", "choices", "log"),
            "reveal": tuple(TABLES),
            "verify": tuple(TABLES),
        }.get(self.stage, ())
        if kind not in allowed or name not in self.index:
            raise ValueError("该阶段无权读取此表")
        return TABLES[kind](**arrays(self.root / name, self.index[name]))

    def checked(self, name):
        if name not in self.index or fingerprint(self.root / name) != self.index[name]:
            raise ValueError("结果校验失败 " + name)
        return read(self.root / name)

    def save(self, files, seed, group, kind, obj):
        name = self.name(seed, group, kind)
        if name not in self._names(self.stage):
            raise ValueError("本阶段不能产生此表")
        files[name] = save_arrays(self.root / name, obj.export())

    def seal(self):
        self.open("seal")
        files = {}
        for seed in self.seeds:
            for group in population.GROUPS:
                cohort = population.Cohort(seed, group)
                data = population.generate(cohort)
                for key, table in zip(("stream", "log", "hidden"), data, strict=True):
                    self.save(files, seed, group, key, table)
        return self.finish(files)

    def plan(self):
        self.open("plan")
        files = {}
        for seed in self.seeds:
            model = policy.frozen(population.Cohort(seed, "new").model)
            for group in population.GROUPS:
                stream = self.load(seed, group, "stream")
                population.check(stream, population.Cohort(seed, group))
                self.save(files, seed, group, "choices", policy.decide(stream, model))
        return self.finish(files)

    def parts(self, group):
        result = []
        for seed in self.seeds:
            stream, plans, log = (self.load(seed, group, k) for k in ("stream", "choices", "log"))
            population.check(stream, population.Cohort(seed, group))
            policy.validate(stream, plans)
            check_log(stream.passed(), log)
            row = (seed, stream, plans, log)
            if self.stage == "reveal":
                hidden = self.load(seed, group, "hidden")
                check_oracle(log, hidden)
                row += (hidden,)
            result.append(row)
        return result

    def estimate(self):
        self.open("estimate")
        report = {group: score.evaluate(self.parts(group)) for group in population.GROUPS}
        selection = score.conclusion(report["new"])
        return self.finish(
            {
                "observed.json": write(self.root / "observed.json", report),
                "decision.json": write(self.root / "decision.json", selection),
            }
        )

    def reveal(self):
        self.open("reveal")
        report = self.checked("observed.json")
        if self.checked("decision.json") != score.conclusion(report["new"]):
            raise ValueError("主对比已变更")
        from .audit import inspect

        results = {g: inspect(self.parts(g), report[g]) for g in population.GROUPS}
        return self.finish({"simulation.json": write(self.root / "simulation.json", results)})

    def verify(self):
        self.open("verify")
        for name, sha in self.index.items():
            if fingerprint(self.root / name) != sha:
                raise ValueError("文件与记录不一致 " + name)
        return self.previous
