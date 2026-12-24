"""Filter HA subscribe_entities events. This decoder cannot access a socket or service."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from .journal import Grant
from .native import Metadata


@dataclass(frozen=True)
class StateReading:
    entity: str
    state: str
    metadata: Metadata
    assumed: bool
    changed: float

    @property
    def unit(self):
        return self.metadata.unit

    @property
    def event_id(self):
        # HA context ids may contain user identifiers. Use only address and state time.
        return hashlib.sha256(f"{self.entity}/{self.changed:.6f}".encode()).hexdigest()

    def payload(self):
        return {
            "entity_id": self.entity,
            "state": self.state,
            "attributes": {
                "temperature_unit"
                if self.entity.startswith("climate.")
                else "unit_of_measurement": self.unit,
                "assumed_state": self.assumed,
                "device_class": self.metadata.device_class,
                "state_class": self.metadata.state_class,
            },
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
            prior, assumed = self.meta.get(address, (Metadata(), False))
            removed = ()
            if address in new:
                update = new[address]
            elif address in changed:
                delta = changed[address]
                update = delta["+"]
                removed = delta.get("-", {}).get("a", ())
                if "assumed_state" in removed:
                    assumed = False
            else:
                continue
            attrs = update.get("a", {})
            if not isinstance(attrs, dict) or not isinstance(removed, (list, tuple)):
                raise ValueError("无效属性")
            if attrs.get("restored", False) is not False:
                raise ValueError("还原值不能作为新样本")
            meta = prior.update(attrs, removed, climate=address.startswith("climate."))
            # A class edit can arrive without a state. No later delta is
            # entitled to the previous interpretation, even if units match.
            if address in changed and (meta.device_class, meta.state_class) != (
                prior.device_class,
                prior.state_class,
            ):
                raise ValueError("观测含义已变化")
            assumed = attrs.get("assumed_state", assumed)
            if type(assumed) is not bool:
                raise ValueError("无效状态标记")
            if address not in new and "s" not in update:
                # Never treat a context/attribute update as a fresh measurement.
                if self.meta[address] != (meta, assumed):
                    raise ValueError("观测元数据变化")
                continue
            self.meta[address] = (meta, assumed)
            t = update["lc"]
            if type(t) not in (int, float) or not math.isfinite(t) or t < 0:
                raise ValueError("缺少事件时间")
            if not isinstance(update["s"], str):
                raise ValueError("非标量状态")
            items.append(StateReading(address, update["s"], meta, assumed, float(t)))
        self.ready = True
        return items
