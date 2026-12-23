"""Replay a user-initiated synthetic bedroom episode without web or HA access."""

import argparse
import json

from .bedroom import DEVICES, OCCUPANCY, PERMISSIONS, QUALITIES, RESPONSES, Scenario
from .simulation import act, new_state, view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temperature", type=float, default=22)
    parser.add_argument("--permission", choices=PERMISSIONS, default="observe")
    parser.add_argument("--occupancy", choices=OCCUPANCY, default="empty")
    parser.add_argument("--quality", choices=QUALITIES, default="valid")
    parser.add_argument("--device", choices=DEVICES, default="verified")
    parser.add_argument("--response", choices=RESPONSES, default="normal")
    parser.add_argument("--minutes", type=int, default=15)
    parser.add_argument("--answer", choices=["confirm", "cancel", "takeover"])
    parser.add_argument("--advance", type=int, default=900)
    parser.add_argument("--json", action="store_true")
    args = vars(parser.parse_args())
    as_json = args.pop("json")
    reply = args.pop("answer")
    seconds = args.pop("advance")
    state = new_state(Scenario(**args))
    act(state, "start")
    task = state["task"]
    if reply and view(state)["active"]:
        act(state, reply, {"task": task["id"], "member": "U"})
    if seconds and view(state)["active"]:
        act(state, "advance", {"task": task["id"], "seconds": seconds})
    if as_json:
        print(json.dumps(view(state), ensure_ascii=False, indent=2))
        return
    print(f"OmniSpace · {task['id']} · 隔离模拟 · 仅使用虚拟设备")
    for event in task["events"]:
        elapsed = event["at"] - task["started_at"]
        print(f"+{elapsed // 60:02d}分{elapsed % 60:02d}秒  {event['message']}")
    print(f"发令 {len(state['lock']['sent'])} 次，实际提醒 0 次")


if __name__ == "__main__":
    main()
