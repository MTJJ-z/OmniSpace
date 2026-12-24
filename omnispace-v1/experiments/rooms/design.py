"""Predeclared comparisons and code paths shared by development and evaluation."""

from __future__ import annotations

from omni import room_graph as g

from . import fit, panels

VARY = ("trees", "entity_weight", "object_weight", "entity_gate", "object_gate")
ARMS = {
    **{arm: (arm, "main") for arm in fit.CANDIDATES},
    **{arm + "_varied": (arm, "varied") for arm in VARY},
}
# Baseline and two matched pairs get the full scenario grid regardless of their
# validation score. Include the actual validation choices even in a negative result.
INSPECT = (
    "persist",
    "trees",
    "trees_varied",
    "entity_static",
    "object_static",
    "entity_gate",
    "object_gate",
    "entity_gate_varied",
    "object_gate_varied",
)
SHIFT_COST = 0.35
RULE = "mean Brier across five tasks, then 65% ordinary and 35% shared low power, equal new and familiar weights"
CUT_RULES = dict(
    min_nodes_saved=0.12,
    min_edges_saved=0.25,
    pooled=0.00035,
    subgroup=0.0014,
    per_seed=0.0015,
    per_task=0.0014,
    min_rows=75,
    min_positive=30,
    max_miss=0.025,
    min_speed=0.03,
)
SLICES = (
    "all",
    "guest",
    "meter_only",
    "shared",
    "winter",
    "spring",
    "summer",
    "autumn",
    "replacement",
    "move",
    "blackout",
)


def risk(ordinary, shifted):
    return (1 - SHIFT_COST) * ordinary + SHIFT_COST * shifted


def full_grid(arm, decision):
    return arm in INSPECT or arm in (decision["choice"], decision["graph"])


def validation_cases(arm):
    return panels.MAIN


def final_cases(arm, decision):
    main = (*panels.MAIN, *panels.HOLD)
    return (*main, *panels.DIAGNOSTICS) if full_grid(arm, decision) else main


def ablations():
    return ("base", *g.CUTS)


def graph_model(arm):
    return ARMS[arm][0] in g.NEURAL and ARMS[arm][0] not in ("dense", "object_local")
