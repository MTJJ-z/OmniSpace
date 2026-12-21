// A5.4 structure in the existing Y-up world. Full-height meshes are retained;
// the approval camera uses the separately constructed architectural section.
export function buildResidentialStructure(THREE, parent, plan) {
  const walls = [], openings = [], windows = [], rooms = new Map();
  const materials = new Map();
  const finish = (color, opacity = 1) => {
    const key = `${color}:${opacity}`;
    if (!materials.has(key)) materials.set(key, new THREE.MeshStandardMaterial({
      color, roughness: .79, transparent: opacity < 1, opacity,
      depthWrite: opacity === 1,
    }));
    return materials.get(key);
  };
  function mesh(host, name, geometry, material, x = 0, y = 0, z = 0) {
    const node = new THREE.Mesh(geometry, material);
    node.name = name;
    node.position.set(x, y, z);
    host.add(node);
    return node;
  }
  function box(host, name, size, position, color, opacity) {
    return mesh(host, name, new THREE.BoxGeometry(...size), finish(color, opacity), ...position);
  }
  function slab(host, name, points, top, depth, color) {
    const shape = new THREE.Shape(points.map(([x,z]) => new THREE.Vector2(x,-z)));
    const geometry = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, steps: 1 });
    geometry.rotateX(-Math.PI/2);
    return mesh(host,name,geometry,finish(color),0,top-depth,0);
  }
  function group(name, ids = []) {
    const node = new THREE.Group();
    node.name = name;
    node.userData.quanyu_space_ids = ids;
    parent.add(node);
    return node;
  }
  function segment(host, name, start, end, low, high, thickness, color, opacity) {
    const dx = end[0]-start[0], dz = end[1]-start[1];
    const length = Math.hypot(dx,dz);
    const piece = box(host,name,[length,high-low,thickness],[(start[0]+end[0])/2,(low+high)/2,(start[1]+end[1])/2],color,opacity);
    piece.rotation.y = -Math.atan2(dz,dx);
    return piece;
  }
  const wallColor = 0xf2ede3, capColor = 0x4b4745, frameColor = 0x6a6b66;
  const sectionY = plan.section_height_m;
  const shell = slab(parent, "shell:conditioned-footprint",plan.outer_boundary_world_xz,-.02,.17,0x9c8267);
  shell.userData.quanyu_shell = true;
  for (const [id, outline] of Object.entries(plan.room_polygons)) {
    const zone = group(`floors:${id}`,[id]);
    const color = id.includes(":bath") ? 0xc9c1b5 : id.endsWith(":kitchen") ? 0xcac5bc : 0xc4a681;
    const primary = slab(zone,`floor:${id}`,outline,0,.02,color);
    rooms.set(id, { primary, zone });
    for (const [index, polygon] of (plan.room_annexes[id] ?? []).entries()) {
      slab(zone,`floor:${id}:annex-${index}`,polygon,0,.02,color);
    }
  }
  const doorFeatures = new Map(plan.openings.map((item) => [item.id,item]));
  const features = new Map([...plan.windows,...plan.openings].map((item) => [item.id,item]));
  const renderGroups = [];
  for (const wall of plan.walls) {
    const wallGroup = group(`wall:${wall.id}`,wall.space_ids);
    renderGroups.push(wallGroup);
    const [sx,sz] = wall.start, dx = wall.end[0]-sx, dz = wall.end[1]-sz;
    const lineLength = Math.hypot(dx,dz);
    const pointAt = (t) => [sx+dx*t,sz+dz*t];
    const timeAt = ([x,,z]) => Math.max(0,Math.min(1,((x-sx)*dx+(z-sz)*dz)/(lineLength**2)));
    const cuts = wall.apertures.map((id) => {
      const feature = features.get(id);
      return { feature, times: feature.endpoints.map(timeAt).sort((a,b) => a-b) };
    }).sort((a,b) => a.times[0]-b.times[0]);
    function wallPiece(a,b,low,high,kind) {
      if (b-a < .00001 || high-low < .00001) return;
      const start = pointAt(a), end = pointAt(b);
      const piece = segment(wallGroup,`wall:${wall.id}:${kind}:${walls.length}`,start,end,low,high,wall.thickness_m,wallColor);
      piece.userData.quanyu_wall_id = wall.id;
      piece.userData.quanyu_wall_kind = kind;
      piece.userData.full_height = high-low;
      piece.userData.bottom = low;
      walls.push(piece);
      if (low < sectionY && high > sectionY) {
        const cap = segment(wallGroup,`${piece.name}:section`,start,end,sectionY,sectionY+.006,wall.thickness_m,capColor);
        cap.userData.section_only = true;
      }
    }
    let cursor = 0;
    for (const { feature, times: [a,b] } of cuts) {
      wallPiece(cursor,a,0,plan.wall_height_m,"pier");
      wallPiece(a,b,0,feature.bottom_m,"sill");
      wallPiece(a,b,feature.top_m,plan.wall_height_m,"lintel");
      cursor = b;
      const start = pointAt(a), end = pointAt(b);
      const isDoor = doorFeatures.has(feature.id);
      // Portals sit against the measured reveal, with thin frame geometry and metal hardware.
      const featureGroup = group(`${isDoor ? "opening" : "window"}:${feature.id}`,wall.space_ids);
      renderGroups.push(featureGroup);
      (isDoor ? openings : windows).push(featureGroup);
      featureGroup.userData.quanyu_feature_id = feature.id;
      const [low,high] = [feature.bottom_m,feature.top_m];
      for (const [index,p] of [start,end].entries()) {
        box(featureGroup,`jamb:${index}`,[.025,high-low,.025],[p[0],(low+high)/2,p[1]],frameColor);
      }
      const top = segment(featureGroup,"head-frame",start,end,high-.036,high,.06,frameColor);
      top.userData.hide_in_section = true;
      if (!isDoor || feature.kind === "glazed-slide") {
        segment(featureGroup,"sill-frame",start,end,low,low+.042,.075,frameColor);
        segment(featureGroup,"glazing",start,end,low+.043,high-.037,.019,0xb3d9db,.36);
        const middle = [(start[0]+end[0])/2,(start[1]+end[1])/2];
        box(featureGroup,"mullion",[.032,high-low,.048],[middle[0],(low+high)/2,middle[1]],frameColor);
      } else if (feature.hinge && feature.leaf_end) {
        const toXZ = ([x,,z]) => [x,z];
        const hinge = toXZ(feature.hinge), tip = toXZ(feature.leaf_end);
        const leafHeight = 2.04;
        segment(featureGroup,"open-leaf",hinge,tip,0,leafHeight,.035,0xb38a60);
        if (feature.kind === "fold") segment(featureGroup,"folded-leaf",tip,end,0,leafHeight,.035,0xb38a60);
        const handleX = tip[0]*.92+hinge[0]*.08, handleZ = tip[1]*.92+hinge[1]*.08;
        mesh(featureGroup,"lever",new THREE.SphereGeometry(.028,10,6),finish(frameColor),handleX,1.02,handleZ);
      } else {
        const offset = wall.thickness_m*.14;
        const move = ([x,z],shift) => [x-dz/lineLength*shift,z+dx/lineLength*shift];
        const middle = [(start[0]+end[0])/2,(start[1]+end[1])/2];
        segment(featureGroup,"panel-left",move(start,offset),move(middle,offset),.015,high-.04,.03,0xc09c74);
        segment(featureGroup,"panel-right",move(middle,-offset),move(end,-offset),.015,high-.04,.03,0xad875e);
      }
    }
    wallPiece(cursor,1,0,plan.wall_height_m,"pier");
  }
  const balcony = group("balcony",["room:balcony"]);
  renderGroups.push(balcony);
  const perimeter = plan.balcony.boundary_world_xz;
  slab(balcony,"balcony:deck",perimeter,-.015,.145,0xa29383);
  for (const edge of plan.balcony.rail_edge_indices) {
    const start = perimeter[edge], end = perimeter[(edge+1)%perimeter.length];
    const h = plan.balcony.railing_height_m;
    segment(balcony,"balcony:handrail",start,end,h-.046,h,.055,0x49463e);
    segment(balcony,"balcony:bottom-rail",start,end,.10,.13,.030,0x49463e);
    const count = Math.ceil(Math.hypot(end[0]-start[0],end[1]-start[1])/.13);
    for (let i=0;i<=count;i++) {
      const t = i/count;
      box(balcony,`balcony:post-${i}`,[.022,h,.023],[start[0]+(end[0]-start[0])*t,h/2,start[1]+(end[1]-start[1])*t],0x49463e);
    }
  }
  function section(showSection) {
    for (const piece of walls) {
      const { bottom, full_height: full } = piece.userData;
      const height = showSection ? Math.max(0,Math.min(full,sectionY-bottom)) : full;
      piece.visible = height > 0;
      piece.scale.y = height ? height/full : 1;
      piece.position.y = bottom+(height || full)/2;
    }
    for (const groupNode of renderGroups) {
      for (const child of groupNode.children) {
        if (child.userData.section_only) child.visible = showSection;
        if (child.userData.hide_in_section) child.visible = !showSection;
      }
    }
  }
  section(false);
  return { walls, openings, windows, rooms, balcony, shell, renderGroups, section };
}
