import { buildResidentialStructure } from "./residential-structure.js";

export function makeTwinScene(THREE, canvas, overlay, model, onAssetStatus = () => {}, placementsById) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.outputEncoding = THREE.sRGBEncoding;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf4f0e8);
  const ambient = new THREE.HemisphereLight(0xe4f6ff, 0x8e7060, .82);
  scene.add(ambient);
  const light = new THREE.DirectionalLight(0xfff1d4, 1.1);
  light.position.set(-5, 15, 8);
  scene.add(light);
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .05, 1000);
  const groups = new Map();
  const rooms = new Map();
  const devices = new Map();
  const wallNodes = [];
  const doorNodes = [];
  const windowNodes = [];
  const furnitureNodes = [];
  const planFeatureNodes = [];
  const proxyRoot = new THREE.Group();
  proxyRoot.name = "residential-approval-geometry";
  scene.add(proxyRoot);
  const markers = new Map([...overlay.children].map((node) => [node.dataset.objectId, node]));
  const resources = new Map((model.resources ?? []).map((resource) => [resource.id, resource]));
  const colors = [0x5b7c83, 0x547b88, 0x6a7890, 0x6f7e90, 0x5f887e];
  const planGeometry = model.metadata?.plan_geometry ?? {};
  const structure = planGeometry.revision && planGeometry.room_polygons
    ? buildResidentialStructure(THREE, proxyRoot, planGeometry) : null;
  const furnitureAssets = new Map((structure ? planGeometry.furniture_reference ?? [] : []).map((entry) => [entry.id, entry.asset_node]));
  // The demo exports one furnished floor. The residential plan binds furniture individually.
  const demoFloor = !structure && model.model_id === "quanyu.demo.home.v1"
    ? resources.get(model.spaces.find((space) => space.type === "floor")?.resource_id) : null;
  const assetState = { status: structure || demoFloor ? "loading" : "legacy", urls: [], count: 0 };
  let gltfRoot;
  let disposed = false;
  if (structure) {
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = .92;
    ambient.color.setHex(0xf6f3ed);
    ambient.groundColor.setHex(0x8e8170);
    ambient.intensity = .55;
    light.color.setHex(0xfff4e6);
    light.intensity = 1;
    surfaceFinishes();
    if (planGeometry.revision === "mercado-type-a-p1-r4") {
      // Confine the shadow frustum to the apartment. No helper meshes or hit targets.
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      light.castShadow = true;
      light.position.set(-4, 17, -6);
      light.shadow.mapSize.set(2048,2048);
      Object.assign(light.shadow.camera, { left:-8, right:8, top:8, bottom:-8, near:6, far:30 });
      light.shadow.camera.updateProjectionMatrix();
      light.shadow.normalBias = .012;
      light.shadow.bias = -.00012;
      ambient.intensity = .75;
      light.intensity = .93;
      proxyRoot.traverse((node) => {
        if (!node.isMesh || node.material.transparent) return;
        node.receiveShadow = true;
        node.castShadow = node.userData.quanyu_wall_kind != null || node.name.startsWith("balcony:post");
      });
    }
    wallNodes.push(...structure.walls);
    doorNodes.push(...structure.openings);
    windowNodes.push(...structure.windows);
    planFeatureNodes.push(...structure.openings, ...structure.windows, structure.balcony);
  }
  const roomSpaceIds = new Set((model.spaces ?? []).filter((space) => space.type === "room").map((space) => space.id));

  function surfaceFinishes() {
    const textures = new Map();
    function finishMap(kind) {
      if (textures.has(kind)) return textures.get(kind);
      const image = document.createElement("canvas");
      image.width = 512;
      image.height = 512;
      const ctx = image.getContext("2d");
      let seed = 34219;
      const random = () => { seed = (Math.imul(1664525, seed) + 1013904223) >>> 0; return seed / 4294967296; };
      const wooden = kind === "oak";
      const step = wooden ? 44 : 128;
      ctx.fillStyle = "#e0d8cb";
      ctx.fillRect(0,0,512,512);
      for (let y = -1; y < 512; y += step) {
        const shift = wooden ? -Math.floor(random()*230) : 0;
        for (let x = shift; x < 512; x += wooden ? 256 : 128) {
          const value = Math.floor(wooden ? 221 + random()*28 : 225 + random()*18);
          ctx.fillStyle = `rgb(${value},${value},${value})`;
          ctx.fillRect(x+.5,y+.5,wooden ? 255 : 127,step-1);
          if (!wooden) continue;
          for (let i=0; i<22; i++) {
            const start = x+8+random()*201, row = y+2+random()*(step-4);
            ctx.strokeStyle = `rgba(132,111,91,${.045+random()*.125})`;
            ctx.beginPath(); ctx.moveTo(start,row);
            ctx.quadraticCurveTo(start+13,row+random()*2,start+19+random()*27,row);
            ctx.stroke();
          }
        }
      }
      const texture = new THREE.CanvasTexture(image);
      texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
      texture.encoding = THREE.sRGBEncoding;
      texture.anisotropy = Math.min(8,renderer.capabilities.getMaxAnisotropy());
      textures.set(kind,texture);
      return texture;
    }
    for (const [id,{zone}] of structure.rooms) {
      const kind = /:(bath[12]|kitchen)$/.test(id) ? "tile" : "oak";
      for (const floor of zone.children) {
        const geometry = floor.geometry;
        const positions = geometry.attributes.position;
        const uv = geometry.attributes.uv;
        for (let i=0;i<positions.count;i++) uv.setXY(i,positions.getX(i)/(kind === "oak" ? 2.6 : 1.5),positions.getZ(i)/(kind === "oak" ? 1.75 : 1.5));
        uv.needsUpdate = true;
        floor.material.map = finishMap(kind);
      }
    }
  }

  function material(color, options = {}) {
    return new THREE.MeshStandardMaterial({ color, roughness: .78, metalness: .04, ...options });
  }
  function box(parent, width, height, depth, x, y, z, color, options = {}) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(width, height, depth), material(color, options));
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }
  function cylinder(parent, radius, height, x, y, z, color, radialSegments = 16) {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, height, radialSegments), material(color));
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }
  function setNodeMeta(node, data) { Object.assign(node.userData, data); return node; }

  function groupFor(node) {
    if (groups.has(node.id)) return groups.get(node.id);
    const group = new THREE.Group();
    group.name = node.id;
    group.position.fromArray(node.transform.position);
    group.rotation.set(...node.transform.rotation, "XYZ");
    setNodeMeta(group, { quanyu_space_id: node.id, quanyu_node_kind: node.type });
    groups.set(node.id, group);
    const parent = node.parent_id ? spaces.get(node.parent_id) : undefined;
    (parent ? groupFor(parent) : proxyRoot).add(group);
    return group;
  }
  const spaces = new Map((model.spaces ?? []).map((space) => [space.id, space]));
  for (const space of model.spaces ?? []) {
    const group = groupFor(space);
    const [width, , depth] = space.size;
    if (structure) {
      if (space.type === "room") rooms.set(space.key, { group, size: space.size });
      continue;
    }
    if (space.type === "floor") {
      const floor = box(group, width, .16, depth, 0, -.10, 0, 0x6e5b4b);
      floor.name = `${space.id}:floor-slab`;
      setNodeMeta(floor, { quanyu_space_id: space.id, quanyu_geometry_kind: "floor-slab" });
    } else if (space.type === "room") {
      const surface = box(group, width, .08, depth, 0, -.04, 0, colors[rooms.size % colors.length]);
      surface.name = `${space.id}:floor-surface`;
      setNodeMeta(surface, { quanyu_space_id: space.id, quanyu_geometry_kind: "room-floor" });
      rooms.set(space.key, { group, surface, size: space.size });
    }
  }

  const allOpenings = [...(planGeometry.openings ?? model.metadata?.openings ?? [])];
  const allWindows = [...(planGeometry.windows ?? model.metadata?.windows ?? [])];
  const featureById = new Map([...allOpenings, ...allWindows].map((item) => [item.id, item]));
  const wallHeight = Number(planGeometry.wall_height_m) || 2.7;
  const wallThickness = Number(planGeometry.wall_thickness_m) || .12;
  function projectT(point, start, end) {
    const dx = end[0] - start[0]; const dz = end[1] - start[1];
    const length2 = dx * dx + dz * dz || 1;
    return ((point[0] - start[0]) * dx + (point[1] - start[1]) * dz) / length2;
  }
  function wallPiece(parent, start, end, wall, index) {
    const dx = end[0] - start[0]; const dz = end[1] - start[1];
    const length = Math.hypot(dx, dz);
    if (length < .02) return;
    const mesh = box(parent, length, wallHeight, wallThickness, (start[0] + end[0]) / 2, wallHeight / 2, (start[1] + end[1]) / 2, wall.kind === "exterior" ? 0x2f3f4d : wall.kind === "balcony" ? 0x45545d : 0x7b8790);
    mesh.rotation.y = -Math.atan2(dz, dx);
    mesh.name = `wall:${wall.id}:${index}`;
    setNodeMeta(mesh, { quanyu_wall: true, quanyu_wall_id: wall.id, quanyu_wall_kind: wall.kind, quanyu_wall_start: [...start], quanyu_wall_end: [...end], quanyu_space_ids: wall.space_ids ?? [] });
    wallNodes.push(mesh);
  }
  function addWall(wall) {
    const parent = new THREE.Group(); parent.name = `wall-group:${wall.id}`; proxyRoot.add(parent);
    const cuts = [];
    for (const apertureId of wall.apertures ?? []) {
      const feature = featureById.get(apertureId);
      if (!feature?.endpoints?.length) continue;
      const a = projectT([feature.endpoints[0][0], feature.endpoints[0][2]], wall.start, wall.end);
      const b = projectT([feature.endpoints[1][0], feature.endpoints[1][2]], wall.start, wall.end);
      cuts.push([Math.max(0, Math.min(a, b)), Math.min(1, Math.max(a, b))]);
    }
    cuts.sort((a, b) => a[0] - b[0]);
    let cursor = 0;
    for (const [a, b] of cuts) {
      if (a > cursor + .0001) {
        const start = [wall.start[0] + (wall.end[0] - wall.start[0]) * cursor, wall.start[1] + (wall.end[1] - wall.start[1]) * cursor];
        const end = [wall.start[0] + (wall.end[0] - wall.start[0]) * a, wall.start[1] + (wall.end[1] - wall.start[1]) * a];
        wallPiece(parent, start, end, wall, wallNodes.length);
      }
      cursor = Math.max(cursor, b);
    }
    if (cursor < .9999) {
      const start = [wall.start[0] + (wall.end[0] - wall.start[0]) * cursor, wall.start[1] + (wall.end[1] - wall.start[1]) * cursor];
      wallPiece(parent, start, wall.end, wall, wallNodes.length);
    }
  }
  if (!structure) for (const wall of planGeometry.walls ?? []) addWall(wall);

  function addDoor(opening) {
    const node = new THREE.Group(); node.name = `opening:${opening.id}`;
    const from = roomSpaceIds.has(opening.from) ? opening.from : null;
    const to = roomSpaceIds.has(opening.to) ? opening.to : null;
    setNodeMeta(node, { quanyu_plan_feature: "opening", quanyu_feature_id: opening.id, quanyu_width_m: opening.width_m, quanyu_endpoints: opening.endpoints ?? [], quanyu_space_ids: [from, to].filter(Boolean) });
    const hinge = opening.hinge ?? opening.endpoints?.[0]; const end = opening.leaf_end ?? opening.endpoints?.[1];
    if (hinge && end) {
      const dx = end[0] - hinge[0]; const dz = end[2] - hinge[2];
      const length = Math.hypot(dx, dz) || opening.width_m || .8;
      const leaf = box(node, length, 2.1, .045, (hinge[0] + end[0]) / 2, 1.05, (hinge[2] + end[2]) / 2, 0x9c5b31);
      leaf.rotation.y = -Math.atan2(dz, dx); leaf.name = `door-leaf:${opening.id}`;
      setNodeMeta(leaf, { quanyu_plan_feature: "door-leaf", quanyu_feature_id: opening.id });
      cylinder(node, .05, 2.12, hinge[0], 1.06, hinge[2], 0x513724, 10).name = `door-hinge:${opening.id}`;
    }
    proxyRoot.add(node); planFeatureNodes.push(node); doorNodes.push(node);
  }
  function addWindow(windowItem) {
    const node = new THREE.Group(); node.name = `window:${windowItem.id ?? windowItem.room}`;
    setNodeMeta(node, { quanyu_plan_feature: "window", quanyu_feature_id: windowItem.id ?? windowItem.room, quanyu_width_m: windowItem.width_m, quanyu_endpoints: windowItem.endpoints ?? [], quanyu_space_ids: windowItem.room ? [windowItem.room] : [] });
    const alongX = windowItem.axis !== "z"; const width = Number(windowItem.width_m) || .8;
    const glass = box(node, alongX ? width : .045, 1.25, alongX ? .045 : width, windowItem.world_center[0], 1.45, windowItem.world_center[2], 0x80c9d7, { transparent: true, opacity: .58, metalness: .1 });
    glass.name = `window-glass:${windowItem.id ?? windowItem.room}`;
    const frameColor = 0xdee8ea;
    const frameA = box(node, alongX ? .045 : .07, 1.35, alongX ? .07 : .045, windowItem.world_center[0] - (alongX ? width / 2 : 0), 1.45, windowItem.world_center[2] - (alongX ? 0 : width / 2), frameColor);
    const frameB = box(node, alongX ? .045 : .07, 1.35, alongX ? .07 : .045, windowItem.world_center[0] + (alongX ? width / 2 : 0), 1.45, windowItem.world_center[2] + (alongX ? 0 : width / 2), frameColor);
    frameA.name = `window-frame-a:${windowItem.id ?? windowItem.room}`; frameB.name = `window-frame-b:${windowItem.id ?? windowItem.room}`;
    proxyRoot.add(node); planFeatureNodes.push(node); windowNodes.push(node);
  }
  if (!structure) {
    for (const opening of allOpenings) addDoor(opening);
    for (const windowItem of allWindows) addWindow(windowItem);
  }

  function addFurniturePart(parent, mesh, object, kind, meshes) {
    mesh.name = `${object.id}:${kind}`;
    setNodeMeta(mesh, { quanyu_object_id: object.id, quanyu_space_id: object.space_id, quanyu_furniture_part: kind });
    meshes.push(mesh); return mesh;
  }
  function buildFurniture(parent, object) {
    const meshes = []; const resource = resources.get(object.resource_id); const kind = resource?.uri?.split("/").slice(-2, -1)[0] ?? object.resource_id;
    const wood = 0x8d5b35; const fabric = 0xd6c7b6; const dark = 0x2f3235; const white = 0xe9e2d8;
    if (kind === "sofa") {
      addFurniturePart(parent, box(parent, 2.35, .34, .78, 0, .30, 0, fabric), object, "sofa-base", meshes);
      addFurniturePart(parent, box(parent, 2.25, .55, .18, 0, .73, -.30, fabric), object, "sofa-back", meshes);
      for (const x of [-.76, 0, .76]) addFurniturePart(parent, box(parent, .62, .16, .60, x, .55, .02, 0xeee3d3), object, "sofa-cushion", meshes);
      for (const x of [-1.18, 1.18]) addFurniturePart(parent, box(parent, .18, .55, .78, x, .48, 0, fabric), object, "sofa-arm", meshes);
    } else if (kind === "table") {
      addFurniturePart(parent, box(parent, 1.12, .10, .62, 0, .38, 0, wood), object, "tabletop", meshes);
      for (const x of [-.45, .45]) for (const z of [-.22, .22]) addFurniturePart(parent, cylinder(parent, .035, .34, x, .18, z, dark, 10), object, "table-leg", meshes);
    } else if (kind === "console") {
      addFurniturePart(parent, box(parent, 1.80, .38, .34, 0, .28, 0, wood), object, "console-cabinet", meshes);
      addFurniturePart(parent, box(parent, 1.35, .72, .05, 0, .82, -.08, dark), object, "tv-screen", meshes);
      addFurniturePart(parent, box(parent, .08, .16, .08, -.55, .48, 0, 0xc4b49b), object, "console-decor", meshes);
    } else if (kind === "kitchen") {
      addFurniturePart(parent, box(parent, 3.05, .76, .58, 0, .38, -.12, white), object, "kitchen-base", meshes);
      addFurniturePart(parent, box(parent, 3.18, .10, .66, 0, .82, -.12, 0xcfc6b7), object, "kitchen-counter", meshes);
      for (const x of [-1.05, -.35, .35, 1.05]) addFurniturePart(parent, box(parent, .55, .42, .03, x, .40, -.42, 0x785439), object, "cabinet-front", meshes);
      addFurniturePart(parent, box(parent, 1.35, .76, .64, 0, .38, .68, white), object, "island-base", meshes);
      addFurniturePart(parent, box(parent, 1.48, .10, .72, 0, .82, .68, 0xcfc6b7), object, "island-counter", meshes);
      addFurniturePart(parent, cylinder(parent, .18, .03, -.45, .89, -.12, 0x9bb7b8, 20), object, "sink", meshes);
      addFurniturePart(parent, box(parent, .48, .04, .36, .55, .89, -.12, dark), object, "cooktop", meshes);
    } else if (kind === "bed") {
      const [width, , depth] = object.size;
      addFurniturePart(parent, box(parent, width, .22, depth, 0, .12, 0, wood), object, "bed-frame", meshes);
      addFurniturePart(parent, box(parent, width * .94, .24, depth * .90, 0, .35, .02, 0xf1e8dc), object, "mattress", meshes);
      addFurniturePart(parent, box(parent, width * 1.02, .90, .12, 0, .62, -depth / 2 + .06, wood), object, "headboard", meshes);
      for (const x of [-width * .25, width * .25]) addFurniturePart(parent, box(parent, width * .28, .12, .30, x, .52, -depth / 2 + .25, 0xe7dbca), object, "pillow", meshes);
      addFurniturePart(parent, box(parent, width * .94, .08, depth * .42, 0, .51, depth * .18, 0xa8b38b), object, "blanket", meshes);
    } else if (kind === "wardrobe") {
      addFurniturePart(parent, box(parent, .42, 1.75, 1.78, 0, .90, 0, wood), object, "wardrobe-body", meshes);
      for (const z of [-.45, .45]) addFurniturePart(parent, box(parent, .02, 1.60, .82, -.22, .90, z, 0xb9824f), object, "wardrobe-door", meshes);
      for (const z of [-.45, .45]) { const handle = cylinder(parent, .025, .08, -.25, .95, z, dark, 10); handle.rotation.z = Math.PI / 2; addFurniturePart(parent, handle, object, "wardrobe-handle", meshes); }
    } else if (kind === "bath") {
      addFurniturePart(parent, box(parent, .82, .10, 1.08, 0, .05, .05, 0xd8d2c9), object, "bath-floor-tray", meshes);
      addFurniturePart(parent, cylinder(parent, .26, .22, -.22, .52, .20, white, 20), object, "toilet-bowl", meshes);
      addFurniturePart(parent, box(parent, .40, .42, .16, -.22, .70, -.02, white), object, "toilet-tank", meshes);
      addFurniturePart(parent, cylinder(parent, .25, .06, .25, .88, -.25, 0xc9d9d8, 20), object, "sink-basin", meshes);
      addFurniturePart(parent, cylinder(parent, .025, .22, .25, 1.02, -.25, dark, 10), object, "sink-faucet", meshes);
      addFurniturePart(parent, box(parent, .40, .92, .06, .20, .52, .42, 0x9ccdd1, { transparent: true, opacity: .58 }), object, "shower-glass", meshes);
    } else {
      addFurniturePart(parent, box(parent, ...object.size, 0, 0, 0, 0x42c7dc), object, "fallback", meshes);
    }
    return meshes;
  }
  const items = (structure ? planGeometry.furniture_reference : []).map((item) => ({
    id: item.id, space_id: item.space_id, resource_id: item.resource_id,
    type: "furniture", size: item.size_m, transform: item.transform,
    ...placementsById?.get(item.id),
  }));
  for (const object of [...(model.objects ?? []), ...items]) {
    const entityIds = Array.isArray(object.ha?.entity_ids) ? object.ha.entity_ids : [];
    const group = new THREE.Group(); group.name = object.id; group.position.fromArray(object.transform.position); group.rotation.set(...object.transform.rotation, "XYZ");
    setNodeMeta(group, { quanyu_object_id: object.id, quanyu_space_id: object.space_id, quanyu_geometry_kind: "furniture", quanyu_footprint_m: [object.size[0], object.size[2]], quanyu_part_count: 0 });
    groups.get(object.space_id)?.add(group);
    const meshes = furnitureAssets.has(object.id) ? [] : buildFurniture(group, object);
    group.userData.quanyu_part_count = meshes.length;
    devices.set(object.id, { object, group, mesh: meshes[0], meshes, color: 0x42c7dc, marker: markers.get(object.id), gltfMeshes: [], entityIds });
    furnitureNodes.push(group);
  }

  const balcony = planGeometry.balcony;
  if (!structure && balcony?.boundary_world_xz?.length) {
    const balconyGroup = new THREE.Group(); balconyGroup.name = "balcony:structure"; setNodeMeta(balconyGroup, { quanyu_geometry_kind: "balcony", quanyu_space_ids: ["room:master"] }); proxyRoot.add(balconyGroup);
    const [a, b, c, d] = balcony.boundary_world_xz; const centerX = (a[0] + c[0]) / 2; const centerZ = (a[1] + c[1]) / 2;
    box(balconyGroup, Math.abs(b[0] - a[0]), .12, Math.abs(a[1] - d[1]), centerX, -.04, centerZ, 0x8b7965).name = "balcony:floor";
    const railHeight = Number(balcony.railing_height_m) || 1.05; const railColor = 0x435b61;
    for (const [start, end] of [[[a[0], a[1]], [b[0], b[1]]], [[a[0], a[1]], [d[0], d[1]]], [[b[0], b[1]], [c[0], c[1]]]]) {
      const dx = end[0] - start[0]; const dz = end[1] - start[1]; const length = Math.hypot(dx, dz);
      const rail = box(balconyGroup, length, railHeight, .06, (start[0] + end[0]) / 2, railHeight / 2, (start[1] + end[1]) / 2, railColor); rail.rotation.y = -Math.atan2(dz, dx); rail.name = "balcony:railing";
      for (let i = 0; i <= Math.max(1, Math.round(length / .45)); i++) { const t = i / Math.max(1, Math.round(length / .45)); cylinder(balconyGroup, .025, railHeight, start[0] + dx * t, railHeight / 2, start[1] + dz * t, railColor, 8).name = "balcony:post"; }
    }
  }

  scene.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(proxyRoot); const center = bounds.getCenter(new THREE.Vector3()); const extent = bounds.getSize(new THREE.Vector3());
  const projection = new THREE.Vector3(); const focus = new THREE.Vector3(); let width = 1, height = 1, mode = "perspective", room, angle = .44, frame = 0, drag;
  function draw() {
    frame = 0; const focused = mode === "room" && rooms.get(room); if (focused) focused.group.getWorldPosition(focus); else focus.copy(center);
    const size = focused ? Math.hypot(focused.size[0], focused.size[2]) : Math.hypot(extent.x, extent.z);
    const aspect = width / height;
    const framing = structure ? (focused ? .59 : .46) : (focused ? .70 : .58);
    const span = Math.max(.5, size * framing / Math.min(aspect, 1));
    const radius = Math.max(10, span * 3);
    camera.left = -span * aspect; camera.right = span * aspect; camera.top = span; camera.bottom = -span; camera.far = radius * 5;
    const horizontal = radius * (mode === "top" ? 0 : .65);
    camera.up.set(0, mode === "top" ? 0 : 1, mode === "top" ? -1 : 0);
    const viewAngle = angle + (focused && /^(bath[12]|kitchen|balcony)$/.test(room) ? Math.PI : 0);
    camera.position.set(focus.x + Math.sin(viewAngle) * horizontal, focus.y + radius * (focused ? 1.14 : .94), focus.z + Math.cos(viewAngle) * horizontal);
    camera.lookAt(focus);
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    for (const { group, marker } of devices.values()) { if (!marker || marker.hidden) continue; group.getWorldPosition(projection).project(camera); marker.style.left = `${(projection.x * .5 + .5) * width}px`; marker.style.top = `${(-projection.y * .5 + .5) * height}px`; }
  }
  const invalidate = () => { if (!frame) frame = requestAnimationFrame(draw); };
  canvas.__qzDebug = { scene, proxyRoot, camera, groups, devices, rooms, planFeatureNodes, wallNodes, doorNodes, windowNodes, furnitureNodes, planGeometry, model, renderer, structure, assetState };
  const setModelRoomVisibility = () => {
    const isActive = (id) => mode !== "room" || spaces.get(id)?.key === room;
    if (structure) {
      const selectedRoom = mode === "room" && rooms.get(room);
      const cut = .19;
      if (selectedRoom) {
        const {x,z} = selectedRoom.group.position;
        const [w,,d] = selectedRoom.size;
        renderer.clippingPlanes = [
          new THREE.Plane(new THREE.Vector3(1,0,0),-(x-w/2-cut)),
          new THREE.Plane(new THREE.Vector3(-1,0,0),x+w/2+cut),
          new THREE.Plane(new THREE.Vector3(0,0,1),-(z-d/2-cut)),
          new THREE.Plane(new THREE.Vector3(0,0,-1),z+d/2+cut),
        ];
      } else renderer.clippingPlanes = [];
      structure.section(mode !== "full");
      structure.shell.visible = mode !== "room";
      for (const [id, { zone }] of structure.rooms) zone.visible = isActive(id);
      for (const node of structure.renderGroups) {
        node.visible = node.userData.quanyu_space_ids.some(isActive);
      }
      for (const { object, group } of devices.values()) group.visible = isActive(object.space_id);
    } else if (gltfRoot) {
      gltfRoot.traverse((node) => {
        if (node.isMesh) node.visible = isActive(node.userData.quanyu_space_id);
      });
    } else {
      for (const { group } of rooms.values()) group.visible = mode !== "room" || group === rooms.get(room)?.group;
      proxyRoot.traverse((node) => {
        const ids = node.userData?.quanyu_space_ids;
        if (Array.isArray(ids) && ids.length && (node.userData.quanyu_wall || node.userData.quanyu_geometry_kind === "balcony")) {
          node.visible = ids.some(isActive);
        }
      });
    }
    for (const { object, marker } of devices.values()) { if (marker) marker.hidden = mode === "room" && spaces.get(object.space_id)?.key !== room; }
  };
  function assetUrl(resource) {
    const url = new URL(resource.uri, import.meta.url);
    // Persisted HA data must refer to the integration's own assets.
    if (resource.kind !== "gltf" || !url.href.startsWith(new URL("./assets/", import.meta.url).href) ||
        !url.pathname.endsWith(".glb")) {
      throw new Error(`资源不在集成资产目录：${resource.id}`);
    }
    return url;
  }
  async function loadAssets() {
    if (!structure && !demoFloor) return;
    try {
      const { GLTFLoader } = await import("./GLTFLoader.js");
      const loader = new GLTFLoader();
      if (demoFloor) {
        const url = assetUrl(demoFloor);
        const { scene: floor } = await loader.loadAsync(url.href);
        if (disposed) {
          disposeTree(floor);
          return;
        }
        gltfRoot = floor;
        scene.add(floor);
        proxyRoot.visible = false;
        canvas.__qzDebug.gltfRoot = floor;
        setModelRoomVisibility();
        assetState.urls = [url.href];
        assetState.count = 1;
        assetState.status = "loaded";
        invalidate();
        onAssetStatus("GLB 模型已加载");
        return;
      }
      const bindings = new Map();
      for (const [id, nodeName] of furnitureAssets) {
        const device = devices.get(id);
        const resource = resources.get(device?.object.resource_id);
        if (resource?.kind !== "gltf" || !nodeName) throw new Error(`家具资源缺少绑定：${id}`);
        const url = assetUrl(resource);
        if (!bindings.has(url.href)) bindings.set(url.href, []);
        bindings.get(url.href).push({ device, nodeName, id });
      }
      const loaded = await Promise.all([...bindings].map(async ([url, entries]) => {
        const { scene: assets } = await loader.loadAsync(url);
        return { url, assets, entries };
      }));
      if (disposed) {
        for (const { assets } of loaded) disposeTree(assets);
        return;
      }
      const placements = [];
      for (const { assets, entries } of loaded) {
        for (const { device, nodeName, id } of entries) {
          const meshRoot = assets.children.find((node) => node.userData.quanyu_object_id === id);
          if (!meshRoot || meshRoot.name !== nodeName) {
            for (const asset of loaded) disposeTree(asset.assets);
            throw new Error(`GLB 节点不匹配：${nodeName}`);
          }
          placements.push({ device, meshRoot });
        }
      }
      for (const { device, meshRoot } of placements) {
        const placement = placementsById?.get(device.object.id);
        if (placement) meshRoot.scale.multiply(placement.assetScale);
        device.group.add(meshRoot);
        meshRoot.traverse((node) => {
          if (!node.isMesh) return;
          if (renderer.shadowMap.enabled && !node.material.transparent) {
            node.castShadow = true;
            node.receiveShadow = true;
          }
          device.gltfMeshes.push(node);
        });
        device.group.userData.quanyu_part_count = device.gltfMeshes.length;
      }
      assetState.urls = [...bindings.keys()];
      assetState.count = placements.length;
      assetState.status = "loaded";
      onAssetStatus(`${planGeometry.revision} · Blender 家具 ${placements.length} 组`);
    } catch (error) {
      if (disposed) return;
      assetState.status = "error";
      assetState.error = error.message;
      onAssetStatus(demoFloor ? `已切回几何代理 · ${error.message}` : `Blender 家具未加载 · ${error.message}`);
    }
    invalidate();
  }
  function disposeTree(root) {
    root.traverse((node) => {
      node.geometry?.dispose();
      const materials = Array.isArray(node.material) ? node.material : [node.material];
      for (const item of materials) { item?.map?.dispose(); item?.dispose(); }
    });
  }
  setModelRoomVisibility();
  const assetReady = loadAssets();
  const observer = new ResizeObserver(([{ contentRect }]) => { width = Math.max(1, contentRect.width); height = Math.max(1, contentRect.height); renderer.setSize(width, height, false); invalidate(); });
  observer.observe(canvas);
  const start = (event) => { if (event.button !== 0) return; drag = { startX: event.clientX, angle }; canvas.setPointerCapture(event.pointerId); };
  const move = (event) => { if (!drag) return; angle = drag.angle - (event.clientX - drag.startX) * .007; invalidate(); };
  const end = () => { drag = undefined; };
  canvas.addEventListener("pointerdown", start); canvas.addEventListener("pointermove", move); canvas.addEventListener("lostpointercapture", end);
  return {
    view(nextMode, nextRoom) { if (mode !== nextMode) angle = nextMode === "top" ? 0 : .44; mode = nextMode; room = nextRoom; setModelRoomVisibility(); invalidate(); },
    update(states, selected) {
      for (const [id, { object, meshes, marker, color }] of devices) {
        const entityIds = Array.isArray(object.ha?.entity_ids) ? object.ha.entity_ids : []; const linked = entityIds.map((entity) => states[entity]); const unavailable = object.type !== "furniture" && linked.every((state) => !state || ["unavailable", "unknown"].includes(state.state));
        for (const activeMesh of meshes) for (const item of (Array.isArray(activeMesh.material) ? activeMesh.material : [activeMesh.material])) item.color.set(id === selected ? 0xffc166 : unavailable ? 0xa5848e : color);
        if (marker) { marker.dataset.selected = String(id === selected); marker.dataset.offline = String(unavailable); marker.hidden = mode === "room" && spaces.get(object.space_id)?.key !== room; }
      }
      for (const [key, { surface }] of rooms) surface?.material.emissive.setHex(key === room ? 0x12313e : 0); invalidate();
    },
    invalidate,
    whenAssetReady: () => assetReady,
    dispose() { disposed = true; observer.disconnect(); cancelAnimationFrame(frame); canvas.removeEventListener("pointerdown", start); canvas.removeEventListener("pointermove", move); canvas.removeEventListener("lostpointercapture", end); disposeTree(scene); renderer.dispose(); renderer.forceContextLoss(); },
  };
}
