import * as T from "/spatial/three.module.js"
import { GLTFLoader } from "/spatial/GLTFLoader.js"
import { $, esc, icon } from "./common.js"

const color = (v) => new T.Color(v).convertSRGBToLinear()
const clamp = (x, a, b) => Math.min(Math.max(x, a), b)
const Vec = T.Vector3
const master = "room:master"

function assembly(parent, x = 0, y = 0, z = 0) {
  const g = new T.Group()
  g.position.set(x, y, z)
  parent.add(g)
  return g
}
function part(parent, geo, tint, x, y, z) {
  const material = tint.isMaterial
    ? tint
    : new T.MeshStandardMaterial({ color: color(tint), roughness: 0.79 })
  const m = new T.Mesh(geo, material)
  m.position.set(x, y, z)
  parent.add(m)
  m.castShadow = m.receiveShadow = true
  return m
}
function box(g, c, x, y, z, w, h, d, round = 0) {
  const n = round ? 6 : 1,
    geo = new T.BoxGeometry(w, h, d, n, n, n)
  if (round) {
    const a = geo.attributes.position,
      normals = geo.attributes.normal
    const half = new Vec(w / 2, h / 2, d / 2),
      r = Math.min(round, w / 2, h / 2, d / 2)
    const p = new Vec(),
      q = new Vec()
    for (let i = 0; i < a.count; i++) {
      p.fromBufferAttribute(a, i)
      for (const axis of ["x", "y", "z"]) {
        const v = p[axis] / half[axis]
        p[axis] =
          Math.sign(v) *
          ((half[axis] - r) * Math.min(1, 3 * Math.abs(v)) + (r * Math.max(0, 3 * Math.abs(v) - 1)) / 2)
        q[axis] = clamp(p[axis], r - half[axis], half[axis] - r)
      }
      p.sub(q).normalize()
      normals.setXYZ(i, p.x, p.y, p.z)
      p.multiplyScalar(r).add(q)
      a.setXYZ(i, p.x, p.y, p.z)
    }
  }
  return part(g, geo, c, x, y, z)
}
function pot(g, c, x, y, z, r, h, top = r) {
  return part(g, new T.CylinderGeometry(top, r, h, 28), c, x, y, z)
}
function shade(parent, x, y, z, w, d, strength = 0.45) {
  const el = document.createElement("canvas")
  el.width = el.height = 128
  const c = el.getContext("2d")
  const a = c.createRadialGradient(64, 64, 1, 64, 64, 64)
  a.addColorStop(0, "#241500")
  a.addColorStop(0.55, "#24150088")
  a.addColorStop(1, "#24150000")
  c.fillStyle = a
  c.fillRect(0, 0, 128, 128)
  const texture = new T.CanvasTexture(el)
  const m = part(
    parent,
    new T.PlaneGeometry(w, d),
    new T.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false, opacity: strength }),
    x,
    y,
    z,
  )
  m.rotation.x = -Math.PI / 2
  m.castShadow = m.receiveShadow = false
}
function greenery(parent, x, z) {
  const p = assembly(parent, x, 0, z)
  shade(p, 0, 0.01, 0, 0.9, 0.95)
  pot(p, 0xce8456, 0, 0.2, 0, 0.15, 0.39, 0.22)
  pot(p, 0xeaa679, 0, 0.38, 0, 0.23, 0.07)
  pot(p, 0x4b382d, 0, 0.42, 0, 0.205, 0.008)
  for (let i = 0; i < 14; i++) {
    const stem = assembly(p)
    stem.rotation.y = i * 2.4
    const h = 0.6 + ((i * 5) % 13) * 0.048
    const stick = pot(stem, 0x628853, 0.055, h / 2 + 0.2, 0, 0.007, h - 0.38)
    stick.rotation.z = -0.11 / (h - 0.38)
    const leaf = part(
      stem,
      new T.SphereGeometry(1, 14, 12),
      [0x387757, 0x8bb568, 0x4f936f][i % 3],
      0.21,
      h,
      0,
    )
    leaf.scale.set(0.105, 0.245, 0.028)
    leaf.rotation.z = -1.2 + i * 0.06
  }
}
function decorate(g, model) {
  const spec = model.metadata.plan_geometry
  const [cx, , cz] = model.spaces.find((r) => r.id === master).transform.position
  const coords = spec.room_polygons[master].map(([x, z]) => [x - cx, z - cz])
  const x0 = Math.min(...coords.map(([x]) => x)),
    x1 = Math.max(...coords.map(([x]) => x))
  const z0 = Math.min(...coords.map(([, z]) => z)),
    z1 = Math.max(...coords.map(([, z]) => z))
  const w = x1 - x0,
    d = z1 - z0
  const h = 2.44,
    ivory = 0xfff7e9,
    oak = 0xc4905d,
    brass = 0xb88348
  const base = part(
    g,
    new T.ExtrudeGeometry(new T.Shape(coords.map(([x, z]) => new T.Vector2(x, -z))), {
      depth: 0.21,
      bevelEnabled: false,
    }),
    0xd5c0a1,
    0,
    -0.226,
    0,
  )
  base.rotation.x = -Math.PI / 2
  // The closet is recessed outside the main polygon in the r4 model.
  box(g, 0xd5c0a1, x1 - 0.315, -0.12, z1 - 0.88, 0.629, 0.21, 1.77)
  shade(g, 0.12, -0.24, 0, w * 1.72, d * 1.47, 0.45)
  for (let i = 0; i < 16; i++) {
    const width = w / 16,
      x = x0 + (i + 0.5) * width
    let from = z0,
      cut = z0 + 0.65 + ((i * 37) % 11) / 9
    while (from < z1) {
      const to = Math.min(cut, z1)
      box(
        g,
        [0xe7c493, 0xeecda0, 0xe6bf8c, 0xebc696][(i + Math.floor(cut * 7 + 25)) % 4],
        x,
        -0.01,
        (from + to) / 2,
        width - 0.002,
        0.021,
        to - from - 0.003,
      )
      from = to
      cut += 1.37
    }
  }
  const back = assembly(g),
    left = assembly(g)
  const door = spec.openings.find((r) => r.id === "D2-master").endpoints.map((p) => p[2] - cz)
  const doorStart = Math.min(...door),
    doorEnd = Math.max(...door)
  box(left, 0xe4ebda, x0 - 0.065, h / 2, (z0 + doorStart) / 2, 0.13, h, doorStart - z0 + 0.09)
  box(left, ivory, x0 - 0.065, 2.28, (doorStart + z1) / 2, 0.13, 0.32, z1 - doorStart)
  for (const z of [doorStart, doorEnd]) box(left, 0xad8357, x0 - 0.055, 1.075, z, 0.14, 2.15, 0.067)
  box(left, oak, x0 - 0.06, 2.115, (doorStart + doorEnd) / 2, 0.15, 0.073, doorEnd - doorStart + 0.06)
  box(left, 0xc8965d, x0 - 0.07, 1.045, (doorStart + doorEnd) / 2, 0.038, 2.09, doorEnd - doorStart - 0.05)
  for (let i = 0; i < 5; i++)
    box(left, 0xb6804b, x0 - 0.052, 1.035, doorStart + 0.095 + i * 0.17, 0.007, 2.04, 0.012)
  box(left, 0x45483a, x0 - 0.006, 1.045, doorStart + 0.136, 0.064, 0.037, 0.145, 0.012)
  box(left, ivory, x0 + 0.018, 0.055, (z0 + doorStart) / 2, 0.04, 0.11, doorStart - z0)
  // Framed artwork on the wall above the headboard.
  for (let i = 0; i < 2; i++) {
    const z = -1.3 + 0.53 * i
    box(left, 0xba8c55, x0 + 0.024, 1.56, z, 0.047, 0.665, 0.475)
    box(left, ivory, x0 + 0.054, 1.56, z, 0.016, 0.619, 0.43)
    box(left, i ? 0x458475 : 0xd3b38e, x0 + 0.067, 1.53, z, 0.011, 0.414, 0.302)
    const sun = pot(left, i ? 0xf8d192 : 0xe7ebcb, x0 + 0.077, 1.56, z, 0.116, 0.01)
    sun.rotation.z = Math.PI / 2
    box(left, i ? 0x335848 : 0xd2875c, x0 + 0.085, 1.4, z, 0.012, 0.16, 0.302)
  }
  const glass = spec.openings.find((r) => r.id === "D6").endpoints.map((v) => v[0] - cx)
  const a = Math.min(...glass),
    b = Math.max(...glass)
  for (const [lo, hi] of [
    [x0, a],
    [b, x1],
  ])
    box(back, ivory, (lo + hi) / 2, h / 2, z0 - 0.055, hi - lo, h, 0.11)
  box(back, ivory, 0, 2.295, z0 - 0.055, w, 0.29, 0.11)
  box(back, 0xd8e7e4, (a + b) / 2, 1.075, z0 - 0.065, b - a, 2.15, 0.012)
  for (const x of [a, b, (a + b) / 2]) box(back, 0xf3ede0, x, 1.075, z0, 0.045, 2.15, 0.077)
  for (const y of [0.045, 0.77, 2.105]) box(back, 0xf3ede0, 0, y, z0, b - a, 0.045, 0.078)
  box(back, brass, 0, 2.19, z0 + 0.145, w - 0.09, 0.026, 0.032)
  for (const side of [-1, 1])
    for (let i = 0; i < 8; i++) {
      const curtain = pot(
        back,
        i % 2 ? 0xd9d8c4 : 0xfdf9eb,
        side * (1.359 - 0.053 * i),
        1.105,
        z0 + 0.17,
        0.057,
        2.142,
        0.043,
      )
      curtain.scale.z = 1.45
    }
  const rug = assembly(g, 0.06, 0.004, -0.755)
  box(rug, 0xf1e6cc, 0, 0.008, 0, 2.32, 0.02, 2.342, 0.02)
  for (const z of [-1.11, 1.11])
    for (let i = 0; i < 3; i++) box(rug, 0xccaa77, 0, 0.019, z - Math.sign(z) * i * 0.039, 2.24, 0.004, 0.009)
  shade(g, -0.46, 0.029, -0.9468, 2.8, 2.04, 0.62)
  shade(g, 1.12, 0.009, 1.84, 1.42, 2.45, 0.37)
  greenery(g, 1.049, -2.075)
  // Additional accessories are decorative and have no device credentials.
  const lamp = assembly(g, -1.235, 0.49, 0.17)
  pot(lamp, brass, 0, 0.016, 0, 0.084, 0.03)
  pot(lamp, brass, 0, 0.14, 0, 0.019, 0.26)
  pot(lamp, 0xffdda1, 0, 0.27, 0, 0.123, 0.16, 0.084).material.emissive.setHex(0x51350c)
  const probe = assembly(g, 0.68, 1.17, z0 + 0.063)
  box(probe, 0xfffdf8, 0, 0, 0, 0.2, 0.16, 0.04, 0.019)
  box(probe, 0x203f3c, 0, 0, 0.022, 0.15, 0.108, 0.012)
  const ac = assembly(g, x0 + 0.131, 1.95, 0.765)
  box(ac, 0xe4e7d9, -0.034, 0, 0, 0.228, 0.347, 1.041, 0.049)
  box(ac, 0xf9f8f1, 0.068, 0.047, 0, 0.082, 0.245, 1.017, 0.036)
  box(ac, 0x4e605e, 0.093, -0.105, 0, 0.012, 0.041, 0.912)
  box(ac, 0xf0f0e9, 0.086, -0.141, 0, 0.063, 0.017, 0.919, 0.006)
  const led = box(ac, 0x375148, 0.11, 0.035, 0.371, 0.014, 0.019, 0.069)
  const aura = new T.PointLight(0xffbc65, 0, 2.87, 1)
  aura.position.set(-0.78, 1.45, 0.734)
  g.add(aura)
  return { back, left, led, ac, aura }
}

export { assembly, part, box, pot, greenery, shade, color, clamp }

export function makeRenderer(canvas) {
  const properties = { alpha: true, antialias: true, powerPreference: "low-power" }
  const context = canvas.getContext("webgl2", properties) || canvas.getContext("webgl", properties)
  if (!context) throw Error("当前环境不支持三维视图")
  return new T.WebGLRenderer({ canvas, context, ...properties })
}

export async function furnitureAsset() {
  return new GLTFLoader().loadAsync("/spatial/assets/mercado-type-a-p1-r4.glb")
}

async function addFurniture(g, model) {
  return furnish(g, model, master, await furnitureAsset())
}

export function furnish(g, model, id, asset) {
  const selected = model.metadata.plan_geometry.furniture_reference.filter((r) => r.space_id === id)
  for (const r of selected) {
    const node = asset.scene.children.find(
      (n) => n.name === r.asset_node && n.userData.quanyu_object_id === r.id,
    )
    if (!node) throw Error("户型家具标识不一致")
    const p = assembly(g, ...r.transform.position)
    if (r.kind === "wardrobe") {
      // A slatted cutaway finish on the outward face. Keep the r4 door,
      // dimensions and placement on the accessible side untouched.
      for (let i = 0; i < 26; i++)
        box(p, i % 2 ? 0xbb8858 : 0xc59162, -0.742 + i * 0.0594, 1.077, 0.23, 0.051, 2.027, 0.018, 0.005)
      for (const x of [-0.39, 0.39]) box(p, 0x8c6b4d, x, 0.12, 0.235, 0.749, 0.05, 0.024)
    }
    p.rotation.set(...r.transform.rotation)
    p.add(node)
    node.traverse((m) => {
      if (m.isMesh) {
        m.castShadow = true
        m.receiveShadow = true
      }
    })
  }
  return selected.length
}

const labels = {
  master: "主卧",
  bath2: "主卫",
  bath1: "卫浴",
  bed2: "次卧",
  bed3: "卧室 3",
  kitchen: "厨房",
  living: "客厅",
  hall: "玄关",
  balcony: "阳台",
}
export function floorplan(model, highlight = master) {
  const spec = model.metadata.plan_geometry
  const rooms = model.spaces
    .filter((r) => r.type === "room")
    .map((r) => {
      const points = spec.room_polygons[r.id]
      if (!points) return ""
      const xs = points.map((p) => p[0]),
        ys = points.map((p) => p[1])
      const x = r.key === "hall" ? 0.86 : (Math.min(...xs) + Math.max(...xs)) / 2
      const y = (Math.min(...ys) + Math.max(...ys)) / 2
      return `<g class="planRoom ${highlight === r.id ? "current" : ""}" tabindex="0" role="button" aria-label="查看${esc(r.name)}" data-room-id="${esc(r.id)}"><polygon points="${points.map((p) => p.join(",")).join(" ")}"/><text x="${x}" y="${y}">${esc(labels[r.key] || r.name)}</text></g>`
    })
    .join("")
  return `<svg viewBox="-6.8 -5.1 13.6 10.2" aria-label="户型平面图" class="floorplan">${rooms}</svg>`
}
export function readouts(data) {
  const scene = data.evidence
  const temperature = scene.temperature
  return {
    meter: temperature.validity === "valid" ? `${temperature.value} ℃` : "温度未知",
    presence: scene.occupied.validity === "valid" ? (scene.occupied.value ? "有人" : "无人") : "占用未知",
    air:
      data.task?.command && !data.task?.device && data.task.phase === "tracking"
        ? "响应未知"
        : !scene.targets.length
          ? "无空调"
          : scene.targets.length > 1
            ? "多台空调"
            : !scene.targets[0].online
              ? "已离线"
              : scene.mode.validity !== "valid"
                ? "状态未知"
                : scene.mode.value === "off"
                  ? "已关闭"
                  : scene.mode.value === "heat"
                    ? "制热中"
                    : "已开启",
  }
}

export function mountScene(host, model, first) {
  const canvas = $("canvas", host)
  const panel = $(".plan", host)
  panel.innerHTML = floorplan(model)
  const pins = $(".pins", host)
  let data = first,
    renderer,
    angle = 1.065,
    pitch = 0.56,
    zoom = 1,
    frame,
    disposed = false,
    observer,
    ready = false
  const abort = new AbortController()
  function flat(value) {
    panel.hidden = !value
    canvas.hidden = pins.hidden = value
    for (const el of host.querySelectorAll("[data-view]"))
      el.setAttribute("aria-pressed", (el.dataset.view === "map") === value)
    $(".sceneControls", host).hidden = value
    $(".gesture", host).textContent = value ? "选择房间查看对象" : "拖动旋转 · 滚轮缩放"
    if (!value && renderer) schedule()
  }
  const useMap = () => {
    flat(true)
    const b = $('[data-view="3d"]', host)
    b.disabled = true
    b.title = "无法载入三维视图，已启用户型图"
    host.dataset.scene = "plan"
  }
  const dispose = () => {
    disposed = true
    cancelAnimationFrame(frame)
    abort.abort()
    observer?.disconnect()
    if (!renderer) return
    scene.traverse((n) => {
      n.geometry?.dispose()
      n.material?.map?.dispose()
      n.material?.dispose()
    })
    key.shadow.dispose()
    renderer.dispose()
    renderer.forceContextLoss()
  }
  const listen = (el, type, fn) => el.addEventListener(type, fn, { signal: abort.signal })
  listen(host, "click", (ev) => {
    const button = ev.target.closest("[data-view],[data-camera]")
    if (!button) return
    if (button.dataset.view) return flat(button.dataset.view === "map")
    switch (button.dataset.camera) {
      case "plus":
        zoom = clamp(zoom + 0.15, 0.74, 1.7)
        break
      case "minus":
        zoom = clamp(zoom - 0.15, 0.74, 1.7)
        break
      case "reset":
        angle = 1.065
        pitch = 0.56
        zoom = 1
    }
    schedule()
  })
  try {
    renderer = makeRenderer(canvas)
  } catch {
    useMap()
    return { update() {}, dispose }
  }
  const scene = new T.Scene(),
    camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 45)
  renderer.setPixelRatio(Math.min(1.6, devicePixelRatio || 1))
  renderer.outputEncoding = T.sRGBEncoding
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFSoftShadowMap
  const key = new T.DirectionalLight(0xffefd9, 0.58)
  key.position.set(3.8, 7, -4.8)
  key.castShadow = true
  key.shadow.mapSize.set(1024, 1024)
  Object.assign(key.shadow.camera, { top: 4, bottom: -4, left: -4, right: 4, near: 0.1, far: 18 })
  key.shadow.camera.updateProjectionMatrix()
  key.shadow.normalBias = 0.009
  key.shadow.bias = -0.00018
  const rim = new T.DirectionalLight(0xe1f5ff, 0.24)
  rim.position.set(-3, 5, 4)
  scene.add(new T.HemisphereLight(0xfffefc, 0xe8dec8, 0.58), key, rim)
  const room = assembly(scene)
  const { back, left, ac, led, aura } = decorate(room, model)
  const markers = [
    { type: "air", icon: "air", point: new Vec(-1.28, 2.24, 0.78) },
    { type: "meter", icon: "temp", point: new Vec(0.68, 1.32, -2.565) },
    { type: "presence", icon: "user", point: new Vec(0.925, 0.065, -0.235) },
  ]
  for (const m of markers) {
    const b = document.createElement("button")
    b.className = "pin " + m.type
    b.dataset.fact = m.type
    b.innerHTML = icon(m.icon, 17) + "<span></span><i></i>"
    m.button = b
    pins.append(b)
  }
  function update(value) {
    const prev = readouts(data),
      next = readouts(value)
    data = value
    ac.visible = data.evidence.targets.length > 0
    const on = next.air === "制热中"
    led.material.emissive.setHex(on ? 0xff931e : 0x124139)
    aura.intensity = on ? 1.24 : 0
    for (const { button, type } of markers) {
      $("span", button).textContent = next[type]
      button.classList.toggle("unknown", next[type].includes("未知"))
      button.title = { meter: "独立温度计", air: "主卧空调", presence: "占用探头" }[type] + " · 查看依据"
      button.setAttribute("aria-label", button.title + " · " + next[type])
    }
    if (prev.air !== next.air) schedule()
  }
  function render() {
    frame = 0
    if (disposed || !panel.hidden) return
    const w = canvas.clientWidth,
      h = canvas.clientHeight
    if (!w || !h) return
    const aspect = w / h
    const px = renderer.getPixelRatio()
    if (canvas.width !== Math.floor(w * px) || canvas.height !== Math.floor(h * px))
      renderer.setSize(w, h, false)
    const horizontal = Math.abs(Math.cos(angle)) * 3.04 + Math.abs(Math.sin(angle)) * 5.42
    const vertical =
      (Math.abs(Math.sin(angle)) * 3.04 + Math.abs(Math.cos(angle)) * 5.42) * Math.sin(pitch) +
      2.65 * Math.cos(pitch)
    const span = Math.max((horizontal + 0.71) / aspect, vertical + 0.76) / zoom
    const target = new Vec(0, 1.145, 0)
    Object.assign(camera, {
      left: (-span * aspect) / 2,
      right: (span * aspect) / 2,
      top: span / 2,
      bottom: -span / 2,
    })
    camera.position.setFromSphericalCoords(12, Math.PI / 2 - pitch, angle).add(target)
    camera.lookAt(target)
    camera.updateProjectionMatrix()
    camera.updateMatrixWorld()
    back.visible = Math.cos(angle) > -0.08
    left.visible = Math.sin(angle) > -0.08
    ac.visible = left.visible && data.evidence.targets.length > 0
    renderer.render(scene, camera)
    for (const { point, button, type } of markers) {
      const v = point.clone().project(camera)
      const x = ((1 + v.x) * w) / 2,
        y = ((1 - v.y) * h) / 2
      button.style.left = clamp(x, 62, w - 62) + "px"
      button.style.top = clamp(y, 65, h - 25) + "px"
      button.hidden = x < 0 || x > w || y < 0 || y > h || (type === "air" && !left.visible)
    }
  }
  function schedule() {
    if (!frame && !disposed && ready) frame = requestAnimationFrame(render)
  }
  function finish() {
    if (disposed) return
    ready = true
    host.dataset.scene = "loaded"
    observer = new ResizeObserver(schedule)
    observer.observe(host)
    update(data)
    schedule()
  }
  addFurniture(room, model)
    .then((n) => {
      host.dataset.furniture = n
      finish()
    })
    .catch(() => {
      if (!disposed) useMap()
    })
  const pointers = new Map()
  listen(canvas, "pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId)
    pointers.set(e.pointerId, e)
    canvas.classList.add("drag")
  })
  listen(canvas, "pointermove", (e) => {
    const p = pointers.get(e.pointerId)
    if (!p) return
    angle -= (e.clientX - p.clientX) * 0.009
    pitch = clamp(pitch + (e.clientY - p.clientY) * 0.006, 0.27, 1.42)
    pointers.set(e.pointerId, e)
    schedule()
  })
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
    listen(canvas, type, (e) => {
      pointers.delete(e.pointerId)
      canvas.classList.remove("drag")
    })
  listen(canvas, "keydown", (ev) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(ev.key)) return
    ev.preventDefault()
    if (ev.key === "ArrowLeft") angle += 0.18
    if (ev.key === "ArrowRight") angle -= 0.18
    pitch = clamp(pitch + ({ ArrowUp: 0.11, ArrowDown: -0.11 }[ev.key] || 0), 0.27, 1.42)
    schedule()
  })
  listen(canvas, "wheel", (ev) => {
    ev.preventDefault()
    zoom = clamp(zoom * Math.exp(-0.0012 * ev.deltaY), 0.74, 1.7)
    schedule()
  })
  listen(canvas, "webglcontextlost", () => {
    if (!disposed) useMap()
  })
  return { dispose, update }
}
