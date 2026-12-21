const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const build = process.env.QYZL_EXPECTED_BUILD || "mercado-type-a-p1-r3";
  const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH,
    args: ['--enable-webgl','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
  try {
    const base = process.env.QYZL_DEMO_URL || 'http://127.0.0.1:4194';
    const output = process.argv[2];
    assert(output, 'Supply an evidence directory');
    fs.mkdirSync(output, { recursive: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 980 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const assetResponse = page.waitForResponse(response => response.url().endsWith(`/assets/${build}.glb`));
    await page.goto(`${base}/#/lovelace/residential-approval`, { waitUntil: 'domcontentloaded' });
    const twin = page.locator('qyzl-space-twin-view');
    await twin.locator('.source').getByText('Mercado Type A', { exact: false }).waitFor();
    const asset = await assetResponse;
    assert.equal(asset.status(),200);
    await twin.locator('.asset-status').getByText('Blender 家具 24 组', { exact: false }).waitFor({timeout: 30000});
    const images = await twin.locator('.references img').evaluateAll(nodes => Promise.all(nodes.map(async image => {
      await image.decode();
      return { src: image.src, width: image.naturalWidth, height: image.naturalHeight };
    })));
    assert.equal(images.length, 5);
    const canvas = twin.locator('canvas');
    const pause = () => canvas.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await pause();
    await page.screenshot({path: path.join(output,'whole.png')});
    await twin.getByRole('button',{name:'全高墙体',exact:true}).click();
    await pause();
    const snapshot = await canvas.evaluate(async canvas => {
      const THREE = await import('/quanyu/vendor/three.module.js');
      const d = canvas.__qzDebug;
      const v = new THREE.Vector3();
      const wp = (mesh,x=0,y=0,z=0) => mesh.localToWorld(v.set(x,y,z)).toArray();
      const extent = (mesh) => new THREE.Box3().setFromObject(mesh);
      const pair = (mesh) => {
        const length = mesh.geometry.parameters.width/2;
        return [wp(mesh,-length),wp(mesh,length)];
      };
      const measureFeature = group => ({ id: group.userData.quanyu_feature_id,
        ends: [wp(group.getObjectByName('jamb:0')),wp(group.getObjectByName('jamb:1'))],
        leaf: group.getObjectByName('open-leaf') ? pair(group.getObjectByName('open-leaf')) : null });
      d.scene.updateMatrixWorld(true);
      const roomIds = [...d.rooms.keys()];
      const plan = d.structure;
      const slab = (mesh) => {
        const pos = mesh.geometry.attributes.position;
        return [...new Map(Array.from({length:pos.count},(_,i) => {
          const [x,,z] = wp(mesh,pos.getX(i),pos.getY(i),pos.getZ(i));
          return [`${x.toFixed(4)},${z.toFixed(4)}`,[x,z]];
        })).values()];
      };
      const furniture = d.furnitureNodes.map(group => {
        const box = extent(group);
        return { id: group.name, meshOrigin: wp(group.children[0]), aabb: [box.min.toArray(),box.max.toArray()],
          worldRotation: group.getWorldQuaternion(new THREE.Quaternion()).toArray(),
          parts: group.userData.quanyu_part_count };
      });
      return { modelId:d.model.model_id,schema:d.model.schema_version,build:d.planGeometry.revision,
        assets: d.assetState, roomIds, renderer:{...d.renderer.info.render},
        wallPieces:d.wallNodes.map(mesh => {
          const box = extent(mesh);
          return {id:mesh.userData.quanyu_wall_id,kind:mesh.userData.quanyu_wall_kind,line:pair(mesh),vertical:[box.min.y,box.max.y],thickness:mesh.geometry.parameters.depth};
        }), doors:d.doorNodes.map(measureFeature), windows:d.windowNodes.map(measureFeature),
        shell:slab(plan.shell), rooms:Object.fromEntries([...plan.rooms].map(([id,{primary}])=>[id,slab(primary)])),
        balcony:slab(plan.balcony.getObjectByName('balcony:deck')),rail:pair(plan.balcony.getObjectByName('balcony:handrail')),
        furniture };
    });
    assert.equal(snapshot.schema, 'quanyu.spatial-model/v1');
    assert.equal(snapshot.build, build);
    assert.equal(snapshot.assets.status,'loaded');
    assert.equal(snapshot.doors.length,12);
    assert.equal(snapshot.windows.length,3);
    assert(snapshot.furniture.every(item => item.parts >= 1));
    assert(snapshot.renderer.triangles > 20000);
    assert(snapshot.wallPieces.some(item => item.kind === 'lintel' && item.vertical[1] >= 2.699));
    await page.screenshot({ path: path.join(output,'full-walls.png') });
    for (const key of snapshot.roomIds) {
      await twin.locator(`button[data-room="${key}"]`).click();
      await pause();
      const shown = await canvas.evaluate(el => {
        const d = el.__qzDebug;
        return { visibleObjects: d.furnitureNodes.filter(node => node.visible).map(node=>node.userData.quanyu_space_id),
          visibleFloors: [...d.structure.rooms].filter(([,item])=>item.zone.visible).map(([key])=>key) };
      });
      assert(shown.visibleObjects.every(id => id === `room:${key}`));
      assert.deepEqual(shown.visibleFloors, key==='balcony' ? [] : [`room:${key}`]);
      await page.screenshot({path:path.join(output,`room-${key}.png`)});
    }
    await twin.getByRole('button',{name:'俯视',exact:true}).click();
    await pause();
    await page.screenshot({path:path.join(output,'orthographic-ui.png')});
    const ortho = await canvas.evaluate(async canvas => {
      const {Vector3} = await import('/quanyu/vendor/three.module.js');
      const {renderer,scene,camera,structure} = canvas.__qzDebug;
      renderer.render(scene,camera);
      const xy = (x,z) => {
        const p = new Vector3(x,0,z).project(camera);
        return [(p.x+1)*canvas.width/2,(1-p.y)*canvas.height/2];
      };
      return { data: canvas.toDataURL('image/png'), registration: [xy(0,0),xy(1,0),xy(0,1)],
        direction: camera.getWorldDirection(new Vector3()).toArray(), restored: structure.renderGroups.every(n => n.visible) };
    });
    assert(ortho.direction[1] < -.99999 && ortho.restored);
    fs.writeFileSync(path.join(output,'orthographic-three.png'),Buffer.from(ortho.data.split(',')[1],'base64'));
    delete ortho.data;
    const dragBox = await canvas.boundingBox();
    const before = await canvas.evaluate(c=>c.__qzDebug.camera.position.toArray());
    await twin.getByRole('button',{name:'立体',exact:true}).click();
    await pause();
    const dragOrigin = await canvas.evaluate(c=>c.__qzDebug.camera.position.toArray());
    await page.mouse.move(dragBox.x+dragBox.width*.51,dragBox.y+dragBox.height*.45);
    await page.mouse.down();
    await page.mouse.move(dragBox.x+dragBox.width*.62,dragBox.y+dragBox.height*.45,{steps: 4});
    await page.mouse.up();
    await pause();
    const after = await canvas.evaluate(c=>c.__qzDebug.camera.position.toArray());
    assert.notDeepEqual(dragOrigin,after);
    assert.notDeepEqual(before,after);
    const sha256 = data => createHash('sha256').update(data).digest('hex');
    const modules = ['frontend_latest/main.js','quanyu/residential-approval.fixture.json','quanyu/spatial/twin-scene.js','quanyu/spatial/residential-structure.js','quanyu/spatial/space-twin-view.js'];
    const served = {};
    for (const module of modules) {
      const response = await page.request.get(`${base}/${module}`);
      assert(response.ok(),module);
      served[module] = sha256(await response.body());
    }
    served[asset.url().replace(`${base}/`,'')] = sha256(await asset.body());
    await page.goto(`${base}/#/lovelace/model-preview`);
    const legacy = page.locator('qyzl-space-twin-view canvas');
    await legacy.waitFor();
    await page.waitForFunction(() => {
      const find = root => {
        const view = root.querySelector('qyzl-space-twin-view');
        if(view) return view.shadowRoot?.querySelector('canvas')?.__qzDebug?.assetState?.status==='legacy';
        for(const el of root.querySelectorAll('*')) if(el.shadowRoot && find(el.shadowRoot)) return true;
        return false;
      };
      return find(document);
    });
    await page.goto(`${base}/#/lovelace/spaces`);
    await page.locator('qyzl-space-card').waitFor();
    assert.deepEqual(errors, []);
    const evidence = { base, served, snapshot, ortho, images, interactions: { dragOrigin,after, roomViews:snapshot.roomIds, legacyModelPreview:true, legacySpaces:true }, errors };
    fs.writeFileSync(path.join(output,'browser-runtime.json'), JSON.stringify(evidence,null,2));
    console.log(JSON.stringify({build:snapshot.build,asset:snapshot.assets,renderer:snapshot.renderer,rooms:snapshot.roomIds,errors}));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
