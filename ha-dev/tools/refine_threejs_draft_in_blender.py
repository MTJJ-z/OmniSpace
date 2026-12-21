"""Import a live Three.js twin draft, refine the living room, and export GLB.

The JSON exchange file is produced by tools/export_threejs_twin_draft.cjs from
the running model-preview page. Its world-baked mesh coordinates are the
authoritative draft; this script does not reconstruct room geometry from the
fixture.
"""

import argparse
import json
import sys
from pathlib import Path

import bpy


def to_blender(point):
    """Three.js right-handed Y-up -> Blender right-handed Z-up."""
    x, y, z = point
    return (x, -z, y)


def from_color(value):
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def build(draft_path, blend_path, glb_path):
    draft_path = Path(draft_path).resolve()
    blend_path = Path(blend_path).resolve()
    glb_path = Path(glb_path).resolve()
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    if draft.get("schema_version") != "quanyu.threejs-draft/v1":
        raise ValueError("Expected an export from the live Three.js twin scene")

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1
    scene["model_origin"] = "threejs_live_proxy_draft; demonstration geometry; not field measured"
    scene["source_draft"] = str(draft_path)
    scene["coordinate_system"] = "right-handed Y-up meters; Three.js world-baked mesh positions"

    collection = bpy.data.collections.new("Three.js draft | living room refined")
    scene.collection.children.link(collection)
    materials = {}

    def material(hex_color):
        if hex_color not in materials:
            mat = bpy.data.materials.new(f"Draft material | {hex_color}")
            mat.diffuse_color = (*from_color(hex_color), 1)
            mat.use_nodes = True
            bsdf = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
            bsdf.inputs["Base Color"].default_value = (*from_color(hex_color), 1)
            bsdf.inputs["Roughness"].default_value = .82
            materials[hex_color] = mat
        return materials[hex_color]

    living = next(space for space in draft["spaces"] if space["id"] == "room:living")
    room_anchor = bpy.data.objects.new(living["id"], None)
    collection.objects.link(room_anchor)
    room_anchor.location = to_blender(living["transform"]["position"])
    room_anchor["quanyu_space_id"] = living["id"]
    room_anchor["quanyu_demo_fixture"] = True
    scene["living_room_dimensions_m"] = json.dumps(living["size"])
    for obj in draft["objects"]:
        if obj["space_id"] != living["id"]:
            continue
        empty = bpy.data.objects.new(obj["id"], None)
        collection.objects.link(empty)
        empty.location = to_blender(obj["transform"]["position"])
        empty.parent = room_anchor
        empty["quanyu_object_id"] = obj["id"]
        empty["quanyu_space_id"] = obj["space_id"]
        empty["quanyu_entity_ids"] = ",".join(obj["entity_ids"])
        empty["quanyu_demo_fixture"] = True

    imported, refined = 0, 0
    for entry in draft["meshes"]:
        is_living = entry["space_id"] == living["id"]
        # Rebuild the sofa, coffee table and TV console from the richer source
        # pieces. Keep all living room HA marker proxy geometry from Three.js.
        if is_living and not entry["object_id"] and not any(
            marker in entry["name"] for marker in ("floor", "wall", "shell")
        ):
            continue
        vertices = entry["vertices"]
        faces = entry["triangles"]
        mesh = bpy.data.meshes.new(entry["name"])
        mesh.from_pydata(
            [to_blender(vertices[i:i + 3]) for i in range(0, len(vertices), 3)],
            [],
            [faces[i:i + 3] for i in range(0, len(faces), 3)],
        )
        mesh.materials.append(material(entry["color"]))
        obj = bpy.data.objects.new(entry["name"], mesh)
        collection.objects.link(obj)
        if entry["space_id"]:
            obj["quanyu_space_id"] = entry["space_id"]
            obj["quanyu_demo_fixture"] = True
        if entry["object_id"]:
            obj["quanyu_object_id"] = entry["object_id"]
            obj["quanyu_entity_ids"] = entry["entity_ids"]
        imported += 1

    def box(name, dims, center, color, bevel=0):
        bpy.ops.mesh.primitive_cube_add(size=1, location=to_blender(center))
        obj = bpy.context.object
        obj.name = name
        obj.dimensions = (dims[0], dims[2], dims[1])
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(material(color))
        if bevel:
            mod = obj.modifiers.new("Soft upholstery edges", "BEVEL")
            mod.width = bevel
            mod.segments = 3
            obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
        obj["quanyu_space_id"] = living["id"]
        obj["quanyu_demo_refinement"] = True
        return obj

    # These elements follow the existing demo's Three.js world coordinates.
    # The second pass adds upholstery, table legs, media console drawers and
    # display components in the existing footprint.
    blue, cushion, linen, walnut, oak, ink = (
        "#668cab", "#8cacc3", "#ebdfcd", "#a8805e", "#ccac83", "#263344"
    )
    for x in (-5.11, -2.34):
        box(f"refined sofa arm | {x}", [.30, .42, .96], [x, .60, 3.28], blue, .075)
    for x in (-4.55, -3.73, -2.91):
        box(f"refined sofa seat cushion | {x}", [.78, .19, .80], [x, .61, 3.15], cushion, .065)
    for x in (-4.55, -3.73, -2.91):
        box(f"refined sofa back cushion | {x}", [.80, .48, .22], [x, .78, 3.72], blue, .07)
    for x in (-4.96, -2.18):
        for z in (2.82, 3.72):
            box(f"refined sofa foot | {x},{z}", [.055, .16, .055], [x, .09, z], ink, .012)
    for x in (-4.9, -2.84):
        for z in (1.79, 2.23):
            box(f"refined coffee table leg | {x},{z}", [.065, .38, .065], [x, .20, z], walnut, .012)
    box("refined coffee table top", [1.38, .09, .70], [-3.7, .44, 2.01], oak, .045)
    box("refined media console body", [2.72, .36, .49], [-3.8, .22, .42], walnut, .025)
    box("refined media console top", [2.78, .06, .55], [-3.8, .44, .42], oak, .02)
    for x in (-4.61, -3.82, -3.03):
        box(f"refined media console drawer | {x}", [.46, .25, .025], [x, .28, .677], oak, .012)
    box("refined television screen", [1.83, .68, .035], [-3.8, .78, .539], ink, .02)
    box("refined television screen inset", [1.72, .59, .012], [-3.8, .78, .56], "#435a6c", .008)
    refined = 1

    # All Three.js source spaces and their exact transform/size values stay
    # attached to the Blender scene for review and future full-home expansion.
    for space in draft["spaces"]:
        if space["type"] != "room" or space["id"] == living["id"]:
            continue
        empty = bpy.data.objects.new(space["id"], None)
        collection.objects.link(empty)
        empty.location = to_blender(space["transform"]["position"])
        empty["quanyu_space_id"] = space["id"]
        empty["quanyu_demo_fixture"] = True
        empty["source_transform"] = json.dumps(space["transform"], separators=(",", ":"))
        empty["source_size_m"] = json.dumps(space["size"])
    for obj in draft["objects"]:
        if obj["space_id"] == living["id"]:
            continue
        empty = bpy.data.objects.new(obj["id"], None)
        collection.objects.link(empty)
        empty.location = to_blender(obj["transform"]["position"])
        empty["quanyu_object_id"] = obj["id"]
        empty["quanyu_space_id"] = obj["space_id"]
        empty["quanyu_entity_ids"] = ",".join(obj["entity_ids"])
        empty["quanyu_demo_fixture"] = True

    blend_path.parent.mkdir(parents=True, exist_ok=True)
    glb_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format="GLB",
        export_extras=True,
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
        export_animations=False,
        export_cameras=False,
        export_lights=False,
    )
    return {
        "source": str(draft_path),
        "blend": str(blend_path),
        "glb": str(glb_path),
        "source_rooms": len(draft["spaces"]),
        "source_objects": len(draft["objects"]),
        "source_meshes_imported": imported,
        "living_room_refined": refined,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft", required=True)
    parser.add_argument("--blend", required=True)
    parser.add_argument("--glb", required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    print(json.dumps(build(args.draft, args.blend, args.glb), ensure_ascii=False))
