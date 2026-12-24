"""Interpret a narrow subset of HA metadata without inferring location, identity or purpose."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .world import Binding, normalize

# Only these labels can occur in the local projection. Never carry arbitrary
# integration strings through to experiments or materialize a friendly name.
QUANTITIES = ("temperature", "humidity", "power")
BINARY = {
    "occupancy": "occupied",
    "light": "light",
    "motion": "motion",
    "moisture": "moisture",
    "door": "door",
    "window": "window",
}
DEVICE_CLASSES = (
    *QUANTITIES,
    *BINARY,
    "energy",
    "battery",
    "voltage",
    "switch",
    "outlet",
    "tv",
    "speaker",
    "receiver",
    "button",
)
STATE_CLASSES = ("measurement", "total", "total_increasing", "measurement_angle")
UNITS = ("°C", "°F", "K", "%", "W", "kW", "Wh", "kWh", "V")
SWITCH_FEATURES = ("heating", "drying", "vent", "mist", "light")


@dataclass(frozen=True)
class Metadata:
    device_class: str | None = None
    state_class: str | None = None
    unit: str | None = None

    def update(self, attrs, removed=(), *, climate=False):
        def project(key, values, existing):
            if key not in attrs:
                return None if key in removed else existing
            raw = attrs[key]
            if raw is None:
                return None
            return raw if type(raw) is str and raw in values else "other"

        return Metadata(
            project("device_class", DEVICE_CLASSES, self.device_class),
            project("state_class", STATE_CLASSES, self.state_class),
            project("temperature_unit" if climate else "unit_of_measurement", UNITS, self.unit),
        )


@dataclass(frozen=True)
class Hint:
    resolution: str
    feature: str | None
    reason: str
    unit: str | None = None


def _quantity(key, unit):
    try:
        _, out = normalize(key, 1, unit)
    except ValueError:
        return Hint("reject", None, "unit")
    return Hint("auto", key, "measurement", out)


def describe(domain: str, meta: Metadata, attribute: str = "state") -> Hint:
    """Identify a candidate channel, never an approved binding or independent witness."""
    kind, period, unit = meta.device_class, meta.state_class, meta.unit
    if "other" in (kind, period, unit):
        return Hint("reject", None, "unknown_metadata")
    if domain == "climate" and kind is None and period is None:
        if attribute in ("temperature", "current_temperature"):
            return _quantity("setpoint" if attribute == "temperature" else "temperature", unit)
        if attribute == "state":
            return Hint("auto", "mode", "hvac_mode")
    if attribute != "state":
        return Hint("reject", None, "attribute")
    if domain == "sensor":
        if period in ("total", "total_increasing") or kind == "energy":
            return Hint("reject", None, "cumulative")
        if period not in (None, "measurement"):
            return Hint("reject", None, "aggregation")
        if kind in QUANTITIES:
            return _quantity(kind, unit)
        if kind is None:
            return Hint("manual", None, "missing_class")
        return Hint("reject", None, "quantity")
    if unit is not None or period is not None:
        return Hint("reject", None, "dimension")
    if domain == "binary_sensor":
        if kind in BINARY:
            return Hint("auto", BINARY[kind], "binary")
        if kind is None:
            return Hint("manual", None, "missing_class")
    if domain == "light" and kind is None:
        return Hint("auto", "light", "domain")
    if domain == "media_player" and kind in (None, "tv", "speaker", "receiver"):
        return Hint("auto", "playing", "media")
    if domain == "switch" and kind in (None, "outlet", "switch"):
        return Hint("manual", None, "purpose")
    if domain == "event":
        return Hint("reject", None, "event")
    return Hint("reject", None, "domain")


def compatible(binding: Binding, meta: Metadata) -> bool:
    """Only an already verified Object mapping can resolve a manually named function."""
    domain = binding.registry[0]
    hint = describe(domain, meta, binding.attribute)
    if not binding.trusted:
        return False
    if hint.resolution == "auto":
        return hint.feature == binding.feature and hint.unit == binding.unit
    if hint.resolution != "manual" or binding.unit is not None:
        return False
    if domain == "switch":
        return binding.feature in SWITCH_FEATURES
    # An explicitly identified flow switch is not a leak or occupancy detector.
    return domain == "binary_sensor" and binding.feature == "water"


def checked_binding(binding: Binding, entry: dict) -> Binding:
    """Verify a previously resolved identity against its native and displayed class."""
    # The owner resolves registration once per binding, outside the reader.
    # Only the verification bit is persisted in the Object projection.
    native = entry.get("original_device_class")
    override = entry.get("device_class")
    classes = (native, override if override is not None else native)
    if (
        entry.get("entity_id") != binding.entity
        or entry.get("platform") != binding.platform
        or entry.get("unique_id") != binding.uid
        or binding.node != "ha/" + str(entry.get("device_id") or "")
        or not entry.get("device_id")
        or "original_device_class" not in entry
        or "device_class" not in entry
        or any(
            (kind is not None and type(kind) is not str)
            or not compatible(binding, Metadata(kind, None, binding.unit))
            for kind in classes
        )
    ):
        return replace(binding, verified=False)
    return binding
