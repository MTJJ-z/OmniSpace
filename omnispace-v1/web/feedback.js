import { $, esc, icon, jsonBlock, request, sheet, toast } from "./common.js"
import {
  title,
  conditions,
  outcomes,
  stages,
  elapsed,
  ledger,
  explain,
  evidence,
  rawView,
  suggested,
} from "./feedbackEvidence.js"

const fallback = ["late_temp", 3]
const base = "#lab/bed/feedback"
function route(choices) {
  const [, , , name, step] = location.hash.split("/")
  if (name === "compare") return [name, 0]
  if (!choices.has(name) && !/^B\d{3}$/.test(name)) return fallback
  return [name, /^[0-5]$/.test(step) ? Number(step) : 0]
}

function launch(exhibit) {
  if (exhibit) location.hash = exhibit === "air" ? "#lab" : "#lab/" + exhibit
}
function manifest(meta) {
  return `<p>实验台显式开启洗澡模式，在隔离的 HA Core 内授权一次主卧制热。只有本机模拟的 MQTT 设备可收到命令。页面仅回放记录。</p>
 <p>计划使用 22 ℃、无人、空调关闭的主卧快照。发令后分别核对网关、空调和独立测温的注册身份、采样顺序、来源与任务绑定。复核旧请求不能取得新读数。</p>
 <p>观察最多 ${meta.seconds} 秒。HA 从预留命令时开始限制读取，记录器从收到命令时计时。到期只用截止前可见的证据，每次最多留下一个本地提示。</p>
 <p>这 ${meta.choices.length} 组按条件构造，不能据此估计现实故障率。版本对照使用单独运行的试验，没有把结果混入回放。</p>
 ${jsonBlock({ ...meta, choices: undefined })}`
}
function picks(meta) {
  const opts = Object.keys(conditions).flatMap((c) => meta.choices.filter(([, condition]) => condition === c))
  return `<label class="fbSelect"><span>切换实验 · ${opts.length} 组</span>
 <select name="feedbackCase" aria-label="选择回报实验"><option value="" disabled>随机记录</option>
 ${opts.map(([name, cond, ch]) => `<option value="${name}">${title(cond, ch)}</option>`).join("")}</select></label>`
}

function current(r) {
  return `<div class="ordTop"><h2>逐步回看</h2><span>${esc(r.task.id)} · 授权后 ${elapsed(r.at, r.started)}</span></div>
 <div class="fbTrack">${["decision", ...r.events.map((e) => e.kind), ...(r.kind === "end" ? ["end"] : [])].map((k, i) => `<button data-fb-step="${i}" aria-current="${i === r.step ? "step" : "false"}"><span>${i + 1}</span>${stages[k]}</button>`).join("")}</div>
 <div class="fbButtons">
 <button data-fb="first" ${r.step ? "" : "disabled"}>起点</button>
 <button data-fb="prev" ${r.step ? "" : "disabled"}>${icon("left", 16)}上一步</button>
 <button class="primary" data-fb="next" ${r.kind === "end" ? "disabled" : ""}>下一步${icon("right", 16)}</button>
 </div>`
}
function closing(r) {
  const p = r.events.at(-1)?.proof
  return `<div class="fbAudit">
 <h3>${r.result ? "本次已结束" : "当前记录"}</h3>
 <dl><div><dt>授权</dt><dd>已明确开启 · 仅本次</dd></div>
 <div><dt>绑定</dt><dd>v${r.grant.version}${p?.live_binding && p.live_binding !== r.grant.version ? " → v" + p.live_binding : ""}</dd></div>
 <div><dt>送达命令</dt><dd>${r.commands.length} 条</dd></div>
 <div><dt>本地提示</dt><dd>${r.notices.length} 条</dd></div>
 ${r.closure ? `<div><dt>结束后再读</dt><dd>${r.closure.after.result === "not_current" ? "已拒绝" : "待复核"}</dd></div>` : ""}</dl>
 ${r.notices.map((n) => `<p>${esc(n.text)}。仅记入本地。</p>`).join("")}
 </div>`
}

function playback(r, selected, choices, active) {
  const [heading, message, tone] = explain(r)
  const choice = choices.get(selected)
  const caption = choice
    ? title(choice[1], choice[2])
    : r.result
      ? title(r.condition, r.channel)
      : "随机记录 · 观察已知证据"
  return `<div class="fbGrid">
 <article class="card fbStory">
 <div class="ordTop"><h2>${caption}</h2><span>主卧 · 目标 ${r.snapshot.permission.setpoint} ℃</span></div>
 <div class="labInterpret ${tone}" role="status"><h3>${heading}</h3><p>${message}</p></div>
 ${ledger(r, active)}${evidence(r, active)}</article>
 <aside class="card fbSteps">${current(r)}${closing(r)}
 <p class="fbHint">${icon("shield", 16)}虚拟设备实测 · 不发真实提醒</p></aside></div>`
}

function panelComparison(data, selected) {
  const rows = data.rows
  const wrong = (k) => rows.filter((x) => x[k].result === "done" && x.reference !== "done").length
  const score = (k, f) => rows.reduce((n, x) => n + Number(x[k][f]), 0)
  const focus = rows.find((x) => x.name === selected) || rows.find((x) => x.name === fallback[0]) || rows[0]
  const verdict = (x) => (x.result ? outcomes[x.result] : "继续等待")
  const tick = (x) => (x.result === "done" ? "完成" : x.result ? "停止" : "等待")
  function line(label, b, a) {
    return `<div><dt>${label}</dt><dd>${b} <span>→</span> ${a}</dd></div>`
  }
  function column(x, heading) {
    return `<section><span>${heading}</span><h3>${verdict(x)}</h3><dl>
    <div><dt>红外发射</dt><dd>${x.ir ? "有回执" : "未知"}</dd></div>
    <div><dt>设备响应</dt><dd>${x.matched ? "已匹配" : "未知"}</dd></div>
    <div><dt>独立测温</dt><dd>${x.reached ? "达标" : "未知"}</dd></div>
    <div><dt>再次复核</dt><dd>${x.repeat_read ? "含现场数据" : "无现场数据"}</dd></div>
    <div><dt>发令 / 重试</dt><dd>${x.commands} / ${x.retries}</dd></div></dl></section>`
  }
  return `<article class="card fbCompare">
 <div class="ordTop"><h2>中途不看，最后还能判断对吗？</h2><button class="link" data-fb="report">${icon("eye", 16)}对照记录</button></div>
 <p>同一份脚本分别在 M21 和修订版运行 ${rows.length} 组。命令送达后先读一次，再注入变化，中途不查，最后读取一次。等待中的任务没有提前算作失败。</p>
 <dl class="fbSummary">${line("误报完成", wrong("before"), wrong("after"))}${line("重复复核返回现场数据", score("before", "repeat_read"), score("after", "repeat_read"))}${line("实际发令", score("before", "commands"), score("after", "commands"))}${line("额外重试", score("before", "retries"), score("after", "retries"))}</dl>
 <div class="fbDuo">
 <div class="fbPrompt"><h3>${title(focus.condition, focus.channel)}</h3>
 <div class="fbCompareCols">${column(focus.before, "M21")}${column(focus.after, "修订版")}</div>
 <div class="fbRef"><b>独立逐步复试 · ${outcomes[focus.reference]}</b><p>同一条件的另一轮实验，最长观察 60 秒。与上面两次独立运行，时间和设备标识会不同。</p>
 <button data-open-case="${focus.name}" class="primary">查看逐步证据 ${icon("right", 16)}</button></div>
 </div>
 <div class="fbTable"><div><b>选择情境</b><b>M21</b><b>修订版</b></div>
 ${rows.map((x) => `<button data-pair="${x.name}" aria-pressed="${x.name === focus.name}"><span>${title(x.condition, x.channel)}</span><span>${tick(x.before)}</span><span>${tick(x.after)}</span></button>`).join("")}</div></div>
 <p>这是针对已知问题构造的边界样本。每轮只有一个测试家庭，不代表真实使用中的误报率。</p></article>`
}

export async function mountFeedback(root, meta, header) {
  const back = `<a class="coreLink" href="#lab/bed">${icon("left", 16)}卧室制热</a>`
  if (!meta?.available) {
    root.innerHTML = header + `<div class="card ordProblem">回报记录缺失或校验未通过。${back}</div>`
    return {
      listener(el) {
        launch(el.dataset.exhibit)
      },
      render() {},
    }
  }
  const choices = new Map(meta.choices.map((o) => [o[0], o]))
  let key,
    record,
    active,
    seq = 0,
    lost = false,
    last,
    requested,
    focus
  const init = route(choices)
  if (init[0] === "compare") focus = location.hash.split("/")[4]
  root.innerHTML =
    header +
    `<div class="fbNav">${back}<div class="fbActions">
 ${picks(meta)}<button data-fb="draw" class="outline">${icon("stage", 17)}随机抽一组</button>
 <button data-fb="compare" class="outline">${icon("report", 17)}对比两个版本</button>
 </div></div>
 <div class="fbPanel" aria-busy="true"><p>正在读取回报记录…</p></div>`
  const panel = $(".fbPanel", root),
    selector = $('[name="feedbackCase"]', root),
    compare = $('[data-fb="compare"]', root)
  function draw() {
    const previous = panel.contains(document.activeElement) ? document.activeElement.dataset : null
    const pairing = record.mode === "compare"
    selector.value = choices.has(key) ? key : ""
    selector.parentElement.hidden = pairing
    compare.innerHTML = pairing ? icon("left", 16) + "回到逐步回放" : icon("report", 17) + "对比两个版本"
    compare.setAttribute("aria-pressed", String(pairing))
    if (pairing) {
      if (!record.rows.some((x) => x.name === focus)) focus = fallback[0]
      panel.innerHTML = panelComparison(record, focus)
    } else panel.innerHTML = playback(record, key, choices, active)
    const dest = pairing ? `compare/${focus}` : `${key}/${record.step}`
    window.history.replaceState(null, "", base + "/" + dest)
    if (previous) {
      const [k, v] = Object.entries(previous)[0] || []
      const target = [...panel.querySelectorAll("button:not(:disabled)")].find((b) => k && b.dataset[k] === v)
      ;(target || $('[aria-current="step"]', panel) || $('[aria-pressed="true"]', panel))?.focus({
        preventScroll: true,
      })
    }
  }
  async function load(name, step) {
    requested = [name, step]
    panel.setAttribute("aria-busy", "true")
    const id = ++seq
    try {
      const next = await request(`lab/feedback/${name}/${step}`)
      if (lost || id !== seq || !root.isConnected) return
      if (record?.mode !== "compare" && record && name === "compare") {
        last = [key, record.step]
        focus = key
      }
      key = name
      record = next
      active = name === "compare" ? null : suggested(record)
      draw()
    } catch (e) {
      if (lost || id !== seq || !root.isConnected) return
      if (record) {
        requested = [key, record.step ?? 0]
        draw()
        toast(e.message)
      } else
        panel.innerHTML = `<div class="card ordProblem"><p>${esc(e.message)}</p>
       <button data-fb="retry">重试</button><button data-fb="reset">默认记录</button></div>`
    } finally {
      if (id === seq && !lost) panel.setAttribute("aria-busy", "false")
    }
  }
  async function listener(el) {
    const d = el.dataset
    if (d.exhibit) return launch(d.exhibit)
    if (d.lab === "manifest") return sheet("发令后的回报 · 实验来源", manifest(meta))
    if (d.fb === "retry") return load(...requested)
    if (d.fb === "reset") return load(...fallback)
    if (d.fb === "draw") {
      let n = 1 + Math.floor(Math.random() * (choices.size - Number(!!record?.task)))
      if (record?.task && n >= Number(record.task.id.slice(1))) n++
      return load("B" + String(n).padStart(3, "0"), 0)
    }
    if (!record) return
    if (d.fb === "compare")
      return record.mode === "compare" ? load(...(last || fallback)) : load("compare", 0)
    if (record.mode === "compare") {
      if (d.fb === "report") return sheet("两个版本 · 独立实测", jsonBlock(record))
      if (d.pair) {
        focus = d.pair
        draw()
        if (matchMedia("(max-width:800px)").matches) $(".fbPrompt", panel).scrollIntoView({ block: "start" })
      }
      if (d.openCase) {
        await load(d.openCase, 0)
        if (!lost) panel.scrollIntoView({ block: "start" })
      }
      return
    }
    if (d.channel) {
      active = d.channel
      draw()
      return
    }
    if (d.fb === "raw") return rawView(record)
    const step = d.fbStep ?? { first: 0, prev: record.step - 1, next: record.step + 1 }[d.fb]
    if (step != null) return load(key, Number(step))
  }
  await load(...init)
  return {
    listener,
    change(el) {
      if (el === selector) return load(el.value, 0)
    },
    render() {},
    dispose() {
      lost = true
      seq++
    },
  }
}
