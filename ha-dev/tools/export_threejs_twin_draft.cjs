const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const base = "http://127.0.0.1:4180";
(async () => {
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH});
 try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  await page.goto(base+"/#/lovelace/spaces",{waitUntil:"domcontentloaded"});
  await page.waitForFunction(()=>{const walk=r=>{if(!r)return;for(const e of r.querySelectorAll?.("*")||[]){if(e.localName==="qyzl-space-card"&&e.shadowRoot?.querySelector("canvas")?.__qzSpaceDraft)return e;const x=walk(e.shadowRoot);if(x)return x}};return !!walk(document)},null,{timeout:20000});
  const draft=await page.evaluate(async()=>{
   const walk=r=>{if(!r)return;for(const e of r.querySelectorAll?.("*")||[]){if(e.localName==="qyzl-space-card"&&e.shadowRoot?.querySelector("canvas")?.__qzSpaceDraft)return e;const x=walk(e.shadowRoot);if(x)return x}};
   const card=walk(document),canvas=card.shadowRoot.querySelector("canvas"),d=canvas.__qzSpaceDraft,meshes=[];
   d.house.updateMatrixWorld(true);
   d.house.traverse(n=>{if(!n.isMesh)return;let owner=n;while(owner&&!owner.userData.quanyu_space_id)owner=owner.parent;if(owner?.userData.quanyu_space_id!=="room:living")return;const p=n.geometry.attributes.position,idx=n.geometry.index,e=n.matrixWorld.elements,v=[];for(let i=0;i<p.count;i++){const x=p.getX(i),y=p.getY(i),z=p.getZ(i);v.push(e[0]*x+e[4]*y+e[8]*z+e[12],e[1]*x+e[5]*y+e[9]*z+e[13],e[2]*x+e[6]*y+e[10]*z+e[14])}const t=[];for(let i=0;i+2<(idx?idx.count:p.count);i+=3)t.push(idx?idx.getX(i):i,idx?idx.getX(i+1):i+1,idx?idx.getX(i+2):i+2);const m=Array.isArray(n.material)?n.material[0]:n.material,c=m?.color?.getHex?.()??0xffffff;meshes.push({name:n.name,space_id:"room:living",color:"#"+c.toString(16).padStart(6,"0"),vertices:v,triangles:t})});
   const fixture=await fetch("/quanyu/spatial-model.fixture.json").then(r=>r.json());return {schema_version:"quanyu.threejs-draft/v1",source:"live Three.js HA demo living-room scene; stable anchors from current fixture",coordinate_system:{handedness:"right",up_axis:"Y",length_unit:"m",transform_space:"world-baked Three.js vertices"},spaces:fixture.spaces.map(({id,key,type,name,parent_id,transform,size})=>({id,key,type,name,parent_id,transform,size})),objects:fixture.objects.map(({id,name,space_id,transform,size,ha})=>({id,name,space_id,transform,size,entity_ids:ha.entity_ids})),meshes};
  });
  const out=path.resolve("custom_components/quanyu_zhilian/data/threejs-twin-draft-v1.json");fs.writeFileSync(out,JSON.stringify(draft)+"\n");console.log(JSON.stringify({out,rooms:draft.spaces.filter(s=>s.type==="room").length,objects:draft.objects.length,meshes:draft.meshes.length,bytes:fs.statSync(out).size}));
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
