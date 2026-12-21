const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.goto("http://127.0.0.1:4180/#/lovelace/model-preview", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  const report = await page.evaluate(() => {
    const find = (root, s) => root.querySelector?.(s) || [...(root.querySelectorAll?.("*") || [])].map((e) => e.shadowRoot && find(e.shadowRoot, s)).find(Boolean);
    const d = find(document, "canvas").__qzDebug;
    const out = [];
    d.gltfRoot.traverse((n) => {
      if (n.isMesh && /sofaseat$|bedmattress|floor\\|backwall/i.test(n.name)) {
        const chain=[]; for(let p=n;p;p=p.parent) chain.push({name:p.name,type:p.type,visible:p.visible,layers:p.layers.mask});
        out.push({ name:n.name, visible:n.visible, frustumCulled:n.frustumCulled, p:n.position.toArray(), groups:n.geometry.groups, drawRange:n.geometry.drawRange, vertexCount:n.geometry.attributes.position?.count, indexCount:n.geometry.index?.count, chain, mat:Array.isArray(n.material)?n.material.map(m=>({type:m.type,color:m.color?.getHexString(),visible:m.visible,depthTest:m.depthTest,opacity:m.opacity,transparent:m.transparent,side:m.side})):n.material?.type });
      }
    });
    d.renderer.render(d.scene,d.camera);
    return { out, info:d.renderer.info.render, renderList:d.renderer.renderLists?.get(d.scene,d.camera)?.opaque?.map(x=>x.object.name).slice(0,30), canvas:[d.renderer.domElement.width,d.renderer.domElement.height], lost:d.renderer.getContext().isContextLost(),rootParent:d.gltfRoot.parent?.type, children:d.scene.children.map(x=>[x.type,x.name,x.visible,x.children.length]) };
  });
  console.log(JSON.stringify(report,null,2));
  await page.screenshot({ path:"dist/twin-recheck.png", fullPage:true });
  await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
