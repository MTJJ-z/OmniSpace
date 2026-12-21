// Room and structure IDs come exclusively from the authenticated HA projection.
const endpoint = "quanyu_zhilian/spatial_model/";
function element(tag, text, parent, click) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (click) el.onclick = click;
  parent.append(el);
  return el;
}
const fmt = n => Number(n.toFixed(3));
const vector = a => a ? a.map(fmt).join(" · ") + " m" : "未知";

// Keep the editor and its expected model intact. Only resolve current source IDs.
export function watchBindings(view, response) {
  const conn = view._hass.connection;
  let generation = 0, timer, disposed = false;
  const display = (nodes, message = "") => {
    response.liveNodes = nodes;
    response.bindingMessage = message;
    view.updateHouse?.();
  };
  const failed = () => display(null, "观测来源失效，请刷新");
  const invalidate = () => {
    if (disposed) return;
    clearTimeout(timer);
    generation++;
    display(null, "正在核对观测来源");
  };
  const refresh = (initial = false) => {
    if (disposed) return;
    if (initial !== true) invalidate();
    else clearTimeout(timer);
    const ticket = generation;
    timer = setTimeout(async () => {
      try {
        const fresh = await view._hass.callWS({type:endpoint+"get"});
        if (disposed || ticket !== generation) return;
        const nodes = fresh.ha_snapshot?.house?.nodes;
        if (!nodes || fresh.model?.model_id !== response.model.model_id) return failed();
        display(nodes);
      } catch {
        if (!disposed && ticket === generation) failed();
      }
    }, 100);
  };
  const changed = event => {
    const keys = event.data?.changes;
    if (keys && event.data.action === "update" &&
        !["area_id","device_id","entity_id","disabled_by","device_class","original_device_class",
          "via_device_id","temperature_entity_id","humidity_entity_id"].some(k=>k in keys)) return;
    refresh();
  };
  const subscriptions = ["area_registry_updated","device_registry_updated","entity_registry_updated",
    "quanyu_zhilian_spatial_model_updated"].map(type=>conn.subscribeEvents(changed,type));
  conn.addEventListener("disconnected",invalidate);
  conn.addEventListener("ready",refresh);
  view.stopBindings = () => {
    disposed = true;
    clearTimeout(timer);
    conn.removeEventListener("disconnected",invalidate);
    conn.removeEventListener("ready",refresh);
    for (const sub of subscriptions) sub.then(unsub=>unsub()).catch(()=>{});
    view.stopBindings = null;
  };
  response.liveNodes = response.ha_snapshot.house.nodes;
  // Cover changes between the initial get and subscription acknowledgement.
  Promise.all(subscriptions).then(()=>refresh(true),()=>{
    if (disposed) return;
    view.stopBindings();
    failed();
  });
}

// A support-local plan stays aligned to the furniture axes at any room yaw.
function surfacePicker(form, inputs, status){
  const box=element("div","",form);
  box.className="surface-picker";
  element("small","点选放置中心 · 局部 X 向右，Z 向下 · 按 1 cm 取整",box);
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg");
  box.append(svg);
  function shape(tag,attrs){
    const node=document.createElementNS(ns,tag);
    for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
    svg.append(node);
    return node;
  }
  let marker,base;
  function redraw(){
    if(!marker)return;
    const [x,z]=inputs.map(i=>i.valueAsNumber);
    marker.style.display=Number.isFinite(x+z)?"":"none";
    if(Number.isFinite(x+z))marker.setAttribute("transform","translate("+x+" "+z+")");
  }
  inputs.forEach(input=>input.addEventListener("input",redraw));
  svg.onclick=event=>{
    if(!marker)return;
    const p=new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const [x,z]=[p.x,p.y].map(n=>Number(n.toFixed(2)));
    const u=2*x/base.size[0],v=2*z/base.size[2];
    if(base.surface_shape==="ellipse" ? u*u+v*v>1+1e-12 : Math.max(Math.abs(u),Math.abs(v))>1){
      status.textContent="超出支撑面，原偏移已保留";
      return;
    }
    inputs[0].value=x;
    inputs[1].value=z;
    inputs[0].dispatchEvent(new Event("input",{bubbles:true}));
    status.textContent="已预填偏移，保存后更新位置";
  };
  return item=>{
    base=item;
    marker=null;
    svg.replaceChildren();
    box.hidden=!base?.size;
    if(box.hidden)return;
    const [w,,d]=base.size, r=Math.max(w,d)*.025;
    svg.setAttribute("viewBox",[-w*.56,-d*.56,w*1.12,d*1.12].join(" "));
    const fill="#48758a";
    if(base.surface_shape==="ellipse")shape("ellipse",{rx:w/2,ry:d/2,fill});
    else shape("rect",{x:-w/2,y:-d/2,width:w,height:d,fill});
    shape("path",{d:"M"+(-w/2)+" 0H"+w/2+"M0 "+(-d/2)+"V"+d/2,stroke:"#afc9ce","stroke-width":r/8});
    marker=shape("circle",{r,fill:"#ffce92",stroke:"#142e3b","stroke-width":r/4});
    redraw();
  };
}

export function showHouse(view, response) {
  const host = view.$(".house");
  view.disposeEditor?.();
  const editable = !!response.original_model;
  const plan = editable && response.model.metadata.plan_geometry;
  host.classList.toggle("mercado",editable);
  const data = response.ha_snapshot.house;
  const nodes = data.nodes;
  const rooms = Object.values(nodes).filter(n => n.type === "room");
  const room = nodes[view.area] || rooms[0];
  view.area = room.id;
  const selected = nodes[view.focusId] || room;
  let dirty=false;
  const leave=()=>!dirty || confirm("放弃尚未保存的修改？");
  const sourceName=n=>response.model.spaces.find(s=>s.id===n.id)?.name || n.name;
  const name=n=>editable && n.type==="room" ? sourceName(n) : editable && n.type==="item" ? ({
    table:"茶几",sofa:"沙发",console:"电视柜",chair:"单椅",rug:"地毯",bed:"床",plant:"盆栽",
    nightstand:"床头柜",fridge:"冰箱",wardrobe:"衣柜",tub:"浴缸",toilet:"马桶",vanity:"洗漱台",
    "range-run":"灶台","sink-run":"水槽柜"
  }[n.kind] || n.name) : n.name;
  const select = id => {
    if(!leave())return;
    view.focusId = id;
    if (nodes[id].type === "room") view.area = id;
    else if (!nodes[id].room_ids.includes(view.area)) view.area = nodes[id].room_ids[0];
    showHouse(view, response);
  };
  host.replaceChildren();
  const body = element("div","",host);
  const bar = element("nav","",body);
  element("button","☰",bar,()=>view.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true})));
  element("strong",editable?"Mercado  ·  Type A":"空间孪生",bar);
  if(editable){
    element("button","查看只读原图",bar,()=>{if(leave())view.showOriginal(response.original_model)}).dataset.original="";
  }
  element("button","刷新",bar,()=>{if(leave())view.loadModel()});
  const tabs=editable?element("nav","",body):bar;
  for (const r of rooms) {
    const tab = element("button",name(r),tabs,()=>select(r.id));
    tab.dataset.area = r.id;
    tab.setAttribute("aria-pressed",r===room);
  }
  const three=editable && view.mode==="3d";
  let scene;
  const tools=editable?element("div","",body):body;
  if(editable){
    tools.className="view-options";
    for(const [mode,text] of [["2d","平面图"],["3d","三维"]]){
      const button=element("button",text,tools,()=>{
        if(mode===(view.mode||"2d"))return;
        const form=host.querySelector("form");
        const draft=dirty && form ? [...form.querySelectorAll("input,select")].map(i=>i.value) : null;
        const binding=host.querySelector("[data-binding]").value;
        view.mode=mode;
        showHouse(view,response);
        if(dirty){
          const area=host.querySelector("[data-binding]");
          area.value=binding;
          area.dispatchEvent(new Event("input",{bubbles:true}));
          if(draft)host.querySelectorAll("form input,form select").forEach((input,i)=>{
            input.value=draft[i];
            if(input.tagName==="SELECT")input.dispatchEvent(new Event("change"));
            if(formDirty)input.dispatchEvent(new Event("input",{bubbles:true}));
          });
        }
      });
      button.dataset.mode=mode;
      button.setAttribute("aria-pressed",mode===(view.mode||"2d"));
    }
  }
  const metrics = element("p","",tools);
  metrics.className="metrics";
  let temperature;
  if(editable){
    temperature=element("button","温度来源",tools,()=>{
      if(temperature.dataset.temperature)view.dispatchEvent(new CustomEvent("hass-more-info",
        {detail:{entityId:temperature.dataset.temperature},bubbles:true,composed:true}));
    });
  }
  if(three){
    const canvas=element("canvas","",body);
    canvas.setAttribute("aria-label","三维住宅");
    import("./mercado-scene.js").then(async ({mountMercado})=>{
      if(!canvas.isConnected)return;
      const mounted=await mountMercado(canvas,response,room.id,selected.id,select,view._hass);
      if(!canvas.isConnected)mounted.dispose();
      else {scene=mounted;scene.update(view._hass)}
    }).catch(e=>{if(canvas.isConnected)status.textContent="三维加载失败 · "+e.message});
  }
  view.disposeEditor=()=>{scene?.dispose();view.disposeEditor=null};
  if(!three){
  const map= document.createElementNS("http://www.w3.org/2000/svg","svg");
  body.append(map);
  const edges = (axis, sign) => rooms.map(r=>r.position[axis]+sign*r.size[axis]/2);
  const x=Math.min(...edges(0,-1)), z=Math.min(...edges(2,-1));
  const w=Math.max(...edges(0,1))-x, d=Math.max(...edges(2,1))-z;
  map.setAttribute("viewBox",[x-.4,z-.4,w+.8,d+.8].join(" "));
  function shape(tag,attrs,object) {
    const s=document.createElementNS(map.namespaceURI,tag);
    for (const [k,v] of Object.entries(attrs)) s.setAttribute(k,v);
    if(object){
      s.dataset.node=object.id;
      s.onclick=()=>select(object.id);
      s.classList.toggle("chosen",object===selected);
    }
    map.append(s);
    return s;
  }
  const colors={wall:"#86a8b8",door:"#ffbb6a",window:"#81dcff",item:"#457c92",ha_device:"#7af0c1"};
  for(const type of ["room","wall","item","window","door","ha_device"]){
    const layer=Object.values(nodes).filter(n=>n.type===type && n.position);
    if(editable && type==="item")layer.sort((a,b)=>Number(b.kind==="rug")-Number(a.kind==="rug"));
    for(const n of layer){
      const parent=nodes[n.frame];
      const px=n.position[0]+(parent?.position[0]??0), pz=n.position[2]+(parent?.position[2]??0);
      const transform="translate("+px+" "+pz+") rotate("+(-(n.yaw??0)*180/Math.PI)+")";
      const fill=editable && n.kind==="rug"?"#305468":colors[type] || (n===room?"#214455":"#193444");
      if(plan && type==="room"){
        const outline=plan.room_polygons[n.id] || plan.balcony.boundary_world_xz;
        for(const polygon of [outline,...(plan.room_annexes[n.id]||[])])
          shape("polygon",{points:polygon.map(p=>p.join(",")).join(" "),fill},n);
      }else if(editable && n.surface_shape==="ellipse" && n.size){
        shape("ellipse",{transform,rx:n.size[0]/2,ry:n.size[2]/2,fill:"#b28254"},n);
      }else if(n.size){
        shape("rect",{transform,x:-n.size[0]/2,y:-n.size[2]/2,width:n.size[0],height:n.size[2],fill},n);
      }else shape("circle",{transform,r:.075,fill},n);
      if(type==="room" || (type==="item" && !editable)){
        const label=shape("text",{x:px,y:type==="room"?pz-n.size[2]/2+.36:pz+.05});
        label.textContent=name(n);
      }
    }
  }
  if(editable)map.querySelectorAll("text").forEach(label=>map.append(label));
  element("small","俯视 · 米　+X 向右　+Z 向下　橙色为门　蓝色为窗　绿色为设备",body);
  }
  const list=element("nav","",body);
  const members=[...room.members];
  if(editable)members.sort((a,b)=>Number(!["item","ha_device"].includes(nodes[a].type))-Number(!["item","ha_device"].includes(nodes[b].type)));
  for (const id of members){
    const n=nodes[id];
    const btn=element("button",name(n)||id,list,()=>select(id));
    btn.dataset.member=id;
    btn.setAttribute("aria-pressed",selected===n);
  }
  const detail=element("section","",host);
  element("small",selected.id,detail);
  element("h2",name(selected) || selected.id,detail);
  if(editable){
    detail.addEventListener("input",()=>{dirty=true});
    const basis=selected.type==="item" ? (selected.basis==="visual"?"视觉估算":"图纸参考") : "图纸参考 · 高度估算";
    element("small",selected.ha?.device_id ? "HA 设备 · 未知尺寸用示意模型" : basis+" · 未现场复尺",detail);
    const current=room.ha?.area_id||"";
    const mapping=element("div","",detail);
    mapping.className="binding";
    element("small",name(room)+" · HA 区域",mapping);
    const areas=element("select","",mapping);
    areas.dataset.binding="";
    element("option","未绑定",areas).value="";
    for(const [key,area] of Object.entries(view._hass.areas||{}))
      element("option",area.name,areas).value=area.area_id||key;
    if(current && ![...areas.options].some(o=>o.value===current))
      element("option","区域已失效 · "+current,areas).value=current;
    areas.value=current;
    const bind=element("button","保存映射",mapping,async()=>{
      if(areas.value===current)return;
      const model=structuredClone(response.model);
      const target=model.spaces.find(s=>s.id===room.id);
      if(areas.value)target.ha.area_id=areas.value;
      else delete target.ha.area_id;
      const ids=new Set(room.members.map(key=>nodes[key].ha?.device_id).filter(Boolean));
      model.placements=(model.placements||[]).filter(p=>!ids.has(p.device_id));
      if(current && model.placements.length!==(response.model.placements||[]).length &&
         !confirm("更改映射将解除本房设备的摆放关系，HA 设备仍保留。继续？"))return;
      if(formDirty && !confirm("保存映射将放弃未提交的位置修改。继续？"))return;
      bind.disabled=true;
      try{
        await view._hass.callWS({type:endpoint+"set",model,expected:response.model});
        view.focusId=room.id;
        if(await view.loadModel())view.$(".house [role=status]").textContent="映射已保存";
      }catch(e){status.textContent="映射失败 · "+e.message}
      finally{bind.disabled=false}
    });
    bind.dataset.bind="";
  }
  let formDirty=false;
  element("p","位置　"+vector(selected.position)+"\n尺寸　"+vector(selected.size)+"\n朝向　"+
    (selected.yaw==null?"未知":fmt(selected.yaw*180/Math.PI)+"°")+"\n参照　"+selected.frame,detail);
  for (const [label, ids] of [["所属空间",selected.room_ids],["相邻",selected.adjacent],["连通",selected.connected],
    ["所在墙",[selected.wall_id].filter(Boolean)],["开口",selected.opening_ids],["放置于",[selected.on_item_id].filter(Boolean)]]){
    if(!ids?.length)continue;
    const row=element("nav","",detail);
    element("small",label,row);
    for(const id of ids)element("button",name(nodes[id]),row,()=>select(id));
  }
  const live=[];
  for(const id of selected.ha?.entity_ids||[]){
    const btn=element("button",id,detail,()=>view.dispatchEvent(new CustomEvent("hass-more-info",
      {detail:{entityId:id},bubbles:true,composed:true})));
    btn.dataset.entity=id;
    live.push(()=>{btn.textContent=id+" · "+(view._hass.states[id]?.state??"未知")+" ›"});
    if(id.startsWith("light."))element("button","切换灯光",detail,async()=>{
      try{await view._hass.callService("light","toggle",{entity_id:id})}
      catch(e){status.textContent=e.message}
    });
  }
  if (["door","window"].includes(selected.type)) {
    const contact = element("p","",detail);
    contact.className="contact";
    live.push(()=>{
      const current=response.liveNodes?.[selected.id];
      if(current?.type!==selected.type){
        contact.textContent=response.bindingMessage || "开口已变更，请刷新";
        return;
      }
      const source=current.contact_entity_id;
      const state=view._hass.states[source];
      const observed=state && !state.attributes.restored && [selected.type,"opening"].includes(state.attributes.device_class);
      const value=observed && state.state==="on" ? "开启" : observed && state.state==="off" ? "关闭" : "未知";
      contact.textContent="当前开合　"+value+"　"+(source||"未关联");
    });
  }
  const status=element("p","",detail);
  status.setAttribute("role","status");
  if(selected.type==="item" || selected.type==="ha_device"){
    const device=selected.ha?.device_id;
    if(editable && device)element("small","依附时填写支撑面局部偏移。尺寸未知可留空。",detail);
    const form=element("form","",detail);
    if(editable)form.addEventListener("input",()=>{dirty=true;formDirty=true});
    const fields=[];
    const field=(key,label,values)=>{
      const row=element("label","",form); element("span",label,row);
      const inputs=values.map(v=>{
        const input=element("input","",row);
        input.type="number";input.step="any";input.value=v??"";
        input.name=key+(row.children.length-1);
        input.setAttribute("aria-label",label+" "+(row.children.length-1));
        return input;
      });
      fields.push([key,inputs]);
    };
    const original=device?response.model.placements?.find(p=>p.device_id===device):selected;
    let support;
    if(device){
      element("small","放置方式",form);
      support=element("select","",form);
      support.setAttribute("aria-label","放置方式");
      element("option","独立放置",support).value="";
      for(const key of room.members){
        if(nodes[key].type==="item")element("option",name(nodes[key])+" · "+key,support).value=key;
      }
      support.value=selected.on_item_id||"";
      if(editable && selected.placement_valid===false && nodes[original?.on_item_id]?.surface_shape==="ellipse"){
        support.value=original.on_item_id;
        status.textContent="旧放置中心超出椭圆支撑面，请纠正后保存";
      }
    }
    field("position","房间位置 X / Y / Z",selected.position || [null,null,null]);
    field("size","尺寸 X / Y / Z",selected.size || [null,null,null]);
    if(editable && !device)fields[1][1].forEach(input=>input.readOnly=true);
    field("yaw","局部朝向 °",[original?.yaw==null?null:Number((original.yaw*180/Math.PI).toFixed(8))]);
    if(device){
      field("offset_xz","支撑面偏移 X / Z",original?.offset_xz || [null,null]);
      const setSurface=editable ? surfacePicker(form,fields[3][1],status) : null;
      const adjust=()=>{
        const base=nodes[support.value];
        const inputs=fields[3][1];
        fields[0][1][0].parentElement.hidden=!!base;
        inputs[0].parentElement.hidden=!base;
        const angle=base?.yaw??0;
        const local=selected.yaw==null?null:selected.yaw-angle;
        fields[2][1][0].value=local==null?"":Number((local*180/Math.PI).toFixed(8));
        if(!base){setSurface?.(base);return}
        let offset=original?.on_item_id===base.id?original.offset_xz:null;
        if(!offset && base.position && selected.position){
          const dx=selected.position[0]-base.position[0],dz=selected.position[2]-base.position[2];
          offset=[dx*Math.cos(angle)-dz*Math.sin(angle),dx*Math.sin(angle)+dz*Math.cos(angle)];
        }
        inputs.forEach((input,i)=>input.value=offset?.[i]??"");
        setSurface?.(base);
      };
      support.onchange=adjust;
      adjust();
    }
    const save=element("button","保存更改",form);
    form.onsubmit=async event=>{
      event.preventDefault();
      save.disabled=true;
      try{
        if(editable && detail.querySelector("[data-binding]").value!==(room.ha?.area_id||""))
          throw Error("请先保存区域映射或恢复原区域");
        const model=structuredClone(response.model);
        let target=device?model.placements?.find(p=>p.device_id===device):model.items.find(i=>i.id===selected.id);
        if(!target){target={device_id:device};(model.placements??=[]).push(target)}
        if(device){
          if(support.value)target.on_item_id=support.value;
          else delete target.on_item_id;
        }
        for(const [key,inputs] of fields){
          if(inputs[0].parentElement.hidden){delete target[key];continue}
          if(inputs.every(i=>!i.value)){delete target[key];continue}
          if(inputs.some(i=>!i.value))throw Error("请完整填写每组坐标");
          if(key==="yaw" && original?.yaw!=null && inputs[0].valueAsNumber===Number((original.yaw*180/Math.PI).toFixed(8)))continue;
          target[key]=key==="yaw"?inputs[0].valueAsNumber*Math.PI/180:inputs.map(i=>i.valueAsNumber);
        }
        if(editable && target.on_item_id && !target.offset_xz)throw Error("请填写支撑面偏移 X 和 Z");
        if(device && Object.keys(target).length===1)model.placements=model.placements.filter(p=>p!==target);
        await view._hass.callWS({type:endpoint+"set",model,expected:response.model});
        if (!await view.loadModel()) return;
        view.$(".house [role=status]").textContent="已保存并回读";
      }catch(e){status.textContent="保存失败 · "+e.message}
      finally{save.disabled=false}
    };
  }
  view.updateHouse=()=>{
    scene?.update(view._hass);
    live.forEach(fn=>fn());
    const current=response.liveNodes?.[room.id];
    if(temperature){
      temperature.dataset.temperature=current?.temperature_entity_id||"";
      temperature.disabled=!temperature.dataset.temperature;
    }
    if(current?.type!=="room"){
      metrics.textContent=response.bindingMessage || "房间已变更，请刷新";
      return;
    }
    const id=current.temperature_entity_id;
    const state=view._hass.states[id];
    const value=state && state.attributes.device_class==="temperature" &&
      ["°C","°F","K"].includes(state.attributes.unit_of_measurement) && state.state.trim() &&
      Number.isFinite(+state.state) && !state.attributes.restored ?
      state.state+" "+state.attributes.unit_of_measurement : "缺测";
    metrics.textContent=name(room)+"　"+value+"　·　"+(id||"无有效温度来源");
    const humidity=current.humidity_entity_id;
    const h=view._hass.states[humidity];
    const percent=h && !h.attributes.restored && h.attributes.unit_of_measurement==="%" &&
      h.attributes.device_class==="humidity" && h.state.trim() && +h.state>=0 && +h.state<=100 ? h.state+" %" : "缺测";
    if(humidity)metrics.textContent+="\n湿度　"+percent+"　·　"+humidity;
  };
  view.updateHouse();
}
