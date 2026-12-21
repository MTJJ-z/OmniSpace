const fs=require("node:fs"), path=require("node:path"),assert=require("node:assert/strict");
const {chromium}=require(require.resolve("playwright",{paths:[process.cwd(),path.join(process.env.USERPROFILE,".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules")]}));
const [base,action]=process.argv.slice(2);
const password=fs.readFileSync(0,"utf8");
const exe=path.join(process.env.LOCALAPPDATA,"ms-playwright/chromium-1248/chrome-win64/chrome.exe");
(async()=>{
 const browser=await chromium.launch({args:["--enable-unsafe-swiftshader"],executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH||(fs.existsSync(exe)?exe:undefined)});
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 const page=await context.newPage();
 page.setDefaultTimeout(12000);
 const errors=[];
 page.on("pageerror",err=>errors.push(err.message));
 const root=page.locator("quanyu-space-twin-panel .house");
 const click=selector=>root.locator(selector).click();
 const snapshot=async()=>root.evaluate(host=>{
   const svg=host.querySelector("svg");
   const center=s=>{
     const el=host.querySelector(s);
     const r=el.getBoundingClientRect();
     const p=new DOMPoint(r.x+r.width/2,r.y+r.height/2).matrixTransform(svg.getScreenCTM().inverse());
     return [p.x,p.y];
   };
   const desk=center('[data-node="desk"]');
   const panel=host.getRootNode().host;
   const lamp=Object.values(panel._hass.entities).find(e=>e.entity_id==="light.qyzl_desk");
   const light=center('[data-node="ha/'+lamp.device_id+'"]');
   return {desk,light,metrics:host.querySelector(".metrics").textContent};
 });
 const result={action,errors};
 try{
   async function login(tab){
     await tab.goto(base+"/quanyu-space-twin");
     await tab.locator('input[name=username],input[autocomplete=username]').first().fill("lab");
     const pass=tab.locator('input[type=password]').first();
     await pass.fill(password);
     await pass.press("Enter");
   }
   await login(page);
   if(action==="residential"){
     const panel=page.locator("quanyu-space-twin-panel");
     await panel.locator(".asset-status").getByText(/Blender 家具 24 组/).waitFor({timeout:30000});
     await panel.locator('[data-room="living"]').click();
     await page.waitForTimeout(400);
     result.render=await panel.locator("canvas").evaluate(c=>{
       const d=c.__qzDebug;
       return {asset:d.assetState,room:c.getRootNode().host.room,triangles:d.renderer.info.render.triangles};
     });
     assert.equal(result.render.asset.count,24);
     assert.equal(result.render.room,"living");
     assert(result.render.triangles>0);
     assert.deepEqual(errors,[]);
     await page.screenshot({path:"docs/house-ui/residential.png"});
     console.log(JSON.stringify(result));return;
   }
   await root.waitFor({timeout:25000});
   const read=async()=>{
     const s=await snapshot();
     const data=await root.evaluate(async el=>(await el.getRootNode().host._hass.callWS({type:"quanyu_zhilian/spatial_model/get"})).ha_snapshot.house.nodes);
     const lamp=Object.values(data).find(n=>n.ha?.entity_ids?.includes("light.qyzl_desk"));
     for(const [key,n] of [["desk",data.desk],["light",lamp]]){
       const expected=[0,2].map(i=>n.position[i]+data[n.frame].position[i]);
       assert(expected.every((v,i)=>Math.abs(v-s[key][i])<.001),JSON.stringify({expected,s}));
       s[key+"Expected"]=expected;
     }
     return s;
   };
   result.start=await read();
   if(action.startsWith("live-")){
     const sync=name=>path.join("dist",action.slice(5),name);
     const signal=name=>fs.writeFileSync(sync(name),"");
     await click('[data-member="door"]');
     result.sharedSession=process.env.QYZL_SHARED_TAB==="1";
     const draft=result.sharedSession?await context.newPage():await browser.newPage();
     draft.on("pageerror",err=>errors.push("draft "+err.message));
     if(result.sharedSession)await draft.goto(base+"/quanyu-space-twin");
     else await login(draft);
     const editor=draft.locator("quanyu-space-twin-panel .house");
     await editor.locator('[data-member="desk"]').click();
     const field=editor.locator('[name=position1]');
     await field.fill("0.61");
     const check=()=>root.evaluate(el=>{
       const states=el.getRootNode().host._hass.states;
       return {metrics:el.querySelector(".metrics").textContent,contact:el.querySelector(".contact").textContent,
         old:["sensor.qyzl_b","sensor.hum_b","binary_sensor.contact_b"].map(id=>states[id].state)};
     });
     result.before=await check();
     assert.match(result.before.metrics,/21 .*qyzl_b.*\n.*68 .*hum_b/);
     assert.match(result.before.contact,/开启.*contact_b/);
     signal("ready");
     await root.locator(".metrics").filter({hasText:/23 .*qyzl_a/}).waitFor();
     result.temperature=await check();
     signal("temperature");
     await root.locator(".metrics").filter({hasText:/38 .*hum_a/}).waitFor();
     result.humidity=await check();
     assert.match(result.humidity.contact,/开启.*contact_b/);
     signal("humidity");
     await root.locator(".contact").filter({hasText:/关闭.*contact_a/}).waitFor();
     result.bound=await check();
     signal("bound");
     for(let i=0;i<100&&!fs.existsSync(sync("changed"));i++)await page.waitForTimeout(100);
     assert(fs.existsSync(sync("changed")));
     await page.waitForTimeout(1200);
     result.after=await check();
     assert.deepEqual(result.after.old,["30","56","on"]);
     assert.match(result.after.metrics,/23 .*qyzl_a.*\n.*38 .*hum_a/);
     assert.match(result.after.contact,/关闭.*contact_a/);
     assert.equal(result.after.metrics,result.bound.metrics);
     assert.equal(result.after.contact,result.bound.contact);
     await page.screenshot({path:"docs/observations/live.png"});
     result.draft=await field.inputValue();
     assert.equal(result.draft,"0.61");
     assert.equal(await editor.locator(".metrics").textContent(),result.after.metrics);
     await editor.getByText("保存更改").click();
     await editor.getByText(/保存失败/).waitFor();
     result.conflict=await editor.locator("[role=status]").textContent();
     assert.match(result.conflict,/模型已更新/);
     assert.equal(await field.inputValue(),result.draft);
   }else if(action==="attachment"){
     await root.getByText("New lamp",{exact:true}).first().click();
     const select=root.locator("select");
     assert.deepEqual(await select.locator("option").evaluateAll(ns=>ns.map(n=>n.value)),["","desk"]);
     const save=root.getByText("保存更改");
     const inspect=async()=>root.evaluate(async el=>{
       const r=await el.getRootNode().host._hass.callWS({type:"quanyu_zhilian/spatial_model/get"});
       return Object.values(r.ha_snapshot.house.nodes).find(n=>n.ha?.entity_ids?.includes("light.qyzl_desk"));
     });
     result.initial=await inspect();
     await select.selectOption("");
     await save.click();
     await root.locator("[name=position1]").waitFor();
     await root.getByText("已保存并回读").waitFor();
     result.free=await inspect();
     assert.equal(result.free.on_item_id,null);
     assert.deepEqual(result.initial.position,result.free.position);
     assert.equal(result.initial.yaw,result.free.yaw);
     await select.selectOption("desk");
     await root.locator("[name=offset_xz1]").fill("5");
     await save.click();
     await root.getByText(/保存失败/).waitFor();
     assert.deepEqual(await inspect(),result.free);
     await root.locator("[name=offset_xz1]").fill("-0.25");
     await save.click();
     await root.getByText("已保存并回读").waitFor();
     result.attached=await inspect();
     assert.equal(result.attached.on_item_id,"desk");
     assert(Math.abs(result.attached.position[0]-.15)<1e-8);
     result.screen=await read();
     await page.screenshot({path:"docs/attachment/attached.png"});
     await page.reload();await root.waitFor();
     assert.deepEqual(await inspect(),result.attached);
   }else if(["unknown","opened"].includes(action)){
     result.sides=[];
     for(const id of ["room:hall","room:study"]){
       await click('[data-area="'+id+'"]');
       await click('[data-member="door"]');
       result.sides.push(await root.locator(".contact").textContent());
     }
     assert.equal(result.sides[0],result.sides[1]);
     assert.match(result.sides[0],action==="unknown"?/未知.*contact_a/:/开启.*contact_b/);
     assert.match(result.start.metrics,action==="unknown"?/缺测.*hum_a/:/68.*hum_b/);
     await page.screenshot({path:"docs/observations/"+action+".png"});
   }else if(action==="edit"){
     for(const id of ["room:hall","room:study"]){
       await click('[data-area="'+id+'"]');
       for(const member of ["common","door"]){
         await click('[data-member="'+member+'"]');
         assert.equal(await root.locator("section small").first().textContent(),member);
       }
     }
     await page.screenshot({path:"docs/house-ui/door.png"});
     await click('[data-member="desk"]');
     const save=root.getByText("保存更改");
     await root.locator('[name=position1]').fill("10");
     await save.click();
     await root.getByText(/保存失败/).waitFor();
     result.rejection=await root.locator("[role=status]").textContent();
     assert.deepEqual(await read(),result.start);
     await root.locator('[name=position1]').fill("0.4");
     await root.locator('[name=yaw1]').fill("0");
     await save.click();
     await root.getByText("已保存并回读").waitFor();
     result.saved=await read();
     await page.screenshot({path:"docs/house-ui/saved.png"});
     await page.reload();await root.waitFor();
     result.reload=await read();
     assert.deepEqual(result.saved,result.reload);
   }else if(action==="missing"){
     assert.match(result.start.metrics,/缺测/);
     await page.screenshot({path:"docs/house-ui/missing.png"});
   }else{
     assert.match(result.start.metrics,/21/);
     await root.getByText("New lamp",{exact:true}).first().click();
     await click('[data-entity="light.qyzl_desk"]');
     await page.getByRole("dialog").waitFor();
     await page.screenshot({path:"docs/house-ui/detail.png"});
     await page.keyboard.press("Escape");
     await root.getByText("切换灯光").click();
   }
   assert.deepEqual(errors,[]);
   console.log(JSON.stringify(result));
 }catch(e){
   console.error(errors,await page.locator("body").innerText().catch(()=>""));
   await page.screenshot({path:"dist/ui-failure.png"});
   throw e;
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
