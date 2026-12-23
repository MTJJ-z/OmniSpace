"""Inspect an isolated house without importing HA or giving it a service client."""

import argparse
import json
from dataclasses import asdict

from .world import MASTER, residence


def query(object_id):
    graph = residence()
    return {
        "home": graph.home,
        "topology_version": graph.version,
        "object": asdict(graph.node(object_id)),
        "relations": [asdict(e) for e in graph.edges if object_id in (e.source, e.target)],
        "bindings": [asdict(b) for b in graph.bindings if b.node == object_id],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("object_id", nargs="?", default=MASTER)
    args = parser.parse_args()
    try:
        print(json.dumps(query(args.object_id), indent=2, ensure_ascii=False))
    except StopIteration:
        parser.error("空间中没有这个对象")
