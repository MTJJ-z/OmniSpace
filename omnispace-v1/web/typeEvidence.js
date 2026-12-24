import { esc, icon } from "./common.js"

const stageNames = {
  baseline: "初次采样",
  edit: "改成门磁",
  reconnect: "重新连接",
  restore: "恢复占用类别",
  refresh: "重新采样",
}
export const maxCuts = Object.keys(stageNames).length
const status = { valid: "有效", gap: "有缺口", missing: "缺测" }
const notes = {
  baseline: "读数来自浴室占用探头，身份、类别和本次绑定已对齐。",
  edit: "设备类别变为门磁。即使没有新的开关值，也要停止旧订阅，并把先前的无人读数标为不确定。",
  reconnect: "地址相同，类别仍是门磁。新订阅拒绝把这条读数写成占用。",
  restore: "已恢复占用类别，但 HA 返回的是重新绑定前的状态，等待新采样。",
  refresh: "新绑定下收到探头的新回报。只有这条新证据能恢复占用判断。",
}
const occupancy = (r) => (r.value === null ? "未知" : r.value ? "有人" : "无人")
const elapsed = (time, start) => ((time - start) * 1000).toFixed(2) + " ms"
const kv = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`

export function streamView(d) {
  const current = d.stream.at(-1)
  const start = d.stream[0].at
  const rows = d.stream
    .map(
      (r, i) => `<li><button data-cutoff="${i}" aria-pressed="${i === d.step}">
   <span>${i + 1}</span><b>${stageNames[r.stage]}</b><span>v${r.version}</span>
   <strong>${occupancy(r)}</strong><small>+ ${elapsed(r.at, start)}</small></button></li>`,
    )
    .join("")
  return `<div class="tyGrid">
  <section class="card tyLog">
   <h2>地址没变，读数还能用吗？</h2>
   <p>浴室占用 · HA 只读账号 · 本次采样的累计记录</p>
   <div class="tyStep"><button data-advance="-1" ${d.step === 0 ? "disabled" : ""}>${icon("left", 17)}上一步</button><b>${d.step + 1} / ${d.total}</b>
   <button class="primary" data-advance="1" ${d.step === d.total - 1 ? "disabled" : ""}>下一步${icon("right", 17)}</button></div>
   <ol>${rows}</ol><p>时间相对首个检查点。只请求当前及以前的证据。</p></section>
  <section class="card tyItem"><h2>${stageNames[current.stage]}</h2>
    <div aria-live="polite" class="tyHint ${current.value === null ? "manual" : "auto"}"><h3>${occupancy(current)} · ${status[current.validity]}</h3>
     <p>${notes[current.stage]}</p></div>
    <dl>${kv("订阅", current.closed ? "已停止" : "读取中")}${kv("绑定版本", "v" + current.version)}${kv("已写入", current.count + " 条")}${kv("累计缺口", current.gaps.length + " 次")}</dl>
    <p>这里只观察虚拟探头，不触发任何任务。制热复核来自另一组独立试验。</p>
    <button class="link" data-types="checks">查看制热复核 ${icon("right", 15)}</button>
  </section></div>`
}

const who = { occupancy: "占用", door: "门磁", moisture: "潮湿", motion: "运动" }
const phases = {
  before: "开启前改类别",
  after: "确认后改类别",
  returned: "确认后改回",
  masked: "覆盖来源类别",
  control: "恢复对照",
}
const why = {
  signal_type_changed: "读数无法证明无人。实验台额外提交一次已确认请求，HA 独立核对类别后仍然拒绝。",
  binding_changed: "确认时的授权没有覆盖新的绑定版本。即使改回原来的类别，旧确认仍然失效。",
  sent: "原始和显示类别都符合占用探头，授权版本未变，执行器允许一条虚拟制热命令。",
}
const verdict = {
  signal_type_changed: "类别不符",
  binding_changed: "绑定改变",
  sent: "放行一次",
  duplicate: "已处理",
}
export function guardView(rows, slot) {
  const selected = rows[slot - 1]
  const sent = rows.reduce((n, r) => n + r.commands.length, 0)
  const extra = rows.reduce((n, r) => n + r.commands.length - r.initial_count, 0)
  const blocks = rows.filter((r) => !r.commands.length).length
  const groups = Object.entries(phases)
    .map(([k, title]) => {
      const choices = rows
        .flatMap((r, i) =>
          r.phase !== k
            ? []
            : [
                `<button data-trial-id="${i + 1}" aria-pressed="${i + 1 === slot}" aria-label="${r.task} ${title} ${who[r.change] || "原始"} ${verdict[r.first]}">
  <span>${r.task}</span><b>${who[r.change] || "原始"}</b><small>${verdict[r.first]}</small></button>`,
              ],
        )
        .join("")
      return `<div class="tyRow"><b>${title}</b><div>${choices}</div></div>`
    })
    .join("")
  const r = selected
  const alias = who[r.override] || "未覆盖"
  return `<div class="tyGrid">
  <section class="card tyMatrix">
    <h2>都显示 off，能证明无人吗？</h2>
    <p>主卧 · 测试账号 · ${rows.length} 组整批复盘</p>
    <div class="tyStats"><span>拦截 <b>${blocks} 组</b></span><span>接收 <b>${sent} 条</b></span><span>再查新增 <b>${extra} 条</b></span></div>
    ${groups}
  </section>
  <section class="card tyItem tyCase" tabindex="-1"><h2>${r.task} · ${phases[r.phase]}</h2>
    <p>${r.phase === "returned" ? "类别曾改为" + who[r.change] + "，现已恢复" : r.change ? "试验类别为" + who[r.change] : "使用原始类别"}，探头回报 ${esc(r.state)}。</p>
    <dl>${kv("原始类别", who[r.native])}${kv("界面覆盖", alias)}${kv("HA 显示", who[r.seen])}
    ${kv("授权 → 复核", `v${r.version} → v${r.live}`)}${kv("规划", r.probe ? "跳过" : "逐次确认")}${kv("再次复核", verdict[r.again])}</dl>
    <div class="tyHint ${r.first === "sent" ? "auto" : "manual"}"><h3>${verdict[r.first]} · 收到 ${r.commands.length} 条</h3>
    <p>${why[r.first]}</p></div>
    <p>${r.probe ? "强制复核只在本次隔离试验中使用。" : ""}未验证红外、空调反馈或实际室温。</p>
    <button class="link tyJump" data-ty-jump>${icon("left", 16)}返回所选试验</button>
    <a href="#lab/bed/order" class="coreLink">再看采样顺序 ${icon("right", 16)}</a>
  </section></div>`
}
