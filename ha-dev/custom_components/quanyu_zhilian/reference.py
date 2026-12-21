"""Read the existing Mercado reference without copying it into editable geometry."""

from math import atan2, hypot


def reference_nodes(plan, rooms):
    """Use source membership, not nearest room or a clique across a long wall."""
    nodes = {}
    walls = {}

    def add(row, node_type, ids, **pose):
        key = row["id"]
        if not isinstance(key, str) or not key or key in nodes or not set(ids) <= rooms.keys():
            raise ValueError("invalid reference identity or room")
        nodes[key] = dict(
            id=key,
            type=node_type,
            name=row.get("asset_node", key),
            reference=plan["revision"],
            room_ids=list(dict.fromkeys(ids)),
            ha=None,
            frame="world",
            **pose,
        )

    for wall in plan["walls"]:
        x, z = wall["start"]
        u, v = wall["end"]
        add(
            wall,
            "wall",
            wall["space_ids"],
            position=[(x + u) / 2, 0, (z + v) / 2],
            size=[hypot(u - x, v - z), plan["wall_height_m"], wall["thickness_m"]],
            yaw=atan2(z - v, u - x),
            kind=wall["kind"],
            opening_ids=[],
        )
        walls[wall["id"]] = nodes[wall["id"]]
    for group, kind in (("openings", "door"), ("windows", "window")):
        for row in plan[group]:
            ids = (
                [row["room"]]
                if kind == "window"
                else [r for r in (row["from"], row["to"]) if r != "exterior"]
            )
            parent = walls[row["wall"]]
            (x, _, z), (u, _, v) = row["endpoints"]
            add(
                row,
                kind,
                ids,
                wall_id=parent["id"],
                position=[(x + u) / 2, row["bottom_m"], (z + v) / 2],
                size=[row["width_m"], row["top_m"] - row["bottom_m"], parent["size"][2]],
                yaw=atan2(z - v, u - x),
                kind=row["kind"],
            )
            parent["opening_ids"].append(row["id"])
    for item in plan["furniture_reference"]:
        add(
            item,
            "item",
            [item["space_id"]],
            kind=item["kind"],
            position=item["center_world"],
            size=item["size_m"],
            yaw=item["rotation_y"],
            basis=item["basis"],
        )
    return nodes
