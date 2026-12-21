import * as THREE from "./vendor/three.module.js";
import { addGroundShadow, furnish, furnishNativeDevices } from "./space-details.js";
import { roomOffsets, spaceDevices } from "./space-layout.js";

// Ground plan axes are metres. The central hall has an opening to each room.
const roomPlans = {
  "01": { center: [-4, 3.2], size: [8, 4.6], floor: 0xb79573, label: [-4.75, 1.45, 4.8], gateway: [-1.95, 1.5], door: -1.15, stop: 2.8 },
  "02": { center: [-4, -3.2], size: [8, 4.6], floor: 0xc4a684, label: [-4.65, 1.45, -2.15], gateway: [-2.1, -1.75], door: -1.15, stop: -2.9 },
  "03": { center: [4, -3.2], size: [8, 4.6], floor: 0xa7876c, label: [4.9, 1.45, -3.4], gateway: [6.4, -1.75], door: 1.35, stop: -2.8 },
  "04": { center: [1.65, 3.2], size: [3.3, 4.6], floor: 0xb6bec8, label: [.65, 1.15, 4.4], gateway: [.6, 2.6], door: 2.1, stop: 3.75 },
  "05": { center: [5.65, 3.2], size: [4.7, 4.6], floor: 0xc1cec9, label: [5.8, 1.45, 4.2], door: 4.25, stop: 2.62 },
};

export function makeScene(canvas, overlay, onArrival) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
  renderer.outputEncoding = THREE.sRGBEncoding;
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-8, 8, 5, -5, .1, 70);
  const house = new THREE.Group();
  scene.add(house, new THREE.HemisphereLight(0xf5fbff, 0xb09b81, .67));
  const sun = new THREE.DirectionalLight(0xfff6e8, .70);
  sun.position.set(-6, 12, 5);
  scene.add(sun);
  const materials = new Map();
  let furniture = house;
  function box(x, y, z, w, h, d, color, parent = furniture) {
    if (!materials.has(color)) materials.set(color, new THREE.MeshStandardMaterial({ color, roughness: .86 }));
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), materials.get(color));
    mesh.position.set(x, y, z);
    mesh.userData.quanyu_space_id = parent.userData.quanyu_space_id ?? null;
    mesh.name = parent.userData.quanyu_space_id ? `${parent.userData.quanyu_space_id}:mesh` : "threejs-house-mesh";
    parent.add(mesh);
    return mesh;
  }
  function round(x, y, z, top, bottom, height, color) {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, height, 24), new THREE.MeshStandardMaterial({ color, roughness: .7 }));
    mesh.position.set(x, y, z);
    mesh.userData.quanyu_space_id = furniture.userData.quanyu_space_id ?? null;
    mesh.name = furniture.userData.quanyu_space_id ? `${furniture.userData.quanyu_space_id}:round-mesh` : "threejs-house-round-mesh";
    furniture.add(mesh);
    return mesh;
  }
  const wood = 0xa8805e, oak = 0xccac83, wall = 0xdce4eb, blue = 0x668cab, ink = 0x263344, linen = 0xebdfcd;
  const groundShadow = addGroundShadow(house);
  box(0, -.42, 0, 16.58, .41, 11.58, 0x455971);
  box(0, -.245, 0, 16.46, .15, 11.46, 0x8296a9);
  box(0, -.08, 0, 16, .16, 1.8, 0xd4c5ae);
  for (let x = -7; x < 8; x++) box(x, .006, 0, .016, .012, 1.78, 0xb6a991);
  for (const { center: [x, z], size: [w, d], floor } of Object.values(roomPlans)) {
    box(x, -.08, z, w, .16, d, floor);
    for (let seam = -d / 2 + .46; seam < d / 2; seam += .46) {
      box(x, .006, z + seam, w, .012, .015, w === 8 ? 0x9d7f65 : 0x9ba9ae);
    }
  }
  const wallRun = (left, right, z, height) => box((left + right) / 2, height / 2, z, right - left, height, .16, wall);
  wallRun(-8.1, 8.1, -5.54, 1.38);
  box(-8.04, .56, 0, .18, 1.12, 11, wall);
  box(8.04, .4, 0, .18, .8, 11, wall);
  wallRun(-8.1, 1.6, 5.54, .24);
  wallRun(3.06, 8.1, 5.54, .24);
  for (const [x, z, height] of [[0, -3.2, .91], [0, 3.2, .46], [3.3, 3.2, .53]]) {
    box(x, height / 2, z, .16, height, 4.6, wall);
  }
  for (const [left, right, z] of [[-8,-1.84,-.9],[-.46,.66,-.9],[2.04,8,-.9],[-8,-1.84,.9],[-.46,1.41,.9],[2.79,3.56,.9],[4.94,8,.9]]) {
    wallRun(left, right, z, .56);
  }
  for (const { center: [, z], door } of Object.values(roomPlans)) {
    box(door, .012, Math.sign(z) * .9, 1.38, .022, .21, 0xa48b71);
  }
  for (const x of [-4.95, 3.55]) {
    box(x, 1.06, -5.42, 2.8, .96, .09, 0x536d87);
    box(x, 1.07, -5.35, 2.62, .8, .06, 0x90bdd1);
    box(x, 1.07, -5.30, .045, .82, .045, wall);
  }
  const spaceIds = { "01": "room:living", "02": "room:study", "03": "room:bedroom", "04": "room:entrance" };
  const interior = Object.fromEntries(Object.entries(roomOffsets).map(([id, [x, z]]) => {
    const group = new THREE.Group();
    group.position.set(x, 0, z);
    group.name = spaceIds[id];
    group.userData.quanyu_space_id = spaceIds[id];
    house.add(group);
    return [id, group];
  }));
  furniture = interior["01"];
  // Living room: sofa, rug, TV, air conditioner and ceiling-light marker.
  box(-3.35, .032, 2.08, 3.4, .05, 2.7, 0xb7c9d6);
  box(-3.72, .32, 3.27, 3.02, .51, 1.12, blue).name = "sofa-base";
  box(-3.72, .73, 3.72, 3.08, .64, .27, blue).name = "sofa-back";
  for (const x of [-5.11, -2.34]) box(x, .6, 3.28, .29, .41, 1.02, blue);
  for (const x of [-4.55, -3.73, -2.91]) box(x, .59, 3.15, .77, .16, .79, 0x8cacc3);
  box(-3.7, .22, 2.01, 1.38, .4, .7, oak).name = "coffee-table";
  box(-3.92, .44, 2.01, .32, .065, .22, 0x556f8b);
  box(-3.8, .22, .42, 2.72, .36, .49, wood);
  box(-3.8, .78, .47, 1.96, .81, .12, ink);
  box(-1.74, 1.14, .29, 1.1, .34, .27, 0xf3f8fc);
  const acVent = box(-1.74, 1.035, .44, .88, .041, .035, 0x738392);
  const bulb = round(-2.66, 1.29, 1.95, .2, .3, .17, 0xf4f9fc);
  bulb.material = new THREE.MeshStandardMaterial({ color: 0xf4f9fc, emissive: 0xffb23c, emissiveIntensity: 0 });
  const lamp = new THREE.PointLight(0xffba62, 0, 7);
  lamp.position.set(-2.66, 1.47, 1.95);
  furniture.add(lamp);

  // Study and bedroom furniture make each zone recognizable without labels.
  furniture = interior["02"];
  box(-3.55, .47, -3.18, 3.5, .9, .82, oak);
  box(-3.65, 1.18, -3.39, 1.31, .56, .11, ink);
  box(-3.65, .96, -2.99, .85, .048, .25, 0x707c88);
  round(-3.65, .26, -2.08, .35, .22, .48, 0x4f657a);
  box(-5.39, .63, -1.5, .66, 1.2, 2.22, wood);
  for (const z of [-2.2, -1.55, -.9]) box(-5.36, 1.25, z, .44, .21, .47, blue);
  furniture = interior["03"];
  box(3.77, .05, -2.1, 3.72, .08, 2.86, 0x9baab9);
  box(3.9, .28, -2.6, 2.29, .49, 2.4, wood);
  box(3.9, .56, -2.66, 2.19, .22, 2.3, linen);
  box(3.9, .69, -2.26, 2.23, .11, 1.31, 0x8299b1);
  box(3.9, .54, -3.83, 2.38, 1.03, .18, wood);
  for (const x of [3.32, 4.46]) box(x, .72, -3.45, .79, .14, .48, 0xf7efe0);
  box(2.25, .28, -3.35, .62, .55, .56, oak);
  const curtains = [2.23, 4.87].map((x) => {
    const curtain = new THREE.Group();
    curtain.position.set(x, .89, -3.7);
    furniture.add(curtain);
    box(0, 0, 0, .63, 1.48, .07, blue, curtain);
    for (let fold = 0; fold < 7; fold++) {
      box(-.273 + fold * .091, 0, .037, .043, 1.48, .04, fold % 2 ? 0x6385a0 : 0x80a1b9, curtain);
    }
    return curtain;
  });
  box(3.53, 1.66, -3.73, 3.42, .045, .072, 0x997857);

  // Entry door and wall-mounted CYD nodes.
  furniture = interior["04"];
  box(4.46, .029, 2.47, 1.72, .045, 1.19, 0x7e8c98);
  box(2.25, .36, .59, 1.49, .71, .69, oak);
  box(4.78, .89, 3.99, .16, 1.73, .18, wood);
  box(3.36, .89, 3.99, .16, 1.73, .18, wood);
  const door = new THREE.Group();
  door.position.set(3.44, 0, 3.98);
  furniture.add(door);
  box(.67, .85, 0, 1.33, 1.67, .13, wood, door);
  box(1.16, .92, -.09, .14, .095, .08, 0xf1c985, door);
  const irDiode = furnish({ box, round, enterRoom: (id) => (furniture = interior[id]), palette: { ink, wall, wood, oak, blue } });
  furniture = house;
  const syncNativeDevices = furnishNativeDevices({ house, box, round, palette: { ink, wall, wood, oak } });
  const gatewayScreens = {};
  const roomHighlights = {};
  const gateways = Object.entries(roomPlans).filter(([, plan]) => plan.gateway);
  for (const [id, { gateway: [x, z] }] of gateways) {
    box(x, .39, z, .44, .76, .37, 0x8b9aaa);
    box(x, .83, z, .54, .15, .41, ink);
    const screen = box(x, .912, z, .39, .022, .27, 0x68bad9);
    screen.material = new THREE.MeshBasicMaterial({ color: 0x5ac6df });
    gatewayScreens[id] = screen.material;
    for (const delta of [-.11, 0, .11]) box(x + delta, .925, z, .08, .006, .012, 0xd4f4f9);
    const highlight = new THREE.Mesh(new THREE.RingGeometry(.38, .42, 40), new THREE.MeshBasicMaterial({color: 0x039cbe, transparent: true, opacity: .78}));
    highlight.rotation.x = -Math.PI / 2;
    highlight.position.set(x, .018, z);
    house.add(highlight);
    roomHighlights[id] = highlight;
  }
  const hub = [-.25, .57, .66];
  box(hub[0], .27, hub[2], .46, .54, .32, 0x8b9aaa);
  box(...hub, .60, .19, .47, 0x21465b);
  box(hub[0], .671, hub[2], .51, .016, .38, 0x117c9f);
  for (const offset of [-.12, 0, .12]) box(hub[0] + offset, .58, .87, .063, .024, .016, 0x91dfeb);
  const packetMaterial = new THREE.MeshBasicMaterial({ color: 0xf59a35 });
  const packet = new THREE.Mesh(new THREE.SphereGeometry(.092, 12, 8), packetMaterial);
  packet.visible = false;
  house.add(packet);
  const links = {};
  for (const [id, { gateway: [x, z] }] of gateways) {
    const start = new THREE.Vector3(...hub);
    const end = new THREE.Vector3(x, .935, z);
    const arc = new THREE.QuadraticBezierCurve3(start, new THREE.Vector3((start.x + end.x) / 2, 2.05, (start.z + end.z) / 2), end);
    const geometry = new THREE.BufferGeometry().setFromPoints(arc.getPoints(28));
    const line = new THREE.Line(geometry, new THREE.LineDashedMaterial({ color: 0x079fc7, dashSize: .13, gapSize: .1, transparent: true, opacity: .52 }));
    line.computeLineDistances();
    house.add(line);
    links[id] = { line, arc };
  }
  const avatar = new THREE.Group();
  house.add(avatar);
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(.24, .51, 8, 20), new THREE.MeshStandardMaterial({ color: 0x087daf, roughness: .43 }));
  body.position.y = .505;
  avatar.add(body);
  box(0, .67, .219, .29, .125, .083, 0xd9f2ff, avatar);
  for (const x of [-.059, .059]) box(x, .675, .266, .035, .042, .012, ink, avatar);
  const baseRing = new THREE.Mesh(new THREE.RingGeometry(.30, .357, 32), new THREE.MeshBasicMaterial({ color: 0x1baad7, side: THREE.DoubleSide }));
  baseRing.rotation.x = -Math.PI / 2;
  baseRing.position.y = .022;
  avatar.add(baseRing);
  let avatarDestination = "04";
  avatar.position.set(roomPlans["04"].door, 0, roomPlans["04"].stop);
  avatar.rotation.y = -.33;
  const walk = [];
  let lastDraw = 0;
  const markers = Object.entries(roomPlans).map(([id, { label }]) => ({ button: overlay.querySelector(`[data-room="${id}"]`), point: new THREE.Vector3(...label) }));
  const hotspots = spaceDevices.map(({ id, anchor }) => ({ button: overlay.querySelector(`[data-device-point="${id}"]`), point: new THREE.Vector3(...anchor) }));
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  canvas.__qzSpaceDraft = { scene, house, renderer, roomPlans };
  let yaw = -.33;
  let mode = "perspective";
  let focusRoom = "01";
  let width = 1;
  let height = 1;
  let frame = 0;
  let doorTarget = 0;
  let curtainTarget = 1;
  let curtainPosition = 1;
  let activeLink;
  let activeDevice;
  let inboundLink;
  let inboundStart = -Infinity;
  let packetStart = 0;
  let previousIr;
  let irUntil = -Infinity;
  const projected = new THREE.Vector3();
  const focus = new THREE.Vector3();
  const target = new THREE.Vector3();
  const occupiedPins = [];
  const placeOverlay = (button, point, offsetX = 0, offsetY = 0) => {
    projected.copy(point).project(camera);
    const x = (projected.x * .5 + .5) * width + offsetX;
    const y = (-projected.y * .5 + .5) * height + offsetY;
    const safeY = Math.min(height - 43, Math.max(62, y));
    if (button.dataset.devicePoint) {
      const safeX = Math.min(width - 19, Math.max(19, x));
      const candidates = [0, -31, 31, -62, 62].map((offset) => safeY + offset);
      const pinY = candidates.find((candidate) => candidate >= 58 && candidate <= height - 40 &&
        occupiedPins.every(([otherX, otherY]) => Math.abs(safeX - otherX) >= 34 || Math.abs(candidate - otherY) >= 30)) ?? safeY;
      occupiedPins.push([safeX, pinY]);
      button.style.left = `${safeX}px`;
      button.style.top = `${pinY}px`;
    } else {
      button.style.left = `${Math.min(width - 33, Math.max(33, x))}px`;
      button.style.top = `${safeY}px`;
    }
  };
  const draw = (time) => {
    frame = 0;
    const dt = Math.min(.05, Math.max(0, (time - lastDraw) / 1000));
    lastDraw = time;
    if (walk.length) {
      const [x, z] = walk[0];
      const dx = x - avatar.position.x;
      const dz = z - avatar.position.z;
      const distance = Math.hypot(dx, dz);
      const stride = dt * 5.2;
      if (distance > .002) avatar.rotation.y = Math.atan2(dx, dz);
      if (distance <= stride) {
        avatar.position.set(x, 0, z);
        walk.shift();
        if (!walk.length) onArrival(avatarDestination);
      } else {
        avatar.position.x += dx / distance * stride;
        avatar.position.z += dz / distance * stride;
      }
    }
    const aspect = width / height;
    const close = mode === "room";
    const top = mode === "top";
    const { center: roomPoint, size: [roomWidth] } = roomPlans[focusRoom];
    const zoom = close ? Math.max(3.05, (roomWidth / 2 + .72) / aspect) : Math.max(6.5, 9.9 / aspect);
    target.set(close ? roomPoint[0] : 0, close ? .51 : .22, close ? roomPoint[1] : 0);
    const approach = reducedMotion ? 1 : .24;
    if (focus.distanceTo(target) < .009) focus.copy(target);
    else focus.lerp(target, approach);
    camera.left = -zoom * aspect;
    camera.right = zoom * aspect;
    camera.top = zoom;
    camera.bottom = -zoom;
    camera.position.set(focus.x + 16 * Math.sin(yaw), top ? 22 : 14, focus.z + (top ? 3 : 16) * Math.cos(yaw));
    camera.lookAt(focus);
    camera.updateProjectionMatrix();

    if (Math.abs(door.rotation.y - doorTarget) < .009) door.rotation.y = doorTarget;
    else door.rotation.y += (doorTarget - door.rotation.y) * approach;
    if (Math.abs(curtainPosition - curtainTarget) < .005) curtainPosition = curtainTarget;
    else curtainPosition += (curtainTarget - curtainPosition) * approach;
    const panelWidth = .39 + (1 - curtainPosition) * 1.48;
    curtains.forEach((panel, index) => {
      panel.scale.x = panelWidth / .65;
      panel.position.x = index ? 5.17 - panelWidth / 2 : 1.89 + panelWidth / 2;
    });
    const inbound = inboundLink && time - inboundStart < 365;
    const current = inbound ? inboundLink : activeLink;
    packet.visible = Boolean(current) && !reducedMotion && !close;
    if (packet.visible) {
      packetMaterial.color.set(inbound ? 0x45d7ee : 0xff9b35);
      const progress = inbound ? 1 - Math.min(1, Math.max(0, (time - inboundStart) / 365)) : Math.max(0, (time - packetStart) / 440) % 1;
      links[current].arc.getPoint(progress, packet.position);
    }
    const irSending = time < irUntil;
    irDiode.material.emissiveIntensity = irSending ? 2.4 : 0;
    renderer.render(scene, camera);
    occupiedPins.length = 0;
    for (const { button, point } of [...markers, ...hotspots]) {
      if (button.hidden) continue;
      const deviceId = button.dataset.devicePoint;
      if (deviceId === "button.qyzl_ir_power") placeOverlay(button, point, -18, -21);
      else if (deviceId === "light.qyzl_living_room_main") placeOverlay(button, point, 16, 9);
      else placeOverlay(button, point);
    }
    if (focus.distanceToSquared(target) || door.rotation.y !== doorTarget || curtainPosition !== curtainTarget || packet.visible || irSending || walk.length) invalidate();
  };
  const invalidate = () => { if (!frame) frame = requestAnimationFrame(draw); };
  const resize = new ResizeObserver(([{ contentRect }]) => {
    width = Math.max(1, contentRect.width);
    height = Math.max(1, contentRect.height);
    renderer.setSize(width, height, false);
    invalidate();
  });
  resize.observe(canvas);
  let drag;
  const start = (event) => {
    if (event.button !== 0) return;
    drag = { x: event.clientX, yaw };
    canvas.setPointerCapture(event.pointerId);
  };
  const move = (event) => {
    if (!drag) return;
    yaw = drag.yaw - (event.clientX - drag.x) * .006;
    invalidate();
  };
  const end = () => { drag = undefined; };
  canvas.addEventListener("pointerdown", start);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("lostpointercapture", end);
  return {
    view(nextMode, room = "01") {
      if (nextMode !== mode) yaw = nextMode === "top" ? 0 : -.33;
      mode = nextMode;
      focusRoom = room;
      invalidate();
    },
    moveUser(room) {
      if (room === avatarDestination) return;
      avatarDestination = room;
      const { door, stop } = roomPlans[room];
      walk.length = 0;
      if (reducedMotion) {
        avatar.position.set(door, 0, stop);
        onArrival(room);
      }
      else walk.push([avatar.position.x, 0], [door, 0], [door, stop]);
      invalidate();
    },
    update({ level, cooling, open, curtain, online, used, active, failed, room, irSent, inbound, device, states }) {
      syncNativeDevices(states);
      lamp.intensity = level * 1.55;
      bulb.material.emissiveIntensity = level * 1.65;
      acVent.material = materials.get(cooling ? 0x68bad9 : 0x738392);
      doorTarget = open ? -1.21 : 0;
      curtainTarget = curtain;
      if (active !== activeLink || activeDevice !== device) packetStart = performance.now();
      activeLink = active;
      activeDevice = device;
      if (inbound && !inboundLink) inboundStart = performance.now();
      inboundLink = inbound;
      if (previousIr !== undefined && previousIr !== irSent) irUntil = performance.now() + 460;
      previousIr = irSent;
      for (const [id, { line }] of Object.entries(links)) {
        const connected = online(id);
        const color = !connected ? 0xd34340 : active === id ? 0xf08b28 : used.has(id) ? 0x009687 : 0x39a6c5;
        line.material.color.set(color);
        line.material.opacity = used.has(id) || failed === id ? .95 : .28;
        line.visible = mode !== "room" || active === id;
        gatewayScreens[id].color.set(connected ? (active === id ? 0xffae49 : 0x54c7dd) : 0xe45f55);
        roomHighlights[id].visible = room === id;
        roomHighlights[id].material.color.set(color);
      }
      invalidate();
    },
    dispose() {
      resize.disconnect();
      cancelAnimationFrame(frame);
      canvas.removeEventListener("pointerdown", start);
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("lostpointercapture", end);
      const disposed = new Set();
      house.traverse((object) => {
        object.geometry?.dispose();
        if (object.material && !disposed.has(object.material)) {
          object.material.dispose();
          disposed.add(object.material);
        }
      });
      materials.forEach((material) => { if (!disposed.has(material)) material.dispose(); });
      groundShadow.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
    },
  };
}
