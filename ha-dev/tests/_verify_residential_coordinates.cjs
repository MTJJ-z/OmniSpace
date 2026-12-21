const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const baseUrl = process.env.QYZL_DEMO_URL || "http://127.0.0.1:4183";
const coordinatePath = path.resolve(__dirname, "../../项目资料/01_真实住宅户型_三房审批稿/coordinate-data.json");
const output = path.resolve(__dirname, "../../项目资料/01_真实住宅户型_三房审批稿/runtime-coordinate-evidence.json");
const coordinate = JSON.parse(fs.readFileSync(coordinatePath, "utf8"));

function closeEnough(a, b, tolerance = 1e-4) {
  return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, index) => Math.abs(value - b[index]) <= tolerance);
}
function endpointMatch(actual, expected) {
  return closeEnough(actual[0], expected[0]) && closeEnough(actual[1], expected[1]);
}

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH || undefined,
    args: ["--enable-webgl", "--ignore-gpu-blocklist"],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${baseUrl}/#/lovelace/residential-approval`, { waitUntil: "domcontentloaded" });
  const twin = page.locator("qyzl-space-twin-view");
  await twin.locator(".source").getByText("真实户型参考", { exact: false }).waitFor({ timeout: 15000 });
  const canvas = twin.locator("canvas");
  await canvas.evaluate((node) => Boolean(node.__qzDebug) || new Promise((resolve) => {
    const timer = setInterval(() => { if (node.__qzDebug) { clearInterval(timer); resolve(true); } }, 50);
    setTimeout(() => { clearInterval(timer); resolve(false); }, 15000);
  })).then((ready) => assert.equal(ready, true, "Three.js debug scene did not initialize"));

  const runtime = await canvas.evaluate((node) => {
    const debug = node.__qzDebug;
    const position = (object3d) => { const e = object3d.matrixWorld.elements; return [e[12], e[13], e[14]]; };
    const rotation = (object3d) => object3d.rotation.toArray().slice(0, 3);
    return {
      model_id: debug.model.model_id,
      renderer: { calls: debug.renderer.info.render.calls, triangles: debug.renderer.info.render.triangles },
      coordinate_system: debug.model.coordinate_system,
      transform: debug.model.metadata.transform,
      rooms: [...debug.rooms.entries()].map(([key, value]) => ({ key, world_center: position(value.group), size: value.size })),
      objects: [...debug.devices.entries()].map(([id, value]) => ({ id, world_position: position(value.group), rotation: rotation(value.group), footprint_m: value.group.userData.quanyu_footprint_m, part_count: value.group.userData.quanyu_part_count })),
      walls: debug.wallNodes.map((node) => ({ id: node.userData.quanyu_wall_id, kind: node.userData.quanyu_wall_kind, start: node.userData.quanyu_wall_start, end: node.userData.quanyu_wall_end })),
      openings: debug.doorNodes.map((node) => ({ id: node.userData.quanyu_feature_id, width_m: node.userData.quanyu_width_m, endpoints: node.userData.quanyu_endpoints, direction: debug.planGeometry.door_swings?.find((item) => item.opening_id === node.userData.quanyu_feature_id)?.direction })),
      windows: debug.windowNodes.map((node) => ({ id: node.userData.quanyu_feature_id, width_m: node.userData.quanyu_width_m, endpoints: node.userData.quanyu_endpoints })),
      balcony: Boolean(debug.scene.getObjectByName("balcony:structure")),
      plan_feature_count: debug.planFeatureNodes.length,
    };
  });

  const expected = coordinate.geometry_reference;
  const sofaBefore = runtime.objects.find((item) => item.id === "furniture:living-sofa");
  const actualByWall = new Map();
  for (const wall of runtime.walls) actualByWall.set(wall.id, [...(actualByWall.get(wall.id) ?? []), wall]);
  const wallChecks = expected.walls.map((wall) => {
    const actualSegments = actualByWall.get(wall.id) ?? [];
    const expectedLength = Math.hypot(wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]);
    const expectedVisibleLength = expectedLength - (wall.apertures ?? []).reduce((sum, id) => {
      const feature = [...expected.openings, ...expected.windows].find((item) => item.id === id);
      return sum + (feature?.width_m ?? 0);
    }, 0);
    const actualLength = actualSegments.reduce((sum, item) => sum + Math.hypot(item.end[0] - item.start[0], item.end[1] - item.start[1]), 0);
    const hasExpectedCoverage = Math.abs(actualLength - expectedVisibleLength) < 1e-3;
    return { id: wall.id, expected_start: wall.start, expected_end: wall.end, actual_segments: actualSegments, expected_length_m: expectedLength, expected_visible_length_m: expectedVisibleLength, actual_length_m: actualLength, deviation_m: actualLength - expectedVisibleLength, pass: hasExpectedCoverage && actualSegments.length > 0 };
  });
  const openingChecks = expected.openings.map((item) => {
    const actual = runtime.openings.find((candidate) => candidate.id === item.id);
    return { id: item.id, expected_endpoints: item.endpoints, actual_endpoints: actual?.endpoints ?? [], expected_width_m: item.width_m, actual_width_m: actual?.width_m, swing_direction: item.swing_direction, pass: Boolean(actual) && endpointMatch(actual.endpoints, item.endpoints) && Math.abs(actual.width_m - item.width_m) < 1e-4 };
  });
  const windowChecks = expected.windows.map((item) => {
    const actual = runtime.windows.find((candidate) => candidate.id === item.id);
    return { id: item.id, expected_endpoints: item.endpoints, actual_endpoints: actual?.endpoints ?? [], expected_width_m: item.width_m, actual_width_m: actual?.width_m, pass: Boolean(actual) && endpointMatch(actual.endpoints, item.endpoints) && Math.abs(actual.width_m - item.width_m) < 1e-4 };
  });
  const furnitureChecks = expected.furniture.map((item) => {
    const actual = runtime.objects.find((candidate) => candidate.id === item.id);
    return { id: item.id, reference_image: item.reference, expected_center_world: item.center_world, actual_center_world: actual?.world_position ?? [], center_delta: actual ? actual.world_position.map((value, index) => value - item.center_world[index]) : [], expected_footprint_m: item.footprint_m, actual_footprint_m: actual?.footprint_m ?? [], expected_rotation_y: item.rotation_y, actual_rotation_y: actual?.rotation?.[1], part_count: actual?.part_count ?? 0, pass: Boolean(actual) && closeEnough(actual.world_position, item.center_world) && closeEnough(actual.footprint_m, [item.footprint_m[0], item.footprint_m[1]]) && Math.abs((actual.rotation?.[1] ?? 0) - item.rotation_y) < 1e-4 && actual.part_count >= 3 };
  });
  const result = {
    url: `${baseUrl}/#/lovelace/residential-approval`,
    model_id: runtime.model_id,
    renderer: runtime.renderer,
    page_errors: errors,
    coordinate_system: runtime.coordinate_system,
    transform: runtime.transform,
    source_geometry: { file: coordinate.source_image, bbox_px: coordinate.source_image_plan_bbox_px, original_png_used: true },
    visual_references: coordinate.visual_reference_images,
    geometry_validation: {
      basis: expected.basis,
      wall_checks: wallChecks,
      opening_checks: openingChecks,
      window_checks: windowChecks,
      balcony: { expected: expected.balcony.boundary_world_xz, runtime_present: runtime.balcony, pass: runtime.balcony },
      furniture_checks: furnitureChecks,
      plan_feature_count: runtime.plan_feature_count,
      pass: wallChecks.every((item) => item.pass) && openingChecks.every((item) => item.pass) && windowChecks.every((item) => item.pass) && furnitureChecks.every((item) => item.pass) && runtime.balcony,
    },
  };
  await twin.getByRole("button", { name: "卧室 2", exact: true }).click();
  await twin.getByRole("button", { name: "房间", exact: true }).click();
  await twin.getByRole("button", { name: "主卧", exact: true }).click();
  await twin.getByRole("button", { name: "俯视", exact: true }).click();
  await page.screenshot({ path: path.resolve(__dirname, "../dist/residential-approval-coordinate-top.png"), fullPage: true });
  const sofaAfter = await canvas.evaluate((node) => {
    const item = node.__qzDebug.devices.get("furniture:living-sofa");
    const e = item.group.matrixWorld.elements;
    return { world_position: [e[12], e[13], e[14]], rotation: item.group.rotation.toArray().slice(0, 3) };
  });
  result.room_switch_stability = {
    object_id: "furniture:living-sofa",
    before: { world_position: sofaBefore.world_position, rotation: sofaBefore.rotation },
    after: sofaAfter,
    position_delta: sofaAfter.world_position.map((value, index) => value - sofaBefore.world_position[index]),
    rotation_delta: sofaAfter.rotation.map((value, index) => value - sofaBefore.rotation[index]),
    pass: closeEnough(sofaAfter.world_position, sofaBefore.world_position) && closeEnough(sofaAfter.rotation, sofaBefore.rotation),
  };
  result.runtime_coordinate_consistency = {
    model_id: runtime.model_id,
    right_handed_y_up_meters: runtime.coordinate_system,
    room_count: runtime.rooms.length,
    object_count: runtime.objects.length,
    room_switch_and_top_view_pass: result.room_switch_stability.pass,
  };
  fs.writeFileSync(output, JSON.stringify(result, null, 2), "utf8");
  console.log(JSON.stringify(result, null, 2));
  assert.deepEqual(errors, []);
  assert.equal(result.geometry_validation.pass, true);
  await browser.close();
})().catch((error) => { console.error(error); process.exit(1); });
