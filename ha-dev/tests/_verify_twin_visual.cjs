const { chromium } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH || undefined,
    args: ["--enable-webgl", "--ignore-gpu-blocklist"],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const glbResponses = [];
  page.on("response", (response) => {
    if (response.url().endsWith(".glb")) glbResponses.push({ status: response.status(), url: response.url() });
  });
  page.on("pageerror", (error) => { throw error; });
  const baseUrl = process.env.QYZL_DEMO_URL || "http://127.0.0.1:4180";
  await page.goto(`${baseUrl}/#/lovelace/model-preview`, { waitUntil: "domcontentloaded" });
  const status = page.locator("qyzl-space-twin-view .asset-status");
  await status.getByText("GLB 模型已加载", { exact: false }).waitFor({ timeout: 20000 });
  assert.ok(glbResponses.some((item) => item.status === 200 && item.url.includes("demo-home-living-review-v1.glb")));
  const draw = JSON.parse(await page.locator("qyzl-space-twin-view canvas")
    .evaluate((canvas) => JSON.stringify(canvas.__qzDebug.renderer.info.render)));
  assert.ok(draw.calls > 200, `the GLB should draw its furnished scene, got ${draw.calls} draw calls`);
  await page.screenshot({ path: "dist/twin-4180-overview.png", fullPage: true });

  const roomCases = [
    ["客厅", "room:living"],
    ["书房", "room:study"],
    ["卧室", "room:bedroom"],
    ["玄关", "room:entrance"],
    ["厨房", "room:kitchen"],
  ];
  const roomMeshCounts = {};
  for (const [label, selectedId] of roomCases) {
    await page.getByRole("button", { name: label, exact: true }).click();
    await page.getByRole("button", { name: "房间", exact: true }).click();
    await page.waitForTimeout(150);
    const counts = await page.locator("qyzl-space-twin-view canvas")
      .evaluate((canvas) => {
      const counts = {};
      canvas.__qzDebug.gltfRoot.traverse((node) => {
        if (!node.isMesh) return;
        const spaceId = node.userData?.quanyu_space_id;
        if (spaceId) counts[spaceId] = (counts[spaceId] ?? 0) + Number(node.visible);
      });
      return counts;
      });
    if (selectedId === "room:living") {
      const furniture = await page.locator("qyzl-space-twin-view canvas").evaluate(canvas => {
        const rendered = [];
        canvas.__qzDebug.gltfRoot.traverse(node => {
          if (!node.isMesh || !node.visible || !node.userData.quanyu_living_review) return;
          node.onAfterRender = () => rendered.push({ name: node.name, lit: node.material.isMeshStandardMaterial });
        });
        canvas.__qzDebug.renderer.render(canvas.__qzDebug.scene, canvas.__qzDebug.camera);
        return rendered;
      });
      assert.ok(furniture.length >= 50 && furniture.every(item => item.lit), JSON.stringify(furniture));
      assert.ok(furniture.some(item => item.name.includes("sofa-base")));
      await page.screenshot({ path: "dist/twin-4180-living.png", fullPage: true });
    }
    assert.ok(counts[selectedId] > 0, `${label} should show its Blender room meshes`);
    assert.ok(Object.entries(counts)
      .filter(([id]) => id !== selectedId && id.startsWith("room:"))
      .every(([, count]) => count === 0), `${label} view should isolate its room meshes`);
    roomMeshCounts[selectedId] = counts[selectedId];
  }
  await page.getByRole("button", { name: "书房", exact: true }).click();
  await page.getByRole("button", { name: "房间", exact: true }).click();
  await page.waitForTimeout(350);
  await page.screenshot({ path: "dist/twin-4180-study.png", fullPage: true });
  const markers = page.locator("qyzl-space-twin-view .object-marker");
  assert.equal(await markers.count(), 0, "the preview should have no floating device buttons");
  const selection = page.locator("qyzl-space-twin-view .selection");
  assert.equal(await selection.isVisible(), false, "the device selection panel should be hidden in the preview");
  await page.route("**/demo-home-living-review-v1.glb", (route) => route.fulfill({ status: 404, body: "missing asset" }));
  await page.reload({ waitUntil: "domcontentloaded" });
  await status.getByText("已切回几何代理", { exact: false }).waitFor({ timeout: 20000 });
  console.log(JSON.stringify({ glbResponses, draw, roomMeshCounts, markers: await markers.count() }, null, 2));
  await browser.close();
})().catch((error) => { console.error(error); process.exit(1); });
