import * as T from "/spatial/three.module.js"
import {
  assembly,
  part,
  box,
  pot,
  greenery,
  shade,
  color,
  clamp,
  furnitureAsset,
  furnish,
  makeRenderer,
} from "./scene.js"
import { $, icon } from "./common.js"

function screenImage() {
  const el = document.createElement("canvas")
  el.width = 800
  el.height = 450
  const ctx = el.getContext("2d")
  const grad = ctx.createLinearGradient(0, 0, 0, 450)
  grad.addColorStop(0, "#1b4972")
  grad.addColorStop(0.54, "#87b5cd")
  grad.addColorStop(1, "#ffe9b3")
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, 800, 450)
  ctx.fillStyle = "#ffe9b3"
  ctx.beginPath()
  ctx.arc(515, 161, 79, 0, Math.PI * 2)
  ctx.fill()
  for (let i = 0; i < 4; i++) {
    ctx.fillStyle = ["#6e8798", "#436b81", "#274f64", "#142f41"][i]
    ctx.beginPath()
    ctx.moveTo(0, 450)
    for (let x = 0; x <= 800; x += 5)
      ctx.lineTo(
        x,
        230 +
          i * 55 +
          44 * Math.sin(x / 116 + i * 1.5) +
          22 * Math.sin(x / 46 + i * 3.2) +
          4 * Math.sin(x / 10),
      )
    ctx.lineTo(800, 450)
    ctx.fill()
  }
  const texture = new T.CanvasTexture(el)
  texture.encoding = T.sRGBEncoding
  return new T.MeshBasicMaterial({ map: texture })
}

function lounge(g) {
  const back = -3.047,
    side = -1.846,
    span = 4.25,
    z = back + span / 2
  box(g, 0x9c7151, 0, -0.103, z, 3.85, 0.2, span + 0.16, 0.055)
  for (let i = 0; i < 20; i++)
    box(
      g,
      [0xe7be87, 0xe6bb83, 0xeec68d, 0xe9c48e, 0xe9bd8a][i % 5],
      0,
      -0.012,
      back + ((i + 0.5) * span) / 20,
      3.72,
      0.03,
      span / 20 - 0.006,
    )
  box(g, 0xfff3df, 0, 1.125, back, 3.85, 2.25, 0.145, 0.018)
  box(g, 0xd0d7c9, side, 1.125, z, 0.146, 2.25, span, 0.018)
  box(g, 0xfffbf3, side, 2.25, z, 0.155, 0.035, span, 0.008)
  box(g, 0xefe4d2, side + 0.08, 0.06, z, 0.04, 0.12, span)
  box(g, 0xf8e5cc, 0, 0.06, back + 0.08, 3.68, 0.12, 0.038)
  // Shaded oak panel, original living room furniture and warm reading lamp.
  for (let i = 0; i < 24; i++)
    box(g, i % 2 ? 0xba8759 : 0xbd8e62, side + 0.084, 1.06, -2.12 + i * 0.11, 0.045, 2.08, 0.103, 0.006)
  const display = assembly(g, -1.637, 1.19, -0.63)
  display.rotation.y = Math.PI / 2
  box(display, 0x253336, 0, 0, 0, 1.75, 1.02, 0.095, 0.045)
  const tv = box(display, screenImage(), 0, 0, 0.051, 1.66, 0.933, 0.008)
  tv.castShadow = tv.receiveShadow = false
  const glow = new T.PointLight(0x92d8ff, 0.55, 2.9, 1.8)
  glow.position.set(-1.21, 1.42, -0.65)
  g.add(glow)
  const windowFrame = assembly(g, -0.23, 1.3, back + 0.09)
  box(windowFrame, 0xb58d70, 0, 0, 0, 2.13, 1.45, 0.095, 0.036)
  box(windowFrame, 0x718b9d, 0, 0, 0.056, 2.02, 1.33, 0.028)
  for (let i = 0; i < 15; i++) {
    const h = 0.13 + ((i * 647) % 219) / 755
    box(windowFrame, i % 3 ? 0x495e75 : 0x405572, -0.93 + i * 0.133, -0.665 + h / 2, 0.076, 0.13, h, 0.025)
    if (i % 3 !== 1) box(windowFrame, 0xffdea1, -0.92 + i * 0.133, h - 0.72, 0.1, 0.032, 0.034, 0.02)
  }
  for (const x of [-0.35, 0.35]) box(windowFrame, 0xfceada, x, 0, 0.081, 0.05, 1.33, 0.036)
  for (let i = 0; i < 7; i++) {
    const x = 0.916 + i * 0.071
    for (const direction of [1, -1])
      box(
        windowFrame,
        i % 2 ? 0xd1c0aa : 0xe4d6c4,
        direction * x,
        -0.13,
        0.135 + (i % 2) * 0.04,
        0.102,
        2.06,
        0.105,
        0.043,
      )
  }
  shade(g, 1.38, 0.01, -2.42, 0.62, 0.69)
  pot(g, 0xb69156, 1.38, 0.07, -2.42, 0.184, 0.073)
  pot(g, 0x9b6c45, 1.38, 0.85, -2.42, 0.027, 1.59)
  const lamp = pot(g, 0xffe0a8, 1.38, 1.56, -2.42, 0.37, 0.4, 0.23)
  lamp.material.emissive = color(0xffb552)
  lamp.material.emissiveIntensity = 0.62
  const warm = new T.PointLight(0xffc67c, 1.13, 2.5)
  warm.position.set(1.35, 1.33, -2.43)
  g.add(warm)
  greenery(g, -1.36, 0.82)
  for (let i = 0; i < 2; i++) {
    const book = box(g, i ? 0xd78750 : 0x558c85, 0, 0.46 + i * 0.047, -0.626, 0.25, 0.044, 0.36, 0.012)
    book.rotation.y = 0.19 - i * 0.29
  }
  shade(g, 1.22, 0.012, -0.76, 1.48, 3.4)
  shade(g, 0, 0.028, -0.63, 1.29, 1.56)
  return (tvOn) => {
    tv.visible = tvOn === true
    glow.intensity = tv.visible ? 0.54 : 0
  }
}

function bathroom(g) {
  const back = 1.017,
    side = 1.44
  const white = 0xfffcf6,
    oak = 0xba895d
  box(g, 0x87a19b, 0, -0.09, 0, 3.02, 0.168, 2.16, 0.05)
  for (let i = 0; i < 9; i++)
    for (let j = 0; j < 6; j++)
      box(
        g,
        (i + j) % 2 ? 0xe2e5dc : 0xe6e7e0,
        -1.29 + i * 0.322,
        -0.007,
        -0.84 + j * 0.338,
        0.316,
        0.026,
        0.329,
        0.004,
      )
  box(g, 0xe5eee4, 0, 1.08, back, 3.016, 2.16, 0.13, 0.02)
  box(g, 0xf9efe0, side, 1.08, 0, 0.138, 2.16, 2.04, 0.02)
  for (let i = 0; i < 11; i++)
    for (let j = 0; j < 6; j++)
      box(
        g,
        [0xa2c5be, 0x91b6af, 0xa5c8bd, 0xafd0c6][(i * 451 + j * 71) % 4],
        -1.3 + i * 0.26,
        0.141 + j * 0.277,
        back - 0.068,
        0.254,
        0.271,
        0.02,
        0.005,
      )
  box(g, white, 0, 2.16, back, 3.026, 0.037, 0.152)
  box(g, 0x6c8f8d, side - 0.087, 1.4, 0.05, 0.026, 1.09, 1.42)
  box(g, 0xe1ece6, side - 0.104, 1.4, 0.05, 0.015, 0.99, 1.35)
  for (let i = 0; i < 6; i++) box(g, 0xa4bdbb, side - 0.122, 1.08 + 0.13 * i, 0.05, 0.021, 0.023, 1.26)
  const mirror = assembly(g, 0.94, 1.4, back - 0.115)
  const rim = pot(mirror, oak, 0, 0, 0, 0.38, 0.05)
  rim.rotation.x = Math.PI / 2
  const glass = pot(mirror, 0xdfeffe, 0, 0, -0.039, 0.346, 0.03)
  glass.rotation.x = Math.PI / 2
  for (const x of [0.71, 0.83]) {
    pot(g, x > 0.8 ? 0x718c80 : 0xe2a971, x, 0.97, 0.78, 0.042, 0.18)
    pot(g, white, x, 1.08, 0.78, 0.022, 0.045)
  }
  box(g, 0x4c8684, 0.71, 0.023, -0.39, 0.97, 0.031, 0.56, 0.021)
  for (const z of [-0.59, -0.19]) box(g, 0xb0c8b7, 0.71, 0.046, z, 0.89, 0.009, 0.016)
  shade(g, -1, 0.017, -0.25, 1, 1.9)
  const shower = assembly(g, -1.05, 0, 0.727)
  pot(shower, 0xb9aa8d, 0, 1.13, 0, 0.019, 1.54)
  box(shower, 0xa99783, 0, 1.9, -0.121, 0.04, 0.041, 0.28, 0.014)
  pot(shower, 0xb6b7ae, 0, 1.858, -0.24, 0.17, 0.054)
  const heater = assembly(g, -0.3, 1.756, 0.818)
  box(heater, white, 0, 0, 0, 0.921, 0.408, 0.17, 0.054)
  const bars = []
  for (let i = 0; i < 6; i++)
    bars.push(box(heater, 0xa6aca0, 0, -0.111 + 0.041 * i, -0.092, 0.737, 0.027, 0.037, 0.012))
  box(heater, 0x586760, 0.352, 0.14, -0.092, 0.079, 0.018, 0.02)
  const light = new T.PointLight(0xffa34d, 1.44, 2.61, 2)
  light.position.set(-0.34, 1.615, 0.518)
  g.add(light)
  const drops = assembly(shower, 0, 1.29, -0.234)
  for (let i = -2; i < 3; i++) {
    const drip = pot(drops, 0x71afcc, 0.047 * i, 0, 0, 0.008, 1.03)
    drip.rotation.z = i * 0.036
  }
  return (on, water) => {
    light.intensity = on === true ? 1.81 : 0
    for (const m of bars) {
      m.material.color = color(on === true ? 0xff7e25 : 0x7e8b85)
      m.material.emissive = color(on === true ? 0xfa5520 : 0x030302)
    }
    drops.visible = water === true
  }
}

function fallback(host, state) {
  const el = $(".fallback", host)
  el.hidden = false
  $("canvas", host).hidden = true
  host.dataset.scene = "diagram"
  const room = (k, label, i) => {
    const v = state.observed[k]
    return `<button class="fallbackRoom" data-observe="${k}">${icon(i, 42)}<strong>${label}</strong><small>${v === null ? "状态未知" : v ? "开启" : "关闭"}</small></button>`
  }
  el.innerHTML = room("playing", "客厅电视", "tv") + room("heating", "主卫取暖", "flame")
}

export function pairScene(host, model, first) {
  const canvas = $("canvas", host)
  let renderer,
    disposed = false,
    request = 0,
    ready = false,
    prev = first,
    tilt = 0,
    grab
  const cancel = new AbortController()
  const listen = (evt, fn) => canvas.addEventListener(evt, fn, { signal: cancel.signal })
  const scene = new T.Scene(),
    camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 54)
  const resize = new ResizeObserver(() => schedule())
  const dispose = () => {
    if (disposed) return
    disposed = true
    cancel.abort()
    resize.disconnect()
    cancelAnimationFrame(request)
    scene.traverse((n) => {
      n.geometry?.dispose()
      n.material?.map?.dispose()
      n.material?.dispose()
      n.shadow?.dispose()
    })
    renderer?.dispose()
    if (renderer && !renderer.getContext().isContextLost()) renderer.forceContextLoss()
  }
  const fail = () => {
    if (disposed) return
    fallback(host, prev)
    dispose()
  }
  const layout = () => {
    request = 0
    if (disposed || !ready) return
    const w = canvas.clientWidth,
      h = canvas.clientHeight
    if (w === 0 || h === 0) return
    renderer.setSize(w, h, false)
    const ratio = w / h,
      span = Math.max(5.47, 11.26 / ratio)
    Object.assign(camera, {
      left: (-span * ratio) / 2,
      right: (span * ratio) / 2,
      top: span / 2,
      bottom: -span / 2,
    })
    camera.position.set(0, 7.98, 11.6)
    camera.lookAt(0, 1.02, 0)
    camera.updateProjectionMatrix()
    camera.updateMatrixWorld()
    const delta = clamp(span * ratio * 0.248, 2.7, 4.5)
    living.position.x = -delta
    bath.position.x = delta
    living.rotation.y = -0.695 + tilt
    bath.rotation.y = 2.71 + tilt
    renderer.render(scene, camera)
  }
  const schedule = () => {
    if (!request && !disposed && ready) request = requestAnimationFrame(layout)
  }
  const update = (value, force = false) => {
    if (disposed) return fallback(host, value)
    const before = prev.observed
    prev = value
    const o = value.observed
    if (!force && ["playing", "heating", "water"].every((k) => o[k] === before[k])) return
    tv(o.playing)
    heat(o.heating, o.water)
    schedule()
  }
  try {
    renderer = makeRenderer(canvas)
  } catch {
    fail()
    return { update, dispose }
  }
  const living = assembly(scene, -2.77),
    bath = assembly(scene, 2.77)
  const room = assembly(living, 0, 0.01, 0.906)
  const tv = lounge(room),
    heat = bathroom(bath)
  bath.scale.setScalar(1.255)
  for (const [group, w, h] of [
    [living, 7.4, 6.7],
    [bath, 5.5, 4.75],
  ]) {
    shade(group, 0, -0.215, 0, w * 1.23, h * 1.24, 0.42)
    shade(group, 0, -0.2, 0, w, h, 0.48)
  }
  const main = new T.DirectionalLight(0xffeed5, 0.62)
  main.position.set(3, 9, 5.5)
  main.castShadow = true
  main.shadow.mapSize.set(1024, 1024)
  main.shadow.normalBias = 0.012
  main.shadow.bias = -0.0002
  Object.assign(main.shadow.camera, { left: -7, right: 7, top: 5, bottom: -5, near: 0.1, far: 22 })
  main.shadow.camera.updateProjectionMatrix()
  const rim = new T.DirectionalLight(0xfff8e6, 0.34)
  rim.position.set(-4, 4, -2)
  scene.add(new T.HemisphereLight(0xf7fbff, 0xffe5ce, 0.58), main, rim)
  renderer.setPixelRatio(Math.min(1.5, devicePixelRatio || 1))
  renderer.outputEncoding = T.sRGBEncoding
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFSoftShadowMap
  furnitureAsset()
    .then((asset) => {
      if (disposed) return
      host.dataset.furniture =
        furnish(room, model, "room:living", asset) + furnish(bath, model, "room:bath2", asset)
      ready = true
      resize.observe(canvas)
      update(prev, true)
      host.dataset.scene = "loaded"
    })
    .catch(fail)
  listen("webglcontextlost", fail)
  listen("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId)
    grab = { x: e.clientX, base: tilt }
  })
  listen("pointermove", (e) => {
    if (!grab) return
    tilt = clamp(grab.base + (e.clientX - grab.x) * 0.003, -0.32, 0.31)
    schedule()
  })
  for (const key of ["pointerup", "pointercancel", "lostpointercapture"])
    listen(key, () => {
      grab = null
    })
  listen("keydown", (e) => {
    if (!["ArrowRight", "ArrowLeft", "Home"].includes(e.key)) return
    e.preventDefault()
    tilt = e.key === "Home" ? 0 : clamp(tilt + (e.key === "ArrowRight" ? 0.12 : -0.12), -0.32, 0.31)
    schedule()
  })
  return { dispose, update }
}
