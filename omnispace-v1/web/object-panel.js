import { $, esc, icon, jsonBlock, request, sheet, time } from "./common.js"

const kinds = {
  home: "住宅",
  floor: "楼层",
  room: "房间",
  item: "家具",
  ha_device: "设备",
  appliance: "用电对象",
  window: "窗",
  door: "门",
  wall: "墙体",
}

const furniture = {
  "living-sofa": "客厅沙发",
  "living-table": "客厅茶几",
  "living-tv": "电视区陈设",
  "living-chair": "客厅单椅",
  "living-rug": "客厅地毯",
  "kitchen-run": "厨房操作台",
  "kitchen-peninsula": "厨房半岛台",
  "kitchen-fridge": "厨房冰箱",
  "balcony-planter": "阳台花盆",
  "master-bed": "主卧床",
  "master-wardrobe": "主卧衣柜",
  "master-nightstand": "主卧床头柜",
  bed2: "卧室 2 的床",
  bed3: "卧室 3 的床",
}
for (const i of [1, 2]) {
  furniture["bath" + i + "-toilet"] = "卫生间 " + i + " 马桶"
  furniture["bath" + i + "-vanity"] = "卫生间 " + i + " 洗手台"
  furniture["bath" + i + "-fixtures"] = "卫生间 " + i + " 固定设施"
}
for (const i of [2, 3]) {
  furniture["bed" + i + "-nightstand"] = "卧室 " + i + " 床头柜"
  furniture["bed" + i + "-wardrobe"] = "卧室 " + i + " 衣柜"
}

const fixtures = {
  "ha/tv": "客厅电视",
  "ha/living-pir": "客厅占用探头",
  "ha/meter": "浴室独立电表",
  "ha/bath-pir": "浴室占用探头",
  "ha/pipe": "浴室用水探头",
  "ha/climate": "浴室温湿度计",
}
const feature = {
  temperature: "环境温度",
  setpoint: "空调设定值",
  mode: "空调模式",
  occupied: "占用",
  heating: "取暖",
  drying: "干燥",
  vent: "换气",
  water: "用水",
  power: "功率",
  light: "面板指示",
  humidity: "湿度",
  playing: "播放",
  mist: "加湿",
}
const units = { "°C": "℃" }
const relevant = {
  occupied: ["无人", "有人"],
  playing: ["未播放", "正在播放"],
  water: ["未用水", "用水中"],
}
const modes = { heat: "制热", cool: "制冷", off: "已关机", fan_only: "送风", dry: "除湿", auto: "自动" }
const valid = {
  valid: "有效",
  missing: "缺测",
  invalid: "读数无效",
  stale: "已过期",
  unsampled: "无采样时间",
  unverified: "身份未核实",
  conflict: "读数冲突",
  assumed: "仅有推定值",
  gap: "采集有缺口",
}
const relations = {
  in: ["位于", "包含"],
  on: ["放在", "承载"],
  measures: ["观测", "测量来源"],
  connected: ["连通", "连通"],
  adjacent: ["相邻", "相邻"],
}
const spells = { rename: "地址变更", replacement: "更换设备", unknown: "身份待核实", unchanged: "绑定未变" }
const symbol = {
  ha_device: "signal",
  room: "home",
  home: "home",
  appliance: "flame",
  floor: "stage",
  item: "graph",
}
const short = (v) => feature[v] || v
function displayName(n) {
  if (n.kind === "item") return furniture[n.name] || n.name
  if (n.kind === "ha_device") return fixtures[n.id] || n.name
  if (["door", "wall", "window"].includes(n.kind)) return kinds[n.kind] + " " + n.name
  return n.name
}
function value(v, key, unit) {
  if (v == null) return "未知"
  if (typeof v === "boolean") return (relevant[key] || ["关", "开"])[Number(v)]
  if (key === "mode") return modes[v] || v
  return String(v) + (unit ? " " + (units[unit] || unit) : "")
}
const stamp = (t) => new Date((t + 8 * 3600) * 1e3).toISOString().slice(5, 10) + " " + time(t)
const row = (a, b) => `<div class="objKV"><span>${esc(a)}</span><b>${esc(b)}</b></div>`
const tone = (key) =>
  `<span class="objTone ${key === "valid" ? "good" : ""}">${esc(valid[key] || "未知")}</span>`
const lookup = (g, id) => g.nodes.find((n) => n.id === id)
function link(g, id, caption) {
  const dest = lookup(g, id)
  return dest
    ? `<button type="button" data-object-id="${esc(id)}" class="objLink">${esc(caption || displayName(dest))}${icon("right", 14)}</button>`
    : ""
}
function adjacent(g, id) {
  const neighbors = new Map()
  for (const e of g.edges) {
    if (e.source !== id && e.target !== id) continue
    const from = e.source === id
    const key = from ? e.target : e.source
    const label = relations[e.relation]?.[from ? 0 : 1] || e.relation
    if (!neighbors.has(key)) neighbors.set(key, new Set())
    neighbors.get(key).add(label)
  }
  return [...neighbors].map(([key, labels]) => ({ key, labels: [...labels].join(" · ") }))
}

function connections(g, id, neighbors) {
  const rooms = g.nodes.filter((n) => n.kind === "room" && n.id !== id)
  return `<div class="objLinks">${neighbors.map((rec) => `<div><span>${esc(rec.labels)}</span>${link(g, rec.key)}</div>`).join("") || "<p>没有已知关系。</p>"}</div>
    <p class="objHint">连通表示有通道。它不能证明有人经过，也不授予控制权限。</p>
    <h3>查看其他房间</h3><div class="objRooms">${rooms.map((n) => link(g, n.id)).join("")}</div>`
}

const registry = (key) => key.map((x) => x || "未登记").join(" / ")
const targetName = (g, key) => displayName(lookup(g, key))
const sourceList = (g, indices) => [...new Set(indices.map((i) => g.bindings[i].node))]
const unique = (values) => [...new Set(values)]
const featureIcon = {
  temperature: "temp",
  occupied: "user",
  setpoint: "tune",
  heating: "flame",
  humidity: "hum",
  water: "droplet",
  mode: "air",
  vent: "wave",
  drying: "air",
  playing: "tv",
  light: "bulb",
}
function sample(g, s, id) {
  const owner = targetName(g, s.source_ref)
  const units = s.unit ? " " + s.unit : ""
  const raw = s.value == null ? "未报告" : String(s.value) + units
  const aged = s.observed_at == null ? "采样时间未知" : g.at - s.observed_at + " 秒前"
  return `<div class="objSample">
     <div>${s.source_ref === id ? esc(owner) : link(g, s.source_ref)}${tone(s.validity)}</div>
     ${row("上报原值", raw)}
     ${row("事件类型", s.baseline ? "启动基线 · 仅记录初值" : "状态事件")}
     ${row("HA 地址", s.entity + " · " + s.attribute)}
     ${row("来源链", s.lineage + (s.duplicate ? " · 同源" : ""))}
     ${row("实际采样", s.observed_at == null ? "未知" : stamp(s.observed_at))}
     ${row("时效", aged + " / 上限 " + s.ttl + " 秒")}
     ${row("发生", stamp(s.occurred_at))}${row("到达", stamp(s.received_at))}
     ${row("可见", stamp(s.available_at))}
     <details><summary>原始记录</summary>${jsonBlock(s)}</details>
   </div>`
}
function readings(g, id, facts) {
  if (!facts.length)
    return `<div class="objEmpty">${icon("graph", 26)}<h3>无观测绑定</h3>
    <p>这个对象有独立身份和空间关系，没有可用的读数。不能从同一房间的设备状态推断它的状态。</p><button type="button" data-section="links">查看空间关系 ${icon("right", 15)}</button></div>`
  return facts
    .map((f) => {
      const key = f.feature_key
      const contributors = sourceList(g, f.channels)
      const chains = unique(f.evidence.map((entry) => entry.lineage).filter(Boolean))
      const same = unique(
        f.channels.flatMap((i) => g.channels[i].related.map((j) => short(g.bindings[j].feature))),
      )
      const notes = []
      if (f.object_id !== id) notes.push(`下方展示“${targetName(g, f.object_id)}”的汇总判断。`)
      if (f.validity === "conflict") notes.push("读数互相冲突，保留未知。")
      if (f.validity === "assumed") notes.push("推定值不能证明真实状态。")
      if (f.validity === "missing" && !f.evidence.length) notes.push("当前绑定下没有可用回报。")
      if (key === "setpoint") notes.push("设定值不代表室温。")
      if (same.length) notes.push(`与${same.join("、")}同源，不能当作独立证据。`)
      const footer = f.evidence.length
        ? `<details><summary>核对 ${f.evidence.length} 条记录 · ${chains.length} 条来源链</summary>
       ${f.evidence.map((s) => sample(g, s, id)).join("")}</details>`
        : ""
      return `<article class="objFact" data-feature="${esc(key)}">
      <div class="objPair"><span>${icon(featureIcon[key] || "signal", 16)}${esc(short(key))}</span>${tone(f.validity)}</div>
      <strong>${esc(value(f.value, key, f.unit))}</strong>
      <div class="objOrigin">${esc(contributors.map((k) => targetName(g, k)).join("、"))} ${icon("next", 14)} ${esc(targetName(g, f.object_id))}</div>
      ${notes.length ? `<p class="objHint">${esc(notes.join(""))}</p>` : ""}${footer}</article>`
    })
    .join("")
}

function changeDetail(r) {
  const item = (rec) =>
    `${row("源设备", rec.node)}${row("HA 地址", rec.entity)}${row("注册身份", registry(rec.registry))}${row("来源链", rec.lineage)}`
  const sameAddress = r.before.entity === r.after.entity
  return `<details class="objChange"><summary>拓扑 v${r.version} · ${esc(spells[r.kind])} · ${stamp(r.at)}</summary>
   <p class="objHint">${r.kind === "rename" ? "地址已改，注册身份仍一致。" : r.kind === "replacement" ? (sameAddress ? "地址相同，设备已换。" : "设备已换。") + "旧设备的观测和授权不可沿用。" : "需重新核实身份。"}</p>
   <h4>变更前</h4>${item(r.before)}<h4>变更后</h4>${item(r.after)}</details>`
}
function channelCard(g, id, i) {
  const b = g.bindings[i],
    c = g.channels[i],
    dest = b.target || b.node
  const related = c.related.map((j) => short(g.bindings[j].feature))
  const capability = b.actions.map((a) => ({ set_heat: "设定制热" })[a] || a).join("、") || "只读"
  const confirms = b.verifies.map(short).join("、") || "未声明"
  const jump = (target) => (id === target ? esc(targetName(g, target)) : link(g, target))
  return `<article class="objBinding"><div class="objPair"><strong>${esc(short(b.feature))}</strong><small>${c.trusted ? "身份已核实" : "身份未核实"} · ${b.online ? "在线" : "离线"}</small></div>
   <div class="objOrigin">${jump(b.node)} ${icon("next", 14)} ${jump(dest)}</div>
   ${row("HA 地址", b.entity)}${row("属性", b.attribute)}
   ${row("注册身份", registry(c.registry))}${row("来源链", b.lineage)}
   ${row("有效时长", b.ttl + " 秒")}${row("能力", capability)}${row("可复核", confirms)}
   ${related.length ? `<p class="objHint">同源通道含${esc(unique(related).join("、"))}。只算一条来源链。</p>` : ""}
   <details><summary>绑定字段</summary>${jsonBlock(b)}</details></article>`
}
function channels(g, id, indices, changes) {
  if (!indices.length && !changes.length) return '<p class="objHint">无观测绑定。没有注册设备或能力。</p>'
  return `<p class="objHint">设备能力不授予控制权限。注册身份按域、平台与唯一 ID 核对。</p>
   ${changes.length ? `<h3>已知变更</h3>${changes.slice().reverse().map(changeDetail).join("")}<h3>当前绑定</h3>` : ""}
   ${indices.map((i) => channelCard(g, id, i)).join("")}`
}

const indicesFor = (g, id) => g.bindings.flatMap((b, i) => (b.node === id || b.target === id ? [i] : []))
const tabNames = { facts: "观测", links: "关系", bindings: "绑定" }
function project(g, id) {
  const indices = indicesFor(g, id)
  const facts = g.observations.filter(
    (f) => f.object_id === id || f.channels.some((i) => indices.includes(i)),
  )
  const changes = g.changes.filter((r) => r.object_id === id || r.after.node === id)
  const links = adjacent(g, id)
  const count = { facts: facts.length, links: links.length, bindings: indices.length }
  return { count, indices, changes, facts, links }
}
function pane(g, id, section) {
  const node = lookup(g, id)
  const { count, indices, changes, facts, links } = project(g, id)
  const kind = kinds[node.kind] || node.kind
  const parent = node.parent ? link(g, node.parent) : ""
  const info = indices.length
    ? `${indices.length} 条绑定${changes.length ? " · " + changes.length + " 次变更" : ""}`
    : "无观测绑定"
  const name = displayName(node)
  let body
  switch (section) {
    case "links":
      body = connections(g, id, links)
      break
    case "bindings":
      body = channels(g, id, indices, changes)
      break
    default:
      body = readings(g, id, facts)
  }
  return `<div class="objTitle"><i>${icon(symbol[node.kind] || "graph", 23)}</i><div>
    <h3 tabindex="-1">${esc(name)}</h3><div>${esc(kind)} · ${info}</div>
    </div>${parent}</div><code>${esc(id)}</code>
   <div class="objSections" role="group" aria-label="${esc(name)}详情">${Object.entries(tabNames)
     .map(
       ([k, v]) =>
         `<button type="button" data-section="${k}" aria-pressed="${section === k}">${v} <small>${count[k]}</small></button>`,
     )
     .join("")}</div>
   <div class="objContents">${body}</div>`
}

const fold = (q) => String(q).toLowerCase().replace(/\s/g, "")
function searchable(g, n) {
  const channels = indicesFor(g, n.id).flatMap((i) => {
    const b = g.bindings[i]
    return [b.entity, b.uid, b.lineage, short(b.feature)]
  })
  return fold([n.id, n.name, kinds[n.kind], displayName(n), ...channels].join("|"))
}
function view(host, g, id, section, refresh) {
  const stack = []
  const search = g.nodes.map((n) => ({
    id: n.id,
    haystack: searchable(g, n),
    exact: [
      n.id,
      displayName(n),
      ...g.bindings.filter((b) => b.node === n.id).flatMap((b) => [b.entity, b.uid]),
    ]
      .filter(Boolean)
      .map(fold),
  }))
  host.innerHTML = `<div class="objSnapshot"><span>${g.source === "replay" ? "回放" : "卧室"} · ${stamp(g.at)} · 拓扑 v${g.version}</span>
   <button data-fresh class="link">${icon("reset", 15)}刷新</button></div>
   <div class="objChooser">
   <label><span>查找对象</span><input type="search" id="object-query" placeholder="名称、地址或 ID" autocomplete="off" maxlength="96" /></label>
   <label><span>全部 ${g.nodes.length} 个对象</span><select id="objects">${g.nodes.map((n) => `<option value="${esc(n.id)}">${esc(displayName(n))}</option>`).join("")}</select></label>
   </div>
   <div class="objResults" hidden><div role="status"></div><div class="objMatches"></div></div>
   <div class="objBack"></div><section class="objBody" aria-label="对象详情"></section>
   <p class="objHint">只读快照，时间为北京时间。查看期间保留同一时刻的状态，刷新可读取最新快照。</p>`
  const query = $("#object-query", host)
  const select = $("#objects", host)
  const body = $(".objBody", host)
  const back = $(".objBack", host)
  const results = $(".objResults", host)
  function render(focus) {
    query.value = ""
    results.hidden = true
    $(".objMatches", results).replaceChildren()
    select.value = id
    const prev = stack.at(-1)
    back.innerHTML = prev
      ? `<button data-previous class="link">${icon("left", 15)}返回${esc(targetName(g, prev.id))}</button>`
      : ""
    body.innerHTML = pane(g, id, section)
    if (focus === "tab") $('[aria-pressed="true"]', body).focus({ preventScroll: true })
    if (focus === "title") $("h3", body).focus({ preventScroll: true })
    if (focus !== "tab") host.closest(".sheetContent").scrollTop = 0
  }
  function choose(next, focus = "title") {
    if (next !== id) {
      stack.push({ id, section })
      if (stack.length > 40) stack.shift()
      id = next
      section = "facts"
    }
    render(focus)
  }
  function find() {
    const q = fold(query.value)
    results.hidden = !q
    const items = $(".objMatches", results)
    if (!q) {
      items.replaceChildren()
      return
    }
    const matching = search
      .filter((r) => r.haystack.includes(q))
      .sort((a, b) => Number(b.exact.includes(q)) - Number(a.exact.includes(q)))
    $("[role=status]", results).textContent = matching.length
      ? `找到 ${matching.length} 个对象${matching.length > 8 ? "，显示前 8 个" : ""}`
      : "没有匹配的对象"
    items.innerHTML = matching
      .slice(0, 8)
      .map((r) => link(g, r.id))
      .join("")
  }
  query.oninput = find
  query.onkeydown = (e) => {
    if (e.isComposing) return
    if (e.key === "Enter") {
      e.preventDefault()
      if (!results.hidden) $("[data-object-id]", results)?.click()
    }
    if (e.key === "Escape" && query.value) {
      e.preventDefault()
      query.value = ""
      find()
    }
  }
  host.onchange = (e) => {
    e.stopPropagation()
    if (e.target === select) choose(select.value, "select")
  }
  host.onclick = (e) => {
    e.stopPropagation()
    const b = e.target.closest("button")
    if (!b) return
    const d = b.dataset
    if (d.objectId) return choose(d.objectId)
    if (d.section) {
      section = d.section
      render("tab")
      const bar = $(".objSections", host)
      if (bar.getBoundingClientRect().top < host.closest(".sheetContent").getBoundingClientRect().top)
        bar.scrollIntoView({ block: "start" })
    } else if (d.previous !== undefined) {
      const saved = stack.pop()
      id = saved.id
      section = saved.section
      render("title")
    } else if (d.fresh !== undefined) refresh(id, section)
  }
  render()
}

export async function openObjects(screen, chosen, settled, section = "facts") {
  const replay = screen === "replay"
  const defaultId = replay ? "ha/bath-heater" : "room:master"
  const id = chosen || defaultId
  sheet("空间对象", '<div data-object-view><p role="status">正在读取这个时刻的空间状态…</p></div>')
  const host = $("[data-object-view]", $("#sheet"))
  const active = () => host.isConnected && $("#sheet").open
  if (!$("#sheet").contains(document.activeElement)) $("#sheet [data-close]").focus()
  const refresh = (next = id, pane = section) => openObjects(screen, next, settled, pane)
  try {
    // A slider/input write can still be in flight when the drawer opens.
    await settled
    if (!active()) return
    const g = await request(replay ? "watch-graph" : "graph")
    if (!active()) return
    const found = lookup(g, id)
    view(host, g, found ? id : defaultId, found ? section : "facts", refresh)
    if (!found)
      host.insertAdjacentHTML("afterbegin", '<p role="status">当前拓扑中已没有该对象，已回到默认位置。</p>')
  } catch (err) {
    if (!active()) return
    host.innerHTML = `<p role="alert">${esc(err.message || "暂时无法读取快照")}</p><button type="button">重新读取</button>`
    $("button", host).onclick = (e) => {
      e.stopPropagation()
      refresh()
    }
  }
}
