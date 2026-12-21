"""Build the demo spatial shell and HA object meshes from the v1 fixture.

Run with:
  blender --background --python tools/build_spatial_model.py -- \
    --fixture custom_components/quanyu_zhilian/data/spatial-model.fixture.json \
    --blend custom_components/quanyu_zhilian/data/spatial-model-source.blend \
    --glb custom_components/quanyu_zhilian/frontend/spatial/assets/demo-home-v1.glb
"""

import argparse
import json
import sys
from pathlib import Path

import bpy


def blender_location(position):
    """Convert fixture right-handed Y-up coordinates to Blender Z-up."""
    x, y, z = position
    return (x, -z, y)


def blender_dimensions(size):
    """Convert fixture [width, height, depth] to Blender [X, Y, Z]."""
    width, height, depth = size
    return (width, depth, height)


def build(fixture_path, blend_path, glb_path):
    fixture_path = Path(fixture_path).resolve()
    blend_path = Path(blend_path).resolve()
    glb_path = Path(glb_path).resolve()
    model = json.loads(fixture_path.read_text(encoding="utf-8"))

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for datablock in list(datablocks):
            if datablock.users == 0:
                datablocks.remove(datablock)

    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene["coordinate_system"] = "right-handed Y-up, meters; source fixture parent-local XYZ"
    scene["model_origin"] = "demo_fixture; dimensions and anchors are not field measured"

    def material(name, color, roughness=0.82, metallic=0.0):
        result = bpy.data.materials.new(name)
        result.diffuse_color = (*color, 1.0)
        result.use_nodes = True
        shader = next(
            (node for node in result.node_tree.nodes if node.type == "BSDF_PRINCIPLED"),
            None,
        )
        if shader is None:
            shader = result.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        shader.inputs["Base Color"].default_value = (*color, 1.0)
        shader.inputs["Roughness"].default_value = roughness
        shader.inputs["Metallic"].default_value = metallic
        return result

    palette = {
        "shell": material("Shell | slate", (0.075, 0.12, 0.17)),
        "living": material("Room | living | pale oak", (0.72, 0.59, 0.42)),
        "study": material("Room | study | soft sage", (0.62, 0.68, 0.57)),
        "bedroom": material("Room | bedroom | warm linen", (0.72, 0.61, 0.62)),
        "entrance": material("Room | entrance | sand", (0.73, 0.65, 0.51)),
        "kitchen": material("Room | kitchen | cool stone", (0.61, 0.71, 0.68)),
        "floor_oak_a": material("Floor | oak board | light", (0.78, 0.65, 0.48)),
        "floor_oak_b": material("Floor | oak board | mid", (0.71, 0.57, 0.41)),
        "floor_oak_c": material("Floor | oak board | pale", (0.84, 0.72, 0.55)),
        "floor_stone_a": material("Floor | stone tile | light", (0.76, 0.78, 0.73)),
        "floor_stone_b": material("Floor | stone tile | mid", (0.68, 0.72, 0.69)),
        "wall": material("Interior | ivory plaster", (0.76, 0.73, 0.65)),
        "wood": material("Furniture | walnut", (0.25, 0.13, 0.075)),
        "oak": material("Furniture | honey oak", (0.58, 0.34, 0.16)),
        "fabric": material("Furniture | deep teal fabric", (0.075, 0.25, 0.28), 0.92),
        "linen": material("Furniture | pale linen", (0.82, 0.77, 0.65), 0.95),
        "accent": material("Furniture | terracotta", (0.60, 0.20, 0.12)),
        "metal": material("Furniture | brushed metal", (0.34, 0.40, 0.42), 0.3, 0.72),
        "glass": material("Furniture | smoked glass", (0.035, 0.10, 0.14), 0.2, 0.15),
        "green": material("Furniture | plant leaves", (0.12, 0.30, 0.16)),
        "device": material("HA device | cyan", (0.035, 0.32, 0.40), 0.4, 0.08),
        "gateway": material("HA gateway | blue", (0.12, 0.25, 0.49), 0.4, 0.08),
        "sensor": material("HA sensor | pearl", (0.68, 0.73, 0.69), 0.4),
    }

    def cube(name, dimensions, location, mat, bevel=0.0):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=blender_location(location))
        obj = bpy.context.object
        obj.name = name
        obj.dimensions = blender_dimensions(dimensions)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(mat)
        if bevel:
            modifier = obj.modifiers.new("Soft manufactured edges", "BEVEL")
            modifier.width = bevel
            modifier.segments = 2
            obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
        return obj

    def cylinder(name, radius, depth, location, mat, vertices=24):
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=vertices, radius=radius, depth=depth,
            location=blender_location(location),
        )
        obj = bpy.context.object
        obj.name = name
        obj.data.materials.append(mat)
        bevel = obj.modifiers.new("Rounded cylinder rims", "BEVEL")
        bevel.width = min(radius * 0.12, 0.018)
        bevel.segments = 2
        obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
        return obj

    def uv_sphere(name, dimensions, location, mat):
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=20, ring_count=12, radius=1,
            location=blender_location(location),
        )
        obj = bpy.context.object
        obj.name = name
        obj.dimensions = blender_dimensions(dimensions)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(mat)
        return obj

    def anchor(name, location, parent=None, **metadata):
        obj = bpy.data.objects.new(name, None)
        bpy.context.collection.objects.link(obj)
        obj.location = blender_location(location)
        obj.empty_display_type = "PLAIN_AXES"
        if parent:
            obj.parent = parent
        for key, value in metadata.items():
            obj[key] = value
        return obj

    floor = model["spaces"][0]
    floor_anchor = anchor(
        floor["id"], floor["transform"]["position"],
        quanyu_space_id=floor["id"], quanyu_demo_fixture=True,
    )
    slab = cube(
        "Floor plate | demo shell", [floor["size"][0], 0.22, floor["size"][2]],
        [floor["transform"]["position"][i] + (0, -0.12, 0)[i] for i in range(3)],
        palette["shell"],
    )
    slab["quanyu_space_id"] = floor["id"]
    slab["quanyu_demo_fixture"] = True
    slab.parent = floor_anchor

    room_materials = {
        "01": palette["living"], "02": palette["study"],
        "03": palette["bedroom"], "04": palette["entrance"],
        "05": palette["kitchen"],
    }
    room_anchors = {}
    for room in model["spaces"]:
        if room["type"] != "room":
            continue
        room_anchor = anchor(
            room["id"], room["transform"]["position"], floor_anchor,
            quanyu_space_id=room["id"], quanyu_area_id=room["ha"]["area_id"],
            quanyu_demo_fixture=True,
        )
        room_anchors[room["id"]] = room_anchor
        width, height, depth = room["size"]
        floor_obj = cube(
            f"{room['id']} | floor", [width, 0.10, depth],
            [0, -0.055, 0], room_materials[room["key"]],
        )
        floor_obj["quanyu_space_id"] = room["id"]
        floor_obj["quanyu_demo_fixture"] = True
        floor_obj.parent = room_anchor
        # Individual oak boards make the furnished plan legible at the
        # overview scale used by the HA demo. Kitchen and entrance use larger
        # stone strips. All boards remain inside the fixture room footprint.
        board_depth = 0.19 if room["key"] not in {"04", "05"} else 0.38
        board_gap = 0.012
        board_count = max(1, int((depth - 0.10) / (board_depth + board_gap)))
        board_palette = (
            ("floor_stone_a", "floor_stone_b")
            if room["key"] in {"04", "05"}
            else ("floor_oak_a", "floor_oak_b", "floor_oak_c")
        )
        for board_index in range(board_count):
            z = -depth / 2 + 0.05 + board_depth / 2 + board_index * (board_depth + board_gap)
            board = cube(
                f"{room['id']} | floor board {board_index + 1:02d}",
                [width - 0.10, 0.012, board_depth],
                [0, 0.006, z],
                palette[board_palette[(board_index + int(room["key"])) % len(board_palette)]],
            )
            board.parent = room_anchor
            board["quanyu_space_id"] = room["id"]
            board["quanyu_demo_fixture"] = True
        # Keep the room shell at cutaway height so the furniture reads from
        # the overview camera, while retaining enough wall for room shape.
        wall_height = min(height * 0.52, 1.38)
        wall_thickness = 0.12
        back = cube(
            f"{room['id']} | back wall",
            [width, wall_height, wall_thickness],
            [0, wall_height / 2, -depth / 2 + wall_thickness / 2],
            palette["wall"], 0.025,
        )
        back["quanyu_space_id"] = room["id"]
        back["quanyu_demo_fixture"] = True
        back.parent = room_anchor
        left = cube(
            f"{room['id']} | left wall",
            [wall_thickness, wall_height, depth],
            [-width / 2 + wall_thickness / 2, wall_height / 2, 0],
            palette["wall"], 0.025,
        )
        left["quanyu_space_id"] = room["id"]
        left["quanyu_demo_fixture"] = True
        left.parent = room_anchor

    def room_piece(room_id, label, dimensions, position, mat, bevel=0.025):
        obj = cube(f"demo-furniture:{room_id.removeprefix('room:')}:{label}", dimensions, position, mat, bevel)
        obj.parent = room_anchors[room_id]
        obj["quanyu_space_id"] = room_id
        obj["quanyu_demo_furniture"] = True
        return obj

    def room_cylinder(room_id, label, radius, depth, position, mat, vertices=20):
        obj = cylinder(f"demo-furniture:{room_id.removeprefix('room:')}:{label}", radius, depth, position, mat, vertices)
        obj.parent = room_anchors[room_id]
        obj["quanyu_space_id"] = room_id
        obj["quanyu_demo_furniture"] = True
        return obj

    def room_sphere(room_id, label, dimensions, position, mat):
        obj = uv_sphere(f"demo-furniture:{room_id.removeprefix('room:')}:{label}", dimensions, position, mat)
        obj.parent = room_anchors[room_id]
        obj["quanyu_space_id"] = room_id
        obj["quanyu_demo_furniture"] = True
        return obj

    # Living room: layered sectional, cushions, feet, a legged coffee table and
    # a television on a slatted media console.
    room = "room:living"
    room_piece(room, "sofa:seat", [2.65, 0.30, 0.88], [-1.2, 0.38, 1.35], palette["fabric"], 0.10)
    room_piece(room, "sofa:back", [2.65, 0.76, 0.22], [-1.2, 0.82, 1.68], palette["fabric"], 0.09)
    for x in (-2.12, -1.20, -0.28):
        room_piece(room, f"sofa:seat-cushion:{x}", [0.82, 0.12, 0.68], [x, 0.58, 1.27], palette["linen"], 0.055)
        room_piece(room, f"sofa:back-cushion:{x}", [0.82, 0.48, 0.15], [x, 0.91, 1.51], palette["fabric"], 0.065)
    for x in (-2.48, 0.08):
        room_piece(room, "sofa:arm", [0.22, 0.58, 0.92], [x, 0.63, 1.35], palette["fabric"], 0.07)
    for x in (-2.35, -0.05):
        for z in (1.05, 1.65):
            room_cylinder(room, f"sofa:foot:{x}:{z}", 0.045, 0.18, [x, 0.09, z], palette["metal"], 16)
    room_piece(room, "coffee-table:top", [1.25, 0.10, 0.68], [-0.8, 0.43, 0.12], palette["oak"], 0.06)
    for x in (-1.30, -0.30):
        for z in (-0.12, 0.36):
            room_piece(room, f"coffee-table:leg:{x}:{z}", [0.055, 0.40, 0.055], [x, 0.21, z], palette["wood"], 0.015)
    room_piece(room, "media-console:body", [2.0, 0.48, 0.42], [1.85, 0.26, -1.55], palette["wood"], 0.045)
    room_piece(room, "media-console:top", [2.08, 0.075, 0.48], [1.85, 0.54, -1.55], palette["oak"], 0.025)
    for x in (1.18, 1.84, 2.50):
        room_piece(room, f"media-console:drawer:{x}", [0.58, 0.31, 0.025], [x, 0.27, -1.33], palette["oak"], 0.012)
        room_piece(room, f"media-console:pull:{x}", [0.18, 0.025, 0.035], [x, 0.28, -1.30], palette["metal"], 0.008)
    room_piece(room, "television:screen", [1.35, 0.78, 0.075], [1.85, 1.20, -1.65], palette["glass"], 0.035)
    room_piece(room, "television:stand", [0.50, 0.08, 0.22], [1.85, 0.76, -1.62], palette["metal"], 0.02)
    room_cylinder(room, "floor-lamp:stem", 0.025, 1.28, [-3.08, 0.84, 0.90], palette["metal"])
    room_cylinder(room, "floor-lamp:base", 0.23, 0.06, [-3.08, 0.04, 0.90], palette["wood"])
    room_piece(room, "floor-lamp:shade", [0.38, 0.26, 0.38], [-3.08, 1.53, 0.90], palette["linen"], 0.10)
    room_piece(room, "rug", [3.7, 0.025, 2.2], [-0.95, 0.015, 0.10], palette["linen"], 0.04)

    # Study: desk with frame, monitor and chair; shelf bays have visible books.
    room = "room:study"
    room_piece(room, "desk:top", [2.0, 0.12, 0.82], [-1.35, 0.98, -0.82], palette["oak"], 0.04)
    room_piece(room, "desk:apron", [1.72, 0.16, 0.58], [-1.35, 0.83, -0.82], palette["wood"])
    for x in (-2.22, -0.48):
        for z in (-1.12, -0.52):
            room_piece(room, f"desk:leg:{x}:{z}", [0.07, 0.82, 0.07], [x, 0.42, z], palette["metal"], 0.02)
    room_piece(room, "monitor:frame", [0.76, 0.52, 0.075], [-1.35, 1.39, -1.02], palette["glass"], 0.045)
    room_piece(room, "monitor:screen", [0.68, 0.43, 0.018], [-1.35, 1.40, -0.976], palette["gateway"], 0.012)
    room_piece(room, "monitor:stand", [0.08, 0.24, 0.08], [-1.35, 1.20, -0.99], palette["metal"])
    room_piece(room, "keyboard", [0.56, 0.035, 0.18], [-1.35, 1.07, -0.42], palette["glass"], 0.012)
    room_piece(room, "bookcase:frame", [0.34, 1.82, 1.62], [3.15, 0.91, -1.0], palette["wood"], 0.035)
    for y in (0.22, 0.68, 1.14, 1.60):
        room_piece(room, f"bookcase:shelf:{y}", [0.42, 0.055, 1.70], [3.15, y, -1.0], palette["oak"], 0.012)
    for shelf, y in enumerate((0.45, 0.91, 1.37)):
        for index, (z, width, color) in enumerate((
            (-1.56, 0.13, palette["accent"]), (-1.37, 0.16, palette["gateway"]),
            (-1.15, 0.12, palette["linen"]), (-0.96, 0.17, palette["green"]),
            (-0.74, 0.14, palette["fabric"]), (-0.52, 0.16, palette["oak"]),
        )):
            room_piece(room, f"bookcase:book:{shelf}:{index}", [0.23, 0.34 + (index % 2) * 0.08, width], [3.15, y, z], color, 0.012)
    room_piece(room, "desk-chair:seat", [0.60, 0.15, 0.56], [-1.35, 0.57, 0.18], palette["fabric"], 0.07)
    room_piece(room, "desk-chair:back", [0.58, 0.72, 0.16], [-1.35, 0.98, 0.46], palette["fabric"], 0.07)
    room_cylinder(room, "desk-chair:post", 0.055, 0.43, [-1.35, 0.31, 0.18], palette["metal"])
    for angle in range(5):
        import math
        a = angle * (2 * math.pi / 5)
        room_piece(room, f"desk-chair:base:{angle}", [0.36, 0.045, 0.07], [-1.35 + math.cos(a) * 0.17, 0.08, 0.18 + math.sin(a) * 0.17], palette["metal"], 0.02)

    # Bedroom: framed bed, mattress, duvet, pillows, headboard and two nightstands.
    room = "room:bedroom"
    room_piece(room, "bed:frame", [2.1, 0.34, 2.28], [-0.10, 0.24, 0.56], palette["wood"], 0.045)
    room_piece(room, "bed:mattress", [1.98, 0.28, 2.12], [-0.10, 0.53, 0.56], palette["linen"], 0.09)
    room_piece(room, "bed:duvet", [1.94, 0.14, 1.36], [-0.10, 0.72, 0.88], palette["fabric"], 0.065)
    room_piece(room, "bed:runner", [1.96, 0.045, 0.30], [-0.10, 0.80, 1.34], palette["accent"], 0.022)
    room_piece(room, "bed:headboard", [2.14, 1.08, 0.16], [-0.10, 0.75, -0.66], palette["wood"], 0.055)
    for x in (-0.64, 0.44):
        room_piece(room, f"bed:pillow:{x}", [0.86, 0.17, 0.47], [x, 0.76, -0.24], palette["linen"], 0.08)
    for x in (-1.53, 1.33):
        room_piece(room, f"nightstand:body:{x}", [0.52, 0.53, 0.48], [x, 0.28, -0.10], palette["wood"], 0.035)
        room_piece(room, f"nightstand:top:{x}", [0.58, 0.07, 0.54], [x, 0.58, -0.10], palette["oak"], 0.02)
        room_cylinder(room, f"nightstand:lamp-base:{x}", 0.13, 0.045, [x, 0.64, -0.10], palette["metal"])
        room_cylinder(room, f"nightstand:lamp-stem:{x}", 0.022, 0.22, [x, 0.77, -0.10], palette["metal"])
        room_piece(room, f"nightstand:lamp-shade:{x}", [0.25, 0.18, 0.25], [x, 0.97, -0.10], palette["linen"], 0.07)
    room_piece(room, "bedroom:wardrobe", [0.62, 1.95, 1.72], [3.32, 0.98, -1.02], palette["wood"], 0.045)
    for z in (-1.42, -0.62):
        room_piece(room, f"wardrobe:door:{z}", [0.035, 1.78, 0.77], [2.99, 1.02, z], palette["oak"], 0.02)
        room_cylinder(room, f"wardrobe:handle:{z}", 0.022, 0.16, [2.95, 1.03, z + 0.28], palette["metal"], 12)

    # Entrance: recognizable door, low shoe storage, bench and potted plant.
    room = "room:entrance"
    room_piece(room, "entry:door", [0.11, 2.05, 0.96], [-1.52, 1.02, 0.38], palette["wood"], 0.035)
    room_piece(room, "entry:door-inlay", [0.018, 1.25, 0.58], [-1.45, 1.12, 0.38], palette["oak"], 0.025)
    room_cylinder(room, "entry:door-handle", 0.035, 0.08, [-1.40, 1.02, 0.74], palette["metal"], 16)
    room_piece(room, "shoe-cabinet:body", [1.42, 0.82, 0.38], [-0.42, 0.41, -1.70], palette["wood"], 0.04)
    room_piece(room, "shoe-cabinet:top", [1.50, 0.08, 0.43], [-0.42, 0.86, -1.70], palette["oak"], 0.025)
    for x in (-0.84, -0.20):
        room_piece(room, f"shoe-cabinet:front:{x}", [0.55, 0.65, 0.03], [x, 0.40, -1.49], palette["oak"], 0.02)
        room_cylinder(room, f"shoe-cabinet:pull:{x}", 0.025, 0.04, [x, 0.42, -1.46], palette["metal"], 12)
    room_piece(room, "entry:bench-seat", [1.0, 0.12, 0.40], [0.92, 0.48, -1.65], palette["fabric"], 0.05)
    for x in (0.50, 1.34):
        room_piece(room, f"entry:bench-leg:{x}", [0.055, 0.44, 0.055], [x, 0.22, -1.65], palette["wood"])
    room_cylinder(room, "entry:planter", 0.20, 0.36, [1.18, 0.18, 1.60], palette["accent"], 20)
    for dx, dy, dz, dims in (
        (-0.18, 0.62, 0, (0.24, 0.58, 0.22)), (0.16, 0.72, 0.06, (0.26, 0.72, 0.24)),
        (0.0, 0.80, -0.14, (0.22, 0.64, 0.20)),
    ):
        room_sphere(room, f"entry:plant-leaf:{dx}", dims, [1.18 + dx, dy, 1.60 + dz], palette["green"])

    # Kitchen: continuous cabinets, stone worktops, island, sink, faucet,
    # cooktop, refrigerator and readable stools.
    room = "room:kitchen"
    room_piece(room, "kitchen:base-cabinets", [2.72, 0.78, 0.61], [-0.12, 0.39, 1.49], palette["wood"], 0.035)
    room_piece(room, "kitchen:countertop", [2.86, 0.10, 0.72], [-0.12, 0.83, 1.49], palette["linen"], 0.035)
    for x in (-1.10, -0.45, 0.20, 0.85):
        room_piece(room, f"kitchen:cabinet-front:{x}", [0.59, 0.67, 0.03], [x, 0.39, 1.18], palette["oak"], 0.018)
        room_piece(room, f"kitchen:cabinet-pull:{x}", [0.17, 0.025, 0.025], [x, 0.42, 1.15], palette["metal"], 0.008)
    room_piece(room, "kitchen:sink-basin", [0.68, 0.07, 0.42], [-0.45, 0.90, 1.46], palette["metal"], 0.08)
    room_cylinder(room, "kitchen:faucet-stem", 0.027, 0.28, [-0.45, 1.06, 1.27], palette["metal"], 16)
    room_cylinder(room, "kitchen:faucet-spout", 0.025, 0.26, [-0.45, 1.19, 1.40], palette["metal"], 16)
    room_piece(room, "kitchen:cooktop", [0.78, 0.04, 0.54], [0.66, 0.90, 1.47], palette["glass"], 0.025)
    for x, z, radius in ((0.42, 1.34, 0.14), (0.87, 1.34, 0.14), (0.42, 1.60, 0.11), (0.87, 1.60, 0.11)):
        room_cylinder(room, f"kitchen:burner:{x}:{z}", radius, 0.024, [x, 0.94, z], palette["metal"], 24)
    room_piece(room, "kitchen:wall-cabinets", [2.55, 0.72, 0.40], [-0.12, 1.67, 1.84], palette["wood"], 0.035)
    for x in (-0.92, -0.12, 0.68):
        room_piece(room, f"kitchen:upper-door:{x}", [0.72, 0.66, 0.03], [x, 1.67, 1.62], palette["oak"], 0.02)
    room_piece(room, "kitchen:island-body", [1.38, 0.83, 0.82], [1.38, 0.42, -0.10], palette["wood"], 0.035)
    room_piece(room, "kitchen:island-top", [1.52, 0.10, 0.94], [1.38, 0.89, -0.10], palette["linen"], 0.04)
    room_piece(room, "kitchen:fridge-body", [0.68, 1.80, 0.72], [3.20, 0.90, 1.25], palette["sensor"], 0.055)
    room_piece(room, "kitchen:fridge-freezer-line", [0.60, 0.025, 0.02], [3.20, 0.70, 0.87], palette["metal"], 0.008)
    room_piece(room, "kitchen:fridge-handle", [0.035, 0.64, 0.045], [2.84, 0.90, 1.15], palette["metal"], 0.012)
    for x in (0.70, 1.86):
        room_cylinder(room, f"kitchen:stool-seat:{x}", 0.24, 0.10, [x, 0.67, -0.94], palette["fabric"])
        room_cylinder(room, f"kitchen:stool-post:{x}", 0.035, 0.58, [x, 0.37, -0.94], palette["metal"], 16)
        room_cylinder(room, f"kitchen:stool-foot:{x}", 0.20, 0.04, [x, 0.07, -0.94], palette["metal"])

    # Every furniture mesh is demonstrative, generated from this fixture, and
    # carries the space identity for future browsing and selection.

    for device in model["objects"]:
        room_anchor = room_anchors[device["space_id"]]
        device_anchor = anchor(
            device["id"], device["transform"]["position"], room_anchor,
            quanyu_object_id=device["id"],
            quanyu_space_id=device["space_id"],
            quanyu_entity_ids=",".join(device["ha"]["entity_ids"]),
            quanyu_demo_fixture=True,
        )
        resource = next((item for item in model["resources"] if item["id"] == device["resource_id"]), None)
        mat = palette["gateway"] if resource and resource["uri"].endswith("/gateway/v1") else palette["sensor"] if resource and resource["uri"].endswith("/sensor/v1") else palette["device"]
        visual = cube(
            f"{device['id']} | {device['name']}",
            device["size"], [0, 0, 0], mat, min(0.035, min(device["size"]) * 0.16),
        )
        visual.parent = device_anchor
        visual["quanyu_object_id"] = device["id"]
        visual["quanyu_space_id"] = device["space_id"]
        visual["quanyu_entity_ids"] = ",".join(device["ha"]["entity_ids"])
        visual["quanyu_demo_fixture"] = True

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
        "blend": str(blend_path),
        "glb": str(glb_path),
        "rooms": len(room_anchors),
        "objects": len(model["objects"]),
        "fixture": str(fixture_path),
        "coordinate_system": model["coordinate_system"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--blend", required=True)
    parser.add_argument("--glb", required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    print(json.dumps(build(args.fixture, args.blend, args.glb), ensure_ascii=False))


if __name__ == "__main__":
    main()
