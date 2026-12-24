"""Caller-owned, one-way adapter for allowlisted HA state payloads from the lab."""

from __future__ import annotations

from .journal import Collector
from .native import Metadata, compatible
from .world import Sample


class Ingress:
    def __init__(self, writer: Collector):
        self._writer = writer
        self._bootstrapped = False
        if writer.policy.origin != "isolated_ha":
            raise PermissionError("仅用于隔离 HA 实验")

    def _extract(
        self,
        raw,
        *,
        version,
        registry,
        event_id,
        occurred_at,
        received_at,
        available_at,
        observed_at=None,
        baseline=False,
    ):
        binding = self._writer.graphs.get(version) if type(version) is int else None
        if not binding:
            raise PermissionError("采集已停止或该拓扑版本未经授权")
        graph = binding[1]
        address = raw.get("entity_id")
        for b in graph.bindings:
            if b.entity != address or b.registry != tuple(registry):
                continue
            attrs = raw.get("attributes", {})
            if not isinstance(attrs, dict):
                raise ValueError("属性必须为对象")
            # Never forward the attributes object, last_reported, context user
            # or media metadata. Physical measurement time may be unknown.
            value = raw.get("state") if b.attribute == "state" else attrs.get(b.attribute)
            domain = b.registry[0]
            meta = Metadata().update(attrs, climate=domain == "climate")
            unit = (
                meta.unit
                if domain == "sensor" or b.attribute in ("temperature", "current_temperature")
                else None
            )
            assumed = attrs.get("assumed_state", False)
            quality = "assumed" if assumed else "valid"
            if (
                type(assumed) is not bool
                or attrs.get("restored", False) is not False
                or not compatible(b, meta)
                or (
                    domain == "media_player"
                    and value
                    not in ("playing", "paused", "idle", "off", None, "unknown", "unavailable")
                )
            ):
                quality = "invalid"
            yield Sample(
                event_id,
                graph.home,
                version,
                address,
                b.registry,
                value,
                occurred_at,
                received_at,
                available_at,
                observed_at,
                unit,
                quality,
                b.attribute,
                baseline,
            )

    def push(self, raw, **evidence):
        return sum(int(self._writer.offer(sample)) for sample in self._extract(raw, **evidence))

    def baseline(self, records):
        if self._bootstrapped:
            raise ValueError("启动基线只能写入一次")
        count = 0
        for raw, evidence in records:
            for sample in self._extract(raw, baseline=True, **evidence):
                count += int(self._writer.ingest(sample))
        self._bootstrapped = True
        return count + self._writer.flush()

    def drain(self):
        if not self._bootstrapped:
            raise ValueError("尚未对齐启动快照")
        return self._writer.flush()
