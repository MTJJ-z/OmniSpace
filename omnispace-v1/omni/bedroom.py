"""Synthetic home, explicit scoped grants and a deterministic task planner."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Literal

from .world import MASTER, Binding, Fact, Graph, Sample, residence, with_devices

START = 1798027200  # 20:00 Asia/Shanghai, simulated clock
GOAL = 26
LOW, HIGH = 25, 27
ACTIVE = ("ask_room", "ask_target", "confirm", "ready", "tracking")
CONFIRM_TTL = 60
COMMAND = "set_heat"
AC = "ha/ac-01"
THERM = "ha/master-temp"
PIR = "ha/master-presence"
BINDING_ERRORS = {
    "stale": "已过期",
    "missing": "缺测",
    "unverified": "身份未核实",
    "unsampled": "没有采样时间",
    "conflict": "不同读数冲突",
    "assumed": "仅有推定值",
    "invalid": "读数或单位无效",
}
PERMISSIONS = ("observe", "confirm", "auto")
DEVICES = ("verified", "offline", "ir", "ambiguous", "absent", "unknown", "already_on")
QUALITIES = ("valid", "stale", "missing", "conflict", "assumed", "unsampled", "unverified")
OCCUPANCY = ("empty", "occupied", "unknown", "stale", "conflict", "assumed")
RESPONSES = ("normal", "manual", "silent", "cold", "temperature_only", "wrong", "ir_only")


@dataclass(frozen=True)
class Scenario:
    temperature: float = 22
    quality: str = "valid"
    occupancy: str = "empty"
    device: str = "verified"
    permission: str = "observe"
    room: str = MASTER
    response: str = "normal"
    minutes: int = 15
    lower: int = LOW
    upper: int = HIGH
    paused: bool = False
    hold: bool = False
    member: str = "U"

    def __post_init__(self):
        for name, choices in (
            ("quality", QUALITIES),
            ("occupancy", OCCUPANCY),
            ("device", DEVICES),
            ("permission", PERMISSIONS),
            ("room", (MASTER, "")),
            ("response", RESPONSES),
            ("member", ("U", "V", "unknown")),
        ):
            if getattr(self, name) not in choices:
                raise ValueError("不支持的场景参数 " + name)
        if type(self.temperature) not in (int, float) or not 5 <= self.temperature <= 40:
            raise ValueError("温度须在 5–40 ℃")
        if not (
            type(self.lower) is int
            and type(self.upper) is int
            and 20 <= self.lower <= GOAL <= self.upper <= 32
        ):
            raise ValueError("舒适区须包含已授权的 26 ℃")
        if type(self.minutes) is not int or not 1 <= self.minutes <= 60:
            raise ValueError("跟踪时限须为 1–60 分钟")
        if type(self.paused) is not bool or type(self.hold) is not bool:
            raise ValueError("开关参数无效")


@dataclass(frozen=True)
class Permit:
    home: str
    member: str
    room: str
    node: str
    registry: tuple
    action: str
    setpoint: int
    mode: str
    revision: int
    version: int
    expires: int | float


@dataclass(frozen=True)
class Plan:
    task_id: str
    home: str
    member: str
    room: str
    node: str
    registry: tuple
    action: str
    setpoint: int
    mode: str
    grant_revision: int
    version: int
    expires: int | float


@dataclass(frozen=True)
class Decision:
    choice: Literal["ask_room", "skip", "comfortable", "confirm", "ready", "ask_target"]
    reason: str
    plan: Plan | None = None


@dataclass(frozen=True)
class Scene:
    graph: Graph
    temperature: Fact
    occupied: Fact
    ac_mode: Fact
    permit: Permit
    paused: bool
    now: int | float
    lower: int
    upper: int

    def evidence(self):
        return {
            "timestamp": self.now,
            "comfort": [self.lower, self.upper],
            "home": self.graph.home,
            "topology_version": self.graph.version,
            "temperature": asdict(self.temperature),
            "occupied": asdict(self.occupied),
            "mode": asdict(self.ac_mode),
            "permission": asdict(self.permit),
            "paused": self.paused,
            "targets": [asdict(b) for b in self.graph.targets(MASTER, COMMAND)],
        }


def house(settings: dict) -> Graph:
    cfg = Scenario(**settings["scenario"])
    key = settings["device_id"]
    nodes = {
        THERM: ("主卧独立温度计", MASTER),
        PIR: ("主卧占用探头", MASTER),
    }
    bindings = [
        Binding(
            THERM,
            "temperature",
            "sensor.master_thermometer",
            "virtual",
            "temp-01",
            "probe/t",
            target=MASTER,
            unit="°C",
            verified=cfg.quality != "unverified",
        ),
        Binding(
            PIR,
            "occupied",
            "binary_sensor.master_presence",
            "virtual",
            "pir-01",
            "probe/p",
            target=MASTER,
        ),
    ]
    if cfg.quality == "conflict":
        nodes["ha/temp2"] = ("窗边温度计", MASTER)
        bindings.append(
            Binding(
                "ha/temp2",
                "temperature",
                "sensor.temp2",
                "virtual",
                "temp-02",
                "probe/t2",
                target=MASTER,
                unit="°C",
            )
        )
    if cfg.occupancy == "conflict":
        nodes["ha/pir2"] = ("床侧占用探头", MASTER)
        bindings.append(
            Binding(
                "ha/pir2",
                "occupied",
                "binary_sensor.pir2",
                "virtual",
                "pir-02",
                "probe/p2",
                target=MASTER,
            )
        )
    if cfg.device != "absent":
        nodes[key] = ("主卧空调", MASTER)
        bindings.append(
            Binding(
                key,
                "mode",
                settings["entity"],
                "virtual",
                key[3:],
                "climate/" + key,
                actions=(COMMAND,),
                verifies=() if cfg.device == "ir" else ("mode", "setpoint"),
                online=settings["online"],
                verified=cfg.device != "unknown",
            )
        )
        if cfg.device != "ir":
            bindings.append(
                Binding(
                    key,
                    "setpoint",
                    settings["entity"],
                    "virtual",
                    key[3:],
                    "climate/" + key,
                    attribute="temperature",
                    unit="°C",
                    online=settings["online"],
                )
            )
    if cfg.device == "ambiguous":
        nodes["ha/other"] = ("备用空调", MASTER)
        bindings.append(
            Binding(
                "ha/other",
                "mode",
                "climate.other",
                "virtual",
                "other",
                "climate/other",
                actions=(COMMAND,),
                verifies=("mode", "setpoint"),
            )
        )
    return with_devices(residence(), settings["version"], nodes, bindings)


def reading(
    graph, entity, value, at, quality="valid", *, event_id=None, attribute="state", baseline=False
):
    b = graph.lookup(entity, attribute)
    observed = None if quality == "unsampled" else at - (b.ttl + 5 if quality == "stale" else 0)
    return asdict(
        Sample(
            event_id or f"{entity}/{attribute}/{at}",
            graph.home,
            graph.version,
            entity,
            b.registry,
            None if quality == "missing" else value,
            at,
            at,
            at,
            observed,
            b.unit,
            "assumed" if quality == "assumed" else "valid",
            attribute,
            baseline,
        )
    )


def setup(cfg: Scenario, now, revision):
    site = dict(
        scenario=asdict(cfg),
        version=revision,
        device_id=AC,
        entity="climate.master",
        paused=cfg.paused,
        online=cfg.device != "offline",
        samples=[],
    )
    graph = house(site)
    # Only the lab member U has a preset grant. It does not follow a replacement.
    permit = Permit(
        graph.home,
        "U",
        MASTER,
        AC,
        ("climate", "virtual", "ac-01"),
        COMMAND,
        GOAL,
        cfg.permission,
        revision,
        graph.version,
        now + 3600,
    )
    site["permit"] = asdict(permit)
    occ = "missing" if cfg.occupancy == "unknown" else cfg.occupancy
    initial = [
        ("sensor.master_thermometer", cfg.temperature, cfg.quality),
        ("binary_sensor.master_presence", cfg.occupancy == "occupied", occ),
    ]
    if cfg.quality == "conflict":
        initial.append(("sensor.temp2", cfg.temperature + 3, "valid"))
    if cfg.occupancy == "conflict":
        initial.append(("binary_sensor.pir2", True, "valid"))
    if cfg.device != "absent":
        initial.append((site["entity"], "heat" if cfg.device == "already_on" else "off", "valid"))
    site["samples"] = [reading(graph, k, v, now, q, baseline=True) for k, v, q in initial]
    return site


def inspect(site, now) -> Scene:
    graph = house(site)
    samples = [Sample(**r) for r in site["samples"]]
    permit = Permit(**(site["permit"] | {"registry": tuple(site["permit"]["registry"])}))
    return Scene(
        graph,
        graph.fact(samples, MASTER, "temperature", now),
        graph.fact(samples, MASTER, "occupied", now),
        graph.fact(samples, site["device_id"], "mode", now),
        permit,
        site["paused"],
        now,
        site["scenario"]["lower"],
        site["scenario"]["upper"],
    )


def propose(task, scene: Scene):
    if not task["room"]:
        return Decision("ask_room", "这次要准备哪个房间？需要你指定，不根据相邻关系猜测。")
    if task["room"] != MASTER:
        return Decision("skip", "本次授权只适用于主卧")
    if not scene.temperature.valid:
        return Decision(
            "skip", "温度" + BINDING_ERRORS.get(scene.temperature.validity, "不可用") + "，保持现状"
        )
    if scene.lower <= scene.temperature.value <= scene.upper:
        return Decision("comfortable", "室温已合适，保持现状")
    if scene.temperature.value > scene.upper:
        return Decision("skip", "室温偏高，仅允许制热，不启动制冷")
    if scene.paused:
        return Decision("skip", "设备自动化已暂停")
    if not scene.occupied.valid:
        return Decision(
            "skip", "占用" + BINDING_ERRORS.get(scene.occupied.validity, "未知") + "，无法确认无人"
        )
    if scene.occupied.value is not False:
        return Decision("skip", "主卧有人，仅允许无人时制热")
    targets = scene.graph.targets(task["room"], COMMAND)
    if task.get("selection"):
        targets = tuple(b for b in targets if b.node == task["selection"])
    if len(targets) > 1:
        return Decision("ask_target", "有多台空调，请先核实唯一目标及其授权")
    if not targets:
        return Decision("skip", "未找到具备制热能力的空调")
    b, permit = targets[0], scene.permit
    if not b.trusted or not b.online:
        return Decision("skip", "空调离线" if not b.online else "空调注册身份未核实")
    if not {"mode", "setpoint"} <= set(b.verifies):
        return Decision("skip", "单向红外无法核实模式和设定值，保留建议")
    if not scene.ac_mode.valid or scene.ac_mode.value != "off":
        return Decision("skip", "空调未确认关闭，避免覆盖当前操作")
    if (
        permit.mode not in ("confirm", "auto")
        or task["member"] == "unknown"
        or task["member"] != permit.member
        or permit.home != scene.graph.home
        or permit.room != task["room"]
        or permit.action != COMMAND
        or type(permit.setpoint) is not int
        or permit.setpoint != GOAL
        or type(permit.revision) is not int
        or permit.revision <= 0
        or type(permit.version) is not int
        or type(permit.expires) is not type(scene.now)
        or type(scene.now) not in (int, float)
        or (
            type(scene.now) is float
            and not (math.isfinite(scene.now) and math.isfinite(permit.expires))
        )
        or permit.version != scene.graph.version
        or permit.expires <= scene.now
        or permit.node != b.node
        or permit.registry != b.registry
    ):
        return Decision("skip", "仅观察，当前成员没有这台空调的制热授权")
    plan = Plan(
        task["id"],
        scene.graph.home,
        task["member"],
        task["room"],
        b.node,
        b.registry,
        COMMAND,
        GOAL,
        permit.mode,
        permit.revision,
        scene.graph.version,
        scene.now + CONFIRM_TTL,
    )
    reason = (
        f"主卧 {scene.temperature.value:g} ℃，低于 {scene.lower} ℃。无人且空调关闭，可制热到 {GOAL} ℃。"
    )
    return Decision("confirm" if permit.mode == "confirm" else "ready", reason, plan)
