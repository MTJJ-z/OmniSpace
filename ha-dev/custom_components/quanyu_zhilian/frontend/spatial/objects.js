import * as T from "./three.module.js";

const ivory = 0xfaf7ef, ink = 0x283b3e, oak = 0xbc8961, bronze = 0xc89255;
const heights = { sensor: .29, humidifier: .65, lamp: .63 };
const up = new T.Vector3(0, 1, 0);

function group(parent, x=0, y=0, z=0) {
  const g = new T.Group();
  parent.add(g);
  g.position.set(x,y,z);
  return g;
}

function mesh(g, geo, color, x, y, z) {
  const mat = color.isMaterial ? color : new T.MeshStandardMaterial({
    color: new T.Color(color).convertSRGBToLinear(), roughness: color===bronze ? .32 : .72, metalness: color===bronze ? .42 : 0
  });
  const m = new T.Mesh(geo,mat);
  m.position.set(x,y,z);
  m.castShadow = m.receiveShadow = true;
  g.add(m);
  return m;
}

// Project the perimeter onto a rounded cuboid, keeping the broad panels flat.
function box(g,c,x,y,z,w,h,d,r=0) {
  const n = r ? 10 : 1;
  const geo = new T.BoxGeometry(w,h,d,n,n,n);
  if (r) {
    const pos = geo.attributes.position, normal = geo.attributes.normal;
    const v = new T.Vector3(), center = new T.Vector3();
    r = Math.min(r,w*.499,h*.499,d*.499);
    const limit = new T.Vector3(w/2-r,h/2-r,d/2-r), min = limit.clone().negate();
    for(let i=0;i<pos.count;i++) {
      v.fromBufferAttribute(pos,i);
      for (const k of ["x","y","z"]) {
        const t = v[k]/(limit[k]+r);
        v[k] = Math.sign(t)*(limit[k]*Math.min(1,Math.abs(t)*5)+r*Math.max(0,(Math.abs(t)*5-1)/4));
      }
      center.copy(v).clamp(min,limit);
      v.sub(center).normalize();
      normal.setXYZ(i,v.x,v.y,v.z);
      v.multiplyScalar(r).add(center);
      pos.setXYZ(i,v.x,v.y,v.z);
    }
  }
  return mesh(g,geo,c,x,y,z);
}

function disc(g,c,x,y,z,r,h,top=r) {
  return mesh(g,new T.CylinderGeometry(top,r,h,64),c,x,y,z);
}
function turned(g,c,profile) {
  return mesh(g,new T.LatheGeometry(profile.map(p=>new T.Vector2(...p)),80),c,0,0,0);
}
function rod(g,c,a,b,r) {
  const v=new T.Vector3(...b).sub(new T.Vector3(...a));
  const m=disc(g,c,...new T.Vector3(...a).addScaledVector(v,.5).toArray(),r,v.length());
  m.quaternion.setFromUnitVectors(up,v.normalize());
  return m;
}
function texture(w,h,paint) {
  const el=document.createElement("canvas");
  el.width=w;
  el.height=h;
  paint?.(el.getContext("2d"),w,h);
  const map=new T.CanvasTexture(el);
  map.encoding=T.sRGBEncoding;
  return map;
}
function haze(ctx,w) {
  const grad=ctx.createRadialGradient(w/2,w/2,0,w/2,w/2,w/2);
  grad.addColorStop(0,"#fff");
  grad.addColorStop(.5,"#ffffff65");
  grad.addColorStop(1,"#ffffff00");
  ctx.fillStyle=grad;
  ctx.fillRect(0,0,w,w);
}
function shade(g,x,y,z,w,d,opacity=.38,color=0x452613) {
  const m=mesh(g,new T.PlaneGeometry(w,d),new T.MeshBasicMaterial({
    map:texture(128,128,haze),transparent:true,depthWrite:false,opacity,color
  }),x,y+.001,z);
  m.rotation.x=-Math.PI/2;
  m.castShadow=m.receiveShadow=false;
  return m;
}
function indicator(g,x,y,z,r) {
  const m=disc(g,new T.MeshBasicMaterial(),x,y,z,r,.003);
  m.rotation.x=Math.PI/2;
  return d=>m.material.color.set(!d.available ? 0x96574b : d.on ? 0x17ffd8 : 0x253435);
}

function sensor(g) {
  box(g,ivory,0,.145,0,.39,.29,.105,.043);
  box(g,ink,0,.147,.049,.347,.243,.026,.012);
  for(let i=-6;i<=6;i++) box(g,ink,i*.017,.289,-.003,.006,.003,.028,.001);
  for(const s of [-1,1]) box(g,ink,.108*s,.015,-.016,.072,.03,.084,.012);
  const map=texture(768,512);
  const face=mesh(g,new T.PlaneGeometry(.316,.21),new T.MeshBasicMaterial({map}),0,.147,.0622);
  face.castShadow=false;
  return d=>{
    const ctx=map.image.getContext("2d");
    ctx.fillStyle="#cbd7c8";
    ctx.fillRect(0,0,768,512);
    ctx.fillStyle="#213335";
    ctx.font="bold 31px sans-serif";
    ctx.fillText(d.available?"INDOOR     /     THERMO  ·  HYGRO":"OFFLINE",40,63);
    ctx.fillRect(40,90,688,3);
    for (const [i,value] of [d.temperature,d.humidity].entries()) {
      const y=261+i*202;
      ctx.textAlign="right";
      ctx.font="600 184px Arial,sans-serif";
      ctx.fillText(d.available && Number.isFinite(value)?value.toFixed(i?0:1):"– –",564,y,508);
      ctx.textAlign="left";
      ctx.font="bold 71px Arial,sans-serif";
      ctx.fillText(i?"%":"°C",590,y-59);
    }
    map.needsUpdate=true;
  };
}

function humidifier(g) {
  disc(g,ink,0,.024,0,.181,.047);
  turned(g,ivory,[[0,.038],[.182,.038],[.198,.043],[.207,.061],[.21,.09],[.21,.274],[0,.274]]);
  disc(g,0x558c90,0,.281,0,.208,.016);
  turned(g,0xb3dbd9,[[0,.287],[.21,.287],[.201,.57],[.198,.58],[0,.58]]);
  box(g,0x356566,0,.436,.204,.029,.214,.012,.005).rotation.x=-.031;
  for(let i=0;i<6;i++) box(g,ivory,.001,.36+i*.03,.214-i*.001,.016,.003,.002);
  turned(g,ivory,[[.198,.58],[.198,.603],[.194,.617],[.18,.626],[.059,.649],[.049,.646],[.047,.624]]);
  disc(g,ink,0,.624,0,.048,.008);
  disc(g,ink,0,.162,.207,.062,.013).rotation.x=Math.PI/2;
  const led=indicator(g,0,.162,.215,.034);
  for(let i=-8;i<=8;i++) {
    const vent=group(g);
    vent.rotation.y=Math.PI+i*.105;
    box(vent,ink,0,.136,.21,.009,.108,.002);
  }
  const mist=group(g,0,.65,0);
  const map=texture(128,128,haze);
  for(let i=0;i<16;i++) mist.add(new T.Sprite(new T.SpriteMaterial({
    map,color:0x85cfdd,transparent:true,depthWrite:false
  })));
  return d=>{
    led(d);
    mist.visible=!!(d.available && d.on);
    if(mist.visible) return time=>{
      mist.children.forEach((s,i)=>{
        const t=(time/2100+i/16)%1;
        s.position.set(t*.084*Math.sin(i+time*.002),t*.43,t*.05*Math.cos(i));
        s.scale.setScalar(.067+.237*t);
        s.material.opacity=.96*(1-t);
      });
    };
  };
}

function lamp(g) {
  disc(g,ink,0,.014,0,.147,.028);
  turned(g,0x25494a,[[.16,.025],[.159,.041],[.147,.053],[.065,.069],[0,.069]]);
  disc(g,bronze,0,.072,0,.045,.021);
  disc(g,bronze,.095,.061,.045,.016,.02);
  rod(g,ink,[0,.071,0],[-.081,.431,0],.018);
  rod(g,bronze,[-.081,.431,0],[.076,.566,0],.014);
  disc(g,bronze,-.081,.431,0,.038,.057).rotation.x=Math.PI/2;
  disc(g,ink,-.081,.431,.03,.021,.006).rotation.x=Math.PI/2;
  const head=group(g,.076,.566,0);
  head.rotation.z=.36;
  head.rotation.x=-.36;
  disc(head,bronze,0,.015,0,.047,.068);
  turned(head,0x236161,[[.177,-.171],[.172,-.12],[.154,-.074],[.119,-.033],[.071,-.004],[0,.001]]);
  disc(head,bronze,0,-.171,0,.178,.009);
  const diffuser=disc(head,new T.MeshBasicMaterial(),0,-.178,0,.17,.008);
  const light=new T.PointLight(0xffc574,1.15,1.65,2);
  head.add(light);
  light.position.y=-.24;
  const pool=shade(g,.21,.002,.14,.89,.69,.73,0xffcf77);
  return d=>{
    light.visible=pool.visible=!!(d.available && d.on);
    diffuser.material.color.set(light.visible?0xfff6c6:0x726d5d);
  };
}


function lounge(g) {
  box(g,0xe8dcc9,0,-.11,0,5.12,.22,4.12,.045);
  for(let i=0;i<20;i++) {
    const split=-1.62+(i*7%17)*.2;
    for(const [a,b] of [[-2.5,split],[split,2.5]])
      box(g,[0xe2c39f,0xe7caa9,0xebceac,0xe5c6a4][i%4],(a+b)/2,-.013,i*.2-1.9,b-a-.008,.026,.196);
  }
  const back=group(g), side=group(g);
  box(back,0xe3ddd0,0,1.29,-2.06,5.22,2.58,.12);
  box(back,ivory,0,.056,-1.986,5,.112,.028);
  box(side,ivory,-2.56,.362,0,.12,.724,4);
  box(side,ivory,-2.56,2.436,0,.12,.288,4);
  for(const z of [-1.72,1.72]) box(side,ivory,-2.56,1.51,z,.12,1.58,.56);
  box(side,new T.MeshBasicMaterial({color:0xe1f3f9}),-2.575,1.51,0,.021,1.57,2.9).castShadow=false;
  for(const z of [-1.44,-.48,.48,1.44]) box(side,ivory,-2.512,1.51,z,.112,1.58,.048);
  box(side,oak,-2.48,.73,0,.29,.052,3.01);
  for(const z of [-1.26,1.26]) for(let i=0;i<7;i++)
    disc(side,0xf8eee0,-2.35+.034*(i%2),1.25,z+i*.067-.2,.064,2.4,.048);
  // Framed sun and overlapping hills.
  box(back,oak,.51,1.69,-1.963,1.54,1.02,.072);
  box(back,ivory,.51,1.69,-1.92,1.48,.96,.018);
  const art=texture(768,448,ctx=>{
    ctx.fillStyle="#f2ddbb";
    ctx.fillRect(0,0,768,448);
    for(const [x,y,r,c] of [[490,148,90,"#dc7944"],[155,693,507,"#91aca3"],[613,655,421,"#27525a"]]){
      ctx.fillStyle=c;
      ctx.beginPath();
      ctx.arc(x,y,r,0,Math.PI*2);
      ctx.fill();
    }
  });
  mesh(back,new T.PlaneGeometry(1.32,.79),new T.MeshBasicMaterial({map:art}),.51,1.69,-1.909);
  const sofa=group(g,.56,0,-1.22);
  shade(sofa,0,0,0,3.9,1.95,.64);
  for(const x of [-1.28,1.28]) for(const z of [-.37,.37]) disc(sofa,oak,x,.1,z,.043,.2,.067);
  box(sofa,0x406566,0,.26,0,2.94,.24,1.11,.082);
  box(sofa,0x537c79,0,.58,-.465,2.94,.85,.24,.083);
  for(const s of [-1,1]) {
    box(sofa,0x608681,s*1.36,.52,.028,.247,.51,1.064,.085);
    box(sofa,0x84a49b,s*.612,.452,.092,1.22,.202,.936,.076);
    box(sofa,0x789b93,s*.612,.79,-.222,1.218,.611,.278,.109).rotation.x=-.16;
    const cushion=box(sofa,s===1?0xe19759:0xf5e3bd,s*.942,.759,.116,.475,.475,.233,.109);
    cushion.rotation.set(-.26,s*-.44,s*-.22);
  }
  // Console and fluted doors. The top surface is exactly 0.85 m.
  shade(g,-1.55,0,-1.25,2.1,1.33);
  for(const x of [-2.05,-1.05]) for (const z of [-1.49,-1.01]) disc(g,oak,x,.11,z,.042,.22);
  box(g,oak,-1.55,.5,-1.25,1.22,.62,.65,.03);
  for(let i=0;i<24;i++) box(g,0xd5a477,-2.125+i*.05,.51,-.916,.039,.55,.03);
  box(g,0xe5bd8e,-1.55,.825,-1.25,1.28,.05,.71,.018);
  for(const x of [-1.61,-1.49]) disc(g,bronze,x,.53,-.883,.027,.051).rotation.x=Math.PI/2;
  box(g,0xf6ebd8,-.45,.012,.389,2.8,.024,2.32,.012);
  for(const s of [-1,1]) for(let i=0;i<4;i++)
    box(g,0xd5b998,-.45,.025,.389+s*(1.02-i*.036),2.75,.002,i===0 ? .028:.009);
  const table=group(g,-.91,0,.73);
  shade(table,0,.025,0,2,1.22,.48);
  for(const x of [-.52,.52]) for(const z of [-.297,.297])
    rod(table,0x835433,[x,.025,z],[x*.78,.61,z*.82],.04);
  box(table,0xb27d53,0,.61,0,1.46,.08,.94,.038);
  for(let i=0;i<2;i++) box(table,i?0xeab670:ink,.415,.674+i*.046,-.079,.302,.045,.398,.012).rotation.y=.12-i*.26;
  const plant=group(g,2.128,0,-.455);
  shade(plant,0,0,0,.92,.92);
  disc(plant,0xc57952,0,.21,0,.162,.42,.222);
  disc(plant,0x453c34,0,.423,0,.21,.008);
  for(let i=0;i<13;i++){
    const stem=group(plant);
    stem.rotation.y=i*2.4;
    const h=.65+(i*7%13)*.056;
    rod(stem,0x476444,[0,.4,0],[.18,h,0],.009);
    const leaf=mesh(stem,new T.SphereGeometry(1,16,12),[0x658254,0x3a6552,0x91a15f][i%3],.22,h,0);
    leaf.scale.set(.094,.222,.033);
    leaf.rotation.z=-1.13+i*.053;
  }
  return angle=>{
    back.visible=Math.cos(angle)>-.01;
    side.visible=Math.sin(angle)>-.01;
  };
}


function free(root) {
  root.traverse(o=>{
    if(!o.isSprite) o.geometry?.dispose();
    o.material?.map?.dispose();
    o.material?.dispose();
  });
  root.removeFromParent();
}

export function mountObjects(container,{room,devices,selected,onPick}) {
  const renderer=new T.WebGLRenderer({antialias:true});
  const canvas=renderer.domElement;
  canvas.style.cssText="display:block;width:100%;height:100%;touch-action:none;cursor:grab";
  container.append(canvas);
  renderer.outputEncoding=T.sRGBEncoding;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFSoftShadowMap;
  const scene=new T.Scene();
  scene.background=new T.Color(0xf2f0ec);
  const camera=new T.OrthographicCamera(-1,1,1,-1,.01,40);
  const focus=new T.Vector3();
  scene.add(new T.HemisphereLight(0xfffaff,0xd2c2b9,.63));
  const key=new T.DirectionalLight(0xfff2da,.53);
  key.position.set(-3,7,4);
  key.castShadow=true;
  const size=room?4:1;
  Object.assign(key.shadow.camera,{left:-size,right:size,bottom:-size,top:size,near:.1,far:18});
  key.shadow.camera.updateProjectionMatrix();
  key.shadow.mapSize.set(1024,1024);
  key.shadow.normalBias=room ? .009:.001;
  scene.add(key);
  const rim=new T.DirectionalLight(0xc6eaff,.28);
  rim.position.set(3,2,-4);
  scene.add(rim);
  const walls=room?lounge(scene):null;
  if(!room){
    const floor=mesh(scene,new T.PlaneGeometry(20,20),new T.ShadowMaterial({opacity:.13}),0,-.001,0);
    floor.rotation.x=-Math.PI/2;
    floor.castShadow=false;
  }
  let angle=room ? .46:.38, pitch=room ? .56:.29, zoom=1, frame=0, last=0, disposed=false;
  const models=new Map(), ray=new T.Raycaster();
  function render(time=performance.now(),refreshShadows=true){
    if(disposed) return;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h) return;
    const aspect=w/h;
    const kind=models.values().next().value?.kind;
    const [width,height,center]=room?[7.15,Math.max(6.17,6.5*Math.sin(pitch)+2.8*Math.cos(pitch)),1.18]:
      kind==="sensor"?[.57,.5,.148]:kind==="lamp"?[.87,.89,.316]:[.76,1.12,.462];
    // Reserve space for the floating controls without shrinking the interactive canvas.
    const inset=room?Math.min(h*.43,w<560?230:204):0;
    const span=Math.max(height*h/(h-inset),width/aspect)/zoom;
    focus.y=center-(room?span*inset*.17/h:0);
    Object.assign(camera,{left:-span*aspect/2,right:span*aspect/2,top:span/2,bottom:-span/2});
    camera.position.setFromSphericalCoords(12,Math.PI/2-pitch,angle).add(focus);
    camera.lookAt(focus);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    walls?.(angle);
    const points=Object.create(null);
    let active=false;
    for(const [id,m] of models){
      if(m.tick){m.tick(time); active=true;}
      const point=m.root.position.clone();
      point.y+=heights[m.kind]*(m.kind==="lamp" ? .72:.5);
      if(m.pin){
        const scale=span*Math.min(39,Math.max(26,w*.054))/h;
        m.pin.scale.setScalar(scale);
        m.pin.position.y=heights[m.kind]+scale*.59+(m.kind==="humidifier" ? .26:.03);
        point.copy(m.root.position).add(m.pin.position);
      }
      point.project(camera);
      points[id]=[Math.round((1+point.x)*w/2),Math.round((1-point.y)*h/2)];
    }
    canvas.dataset.points=JSON.stringify(points);
    renderer.shadowMap.autoUpdate=false;
    renderer.shadowMap.needsUpdate=refreshShadows;
    renderer.render(scene,camera);
    if(active && !frame && !matchMedia("(prefers-reduced-motion: reduce)").matches) frame=requestAnimationFrame(animate);
  }
  function animate(time){
    frame=0;
    if(time-last<42) frame=requestAnimationFrame(animate);
    else {last=time;render(time,false);}
  }
  let renderedState;
  function update(list){
    if(disposed) return;
    const items=list.filter(d=>Object.hasOwn(heights,d.kind) && (room?Array.isArray(d.position):d.id===(selected??list[0]?.id)));
    // HA also publishes unrelated activity. On software WebGL those redraws
    // can stall the UI long enough to hide a real, short-lived device report.
    const next=JSON.stringify(items.map(d=>[d.id,d.kind,d.position,d.available,d.on,d.temperature,d.humidity]));
    if(renderedState===next)return;
    renderedState=next;
    for(const [id,m] of models) if(!items.some(d=>d.id===id && d.kind===m.kind)){
      free(m.root);
      models.delete(id);
    }
    for(const d of items){
      let m=models.get(d.id);
      if(!m){
        const root=group(scene);
        root.userData.pick=d.id;
        const set={sensor,humidifier,lamp}[d.kind](root);
        const r=d.kind==="sensor" ? .54:.72;
        shade(root,0,0,0,r,d.kind==="sensor" ? .25:r);
        m={root,set,kind:d.kind};
        if(room){
          const map=texture(128,128);
          m.pin=new T.Sprite(new T.SpriteMaterial({map,depthTest:false,depthWrite:false}));
          m.pin.renderOrder=20;
          root.add(m.pin);
        }
        models.set(d.id,m);
      }
      if(room){
        m.root.position.fromArray(d.position);
        const map=m.pin.material.map, ctx=map.image.getContext("2d");
        ctx.clearRect(0,0,128,128);
        ctx.fillStyle=!d.available?"#94462f":d.id===selected?"#07746d":"#233e45";
        ctx.strokeStyle="#fff";
        ctx.lineWidth=7;
        ctx.beginPath();
        ctx.arc(64,64,55,0,Math.PI*2);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle="#fff";
        ctx.font="bold 54px sans-serif";
        ctx.textAlign="center";
        ctx.fillText(!d.available?"!":{lamp:"灯",sensor:"温",humidifier:"雾"}[d.kind],64,83);
        map.needsUpdate=true;
      }
      m.tick=m.set(d);
    }
    render();
  }
  const pointers=new Map(), events=new AbortController();
  const listen=(type,fn)=>canvas.addEventListener(type,fn,{signal:events.signal,passive:false});
  let start,drag=false;
  const distance=()=>{
    const [a,b]=pointers.values();
    return Math.max(1,Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY));
  };
  const scale=f=>{zoom=T.MathUtils.clamp(zoom*f,.68,3.4);render();};
  listen("wheel",e=>{e.preventDefault();scale(Math.exp(-e.deltaY*.0014));});
  listen("pointerdown",e=>{
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,e);
    start=e;
    drag=pointers.size>1;
    canvas.style.cursor="grabbing";
  });
  listen("pointermove",e=>{
    const prev=pointers.get(e.pointerId);
    if(!prev) return;
    const before=pointers.size===2?distance():0;
    pointers.set(e.pointerId,e);
    if(before){scale(distance()/before);return;}
    if(!drag && Math.hypot(e.clientX-start.clientX,e.clientY-start.clientY)<5) return;
    drag=true;
    angle-=(e.clientX-prev.clientX)*.009;
    pitch=T.MathUtils.clamp(pitch+(e.clientY-prev.clientY)*.007,.07,1.43);
    render();
  });
  function finish(e){
    if(!pointers.delete(e.pointerId)||pointers.size) return;
    canvas.style.cursor="grab";
    if(drag||e.type!=="pointerup") return;
    const b=canvas.getBoundingClientRect();
    ray.setFromCamera({x:2*(e.clientX-b.left)/b.width-1,y:1-2*(e.clientY-b.top)/b.height},camera);
    const entries=[...models.values()];
    const hit=ray.intersectObjects(entries.map(m=>m.pin).filter(Boolean),false)[0] ||
      ray.intersectObjects(entries.map(m=>m.root),true).find(i=>i.object.material?.depthWrite && !i.object.isSprite);
    let obj=hit?.object;
    while(obj && obj.userData.pick===undefined) obj=obj.parent;
    if(obj) onPick?.(obj.userData.pick);
  }
  for(const name of ["pointerup","pointercancel","lostpointercapture"]) listen(name,finish);
  const resize=new ResizeObserver(()=>{
    renderer.setSize(canvas.clientWidth,canvas.clientHeight,false);
    render();
  });
  resize.observe(canvas);
  update(devices);
  return {update,dispose(){
    disposed=true;
    resize.disconnect();
    events.abort();
    cancelAnimationFrame(frame);
    free(scene);
    models.clear();
    key.shadow.dispose();
    renderer.dispose();
    canvas.remove();
  }};
}
