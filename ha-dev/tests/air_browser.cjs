const fs=require("node:fs"), path=require("node:path"),assert=require("node:assert/strict");
const {chromium}=require(require.resolve("playwright",{paths:[process.cwd(),path.join(process.env.USERPROFILE||require("node:os").homedir(),".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules")]}));
const {Q_URL:base,Q_STEP:step,Q_USER:user,Q_PASSWORD:password,Q_OUT:out}=process.env;
const exe=path.join(process.env.LOCALAPPDATA||require("node:os").homedir(),"ms-playwright/chromium-1248/chrome-win64/chrome.exe");
const viewport={width:1440,height:960};
const report={step,errors:[],shots:[],picks:[],cases:{}};
async function run(){
  assert.match(base,/^http:\/\/127\.0\.0\.1:\d+$/);
  const browser=await chromium.launch({args:["--enable-unsafe-swiftshader"],executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH||(fs.existsSync(exe)?exe:undefined)});
  report.chrome=browser.version();
  const video=process.env.Q_NO_VIDEO!=="1";
  const context=await browser.newContext({viewport,serviceWorkers:"block",deviceScaleFactor:Number(process.env.Q_SCALE||1),
    ...(process.env.Q_REDUCE_MOTION==="1"?{reducedMotion:"reduce"}:{}),
    ...(video?{recordVideo:{dir:out,size:viewport}}:{})});
  await context.route("**/*",route=>{
    const url=new URL(route.request().url());
    if(url.origin===base||url.protocol==="data:")return route.continue();
    report.blockedRequests=(report.blockedRequests||0)+1;
    return route.abort();
  });
  await context.routeWebSocket("**/*",ws=>{
    if(ws.url()===base.replace("http:","ws:")+"/api/websocket")ws.connectToServer();
    else { report.errors.push("unexpected websocket");ws.close(); }
  });
  const page=await context.newPage();
  page.setDefaultTimeout(18000*Number(process.env.Q_BROWSER_SECOND||1));
  const app=page.locator("quanyu-devices");
  const q=sel=>app.locator(sel);
  const click=sel=>q(sel).first().click();
  const canvas=q("#viewer canvas");
  const wait=ms=>page.waitForTimeout(ms);
  const shot=async name=>{
    await wait(430);
    const layout=await app.evaluate(a=>({width:a.clientWidth,content:a.scrollWidth}));
    console.error(name,layout);
    assert(layout.content<=layout.width+1);
    report.shots.push({name,layout,time:new Date().toISOString()});
    await page.screenshot({path:path.join(out,name+".png")});
  };
  const stage=s=>q('#events[data-stage="'+s+'"]').waitFor({state:"attached",timeout:30000*Number(process.env.Q_BROWSER_SECOND||1)});
  const scenario=async (mode,state)=>{
    if(!await q("#tools").evaluate(el=>el.open))await click("#tools summary");
    await click('[data-mode="'+mode+'"]');
    await stage(state);
    if(mode==="dry")await q("#climate").filter({hasText:/25 W/}).waitFor();
    // Take one observation while the requested stage is present. On slow GPU
    // backends a screenshot can finish *after* the simulated stop command.
    const snapshot=await q('#events[data-stage="'+state+'"]').evaluate(el=>{
      const side=el.closest("#side");
      return {text:side.innerText,climate:side.querySelector("#climate").innerText};
    });
    report.cases[mode]=snapshot.text;
    if(mode==="dry")assert.match(snapshot.climate,/25 W/);
    if(mode==="offline")assert.match(snapshot.climate,/2 \/ 3 台[\s\S]+暂无数据/);
    if(mode==="silent")assert.match(snapshot.climate,/模拟功率\s*0 W/);
    if(mode==="delay"){
      assert.match(snapshot.climate,/加湿器 · 已关闭/);
      return; // Capture the pending detail page before the simulated six-minute reply.
    }
    await shot(mode);
    await click("#tools summary");
  };
  const enter=async()=>{await click("[data-room]");await q("#climate").waitFor();await canvas.waitFor();await wait(400)};
  page.on("pageerror",e=>{report.errors.push(e.message);console.error("page error",e.message)});
  page.on("console",m=>{if(m.type()==="error")console.error(m.text().slice(0,180))});
  try{
    await page.goto(base+"/quanyu-devices");
    await page.locator('input[name=username],input[autocomplete=username]').first().fill(user);
    const input=page.locator("input[type=password]").first();
    await input.fill(password);await input.press("Enter");
    await q(".card[data-kind=sensor]").first().waitFor({timeout:30000});
    const cards=await q(".card").evaluateAll(els=>els.map(e=>({id:e.dataset.device,kind:e.dataset.kind,text:e.innerText})));
    report.cards=cards;
    const devices=cards.filter(c=>!c.text.includes("未放置"));
    assert.equal(devices.length,3);
    assert.equal(new Set(cards.map(c=>c.id)).size,cards.length);
    const spare=cards.find(c=>c.text.includes("备用"));
    assert(spare && spare.text.includes("未放置"));
    const sensor=devices.find(c=>c.kind==="sensor");
    assert.match(sensor.text,/°C/);assert.match(sensor.text,/%/);
    await shot(step+"-list");
    const open=id=>click('.card[data-device="'+id+'"]');
    if(step==="restart"){
      await open(sensor.id);await enter();await stage("done");
      assert.match(await q("#climate").innerText(),/57.*%/);
      assert.match(await q("#climate").innerText(),/已关闭/);
      await shot("restart");assert.deepEqual(report.errors,[]);return;
    }
    assert.equal(cards.length,4);
    // Add two more MQTT devices on the fly, without touching the v1 model.
    const discover=async (key,metric,remove=false)=>app.evaluate(async(a,{key,metric,remove})=>{
      const publish=(topic,payload)=>a._hass.callService("mqtt","publish",{topic,payload,retain:true});
      const state_topic="lab/"+key;
      const config={name:key,unique_id:key,default_entity_id:"sensor."+key,state_topic,
        device:{identifiers:[key],name:key,manufacturer:"全域 · 隔离模拟"},
        device_class:metric,unit_of_measurement:metric==="humidity"?"%":"lx"};
      await publish(state_topic,remove?"":"52");
      await publish("homeassistant/sensor/"+key+"/config",remove?"":JSON.stringify(config));
    },{key,metric,remove});
    await discover("newprobe","humidity");
    await discover("illuminance","illuminance");
    const added=q(".card").filter({hasText:"newprobe"});
    await added.waitFor();await q(".card").filter({hasText:"illuminance"}).waitFor();
    await shot("added");assert.equal(await added.getAttribute("data-kind"),"sensor");
    await q(".card").filter({hasText:"illuminance"}).click();
    await q("#viewer").filter({hasText:"尚未适配"}).waitFor();await shot("unsupported");
    await click("[data-back]");
    await discover("newprobe","humidity",true);await discover("illuminance","illuminance",true);
    await added.waitFor({state:"detached"});
    await open(spare.id);await canvas.waitFor();
    assert.equal(await q("[data-room]").count(),0);
    await shot("spare");await click("[data-back]");
    const rename=name=>app.evaluate((a,{id,name})=>a._hass.callWS({type:"config/device_registry/update",device_id:id,name_by_user:name}),{id:spare.id,name});
    await rename("窗台备用探头");await q(".card").filter({hasText:"窗台备用探头"}).waitFor();
    await rename(null);await q(".card").filter({hasText:"备用温湿度"}).waitFor();
    for(const d of devices){
      await open(d.id);await canvas.waitFor();
      await shot(d.kind);
      const rect=await canvas.boundingBox();
      const x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      const initial=await canvas.screenshot();
      await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+95,y+20,{steps:10});await page.mouse.up();
      await wait(200);
      const rotated=await canvas.screenshot();
      assert(!rotated.equals(initial));
      await page.mouse.wheel(0,-110);await wait(300);assert(!(await canvas.screenshot()).equals(rotated));
      if(d.kind==="lamp"){
        await click("[data-control]");await q('[data-action="turn_off"]').waitFor();await shot("light-on");assert.match(await q("#side").innerText(),/8 W/);
        await click("[data-control]");await q('[data-action="turn_on"]').waitFor();
      }
      await enter();await shot("room-"+d.kind);
      const pos=await canvas.evaluate((el,id)=>JSON.parse(el.dataset.points)[id],d.id);
      const box=await canvas.boundingBox();
      assert.equal(box.height,viewport.height);
      assert.equal(box.width,await app.evaluate(el=>el.clientWidth));
      assert.match(await q("#climate").innerText(),/3 \/ 3 台/);
      assert(!await q("#lab").isVisible());
      const points=await canvas.getAttribute("data-points");
      await page.mouse.click(box.x+pos[0],box.y+pos[1]);
      const dialog=page.getByRole("dialog").first();
      await dialog.waitFor();
      await shot("native-"+d.kind);
      await page.keyboard.press("Escape");
      await dialog.waitFor({state:"hidden"});
      assert.equal(await canvas.getAttribute("data-points"),points);
      report.picks.push({id:d.id,pos});
      await click("[data-back]");
    }
    await enter();
    await scenario("dry","running");await stage("done");await shot("stopped");
    await scenario("offline","offline");assert(report.cases.offline.includes("离线"));
    await click("[data-back]");
    const humid=devices.find(d=>d.kind==="humidifier");
    assert.match(await q('.card[data-device="'+humid.id+'"]').innerText(),/离线/);
    await open(humid.id);assert(await q("[data-control]").isDisabled());await shot("offline-detail");
    await enter();
    await scenario("missing","missing");assert(report.cases.missing.includes("缺测"));
    await scenario("delay","delay");
    await click("[data-back]");await open(humid.id);
    await q('[data-action="turn_on"]').waitFor();
    assert.match(await q("#side").innerText(),/等待设备回报/);
    await shot("pending");
    await q('[data-action="turn_off"]').waitFor();await shot("delayed-on");await enter();
    await scenario("silent","silent");await wait(2300);await stage("silent");
    assert.match(await q("#climate").innerText(),/39.*%/);assert.match(await q("#climate").innerText(),/已关闭/);
    await page.setViewportSize({width:390,height:844});
    await shot("mobile-room");await click("#tools summary");await click('[data-mode="reset"]');await stage("ready");
    await click("#tools summary");await click(".members [data-info]");await page.getByRole("dialog").first().waitFor();await shot("mobile-detail");await page.keyboard.press("Escape");await click("[data-back]");await shot("mobile-cards");
    assert.deepEqual(report.errors,[]);
  }catch(e){
    console.error((await app.count())?await app.evaluate(a=>a.shadowRoot.textContent.slice(-380)):"no app");
    await page.screenshot({path:path.join(out,"failure.png")});throw e;
  }finally{
    fs.writeFileSync(path.join(out,step+".json"),JSON.stringify(report,null,2));
    await context.close();
    if(video)await page.video().saveAs(path.join(out,step+".webm"));
    await browser.close();
  }
}
run().catch(e=>{console.error(e);process.exit(1)});
