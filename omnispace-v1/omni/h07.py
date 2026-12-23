"""The controlled H-07 fixture from the collection design. Every event is simulated."""

from __future__ import annotations

from datetime import UTC, datetime

from .journal import Collector, Grant
from .world import BATH, LIVING, Binding, Sample, project, seed, with_devices

START = int(datetime(2026, 12, 14, 13, tzinfo=UTC).timestamp())  # 21:00 China time
REPLY = 12 * 3600 + 600
HEATER = "ha/bath-heater"
TV = "ha/tv"
CASES = (
    "helpful",
    "bothered",
    "unanswered",
    "read",
    "not_sent",
    "failed",
    "quiet",
    "not_run",
    "gap",
    "revoked",
)
TRACKS = {
    "media_player.tv": (TV, "playing", "tv/play", None, None),
    "binary_sensor.living": ("ha/living-pir", "occupied", "living/motion", LIVING, None),
    "switch.bath_heat": (HEATER, "heating", "heater/heat", None, None),
    "sensor.bath_power": (HEATER, "power", "heater/heat", None, "W"),
    "binary_sensor.bath_panel": (HEATER, "light", "heater/heat", None, None),
    "sensor.independent": ("ha/meter", "power", "independent/meter", None, "W"),
    "switch.bath_drying": (HEATER, "drying", "heater/dryer", None, None),
    "switch.bath_vent": (HEATER, "vent", "heater/vent", None, None),
    "binary_sensor.bath": ("ha/bath-pir", "occupied", "bath/motion", BATH, None),
    "binary_sensor.water": ("ha/pipe", "water", "bath/flow", BATH, None),
    "sensor.bath_rh": ("ha/climate", "humidity", "probe/rh", BATH, "%"),
    "sensor.bath_t": ("ha/climate", "temperature", "probe/t", BATH, "°C"),
}


def living_graph(home="H-07", version=1):
    inventory = {}
    bindings = []
    for i, (entity, (node, key, source, target, unit)) in enumerate(TRACKS.items()):
        inventory[node] = (node, LIVING if node in (TV, "ha/living-pir") else BATH)
        bindings.append(
            Binding(
                node,
                key,
                entity,
                "virtual",
                f"channel-{i}",
                source,
                ttl=150,
                unit=unit,
                target=target,
                derived=entity == "binary_sensor.bath_panel",
            )
        )
    return with_devices(project(home, version, seed()), version, inventory, bindings)


def consent(graph, id="h07", member="U", purposes=("replay", "state", "goal", "policy"), extra=()):
    return Grant(
        id,
        graph.home,
        member,
        (LIVING, BATH),
        tuple(b.address for b in graph.bindings) + tuple(extra),
        purposes,
        START - 3600,
        START + 86400 * 30,
    )


def sample(
    graph, entity, value, at, *, event=None, baseline=False, late=0, visibility=0, attribute="state"
):
    b = graph.lookup(entity, attribute)
    return Sample(
        event or f"{entity}/{at}",
        graph.home,
        graph.version,
        entity,
        b.registry,
        value,
        at,
        at + late,
        at + late + visibility,
        at,
        b.unit,
        attribute=attribute,
        baseline=baseline,
    )


def publish(c, g, now, *, on, playing=True, baseline=False, rh=71):
    for address, value in zip(
        TRACKS,
        (
            playing,
            playing,
            on,
            1180 if on else 0,
            on,
            1184 if on else 4,
            False,
            True,
            False,
            False,
            rh,
            24,
        ),
        strict=True,
    ):
        c.ingest(sample(g, address, value, now, baseline=baseline))


def build(path, case="helpful"):
    if case not in CASES:
        raise ValueError("未知回放分支")
    g = living_graph()
    scope = consent(g)
    now = START - 600
    with Collector(path, scope, lambda: now) as c:
        c.bind(g, now)
        now = START - 300
        publish(c, g, now, on=True, playing=False, baseline=True, rh=78)
        now = START
        publish(c, g, now, on=True)
        if case == "not_run":
            c.freeze("H-07", "D1", now, "tv_playing")
        else:
            c.freeze(
                "H-07",
                "D1",
                now,
                "tv_playing",
                {"wait": "eligible", "quiet": "eligible", "remind": "uncertain"},
                "wait",
                1,
            )
        now = START + 300
        publish(c, g, now, on=True, rh=65)
        if case == "not_run":
            c.freeze("H-07", "D2", now, "check")
        else:
            c.freeze(
                "H-07",
                "D2",
                now,
                "check",
                {"remind": "eligible", "quiet": "eligible"},
                "quiet" if case == "quiet" else "remind",
                1,
            )
            if case != "quiet":
                delivery = {"not_sent": "not_sent", "failed": "failed", "read": "read"}.get(
                    case, "delivered"
                )
                c.interaction("D2", "N2", now, delivery)
        now = START + 600
        if case == "gap":
            c.gap("disconnect", START + 330, now)
        else:
            publish(c, g, now, on=True, rh=60)
        now = START + 720
        publish(c, g, now, on=False, rh=58)
        if case in ("helpful", "bothered", "revoked"):
            now = START + REPLY
            c.feedback(
                "R2",
                "N2",
                now,
                "U",
                rating="bothered" if case == "bothered" else "helpful",
                goal="keep" if case == "bothered" else "off",
                actor="member" if case != "bothered" else "unknown",
            )
            if case == "revoked":
                now += 60
                c.feedback("R3", "N2", now, "U", rating="withdrawn", replaces="R2")
    return scope
