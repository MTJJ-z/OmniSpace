"""Query an isolated object snapshot without a device or service client."""

import argparse
import json

from . import object_view, simulation, watching, week
from .replay import Snapshot
from .world import MASTER, residence


def query(object_id, *, scene="residence", night=1, offset=0, replaced_at=None):
    if scene == "replay":
        state = watching.new_state()
        if replaced_at is not None:
            watching.act(state, "seek", dict(day=night - 1, offset=replaced_at))
            watching.act(state, "replace", {})
        watching.act(state, "seek", dict(day=night - 1, offset=offset))
        data = object_view.replay(state)
    elif scene not in ("bedroom", "residence") or night != 1 or offset != 0 or replaced_at is not None:
        raise ValueError("时间与换机选项只适用于七晚回放")
    elif scene == "bedroom":
        data = object_view.bedroom(simulation.new_state())
    else:
        data = object_view.catalogue(Snapshot(residence(), 0, 0, (), ()), source=scene)
    return object_view.select(data, object_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("object_id", nargs="?")
    parser.add_argument("--scene", choices=("residence", "bedroom", "replay"), default="residence")
    parser.add_argument("--night", type=int, default=1, help="从 1 开始的回放日")
    parser.add_argument("--offset", type=int, default=0, help="当晚开播后经过的秒数")
    parser.add_argument("--replaced-at", type=int, help="模拟在当晚第几秒更换浴霸")
    args = parser.parse_args()
    key = args.object_id or (week.HEATER if args.scene == "replay" else MASTER)
    try:
        result = query(
            key, scene=args.scene, night=args.night, offset=args.offset, replaced_at=args.replaced_at
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except StopIteration:
        parser.error("空间中没有这个对象")
    except ValueError as exc:
        parser.error(str(exc))
