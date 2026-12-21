const fs = require('node:fs');
const { chromium } = require('playwright');
const { createHash } = require('node:crypto');

(async () => {
  const base = process.env.QYZL_DEMO_URL || 'http://127.0.0.1:4194';
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH,
    args: ['--enable-webgl','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
  try {
    const page = await browser.newPage({ viewport: {width:1440,height:980} });
    const build = process.env.QYZL_EXPECTED_BUILD || 'mercado-type-a-p1-r3';
    const glb = page.waitForResponse(response => response.url().endsWith(`/assets/${build}.glb`));
    await page.goto(`${base}/#/lovelace/residential-approval`);
    const twin = page.locator('qyzl-space-twin-view');
    await twin.locator('.asset-status').getByText('Blender 家具 24 组', {exact:false}).waitFor();
    const canvas = twin.locator('canvas');
    const whole = await canvas.evaluate(async canvas => {
      const { Vector3 } = await import('/quanyu/vendor/three.module.js');
      const d = canvas.__qzDebug;
      d.scene.updateMatrixWorld(true);
      const bounds = (a) => [Math.min(...a.map(p => p[0])),Math.min(...a.map(p => p[2])),Math.max(...a.map(p => p[0])),Math.max(...a.map(p => p[2]))];
      const p = new Vector3();
      const vertices = (mesh) => {
        const buf = mesh.geometry.attributes.position;
        return Array.from({length:buf.count}, (_,i) => mesh.localToWorld(p.fromBufferAttribute(buf,i)).toArray());
      };
      const parts = Object.fromEntries(d.furnitureNodes.map(group => {
        const all = [];
        const pieces = [];
        group.children[0].traverse(mesh => {
          if (!mesh.isMesh) return;
          const pts = vertices(mesh);
          for (const vertex of pts) all.push(vertex);
          pieces.push({name:mesh.name, bounds:bounds(pts)});
        });
        return [group.name.replace(/^furniture:/,''), {
          room:group.userData.quanyu_space_id.replace(/^room:/,''), bounds:bounds(all), pieces,
          matrix:[...group.matrixWorld.elements],
        }];
      }));
      return {build:d.planGeometry.revision, parts};
    });
    const inRoom = {};
    for (const room of [...new Set(Object.values(whole.parts).map(p=>p.room))]) {
      await twin.locator(`button[data-room="${room}"]`).click();
      inRoom[room] = await canvas.evaluate(c => Object.fromEntries(c.__qzDebug.furnitureNodes.filter(n=>n.visible).map(n=>[n.name.replace(/^furniture:/,''),[...n.matrixWorld.elements]])));
    }
    if (whole.build !== build) throw new Error(`Unexpected build ${whole.build}`);
    const response = await glb;
    const glbSHA256 = createHash('sha256').update(await response.body()).digest('hex');
    fs.writeFileSync(process.argv[2], JSON.stringify({...whole,base,glbSHA256,inRoom},null,2));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;});
