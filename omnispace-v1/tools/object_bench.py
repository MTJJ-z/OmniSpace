"""Measure synthetic snapshot reconstruction without HTTP, rendering, or JSON encoding."""

from __future__ import annotations

from hashlib import sha256
from statistics import median
from time import perf_counter_ns

from omni import object_view, watching, week
from omni.store import encode


def measure(build, repetitions=20):
    digest = None
    elapsed = []
    for _ in range(repetitions + 1):
        before = perf_counter_ns()
        doc = build()
        elapsed.append(round((perf_counter_ns() - before) / 1e6, 3))
        checksum = sha256(encode(doc).encode()).hexdigest()
        if digest is None:
            digest = checksum
        assert checksum == digest
    return dict(
        first_ms=elapsed[0],
        warm_median_ms=median(elapsed[1:]),
        max_warm_ms=max(elapsed[1:]),
        sha256=digest,
        cache=week.space.cache_info()._asdict(),
        warm_ms=elapsed[1:],
    )


if __name__ == "__main__":
    s = watching.new_state()
    for step in range(week.MAX_UNITS - 1):
        watching.act(s, "seek", dict(day=0, offset=step * 5))
        watching.act(s, "replace", {})
    out = {"switches": len(s["replacements"]), "query": measure(lambda: object_view.replay(s))}
    print(encode(out))
