"""Replace the demo home's living furniture with editable, refined Demo meshes."""
import argparse
import json
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

ROOM = "room:living"


def linear(channel):
    channel /= 255
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def refine(draft_path, blend_path, glb_path):
    draft = json.loads(Path(draft_path).read_text(encoding="utf-8"))
    if draft.get("schema_version") != "quanyu.threejs-draft/v1":
        raise ValueError("Expected the Three.js demo mesh export")
    room = bpy.data.objects[ROOM]
    bpy.data.objects["Floor plate | demo shell"]["quanyu_space_id"] = "floor:main"
    for obj in list(room.children):
        if obj.get("quanyu_demo_furniture"):
            bpy.data.objects.remove(obj, do_unlink=True)

    collection = bpy.data.collections.new("Living room | Original Demo furniture")
    bpy.context.scene.collection.children.link(collection)
    bpy.context.view_layer.update()
    world_to_room = room.matrix_world.inverted()
    materials = {}

    def add_mesh(name, vertices, faces, color, bevel=0, smooth=False):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        if bevel:
            edit = bmesh.new()
            edit.from_mesh(mesh)
            bmesh.ops.remove_doubles(edit, verts=list(edit.verts), dist=0.00001)
            bmesh.ops.dissolve_limit(edit, angle_limit=0.001, verts=list(edit.verts), edges=list(edit.edges))
            edit.to_mesh(mesh)
            edit.free()
            mesh.update()
        if color not in materials:
            rgba = (*(linear(int(color[i:i + 2], 16)) for i in (1, 3, 5)), 1)
            material = bpy.data.materials.new(f"Demo finish {color}")
            material.diffuse_color = rgba
            material.use_nodes = True
            shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
            shader.inputs["Base Color"].default_value = rgba
            shader.inputs["Roughness"].default_value = 0.82
            materials[color] = material
        mesh.materials.append(materials[color])
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        obj.parent = room
        obj["quanyu_space_id"] = ROOM
        obj["quanyu_demo_furniture"] = True
        obj["quanyu_living_review"] = True
        if smooth:
            for polygon in mesh.polygons:
                polygon.use_smooth = True
        if bevel:
            modifier = obj.modifiers.new("Soft edges", "BEVEL")
            modifier.width = bevel
            modifier.segments = 4
            modifier.harden_normals = True
            obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
        return obj

    def box(name, low, high, color, bevel):
        x0, y0, z0 = low
        x1, y1, z1 = high
        verts = [(x0,y0,z0), (x1,y0,z0), (x1,y1,z0), (x0,y1,z0),
                 (x0,y0,z1), (x1,y0,z1), (x1,y1,z1), (x0,y1,z1)]
        faces = [(3,2,1,0), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7)]
        add_mesh(name, verts, faces, color, bevel)

    for index, item in enumerate(draft["meshes"]):
        coords = item["vertices"]
        verts = [world_to_room @ Vector((x, -z, y)) for x, y, z in
                 zip(coords[::3], coords[1::3], coords[2::3])]
        triangles = item["triangles"]
        faces = list(zip(triangles[::3], triangles[1::3], triangles[2::3]))
        name = item["name"] or "Decor"
        low = [min(v[axis] for v in verts) for axis in range(3)]
        high = [max(v[axis] for v in verts) for axis in range(3)]
        if name == "coffee-table":
            box("Coffee table | rounded oak top", [*low[:2], high[2] - .083], high, item["color"], .032)
            for x in (low[0] + .10, high[0] - .10):
                for y in (low[1] + .10, high[1] - .10):
                    box("Coffee table | walnut leg", [x-.035,y-.035,.052],
                        [x+.035,y+.035,high[2]-.075], "#7e5a44", .012)
            continue
        if len(verts) == 24:
            bevel = min(min(b - a for a, b in zip(low, high)) * .2, .015)
            if name.startswith("sofa-") or 3 <= index <= 7:
                bevel = min(min(b - a for a, b in zip(low, high)) * .42, .075)
        else:
            bevel = 0
        add_mesh(f"Living | {name} | {index:02d}", verts, faces, item["color"], bevel, len(verts) != 24)

    bpy.context.scene["living_furniture_source"] = "Original Three.js demo, refined in Blender"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(blend_path).resolve()))
    bpy.ops.export_scene.gltf(
        filepath=str(Path(glb_path).resolve()), export_format="GLB",
        export_extras=True, export_yup=True, export_apply=True,
        export_animations=False, export_cameras=False, export_lights=False,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft", required=True)
    parser.add_argument("--blend", required=True)
    parser.add_argument("--glb", required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    refine(args.draft, args.blend, args.glb)
