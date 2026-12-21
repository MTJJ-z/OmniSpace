"""Contract and persistence checks without a running Home Assistant."""

import copy
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase

MODULE_PATH = Path(__file__).parents[1] / "custom_components/quanyu_zhilian/spatial_model.py"
SPEC = importlib.util.spec_from_file_location("quanyu_spatial_model", MODULE_PATH)
spatial_model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(spatial_model)


class JsonStore:
    def __init__(self, path):
        self.path = path
        self.ignore_write = False

    async def async_load(self):
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return None

    async def async_save(self, model):
        if not self.ignore_write:
            self.path.write_text(json.dumps(model, allow_nan=False), encoding="utf-8")


class AirModelTests(TestCase):
    def test_demo_scope_and_assets(self):
        path = Path(__file__).parents[1] / "examples/first_room/air_model.json"
        model = json.loads(path.read_bytes())
        model["metadata"]["device_models"] = {"abc": "lamp"}
        spatial_model.validate_model(model)
        for patch in ({"origin":"production"}, {"scene_rule":"automation.other"},
                      {"air_demo":1}, {"device_models":{"abc":"bad"}}, {"device_models":[]},):
            with self.subTest(patch=patch), self.assertRaises(spatial_model.SpatialModelError):
                spatial_model.validate_model(model | {"metadata":model["metadata"] | patch})
        with self.assertRaises(spatial_model.SpatialModelError):
            spatial_model.validate_model(model | {"model_id":"other"})


class SpatialModelTests(TestCase):
    def test_items_support_unknown_geometry_and_room_relative_contact(self):
        model = json.loads((MODULE_PATH.parents[2] / "examples/first_room/model.json").read_text(encoding="utf-8"))
        link = model["placements"][0]
        item = model["items"][0]
        spatial_model.validate_model(model)
        self.assertEqual(spatial_model.contact_position(item, link), [-0.5, 0.75, -0.2])
        item["position"] = [1, 0, 0.2]
        self.assertEqual(spatial_model.contact_position(item, link), [1.5, 0.75, 0.0])
        del item["position"], item["size"]
        spatial_model.validate_model(model)
        self.assertIsNone(spatial_model.contact_position(item, link))
        self.assertIsNone(spatial_model.contact_position(item, {}))

    def test_items_and_placements_are_strict(self):
        base = spatial_model.load_fixture()
        item = {"id": "desk", "name": "Desk", "space_id": "room:living", "size": [1, 1, 1]}
        link = {"device_id": "lamp", "on_item_id": "desk"}
        model = base | {"items": [item], "placements": [link]}
        spatial_model.validate_model(model)
        for patch in [
            {"items": [item, item]}, {"items": [item | {"id": "room:living"}]},
            {"items": [item | {"space_id": "floor:main"}]},
            {"items": [item | {"size": [1, 0, 1]}]},
            {"items": [item | {"position": [0, True, 0]}]},
            {"items": [item | {"temperature": 28}]},
            {"placements": [link, link]}, {"placements": [None]},
            {"placements": [link | {"on_item_id": "lamp"}]},
            {"placements": [link | {"offset_xz": [0, 0.51]}]},
            {"placements": [link | {"offset_xz": [0, float("nan")]}]},
        ]:
            with self.subTest(patch=patch), self.assertRaises(spatial_model.SpatialModelError):
                spatial_model.validate_model(model | patch)

    def test_fixture_covers_rooms_ha_objects_and_resources(self):
        model = spatial_model.load_fixture()
        self.assertEqual(len(model["spaces"]), 6)
        self.assertEqual(len(model["objects"]), 22)
        self.assertEqual(len(model["resources"]), 14)
        self.assertEqual({row["key"] for row in model["spaces"] if row["type"] == "room"}, {"01", "02", "03", "04", "05"})

    def test_residential_approval_fixture_accepts_geometry_extension(self):
        path = MODULE_PATH.parent / "data" / "residential-approval.fixture.json"
        model = json.loads(path.read_text(encoding="utf-8"))
        spatial_model.validate_model(model)
        self.assertEqual(model["metadata"]["plan_geometry"]["tracing"]["pdf_sheet"], "A5.4")
        model["metadata"]["plan_geometry"] = []
        with self.assertRaisesRegex(spatial_model.SpatialModelError, "plan_geometry"):
            spatial_model.validate_model(model)

    def test_rejects_duplicate_entities_unknown_fields_and_invalid_references(self):
        model = spatial_model.load_fixture()
        duplicate, unknown, dangling, cycle, invalid_size, invalid_vector = (copy.deepcopy(model) for _ in range(6))
        duplicate["objects"][1]["ha"]["entity_ids"] = duplicate["objects"][0]["ha"]["entity_ids"]
        unknown["spaces"][0]["temporary_ui_state"] = True
        dangling["objects"][0]["resource_id"] = "missing"
        cycle["spaces"][1]["parent_id"] = cycle["spaces"][2]["id"]
        cycle["spaces"][2]["parent_id"] = cycle["spaces"][1]["id"]
        invalid_size["spaces"][0]["size"][0] = 0
        invalid_vector["spaces"][0]["transform"]["position"][0] = float("nan")
        for candidate, error in (
            (duplicate, "maps to multiple"), (unknown, "unknown fields"),
            (dangling, "missing resource"), (cycle, "hierarchy cycle"),
            (invalid_size, "positive"), (invalid_vector, "finite numbers"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(spatial_model.SpatialModelError, error):
                spatial_model.validate_model(candidate)


class SpatialStoreTests(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "model.json"
        self.backend = JsonStore(self.path)
        self.store = spatial_model.SpatialModelStore(self.backend)
        self.model = spatial_model.load_fixture()

    async def test_empty_store_does_not_seed_or_write_the_demo(self):
        model = spatial_model.validate_model(await self.store.async_get())
        self.assertEqual(model["metadata"]["origin"], "production")
        self.assertEqual(model["objects"], [])
        self.assertFalse(self.path.exists())

    async def test_saved_model_survives_reload_without_live_state(self):
        await self.store.async_save(self.model)
        loaded = await spatial_model.SpatialModelStore(JsonStore(self.path)).async_get()
        self.assertEqual(loaded, self.model)
        response = spatial_model.build_response(loaded, states={
            "light.qyzl_living_room_main": SimpleNamespace(
                state="on", attributes={"brightness": 128}, last_changed=None,
            ),
        })
        self.assertIs(spatial_model.validate_response(response), response)
        self.assertEqual(response["ha_snapshot"]["entities"]["light.qyzl_living_room_main"]["state"], "on")
        self.assertEqual(await self.backend.async_load(), response["model"])
        self.assertNotIn("ha_snapshot", response["model"])

    async def test_invalid_or_unconfirmed_save_preserves_the_previous_model(self):
        await self.store.async_save(self.model)
        previous_bytes = self.path.read_bytes()
        with self.assertRaises(spatial_model.SpatialModelError):
            await self.store.async_save({**self.model, "ha_snapshot": {}})
        self.backend.ignore_write = True
        with self.assertRaises(spatial_model.SpatialModelWriteError):
            await self.store.async_save({**self.model, "model_id": "new"})
        self.assertEqual(self.path.read_bytes(), previous_bytes)
        self.assertEqual(await self.store.async_get(), self.model)

    async def test_mercado_creation_guard_and_reload(self):
        empty = await self.store.async_get()
        seed = spatial_model.build_response(empty)["editable_seed"]
        self.assertFalse(self.path.exists())
        with self.assertRaises(spatial_model.SpatialModelError):
            await self.store.async_save(seed)
        await self.store.async_save(self.model)
        self.assertNotIn("editable_seed", spatial_model.build_response(self.model))
        with self.assertRaises(spatial_model.SpatialModelError):
            await self.store.async_save(seed, self.model)
        original = json.loads((MODULE_PATH.parent / "data/residential-approval.fixture.json").read_text(encoding="utf8"))
        await self.store.async_save(original)
        self.assertEqual(spatial_model.build_response(original)["editable_seed"], seed)
        modified = copy.deepcopy(seed)
        modified["spaces"][1]["ha"]["area_id"] = "study"
        with self.assertRaises(spatial_model.SpatialModelError):
            await self.store.async_save(modified, original)
        await self.store.async_save(seed, original)
        table = next(i for i in modified["items"] if i["id"] == "furniture:living-table")
        table.update(position=[0.3, 0, -0.5], yaw=1.5707963267948966)
        lamp = dict(device_id="lamp", on_item_id=table["id"], offset_xz=[0.2, -0.1])
        modified["placements"].append(lamp)
        await self.store.async_save(modified, seed)
        position = spatial_model.contact_position(table, lamp)
        for actual, expected in zip(position, [0.2, 0.42, -0.7], strict=True):
            self.assertAlmostEqual(actual, expected)
        for candidate, expected in [(seed, seed), (seed, None), (original, modified), (self.model, modified)]:
            with self.assertRaises(spatial_model.SpatialModelError):
                await self.store.async_save(candidate, expected)
        loaded = await spatial_model.SpatialModelStore(self.backend).async_get()
        self.assertEqual(loaded, modified)
        response = spatial_model.build_response(loaded)
        self.assertNotIn("editable_seed", response)
        self.assertEqual(response["original_model"], original)
        response["original_model"]["spaces"].clear()
        self.assertEqual(spatial_model.build_response(loaded)["original_model"], original)
        modified["spaces"][1]["ha"].clear()
        with self.assertRaises(spatial_model.SpatialModelError):
            await self.store.async_save(modified, loaded)
        modified["placements"].clear()
        await self.store.async_save(modified, loaded)


class MercadoTests(TestCase):
    def test_seed_matches_every_source_pose(self):
        model = spatial_model.validate_model(spatial_model.editable_seed())
        rooms = {r["id"]: r for r in model["spaces"]}
        rows = model["metadata"]["plan_geometry"]["furniture_reference"]
        self.assertEqual(len(model["items"]), 24)
        for item, source in zip(model["items"], rows, strict=True):
            self.assertEqual(item["id"], source["id"])
            self.assertEqual(item["size"], source["size_m"])
            self.assertEqual(item["yaw"], source["rotation_y"])
            origin = rooms[item["space_id"]]["transform"]["position"]
            for a, b, world in zip(origin, item["position"], source["center_world"], strict=True):
                self.assertAlmostEqual(a + b, world)

    def test_bound_area_exists_and_is_unique(self):
        model = spatial_model.editable_seed()
        lookup = {"study": True}.get
        model["spaces"][1]["ha"]["area_id"] = "study"
        spatial_model.validate_bound_areas(model, lookup)
        for area in ("study", "missing"):
            model["spaces"][2]["ha"]["area_id"] = area
            with self.assertRaises(spatial_model.SpatialModelError):
                spatial_model.validate_bound_areas(model, lookup)

    def test_untrusted_edits_cannot_change_provenance_or_escape_room(self):
        for change in (
            lambda m: m["items"].pop(),
            lambda m: m["items"][0].update(position=[100, 0, 0]),
            lambda m: m["items"][0].update(size=[20, 1, 1]),
            lambda m: m["items"][0].update(space_id="room:bed3"),
            lambda m: m["spaces"][1].update(size=[200, 3, 200]),
            lambda m: m["metadata"]["plan_geometry"]["furniture_reference"][0].update(basis="measured"),
            lambda m: m["metadata"]["plan_geometry"]["walls"].clear(),
        ):
            model = spatial_model.editable_seed()
            change(model)
            with self.assertRaises(spatial_model.SpatialModelError):
                spatial_model.validate_model(model)

    def test_annex_allowed_but_wall_gap_and_concave_cutout_rejected(self):
        model = spatial_model.editable_seed()
        room = next(r for r in model["spaces"] if r["id"] == "room:bed3")
        x, _, z = room["transform"]["position"]
        node = dict(position=[-0.25-x, 0, -0.3-z], size=[0.2, 1, 0.2], yaw=0.6)
        spatial_model.check_mercado_pose(node, room)
        for wx, wz in [(-0.75, -0.3), (-0.85, -0.77), (-0.25, -0.68)]:
            node["position"] = [wx-x, 0, wz-z]
            with self.assertRaises(spatial_model.SpatialModelError):
                spatial_model.check_mercado_pose(node, room)


class OvalTests(IsolatedAsyncioTestCase):
    async def test_old_pose_read_correct_restart(self):
        model = spatial_model.editable_seed()
        model["spaces"][1]["ha"]["area_id"] = "study"
        table = next(i for i in model["items"] if i["id"] == "furniture:living-table")
        table["yaw"] = 0.5235987755982988
        model["placements"] = [dict(device_id="test", on_item_id=table["id"], offset_xz=[.48,.30])]
        with TemporaryDirectory() as folder:
            path = Path(folder)/"model.json"
            path.write_text(json.dumps(model))
            before = path.read_bytes()
            store = spatial_model.SpatialModelStore(JsonStore(path))
            old = await store.async_get()
            spatial_model.validate_response(spatial_model.build_response(old))
            self.assertEqual(old, model)
            with self.assertRaisesRegex(spatial_model.SpatialModelError, "椭圆"):
                await store.async_save(model, old)
            self.assertEqual(path.read_bytes(), before)
            for offset in ([.52,0],[0,-.34],[.312,.272],[.18,.14]):
                model["placements"][0]["offset_xz"] = offset
                spatial_model.validate_model(model)
            await store.async_save(model, old)
            self.assertEqual(await spatial_model.SpatialModelStore(JsonStore(path)).async_get(), model)

    def test_rectangular_table_corner(self):
        model = json.loads((MODULE_PATH.parents[2]/"examples/first_room/model.json").read_bytes())
        model["items"][0].update(kind="table",size=[1.04,.42,.68],yaw=0.5235987755982988)
        model["placements"][0]["offset_xz"] = [.48,.30]
        spatial_model.validate_model(model)
        model["placements"][0]["offset_xz"] = [.521,.30]
        with self.assertRaises(spatial_model.SpatialModelError):
            spatial_model.validate_model(model)
