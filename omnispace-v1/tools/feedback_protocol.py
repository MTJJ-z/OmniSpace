"""Predeclared cases for post-command checks. The offline UI never imports this driver."""

from itertools import product

from .bed_trial import gate as g

CHANNELS = {"temp": g.TEMP, "unit": g.AC, "ir": g.IR}
CONTROLS = ("early_manual", "pause", "cancel", "revoke", "revise", "rebind")
ARRIVALS = ("late", "collision", "fresh", "echo", "cause")
TRIALS = (
    ("valid", None),
    *product((*ARRIVALS, "move", "return"), CHANNELS),
    *((k, None) for k in CONTROLS),
)
WINDOW = 60
VERSION = 1


def label(condition, channel):
    return f"{condition}_{channel}" if channel else condition


def terminal(condition, channel):
    if condition in CONTROLS:
        return "takeover" if condition == "early_manual" else condition
    if condition in ("move", "return"):
        return "binding_changed"
    if condition in ("late", "collision") and channel != "ir":
        return "room_unknown" if channel == "temp" else "response_unknown"
    return "done"


def trials(pilot):
    if not pilot:
        return TRIALS
    return tuple((k, c) for k, c in TRIALS if k not in ("late", "collision") or c == "ir")
