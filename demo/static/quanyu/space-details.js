import * as THREE from "./vendor/three.module.js";

export function furnish({ box, round, enterRoom, palette }) {
  const { ink, wall, wood, oak, blue } = palette;
  let room;
  const glass = 0x769fb6;
  const brass = 0xc49962;
  const plant = (x, z, y, size = 1) => {
    round(x, y + .16 * size, z, .23 * size, .16 * size, .32 * size, 0xbc775f);
    round(x, y + .316 * size, z, .196 * size, .196 * size, .015, 0x543c2d);
    for (let index = 0; index < 7; index++) {
      const angle = index * Math.PI * 2 / 7;
      const leaf = new THREE.Mesh(
        new THREE.SphereGeometry(.16 * size, 10, 6),
        new THREE.MeshStandardMaterial({ color: index % 2 ? 0x488169 : 0x698f62, roughness: 1 })
      );
      leaf.position.set(x + Math.cos(angle) * .13 * size, y + (.45 + index % 3 * .09) * size, z + Math.sin(angle) * .13 * size);
      leaf.scale.set(.57, 1.4, .46);
      leaf.rotation.set(-Math.sin(angle) * .68, angle, -Math.cos(angle) * .68);
      room.add(leaf);
    }
  };
  const book = (x, y, z, color, angle) => {
    const caseMesh = box(x, y, z, .39, .065, .29, color);
    const sheets = box(x, y + .005, z, .37, .039, .282, 0xe0d3c0);
    caseMesh.rotation.y = sheets.rotation.y = angle;
  };

  room = enterRoom("01");
  // Living room. The TV screen stays neutral because the IR adapter has no state feedback.
  box(-3.8, .77, .539, 1.83, .68, .019, 0x334d60);
  const reflection = box(-4.34, .775, .55, .17, .63, .007, 0x435a6c);
  reflection.rotation.z = -.16;
  for (const x of [-4.38, -3.23]) box(x, .37, .47, .19, .055, .28, ink);
  for (const x of [-4.61, -3.82, -3.03]) box(x, .28, .677, .46, .028, .022, brass);
  book(-3.33, .45, 2.03, 0x936251, .17);
  book(-3.36, .50, 2.04, 0x486c83, -.12);
  for (const [x, color] of [[-4.68, 0xc48669], [-2.76, 0xedddc7]]) {
    const cushion = new THREE.Mesh(new THREE.SphereGeometry(.36, 18, 10), new THREE.MeshStandardMaterial({color, roughness: 1}));
    cushion.scale.set(1.05, .23, .86);
    cushion.position.set(x, .79, 3.43);
    cushion.rotation.x = -.62;
    room.add(cushion);
  }
  box(-5.04, .694, 3.03, .43, .052, .62, 0xb09680);
  box(-5.04, .53, 2.742, .43, .35, .04, 0xb09680);
  plant(-5.46, .75, 0, 1.3);
  for (let index = 0; index < 8; index++) box(-2.125 + index * .107, 1.04, .461, .015, .02, .012, ink);
  box(-2.43, .465, .44, .24, .068, .15, ink);
  const irDiode = box(-2.43, .47, .522, .067, .026, .016, 0x954a35);
  irDiode.material = new THREE.MeshStandardMaterial({ color: 0xaa4834, emissive: 0xff6b30, emissiveIntensity: 0 });
  box(-5.31, .58, .38, .25, .21, .11, 0xf7f7ef);
  box(-5.31, .59, .444, .17, .081, .015, glass);

  room = enterRoom("02");
  // Study. Chair, laptop, desk lamp and shelf contents add recognizable scale.
  box(-3.65, 1.33, -2.097, .62, .032, .38, 0x42586a);
  const laptop = box(-3.65, 1.53, -2.245, .62, .37, .032, ink);
  laptop.rotation.x = -.19;
  const seat = box(-3.62, .44, -1.865, .64, .15, .55, 0x41566a);
  seat.rotation.y = -.18;
  const chairBack = box(-3.57, .72, -1.61, .59, .48, .12, blue);
  chairBack.rotation.y = -.18;
  for (const x of [-4.96, -2.18]) box(x, .44, -3.18, .11, .85, .66, wood);
  round(-2.37, .95, -3.0, .115, .15, .04, ink);
  round(-2.37, 1.14, -3.0, .026, .026, .38, brass);
  round(-2.37, 1.35, -3.0, .095, .22, .18, 0xceac7d);
  for (let index = 0; index < 8; index++) {
    const z = -2.36 + index * .16;
    const height = .23 + index % 3 * .04;
    box(-5.37, 1.231 + height / 2, z, .27, height, .119, [0x7e695d, 0x526d80, 0xa28c60, 0xb26d5d][index % 4]);
  }
  plant(-2.5, -3.55, .92, .63);

  room = enterRoom("03");
  // Bedroom. Bedding layers, slatted headboard, reading lamps and dresser.
  box(3.9, .738, -2.06, 2.238, .043, .19, 0x9fb4c3);
  box(3.9, .744, -1.77, 2.24, .052, .34, 0x4c6c83);
  for (let index = 0; index < 15; index++) box(2.858 + index * .15, .777, -1.77, .019, .01, .34, 0x6b8798);
  for (let index = 0; index < 18; index++) box(2.79 + index * .13, .953, -3.728, .045, .14, .027, oak);
  box(5.48, .27, -3.35, .62, .55, .56, oak);
  for (const x of [2.25, 5.48]) {
    round(x, .56, -3.35, .099, .13, .036, brass);
    round(x, .67, -3.35, .025, .023, .2, brass);
    round(x, .821, -3.35, .13, .21, .21, 0xefe1c4);
    box(x, .336, -3.057, .18, .035, .02, brass);
  }
  box(1.08, .36, -2.36, .49, .72, 1.15, wood);
  for (const y of [.22, .41, .59]) box(1.341, y, -2.36, .024, .024, .45, brass);
  plant(1.04, -2.51, .73, .74);

  room = enterRoom("04");
  // Entrance. Low storage, shoe tray and a visible two-part door sensor.
  for (const x of [1.9, 2.6]) box(x, .36, .955, .32, .029, .023, brass);
  box(2.3, .734, .59, 1.52, .056, .71, wood);
  round(2.03, .789, .64, .2, .15, .058, 0x586978);
  box(2.94, .035, 3.24, .82, .06, .62, 0x596c73);
  for (const x of [2.78, 3.07]) {
    box(x, .107, 3.22, .21, .095, .33, ink);
    box(x, .146, 3.27, .155, .08, .22, 0x896354);
  }
  box(3.32, 1.77, 3.95, .16, .19, .12, wall);
  box(3.50, 1.77, 3.95, .066, .19, .1, wall);
  plant(2.1, 3.4, 0, 1.1);
  return irDiode;
}

export function addGroundShadow(house) {
  const image = document.createElement("canvas");
  image.width = image.height = 96;
  const context = image.getContext("2d");
  const gradient = context.createRadialGradient(48, 48, 16, 48, 48, 47);
  gradient.addColorStop(0, "rgba(34, 58, 76, 0.52)");
  gradient.addColorStop(.68, "rgba(34, 58, 76, 0.24)");
  gradient.addColorStop(1, "rgba(34, 58, 76, 0)");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 96, 96);
  const texture = new THREE.CanvasTexture(image);
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(22.8, 16.6), new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false }));
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.set(.35, -.63, .52);
  house.add(shadow);
  return texture;
}

export function furnishNativeDevices({ house, box, round, palette: { ink, wall, wood, oak } }) {
  const indicators = new Map();
  const glow = (id, mesh, color, lit = (state) => state === "on") => {
    mesh.material = new THREE.MeshStandardMaterial({ color: 0xe0edf1, emissive: color, emissiveIntensity: 0 });
    if (!indicators.has(id)) indicators.set(id, { lit, materials: [] });
    indicators.get(id).materials.push(mesh.material);
  };
  const speakerPlaying = (state) => state === "playing";
  const warm = 0xffb75b;
  const cyan = 0x43d5f8;
  const spot = (id, x, y, z) => {
    round(x, y, z, .16, .135, .13, ink);
    glow(id, round(x, y - .07, z, .098, .1, .045, wall), warm);
  };

  // Living room. Floor lamp, ceiling fixtures, speaker, and wall hygrometer.
  round(-6.78, .035, 4.65, .29, .31, .07, ink);
  round(-6.78, .75, 4.65, .032, .035, 1.41, ink);
  glow("light.floor_lamp", round(-6.78, 1.47, 4.65, .19, .32, .31, wall), warm);
  for (const x of [-5.25, -4.8]) spot("light.living_room_spotlights", x, 1.46, 3.02);
  box(-6.06, .27, 2.44, .56, .53, .54, oak);
  round(-6.06, .602, 2.44, .184, .20, .138, 0x566771);
  glow("media_player.living_room_nest_mini", round(-6.06, .68, 2.44, .064, .064, .016, wall), cyan, speakerPlaying);
  box(-7.48, .9, 2.55, .17, .27, .29, wall);
  box(-7.38, .92, 2.55, .032, .10, .18, 0x7198a8);

  // Study. Smart display sits beside the height readout on the standing desk.
  for (const x of [-5.6, -5.15]) spot("light.study_spotlights", x, 1.54, -2.78);
  box(-3.42, 1, -4.4, .34, .14, .27, 0x526473);
  box(-3.42, 1.19, -4.48, .49, .29, .065, ink);
  glow("media_player.study_nest_hub", box(-3.42, 1.19, -4.442, .43, .225, .015, wall), cyan, (state) => !["off", "unavailable", "unknown", undefined].includes(state));
  box(-5.75, .895, -4.085, .26, .085, .085, ink);
  box(-5.75, .901, -4.035, .155, .034, .018, 0x8bbac2);

  // Kitchen. An open aisle leads past the counter to the fridge.
  box(7.38, .43, 2.64, 1.08, .86, 3.21, 0x75948b);
  box(7.34, .89, 2.64, 1.22, .085, 3.26, 0xe0d9cb);
  for (const z of [1.55, 2.33, 3.11, 3.89]) {
    box(6.826, .46, z, .035, .7, .72, 0x83a396);
    box(6.795, .7, z, .042, .037, .28, 0xc5aa7e);
  }
  box(7.34, .94, 1.45, .63, .034, .58, 0x566c74);
  box(7.34, .954, 1.45, .49, .017, .45, 0x304a59);
  round(7.68, 1.06, 1.45, .039, .045, .24, 0xb7c7c9);
  box(7.57, 1.18, 1.45, .27, .047, .048, 0xb7c7c9);
  box(7.35, .952, 2.67, .71, .045, .69, ink);
  for (const z of [2.48, 2.8]) round(7.35, .981, z, .125, .125, .017, 0x5e6971);
  box(7.45, .92, 4.82, .99, 1.84, .97, 0xafbdc7);
  const fridgeDoor = new THREE.Group();
  fridgeDoor.position.set(7.91, 0, 4.31);
  house.add(fridgeDoor);
  box(-.48, 1.13, 0, .96, 1.35, .10, 0xdce3e9, fridgeDoor);
  box(-.48, .23, 0, .96, .42, .10, 0xdce3e9, fridgeDoor);
  box(-.84, 1.15, -.075, .07, .43, .05, 0x6e8494, fridgeDoor);
  glow("binary_sensor.fridge_door", box(-.67, 1.74, -.07, .20, .096, .08, wall, fridgeDoor), 0xff9a48);
  box(5.44, .38, 4.75, 1.72, .72, .83, oak);
  box(5.44, .78, 4.75, 1.86, .13, .96, wood);
  box(6.95, 1.10, 3.68, .33, .34, .24, 0x586c76);
  glow("media_player.kitchen_nest_audio", box(6.778, 1.11, 3.68, .022, .054, .119, wall), cyan, speakerPlaying);
  round(4.67, .48, 1.13, .06, .09, .94, 0x7a8d94);
  glow("binary_sensor.kitchen_motion", round(4.67, 1.016, 1.13, .12, .17, .14, wall), cyan);
  for (const z of [2.5, 3.09]) spot("light.kitchen_spotlights", 5.65, 1.57, z);
  box(6.68, 1.30, 2.04, .15, .092, .92, ink);
  glow("light.worktop_spotlights", box(6.68, 1.24, 2.04, .093, .042, .81, wall), warm);

  return (states) => {
    for (const [id, { lit, materials }] of indicators) {
      const state = states[id];
      const brightness = lit(state?.state) ? (state?.attributes.brightness ?? 255) / 255 : 0;
      for (const material of materials) material.emissiveIntensity = brightness * 1.8;
    }
    fridgeDoor.rotation.y = states["binary_sensor.fridge_door"]?.state === "on" ? -.85 : 0;
  };
}
