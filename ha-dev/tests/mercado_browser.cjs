const fs = require("node:fs"), path = require("node:path"), assert = require("node:assert/strict");
const { chromium } = require(require.resolve("playwright", { paths: [
  process.cwd(), path.join(process.env.USERPROFILE, ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules")
]}));
const [base, run, device] = process.argv.slice(2);
const password = fs.readFileSync(0, "utf8");
const exe = path.join(process.env.LOCALAPPDATA, "ms-playwright/chromium-1248/chrome-win64/chrome.exe");
const table = "furniture:living-table", lamp = "ha/"+device, living = "room:living";
const output = process.env.QYZL_SHARED_TAB==="1" ? "docs/mercado/shared" : "docs/mercado/tabletop";
const origin = [-4.25441,0,-1.526845];
// Independent r4 living-room anchors in metres. +Y up, positive yaw turns +X toward -Z.
// Table height .42, offset (.18,.14) rotated by 90 and 30 degrees respectively.
const poses = [
  {desk:[0,0,-.4], light:[.14,.42,-.58], yaw:Math.PI/2},
  {desk:[-.15,0,-.65], light:[.075884572681199,.42,-.618756443470179], yaw:Math.PI/6}
];
const panel = "quanyu-space-twin-panel";
const result = {origin, poses, units:"m, rad; world +Y up; SVG XZ", tolerance:.001, errors:[]};
const sleep = ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(check, label, seconds=20) {
  for(let i=0;i<seconds*10;i++){
    if(await check()) return;
    await sleep(100);
  }
  throw Error("Timeout: "+label);
}
async function stage(name) {
  const file=path.join("dist",run,name);
  console.error("Mercado",name);
  fs.writeFileSync(file,"");
  await until(()=>fs.existsSync(file+".ok"),name);
}
async function main(){
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({args:["--enable-unsafe-swiftshader"],
    executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH||(fs.existsSync(exe)?exe:undefined)});
  result.chrome=browser.version();
  async function session(label){
    const context=await browser.newContext({viewport:{width:1600,height:1000}});
    await context.addInitScript(()=>{
      window.addEventListener("unhandledrejection",e=>{
        const {code,message,stack}=e.reason||{};
        console.error("mercado-rejection "+JSON.stringify({keys:Object.keys(e.reason||{}),code,message,stack}));
      });
    });
    context.on("page",p=>{
    p.setDefaultTimeout(15000);
    p.on("pageerror",e=>{
      console.error(label,Date.now(),"pageerror",e.message);
      result.errors.push(label+" "+String(e.stack||e.message));
    });
    p.on("console",m=>{
      if(m.text().startsWith("mercado-rejection ")){
        console.error(label,Date.now(),m.text());
        result.errors.push(label+" "+m.text());
      }
    });
    p.on("websocket",ws=>{
      const types=new Map();
      ws.on("framesent",({payload})=>{
        const {id,type}=JSON.parse(payload);
        if(id)types.set(id,type);
      });
      ws.on("framereceived",({payload})=>{
        for(const entry of [JSON.parse(payload)].flat()){
          if(entry.success===false)console.error(label,Date.now(),types.get(entry.id),entry.error?.code);
        }
      });
    });
    });
    return context;
  }
  async function login(tab){
    await tab.goto(base+"/quanyu-space-twin");
    await tab.locator('input[name=username],input[autocomplete=username]').first().fill("lab");
    const pass=tab.locator("input[type=password]").first();
    await pass.fill(password);await pass.press("Enter");
  }
  const context=await session("editor");
  const page=await context.newPage();
  const app=page.locator(panel), root=app.locator(".house");
  const shot=name=>page.screenshot({path:output+"/"+name+".png"});
  const click=s=>root.locator(s).click();
  const member=id=>click('[data-member="'+id+'"]');
  const field=name=>root.locator('[name="'+name+'"]');
  const metrics=root.locator(".metrics");
  const read=()=>root.evaluate(el=>el.getRootNode().host._hass.callWS({type:"quanyu_zhilian/spatial_model/get"}));
  const nodes=async()=>(await read()).ha_snapshot.house.nodes;
  const selected=()=>root.locator("section small").first().textContent();
  const save=async()=>{
    const old=await root.locator("form").elementHandle();
    await root.getByText("保存更改",{exact:true}).click();
    await until(async()=>!await old.evaluate(e=>e.isConnected),"save");
    assert.match(await root.locator("[role=status]").innerText(),/已保存并回读/);
  };
  const ready=async()=>{
    await until(()=>root.locator("canvas").evaluate(c=>c.__qzDebug?.assetState.count===24 && c.__qzDebug.renderer.info.render.triangles>0),"GLB");
    await page.waitForTimeout(350);
  };
  async function mode(m,id){
    await click('[data-mode="'+m+'"]');
    assert.equal(await selected(),id);
    assert.equal(await root.locator('[data-area="room:living"]').getAttribute("aria-pressed"),"true");
    if(m==="3d")await ready();
  }
  async function measure(name,index,three){
    const s=await root.evaluate((host,{table,lamp,three})=>{
      const positions={},counts={},details={};
      let angle;
      for(const id of [table,lamp]){
        if(three){
          const d=host.querySelector("canvas").__qzDebug;
          d.scene.updateMatrixWorld(true);
          const groups=d.scene.getObjectsByProperty("name",id);
          counts[id]=groups.length;
          const g=groups[0];
          positions[id]=g.getWorldPosition(g.position.clone()).toArray();
          if(id===table)angle=Math.atan2(-g.matrixWorld.elements[2],g.matrixWorld.elements[0]);
          let meshes=0;
          let y=id===table?-Infinity:Infinity;
          const top=new Map(),all=new Map();
          const bounds=[Infinity,Infinity,-Infinity,-Infinity];
          g.traverseVisible(o=>{
            if(!o.isMesh)return;
            meshes++;
            if(id===table&&!o.name.includes("Oval_oak_top"))return;
            const attr=o.geometry.attributes.position,p=o.position.clone();
            for(let i=0;i<attr.count;i++){
              p.fromBufferAttribute(attr,i).applyMatrix4(o.matrixWorld);
              if(id===table){
                const point=[+p.x.toFixed(5),+p.z.toFixed(5)];
                all.set(point.join(),point);
                if(p.y>.4199)top.set(point.join(),point);
              }
              y=id===table?Math.max(y,p.y):Math.min(y,p.y);
              bounds[0]=Math.min(bounds[0],p.x);bounds[1]=Math.min(bounds[1],p.z);
              bounds[2]=Math.max(bounds[2],p.x);bounds[3]=Math.max(bounds[3],p.z);
            }
          });
          details[id===table?"Oval_oak_top":"foot"]={y,bounds};
          if(id===table){
            details.topXZ=[...(top.size?top:all).values()];
            details.topSelection=top.size?"y > 0.4199":"all";
          }
          details[id===table?"tableXZ":"lampXZ"]=[(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2];
          details[id]=meshes;
          details.triangles=d.renderer.info.render.triangles;
          details.assets=d.assetState.count;
        }else{
          const elements=host.querySelectorAll('[data-node="'+id+'"]');
          counts[id]=elements.length;
          const e=elements[0],r=e.getBoundingClientRect(),inv=e.ownerSVGElement.getScreenCTM().inverse();
          const p=new DOMPoint(r.x+r.width/2,r.y+r.height/2).matrixTransform(inv);
          details[id]={pixel:[r.x+r.width/2,r.y+r.height/2],inverse:[inv.a,inv.b,inv.c,inv.d,inv.e,inv.f]};
          positions[id]=[p.x,p.y];
          if(id===table){
            const mat=inv.multiply(e.getScreenCTM());
            angle=Math.atan2(-mat.b,mat.a);
          }
        }
      }
      return {positions,counts,details,angle};
    },{table,lamp,three});
    const n=await nodes(), pose=poses[index];
    assert.equal(n[lamp].on_item_id,table);
    s.errors={};s.backend={};s.expected={};
    for(const [id,local] of [[table,pose.desk],[lamp,pose.light]]){
      assert.equal(s.counts[id],1);
      if(three)assert(s.details[id]>0);
      assert.equal(n[id].frame,living);
      s.expected[id]=local.map((x,i)=>x+origin[i]);
      s.backend[id]=n[id].position.map((x,i)=>x+n[living].position[i]);
      const axes=three?[0,1,2]:[0,2];
      const errors=s.errors[id]={
        backend:s.backend[id].map((x,i)=>Math.abs(x-s.expected[id][i])),
        view:axes.map((axis,i)=>Math.abs(s.positions[id][i]-s.expected[id][axis]))
      };
      assert(Math.max(...errors.backend,...errors.view)<result.tolerance,JSON.stringify(s));
    }
    s.yawError=Math.max(Math.abs(n[table].yaw-pose.yaw),Math.abs(s.angle-pose.yaw));
    if(three){
      const d=s.details;
      d.gap=d.foot.y-d.Oval_oak_top.y;
      for(const [id,point] of [[table,d.tableXZ],[lamp,d.lampXZ]]){
        const delta=[0,2].map((axis,i)=>Math.abs(point[i]-s.expected[id][axis]));
        s.errors[id].meshXZ=delta;
        assert(Math.max(...delta)<result.tolerance,JSON.stringify(s));
      }
      console.error("mesh",name,d.Oval_oak_top.y,d.foot.y,d.gap,d.topXZ.length);
      assert(Number.isFinite(d.gap)&&Math.abs(d.gap)<.001,JSON.stringify(s));
    }
    assert(s.yawError<.001,JSON.stringify(s));
    result[name]=s;
    await shot(name);
  }
  async function edit(i){
    const pose=poses[i];
    for(const [axis,value] of pose.desk.entries())await field("position"+(axis+1)).fill(String(value));
    await field("yaw1").fill(i?"30":"90");
    await save();
    assert.equal(await selected(),table);
  }
  async function bind(value){
    await root.locator("[data-binding]").selectOption(value);
    const old=await root.locator("[data-bind]").elementHandle();
    await click("[data-bind]");
    await until(async()=>!await old.evaluate(e=>e.isConnected),"mapping");
    assert.equal(await root.locator("[data-binding]").inputValue(),value);
    assert.match(await root.locator("[role=status]").innerText(),/映射已保存/);
  }
  async function detail(selector,id,name){
    await root.evaluate(el=>el.getRootNode().host.addEventListener("hass-more-info",e=>{el.dataset.opened=e.detail.entityId},{once:true}));
    await click(selector);
    await page.getByRole("dialog").waitFor();
    assert.equal(await root.getAttribute("data-opened"),id);
    await shot(name);
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({state:"hidden"});
    result[name]=id;
  }
  async function toggle(name,value){
    await member(lamp);
    if(name==="scene")await ready();
    const selector='[data-entity="light.qyzl_desk"]';
    await detail(selector,"light.qyzl_desk",name+"-detail");
    await root.getByText("切换灯光").click();
    await stage(name);
    await root.locator(selector).filter({hasText:value}).waitFor();
    if(name==="scene")assert.equal(await root.locator("canvas").evaluate((c,id)=>c.__qzDebug.scene.getObjectByName(id).userData.state,lamp),value);
    await shot(name+"-"+value);
  }
  try{
    await login(page);
    if(run==="restart"){
      await member(table);
      await measure("reopen-plan",1,false);
      await mode("3d",table);
      await measure("reopen-scene",1,true);
      await metrics.filter({hasText:/21 .*qyzl_b/}).waitFor();
    }else{
      await app.locator("[data-create]").click();
      await click('[data-area="room:living"]');
      assert.equal(await root.locator("[data-binding]").inputValue(),"");
      await member(table);
      assert.match(await root.locator("section").innerText(),/视觉估算/);
      result.outlines=await root.locator("svg polygon").count();
      assert(result.outlines>=9);
      await shot("created");
      await stage("created");
      await click("[data-original]");
      await app.locator(".asset-status").getByText(/Blender 家具 24 组/).waitFor();
      await shot("original");
      await app.locator("[data-return]").click();
      await click('[data-area="room:living"]');
      await bind("study");
      await metrics.filter({hasText:/23 .*qyzl_a/}).waitFor();
      await bind("");
      await metrics.filter({hasText:/无有效温度来源/}).waitFor();
      await shot("unbound");
      await stage("unbound");
      await bind("study");
      await member(lamp);
      assert.match(await root.locator("section").innerText(),/未知/);
      await root.locator('select[aria-label="放置方式"]').selectOption(table);
      const beforePick=(await read()).model;
      const picker=root.locator(".surface-picker svg");
      const pickLocal=async(x,z)=>{
        const point=await picker.evaluate((svg,[x,z])=>{
          const p=new DOMPoint(x,z).matrixTransform(svg.getScreenCTM()), rect=svg.getBoundingClientRect();
          return {x:p.x-rect.x-svg.clientLeft,y:p.y-rect.y-svg.clientTop};
        },[x,z]);
        // Chromium dispatches at integral CSS pixels.
        await picker.click({position:{x:point.x+.5,y:point.y+.5}});
        return [await field("offset_xz1").inputValue(),await field("offset_xz2").inputValue()];
      };
      const picked=await pickLocal(.18,.14);
      assert.deepEqual(picked,["0.18","0.14"]);
      await shot("picked");
      const rejected=await pickLocal(.48,.30);
      assert.deepEqual(rejected,picked);
      const notice=await root.locator("[role=status]").textContent();
      assert.match(notice,/超出支撑面/);
      assert.deepEqual((await read()).model,beforePick);
      result.picker={picked,rejected,notice,unchanged:true};
      await shot("outside");
      for(const [key,value] of Object.entries({size1:".18",size2:".32",size3:".18",yaw1:"0"}))
        await field(key).fill(value);
      await save();
      assert.equal((await nodes())[lamp].on_item_id,table);
      const good=(await read()).model;
      await field("offset_xz1").fill(".48");
      await field("offset_xz2").fill(".30");
      await root.getByText("保存更改",{exact:true}).click();
      await root.locator("[role=status]").filter({hasText:/超出椭圆支撑面/}).waitFor();
      assert.deepEqual((await read()).model,good);
      result.manualRejected=await root.locator("[role=status]").innerText();
      await shot("manual-rejected");
      await field("offset_xz1").fill(".18");
      await field("offset_xz2").fill(".14");
      await save();
      await member(table);
      await edit(0);
      await measure("first-plan",0,false);
      await mode("3d",table);
      await measure("first-scene",0,true);
      result.sharedSession=process.env.QYZL_SHARED_TAB==="1";
      const draft=await (result.sharedSession?context:await session("draft")).newPage();
      if(result.sharedSession)await draft.goto(base+"/quanyu-space-twin");
      else await login(draft);
      const editor=draft.locator(panel+" .house");
      await editor.locator('[data-member="'+table+'"]').click();
      const input=editor.locator("[name=position1]");
      await input.fill("-0.08");
      await member(lamp);
      await ready();
      const canvas=root.locator("canvas");
      const pick=await canvas.evaluate((c,id)=>{
        const {scene,camera}=c.__qzDebug, g=scene.getObjectByName(id);
        const p=g.localToWorld(g.position.clone().set(-.22,.42,0)).project(camera);
        return {x:(1+p.x)*c.clientWidth/2,y:(1-p.y)*c.clientHeight/2};
      },table);
      result.pick=pick;
      await canvas.click({position:pick});
      assert.equal(await selected(),table);
      await ready();
      await edit(1);
      await ready();
      await measure("second-scene",1,true);
      await mode("2d",table);
      await measure("second-plan",1,false);
      const committed=(await read()).model;
      assert.equal(await input.inputValue(),"-0.08");
      await editor.getByText("保存更改").click();
      await editor.locator("[role=status]").filter({hasText:/模型已更新/}).waitFor();
      result.conflict={status:await editor.locator("[role=status]").innerText(),draft:await input.inputValue()};
      assert.equal(result.conflict.draft,"-0.08");
      assert.deepEqual((await read()).model,committed);
      await draft.screenshot({path:output+"/conflict.png"});
      await draft.close();
      await page.bringToFront();
      await toggle("plan","on");
      await mode("3d",lamp);
      await toggle("scene","off");
      const ids=await nodes();
      const probe=id=>Object.values(ids).find(n=>n.ha?.entity_ids?.includes(id)).id;
      await member(probe("sensor.qyzl_a"));
      await root.locator('[data-entity="sensor.qyzl_a"]').filter({hasText:/23/}).waitFor();
      result.initial=await metrics.innerText();
      assert.match(result.initial,/23 .*qyzl_a/);
      await detail("[data-temperature]","sensor.qyzl_a","temperature-a");
      await stage("switch");
      await metrics.filter({hasText:/21 .*qyzl_b/}).waitFor();
      result.switched=await metrics.innerText();
      const previous=root.locator('[data-entity="sensor.qyzl_a"]');
      await previous.filter({hasText:/24/}).waitFor();
      result.previous=await previous.innerText();
      await shot("switch");
      await member(probe("sensor.qyzl_b"));
      await root.locator('[data-entity="sensor.qyzl_b"]').filter({hasText:/21/}).waitFor();
      await detail("[data-temperature]","sensor.qyzl_b","temperature-b");
      assert.deepEqual((await read()).model,committed);
    }
    assert.deepEqual(result.errors,[]);
  }catch(e){
    console.error(result.errors,await root.innerText({timeout:500}).catch(()=>"No editor"));
    await shot("failure").catch(()=>{});
    throw e;
  }finally{await browser.close()}
  console.log(JSON.stringify(result));
}
main().catch(e=>{console.error(e);process.exitCode=1});
