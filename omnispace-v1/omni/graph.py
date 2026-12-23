"""Channel and Object graphs share an edge vocabulary and direction."""

from __future__ import annotations

from .series import EDGE_NAMES, GROUPS, MEMBERSHIP, NAMES, RELATIONS

VARIANTS = (
    "dense",
    "entity_static",
    "entity_gate",
    "object_local",
    "object_static",
    "object_weight",
    "object_gate",
)
WIDTH = 12
CONTEXT = 40
BLOCKS = 2


def topology(kind):
    if kind not in ("entity", "object"):
        raise ValueError("未知图视图")
    pooled = kind == "object"
    membership = MEMBERSHIP if pooled else tuple(range(len(NAMES)))
    n = len(GROUPS) if pooled else len(NAMES)
    # Splitting a source into more channels should not increase its prior weight.
    # Normalize by all admitted edges, not by the edges left after an ablation.
    pool = [[float(i == k) / membership.count(i) for k in membership] for i in range(n)]
    links = []
    for idx, (src, dst, role) in enumerate(RELATIONS):
        s, t = GROUPS.index(src), GROUPS.index(dst)
        fan_in = sum(target == dst for _, target, _ in RELATIONS)
        sources = [s] if pooled else [i for i, k in enumerate(MEMBERSHIP) if k == s]
        targets = [t] if pooled else [i for i, k in enumerate(MEMBERSHIP) if k == t]
        for i in sources:
            for j in targets:
                links.append((i, j, idx, EDGE_NAMES.index(role), 1 / (len(sources) * fan_in)))
    return membership, pool, links
