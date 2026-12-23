import {mountObjects} from "./objects.js";

const css = new URL("./devices.css", import.meta.url);
const esc = s => String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const valid = s => !!s && !["unknown","unavailable",""].includes(s.state) && !s.attributes.restored;
const number = s => valid(s) && Number.isFinite(+s.state) ? +s.state : null;
const label = s => !s || s.state==="unavailable" ? "离线" : !valid(s) ? "缺测" :
  ({on:"已开启",off:"已关闭"}[s.state] || s.state+" "+(s.attributes.unit_of_measurement||""));
const modes = {dry:"让空气变干",offline:"加湿器离线",missing:"探头缺测",delay:"延迟回报",silent:"无回报",reset:"重新开始"};
const names={sensor:"温湿度探头",humidifier:"加湿器",lamp:"台灯"};
const glyph = (kind,on)=>`<svg viewBox="0 0 220 150" aria-hidden="true">
<defs><linearGradient id="shell"><stop stop-color="#e1e5df"/><stop offset=".42" stop-color="#fff"/><stop offset="1" stop-color="#d6d9d3"/></linearGradient></defs>
<ellipse cx="111" cy="130" rx="60" ry="7" fill="#2b534c" opacity=".1"/>
${kind==="lamp"?`<ellipse cx="110" cy="123" rx="37" ry="8" fill="#435856"/><path d="M110 120V59" stroke="#a7834e" stroke-width="7"/><path d="M64 75L83 19H137L156 75Z" fill="${on?"#ffc054":"#b76c43"}"/><ellipse cx="110" cy="75" rx="46" ry="8" fill="${on?"#fff4b0":"#e6b592"}"/>`:
kind==="humidifier"?`<rect x="70" y="38" width="80" height="90" rx="17" fill="url(#shell)"/><path d="M70 80H150" stroke="#ccc"/><ellipse cx="110" cy="39" rx="38" ry="9" fill="#fff"/><ellipse cx="110" cy="39" rx="10" ry="3" fill="#637a79"/><circle cx="110" cy="103" r="6" fill="${on?"#27b598":"#c6d2cf"}"/>${on?'<path d="M110 31q-12 -8 0 -15t0 -14" stroke="#98d2cb" stroke-width="5" fill="none"/>':""}`:
kind==="sensor"?`<rect x="60" y="28" width="100" height="98" rx="18" fill="url(#shell)"/><rect x="72" y="39" width="76" height="71" rx="10" fill="#375451"/><path d="M109 51c-4 10-16 19-16 29a17 17 0 0034 0c0-10-12-19-18-29" fill="#9ee4d8"/>`:
'<text x="110" y="80" text-anchor="middle" fill="#586966">暂无模型</text>'}</svg>`;

class Devices extends HTMLElement {
  constructor(){
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.innerHTML=`<link rel="stylesheet" href="${css}"><main><header>
      <button data-menu aria-label="侧边栏">☰</button><strong>全域智联</strong><span>设备与空间</span><small id="badge"></small>
      </header><div id="alert" role="alert"></div><div id="content">正在连接 Home Assistant…</div></main>`;
    this.shadowRoot.addEventListener("click",e=>this.handle(e.target.closest("button")));
    this.unsub=[];
  }
  $(key){return this.shadowRoot.querySelector(key)}
  set hass(h){
    const old=this._hass;
    this._hass=h;
    if(!this.isConnected)return;
    if(!old || old.connection!==h.connection)this.start();
    else if(this.snapshot && old.states!==h.states)this.paint();
  }
  connectedCallback(){if(this._hass)this.start()}
  disconnectedCallback(){this.stop()}
  stop(){
    clearTimeout(this.timer);
    this.epoch=(this.epoch||0)+1;
    this.unsub.splice(0).forEach(p=>p.then(fn=>fn()).catch(()=>{}));
    this.scene?.dispose();this.scene=null;this.layout=null;
  }
  start(){
    this.stop();
    const conn=this._hass.connection;
    const lost=()=>{
      this.$("main").classList.remove("immersive");
      this.$("#alert").textContent="HA 已断开，等待重连。";
      this.snapshot=null;
      this.scene?.dispose();this.scene=null;this.layout=null;
      this.$("#content").replaceChildren();
    };
    conn.addEventListener("disconnected",lost);
    this.unsub.push(Promise.resolve(()=>conn.removeEventListener("disconnected",lost)));
    const refresh=()=>{clearTimeout(this.timer);this.timer=setTimeout(()=>this.load(),180)};
    conn.addEventListener("ready",refresh);
    this.unsub.push(Promise.resolve(()=>conn.removeEventListener("ready",refresh)));
    for(const type of ["device_registry_updated","entity_registry_updated","area_registry_updated","quanyu_zhilian_spatial_model_updated"]){
      this.unsub.push(conn.subscribeEvents(refresh,type));
    }
    this.load();
  }
  async load(){
    const n=++this.epoch;
    try{
      const [snapshot,devices,entities,areas]=await Promise.all(["quanyu_zhilian/spatial_model/get","config/device_registry/list","config/entity_registry/list","config/area_registry/list"].map(type=>this._hass.callWS({type})));
      if(n!==this.epoch)return;
      Object.assign(this,{snapshot,devices,entities,areas});
      this.$("#alert").textContent="";
      this.paint();
    }catch(e){if(n===this.epoch)this.$("#alert").textContent="无法读取设备注册信息，请重新连接。"+e.message}
  }
  inventory(){
    const states=this._hass.states, house=this.snapshot.ha_snapshot.house;
    const meta=this.snapshot.model.metadata||{};
    this.demo=meta.air_demo===true && this.snapshot.model.model_id==="quanyu.air" && meta.origin==="demo_fixture" && !!states["select.air_scenario"];
    this.rule=meta.scene_rule;
    const byDevice=new Map();
    for(const e of this.entities){
      if(!e.disabled_by && e.device_id){
        if(!byDevice.has(e.device_id))byDevice.set(e.device_id,[]);
        byDevice.get(e.device_id).push(e.entity_id);
      }
    }
    return this.devices.filter(d=>!d.disabled_by && d.entry_type!=="service" && byDevice.has(d.id) && (!this.demo || d.manufacturer==="全域 · 隔离模拟")).map(d=>{
      const ids=byDevice.get(d.id), id=d.id;
      const node=house.nodes["ha/"+id];
      const read=type=>states[ids.find(k=>states[k]?.attributes.device_class===type)];
      const temperature=number(read("temperature")),humidity=number(read("humidity"));
      const control=ids.find(k=>/^(switch|light|humidifier)\./.test(k));
      const kind=meta.device_models?.[id] || (read("humidity")||read("temperature")?"sensor":control?.startsWith("light.")?"lamp":null);
      const location=this.demo && d.area_id==="living"?"客厅":this.areas.find(a=>a.area_id===d.area_id)?.name||"未分配区域";
      const placed=this.demo && node?.frame==="room:living" && node.placement_valid && Object.hasOwn(names,kind);
      const available=control?valid(states[control]):ids.some(k=>valid(states[k]));
      return {id,area:d.area_id,name:d.name_by_user||d.name||ids[0],kind,ids,location,available,temperature,humidity,
        on:available && states[control]?.state==="on",control,placed,position:node?.position,support:house.nodes[node?.on_item_id]?.name,
        state:ids.every(k=>!states[k]||states[k].state==="unavailable")?"离线":ids.some(k=>!valid(states[k]))?"缺测":"在线"};
    }).sort((a,b)=>Number(b.placed)-Number(a.placed)||Object.keys(names).indexOf(a.kind)-Object.keys(names).indexOf(b.kind));
  }
  go(id,room=false){
    this.selected=id;this.room=room;this.paint();this.scrollTop=0;
  }
  async handle(btn){
    if(!btn)return;
    const b=btn.dataset;
    if("menu" in b)return this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    if("back" in b)return this.go(null);
    if(b.device)return this.go(b.device);
    if(b.room)return this.go(b.room,true);
    if(b.info)return this.showInfo(b.info);
    try{
      if(b.mode && this.demo && Object.hasOwn(modes,b.mode)){
        await this._hass.callService("select","select_option",{entity_id:"select.air_scenario",option:b.mode});
      }else if(b.control){
        await this._hass.callService(b.control.split(".")[0],b.action,{entity_id:b.control});
      }
    }catch(e){this.$("#alert").textContent="操作未完成 · "+e.message}
  }
  showInfo(entityId){
    if(entityId)this.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId},bubbles:true,composed:true}));
  }
  primary(o){
    return o.control || o.ids.find(k=>this._hass.states[k]?.attributes.device_class==="humidity") || o.ids[0];
  }
  paint(){
    if(!this.snapshot)return;
    const list=this.inventory(),states=this._hass.states;
    const anchor=list.find(o=>o.placed);
    const d=list.find(o=>o.id===this.selected && (!this.room || o.placed)) || (this.room?anchor:null);
    const room=!!(this.room && d?.placed);
    const models=room?list.filter(o=>o.placed):d?[d]:[];
    const layout=JSON.stringify([room,d?.id,this.demo,models.map(o=>[o.id,o.kind,o.position])]);
    this.$("#badge").textContent=this.demo?"隔离体验 · 设备与环境均为模拟":"Home Assistant";
    const box=this.$("#content");
    const summary=o=>o.ids.map(k=>esc(label(states[k]))).join("　");
    const flag=o=>`<em class="${o.state==="在线"?"ok":""}">${o.state}</em>`;
    const set=(el,html)=>{if(el._html!==html){el.innerHTML=html;el._html=html}};
    this.$("main").classList.toggle("immersive",room);
    if(this.layout!==layout){
      this.scene?.dispose();this.scene=null;
      this.layout=layout;
      box.innerHTML=`<nav></nav>${!d?'<section id="cards"></section>':`<div class="split ${room?"space":""}">
        <section class="visual"><div id="viewer"></div><footer>示意模型　·　拖动旋转　滚轮或双指缩放${room?"　·　点设备查看":""}</footer></section>
        <section id="side"></section></div>`}`;
      if(d){
        const viewer=this.$("#viewer");
        if(Object.hasOwn(names,d.kind)){
          try{this.scene=mountObjects(viewer,{room,devices:models,selected:d.id,onPick:id=>{if(room){const o=models.find(v=>v.id===id);if(o)this.showInfo(this.primary(o))}}})}
          catch(e){viewer.textContent="模型加载失败 · "+e.message;console.error(e)}
        }else viewer.textContent="此设备尚未适配三维外观";
      }
    }
    this.scene?.update(models);
    const intro=d?esc(d.name):"我的设备";
    set(this.$("nav"),room?`<button data-menu aria-label="侧边栏">☰</button><button data-back>← 全部设备</button><h1>客厅</h1><small>模拟空间</small>`:`<div>${d?'<button data-back>← 全部设备</button>':"<small>HOME ASSISTANT　 /　设备总览</small>"}<h1>${intro}</h1></div>
      ${!d?`<span>${list.length} 台设备　·　${list.filter(o=>o.state==="在线").length} 台在线</span>${anchor?`<button class="primary" data-room="${esc(anchor.id)}">进入客厅　↗</button>`:""}`:d.placed?`<button class="primary" data-room="${esc(d.id)}">在客厅定位　↗</button>`:flag(d)}`);
    if(!d){
      set(this.$("#cards"),list.map(o=>`<button class="card" data-kind="${esc(o.kind)}" data-device="${esc(o.id)}">
        <div class="art">${flag(o)}${glyph(o.kind,o.on)}</div>
        <div class="pad"><small>${esc(o.location)} · ${o.position?esc(o.support||"已定位"):"未放置"}</small>
        <h2>${esc(o.name)}</h2><b>${summary(o)}</b><i>↗</i></div></button>`).join("")||"尚无可用设备");
      return;
    }
    const side=this.$("#side");
    if(!room){
      const linked=d.placed && ["sensor","humidifier"].includes(d.kind);
      set(side,`<article><div class="row"><h2>实时属性</h2>${flag(d)}</div>
        ${d.ids.map(k=>{
          const s=states[k];
          return `<button class="reading" data-info="${esc(k)}">
          <span>${esc(s?.attributes.friendly_name||k)} ↗</span><b>${esc(label(s))}</b>
          <small>${esc(k)} · ${s?new Date(s.last_updated).toLocaleString("zh-CN"):"暂无回报"}</small></button>`;
        }).join("")}
        ${d.control?`<button class="primary" data-control="${esc(d.control)}" data-action="${d.on?"turn_off":"turn_on"}" ${d.available?"":"disabled"}>${d.on?"关闭":"开启"}${names[d.kind]||"设备"}</button>`:"<p>只读观测 · 点击属性查看 HA 详情</p>"}
        </article><article><h2>位置与联动</h2>
        <p>${esc(d.location)} · ${d.position?esc(d.support||"独立放置")+"<br>XYZ　"+d.position.map(n=>n.toFixed(2)).join("　")+" m":"未放置"}</p>
        ${linked?`<button data-info="${esc(this.rule)}">客厅湿度调节　·　${esc(label(states[this.rule]))} ↗</button>`:"<p>未配置示例联动</p>"}
        ${d.kind==="humidifier" && linked?`<p>${esc(states["sensor.air_stage"]?.attributes.history?.at(-1))}</p>`:""}
        <a href="/config/devices/device/${encodeURIComponent(d.id)}">HA 设备与控制 ↗</a></article>`);
      return;
    }
    const r=this.snapshot.ha_snapshot.house.rooms["room:living"];
    const stage=states["sensor.air_stage"];
    const h=states[r.humidity_entity_id],t=states[r.temperature_entity_id];
    const history=Array.isArray(stage?.attributes.history)?stage.attributes.history:[];
    const mode=states["select.air_scenario"]?.state;
    if(!this.$("#lab")){
      side.innerHTML=`<section id="climate" aria-label="空间概览"></section>
        <details id="tools"><summary>模拟设置</summary><article id="lab">
        <h2>环境模拟</h2><p>湿度低于 40% 启动，高于 55% 停止</p>
        <div id="notice" role="status"></div>
        <div class="modes">${Object.entries(modes).map(([k,v])=>`<button data-mode="${k}" class="${k==="dry"?"primary":""}">${v}</button>`).join("")}</div>
        <small>每次选择从 48% 开始 · <span id="clock-scale"></span> 秒模拟 1 分钟</small></article>
        <article><h2>联动记录</h2><div id="events" aria-live="polite"></div></article></details>`;
    }
    this.$("#clock-scale").textContent=stage?.attributes.seconds_per_minute||1;
    const members=list.filter(o=>o.area==="living");
    const online=members.filter(o=>o.available).length;
    const loads=members.filter(o=>o.control);
    // Count one meter per load. Missing or ambiguous readings cannot establish a total.
    const readings=loads.map(o=>{
      const meters=o.ids.map(k=>states[k]).filter(v=>v?.attributes.device_class==="power");
      if(!o.available || meters.length!==1)return null;
      const meter=meters[0], watts=number(meter);
      return watts!==null && meter.attributes.unit_of_measurement==="W"?watts:null;
    });
    const power=readings.length && readings.every(v=>v!==null)
      ? Number(readings.reduce((sum,v)=>sum+v,0).toFixed(2))+" W":"暂无数据";
    const metric=(title,value,key)=>`<button data-info="${esc(key)}" ${key?"":"disabled"}><small>${title}</small><b>${esc(value)}</b></button>`;
    set(this.$("#climate"),`<div class="metrics">
      <div><small>在线设备</small><b>${online} / ${members.length} 台</b></div>
      ${metric("温度",t?label(t):"未绑定",r.temperature_entity_id)}
      ${metric("湿度",h?label(h):"未绑定",r.humidity_entity_id)}
      <div><small>模拟功率</small><b>${power}</b></div></div>
      <div class="members">${members.map(o=>`<button data-info="${esc(this.primary(o))}" class="${o.on?"active":""}">${esc(names[o.kind]||o.name)} · ${o.control?esc(label(states[o.control])):o.state}</button>`).join("")}</div>`);
    for(const btn of side.querySelectorAll("[data-mode]"))btn.setAttribute("aria-pressed",btn.dataset.mode===mode);
    this.$("#notice").textContent=valid(stage)?(history.at(-1)||"等待观测"):"后端未连接";
    this.$("#events").dataset.stage=stage?.state||"";
    set(this.$("#events"),valid(stage)?history.filter(line=>!/^\d+ 分 · 湿度 [0-9]+%$/.test(line)).slice(-6).reverse().map(line=>`<p>${esc(line)}</p>`).join(""):"后端未连接");
  }
}
customElements.define("quanyu-devices",Devices);
