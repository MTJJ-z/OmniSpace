"""Filter HA subscribe_entities events. This decoder cannot access a socket or service."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from .journal import Grant


@dataclass(frozen=True)
class StateReading:
    entity: str
    state: str
    unit: str | None
    assumed: bool
    changed: float

    @property
    def event_id(self):
        # HA context ids may contain user identifiers. Use only address and state time.
        return hashlib.sha256(f"{self.entity}/{self.changed:.6f}".encode()).hexdigest()

    def payload(self):
        return {
            "entity_id": self.entity,
            "state": self.state,
            "attributes": {"unit_of_measurement": self.unit, "assumed_state": self.assumed},
        }


class NeedResync(ValueError):
    """Discard this subscription and resolve the registry before accepting further data."""


class EntityStream:
    """One registration epoch. Only scalar states and approved measurement metadata survive."""

    def __init__(self, policy: Grant):
        if policy.origin != "isolated_ha" or any(attr != "state" for _, attr in policy.channels):
            raise PermissionError("仅支持隔离 HA 的状态白名单")
        self.addresses = frozenset(a for a, _ in policy.channels)
        self.meta = {}
        self.ready = False
        self.stopped = False

    def read(self, event):
        if self.stopped:
            raise NeedResync("须重新核对绑定")
        try:
            return self._read(event)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
            self.stopped = True
            self.meta.clear()
            raise NeedResync("订阅缺口、无效读数或注册变更，须重建基线") from exc

    def _read(self, event):
        if set(event) - {"a", "c", "r"}:
            raise ValueError("未知格式")
        new, changed = event.get("a", {}), event.get("c", {})
        if not self.ready and (set(new) & self.addresses != self.addresses or changed):
            raise ValueError("缺少初始状态")
        if set(event.get("r", [])) & self.addresses or (self.ready and set(new) & self.addresses):
            raise ValueError("观测通道已变化")
        items = []
        for address in sorted(self.addresses):
            unit, assumed = self.meta.get(address, (None, False))
            if address in new:
                update = new[address]
            elif address in changed:
                delta = changed[address]
                update = delta["+"]
                removed = delta.get("-", {}).get("a", ())
                if "unit_of_measurement" in removed:
                    unit = None
                if "assumed_state" in removed:
                    assumed = False
            else:
                continue
            attrs = update.get("a", {})
            units = attrs.get("unit_of_measurement", unit)
            unit = units if units in ("°C", "°F", "K", "W", "kW", "%", None) else None
            assumed = attrs.get("assumed_state", assumed)
            if type(assumed) is not bool:
                raise ValueError("无效状态标记")
            if address not in new and "s" not in update:
                # Never treat a context/attribute update as a fresh measurement.
                if self.meta[address] != (unit, assumed):
                    raise ValueError("观测元数据变化")
                continue
            self.meta[address] = (unit, assumed)
            t = update["lc"]
            if type(t) not in (int, float) or not math.isfinite(t) or t < 0:
                raise ValueError("缺少事件时间")
            if not isinstance(update["s"], str):
                raise ValueError("非标量状态")
            items.append(StateReading(address, update["s"], unit, assumed, float(t)))
        self.ready = True
        return items
