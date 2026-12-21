const {chromium}=require("playwright");
const assert=require("node:assert/strict");
(async()=>{
 const b=await chromium.launch({executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH,args:["--enable-unsafe-swiftshader"]});
 try {
 const page=await b.newPage({viewport:{width:1440,height:960}});
 const errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 const go=route=>page.goto(process.env.QYZL_DEMO_URL+"/#/lovelace/"+route);
 await go("model-preview");
 const view=page.locator("qyzl-space-twin-view");
 const canvas=view.locator("canvas");
 await canvas.waitFor();
 const sample=()=>canvas.evaluate(async c=>{
   await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
   const d=c.__qzDebug;
   return {mode:d.assetState.status,rooms:d.rooms.size,devices:d.devices.size,calls:d.renderer.info.render.calls,camera:d.camera.position.toArray()};
 });
 await page.waitForTimeout(1200);
 const overview=await sample();
 assert.equal(overview.mode,"legacy");
 assert.equal(overview.rooms,5);
 assert.equal(overview.devices,22);
 assert(overview.calls>0);
 await view.locator('[data-room="02"]').click();
 await view.locator('[data-view="room"]').click();
 const study=await sample();
 assert.notDeepEqual(study.camera,overview.camera);
 await go("home");
 const cards=page.locator("hui-tile-card");
 await cards.first().waitFor();
 const lamp=cards.nth(await cards.evaluateAll(ns=>ns.findIndex(n=>n._config.entity==="light.floor_lamp")));
 const state=()=>lamp.evaluate(n=>n.hass.states[n._config.entity].state);
 const initial=await state();
 const toggle=async()=>{await lamp.locator("ha-tile-icon").click();await page.waitForTimeout(600);return state()};
 const changed=await toggle();
 assert.notEqual(initial,changed);
 assert.equal(await toggle(),initial);
 await lamp.click({position:{x:94,y:25}});
 await page.getByRole("dialog").waitFor();
 assert.deepEqual(errors,[]);
 console.log(JSON.stringify({overview,study,initial,changed,restored:await state(),detail:true,errors}));
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
