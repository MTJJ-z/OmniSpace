import * as THREE from "./three.module.js";
import { makeTwinScene } from "./twin-scene.js";

function addLamp(group, size) {
  const [w, h, d] = size;
  const metal = new THREE.MeshStandardMaterial({ color: 0x364954, metalness: .35 });
  const fabric = new THREE.MeshStandardMaterial({ color: 0xf4dfb4, side: THREE.DoubleSide });
  function part(top, bottom, height, y, material) {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, height, 32), material);
    mesh.position.y = y;
    mesh.castShadow = true;
    body.add(mesh);
  }
  // Dimensions are measured from the support surface, with the origin at the foot.
  const body = new THREE.Group();
  group.add(body);
  body.scale.set(w, h, d);
  part(.31, .35, .09, .045, metal);
  part(.045, .045, .62, .39, metal);
  part(.32, .5, .42, .79, fabric);
  return fabric;
}

function highlight(group, [w, h, d]) {
  const box = new THREE.BoxGeometry(w + .035, h + .025, d + .035);
  const edges = new THREE.EdgesGeometry(box);
  box.dispose();
  const outline = new THREE.LineSegments(edges, new THREE.LineBasicMaterial({
    color: 0x00dae3, depthTest: false, transparent: true, opacity: .95, toneMapped: false,
  }));
  outline.position.y = h / 2;
  outline.renderOrder = 10;
  outline.raycast = () => {};
  group.add(outline);
}

export async function mountMercado(canvas, response, roomId, selectedId, onSelect, hass) {
  const { model } = response;
  const room = model.spaces.find(space => space.id === roomId && space.type === "room");
  if (!room) throw new Error("找不到住宅房间");
  const items = new Map(model.items.map(item => [item.id, item]));
  const placements = new Map();
  for (const source of model.metadata.plan_geometry.furniture_reference) {
    const item = items.get(source.id);
    if (!item) throw new Error("缺少可编辑家具 " + source.id);
    placements.set(item.id, {
      space_id: item.space_id, size: item.size,
      transform: { position: item.position, rotation: [0, item.yaw ?? 0, 0] },
      assetScale: new THREE.Vector3(...item.size).divide(new THREE.Vector3(...source.size_m)),
    });
  }

  const twin = makeTwinScene(THREE, canvas, { children: [] }, model, message=>{
    if(canvas.__qzDebug.assetState.status==="error"){
      const status=canvas.closest(".house")?.querySelector("[role=status]");
      if(status)status.textContent=message;
    }
  }, placements);
  const { groups, devices, camera, scene, renderer } = canvas.__qzDebug;
  const lamps = [];
  for (const node of Object.values(response.ha_snapshot.house.nodes)) {
    if (node.type !== "ha_device" || !node.position || !groups.has(node.frame)) continue;
    const group = new THREE.Group();
    group.name = node.id;
    group.position.fromArray(node.position);
    group.rotation.y = node.yaw ?? 0;
    group.userData = { quanyu_object_id: node.id, quanyu_space_id: node.frame, quanyu_geometry_kind: "ha_device" };
    groups.get(node.frame).add(group);
    const size = node.size ?? [.26, .44, .26];
    const entityIds = (node.ha?.entity_ids ?? []).filter(id => id.startsWith("light."));
    if(entityIds.length){
      lamps.push({group,shade:addLamp(group,size),entityIds});
    }else{
      const marker=new THREE.Mesh(new THREE.BoxGeometry(...size),new THREE.MeshStandardMaterial({color:0x69cfbc}));
      marker.position.y=size[1]/2;
      group.add(marker);
    }
    devices.set(node.id, { object: { ...node, size, space_id: node.frame }, group, entityIds });
  }
  twin.view("room", room.key);
  const selected = devices.get(selectedId);
  if (selected) highlight(selected.group, selected.object.size);
  scene.updateMatrixWorld(true);

  function update(next) {
    for (const { group, shade, entityIds } of lamps) {
      const values = entityIds.map(id => next?.states?.[id]?.state);
      const state = values.includes("on") ? "on" : values.includes("off") ? "off" : "unknown";
      if (state === group.userData.state) continue;
      group.userData.state = state;
      shade.color.setHex(state === "unknown" ? 0xa69fa4 : state === "on" ? 0xffe3a0 : 0x80969b);
      shade.emissive.setHex(state === "on" ? 0xffaf42 : 0x000000);
      twin.invalidate();
    }
  }
  update(hass);

  const ray = new THREE.Raycaster();
  const targets = [...devices.values()].map(entry => entry.group).filter(group => group.visible);
  let press;
  function down(event) {
    press = event.isPrimary && event.button === 0 ? event : undefined;
  }
  function up(event) {
    if (event.pointerId !== press?.pointerId) return;
    const distance = Math.hypot(event.clientX - press.clientX, event.clientY - press.clientY);
    press = undefined;
    if (distance > 5) return;
    const rect = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(
      2 * (event.clientX - rect.left) / rect.width - 1,
      1 - 2 * (event.clientY - rect.top) / rect.height,
    ), camera);
    for (const hit of ray.intersectObjects(targets, true)) {
      if (renderer.clippingPlanes.some(plane => plane.distanceToPoint(hit.point) < 0)) continue;
      let node = hit.object;
      while (node && !targets.includes(node)) node = node.parent;
      if (node) return onSelect(node.name);
    }
  }
  canvas.addEventListener("pointerdown", down);
  canvas.addEventListener("pointerup", up);
  return {
    update,
    dispose() {
      canvas.removeEventListener("pointerdown", down);
      canvas.removeEventListener("pointerup", up);
      twin.dispose();
    },
  };
}
