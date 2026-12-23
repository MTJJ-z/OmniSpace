const { chromium } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH || undefined,
    args: ["--enable-webgl", "--ignore-gpu-blocklist"],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const baseUrl = process.env.QYZL_DEMO_URL || "http://127.0.0.1:4180";
  await page.goto(`${baseUrl}/#/lovelace/residential-approval`, { waitUntil: "domcontentloaded" });
  const twin = page.locator("qyzl-space-twin-view");
  await twin.locator(".source").getByText("真实户型参考", { exact: false }).waitFor({ timeout: 15000 });
  await twin.locator(".asset-status").getByText("Blender 家具 24 组", { exact: false })
    .waitFor({ timeout: 20000 });
  const snapshot = await twin.locator("canvas").evaluate((canvas) => ({
    calls: canvas.__qzDebug.renderer.info.render.calls,
    rooms: [...canvas.__qzDebug.rooms.keys()],
    objects: canvas.__qzDebug.devices.size,
    modelId: canvas.__qzDebug.model.model_id,
  }));
  assert.equal(snapshot.modelId, "quanyu.real-floorplan.mercado-type-a.v1");
  assert.deepEqual(snapshot.rooms.sort(), [
    "balcony", "bath1", "bath2", "bed2", "bed3", "hall", "kitchen", "living", "master",
  ]);
  assert.equal(snapshot.objects, 24);
  assert.ok(snapshot.calls > 0, "Three.js should render the approval scene");
  assert.equal(await twin.locator(".object-marker").count(), 0);
  assert.equal(await twin.locator(".selection").isVisible(), false);
  assert.equal(await twin.locator(".references img").count(), 5, "source and four visual references should be loaded");
  await twin.locator(".references img").evaluateAll((images) => Promise.all(images.map((image) => image.decode())));
  assert.match(await twin.locator(".disclosure").textContent(), /12 个门洞/);
  await page.screenshot({ path: "dist/residential-approval-whole.png", fullPage: true });

  for (const label of ["客厅", "厨房", "主卧", "卧室 2", "卧室 3"]) {
    await twin.getByRole("button", { name: label, exact: true }).click();
    await twin.getByRole("button", { name: "房间", exact: true }).click();
    await page.waitForTimeout(120);
    assert.equal(await twin.getByRole("button", { name: label, exact: true }).getAttribute("aria-pressed"), "true");
  }
  await twin.getByRole("button", { name: "俯视", exact: true }).click();
  await page.screenshot({ path: "dist/residential-approval-top.png", fullPage: true });
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ snapshot, errors }, null, 2));
  await browser.close();
})().catch((error) => { console.error(error); process.exit(1); });
