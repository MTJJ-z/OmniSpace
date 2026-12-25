let state,
  house = null,
  secret = null,
  requestId = 0,
  currentHome = "",
  focusAfter = "",
  jumpTo = "";
const pending = new Map();
const initialState = () => {
  const cohort = Object.hasOwn(catalog.groups, "year") ? "year" : Object.keys(catalog.groups)[0],
    g = catalog.groups[cohort];
  return {
    cohort,
    tab: "compare",
    task: "setpoint",
    curve: "curves",
    plan: "statistics",
    reply: g.branches.original,
    panel: g.extended.length ? "all" : "common",
    room: "bedroom",
    home: g.initial,
    day: g.firstDay,
    truth: false,
  };
};
const owns = (obj, k) => Object.hasOwn(obj, k);
function sanitized(next) {
  const result = { ...initialState(), ...next };
  if (!owns(catalog.groups, result.cohort)) return initialState();
  const g = catalog.groups[result.cohort];
  if (!owns(g.branches.paths, result.reply)) result.reply = g.branches.original;
  for (const [key, options] of Object.entries({ tab: titles, task: tasks, plan: plans, room: rooms })) {
    if (!owns(options, result[key])) result[key] = initialState()[key];
  }
  if (!owns(g.homes, result.home) || !owns(g.homes[result.home], result.plan)) {
    result.home = owns(g.homes[g.initial], result.plan)
      ? g.initial
      : Object.keys(g.homes).find((k) => owns(g.homes[k], result.plan));
    result.day = g.firstDay;
  }
  result.day = Number.isInteger(+result.day) ? clamp(+result.day, 0, g.config.days - 1) : g.firstDay;
  result.truth = result.truth === true || result.truth === "1";
  result.curve =
    result.curve === "matched" && g.scores.matched && ["start", "setpoint"].includes(result.task)
      ? "matched"
      : "curves";
  result.panel = result.panel === "all" ? "all" : "common";
  return result;
}
function fromURL() {
  const hash = new URLSearchParams(location.hash.replace(/^#/, ""));
  const clean = {};
  for (const key of Object.keys(initialState())) if (hash.has(key)) clean[key] = hash.get(key);
  if (hash.has("day")) clean.day = Number(clean.day) - 1;
  return sanitized(clean);
}
function hashFor(s) {
  return "#" + new URLSearchParams({ ...s, truth: s.truth ? "1" : "0", day: s.day + 1 }).toString();
}
window.receive = (key, data) => {
  const call = pending.get(key);
  if (!call) return;
  pending.delete(key);
  call.resolve(data);
};
async function packet(token) {
  if (!window.DecompressionStream) throw new Error("离线解压需要使用较新的浏览器。模型和汇总表仍可查看。");
  const packed =
    catalog.embedded?.[token] ??
    (await new Promise((resolve, reject) => {
      const el = document.createElement("script");
      const done = (fn, v) => {
        pending.delete(token);
        el.remove();
        fn(v);
      };
      const existing = pending.get(token);
      if (existing) {
        pending.set(token, {
          resolve: (v) => {
            existing.resolve(v);
            resolve(v);
          },
          reject: (e) => {
            existing.reject(e);
            reject(e);
          },
        });
        return;
      }
      pending.set(token, { resolve: (v) => done(resolve, v), reject: (e) => done(reject, e) });
      el.onerror = () =>
        pending
          .get(token)
          ?.reject(new Error("本地数据包不可用。请确认 index.html 与 data 文件夹位于同一目录。"));
      el.onload = () => pending.get(token)?.reject(new Error("数据包内容不完整。"));
      el.src = "data/" + token + ".js";
      document.head.append(el);
    }));
  const decoded = Uint8Array.from(atob(packed), (v) => v.charCodeAt(0));
  const inflated = new Blob([decoded]).stream().pipeThrough(new DecompressionStream("gzip"));
  return JSON.parse(await new Response(inflated).text());
}
function exportRows(which) {
  const g = group();
  if (which === "joint") return download(g.joint.metrics, which);
  if (which === "reply")
    return download(
      g.branches.paths[state.reply].daily.map((r) => ({ home: g.branches.home, choice: state.reply, ...r })),
      g.branches.home + "-" + state.reply,
    );
  if (which === "shift") return download(g.shift, which);
  if (which === "alerts") return download(g.alerts.metrics, which);
  if (which === "population") return download(g.population, which);
  if (which === "breadth") return download(g.breadth.pairs, which);
  if (which === "startup") return download(g.startup, which);
  const rows =
    which === "fields"
      ? allFields()
      : which === "sensors"
        ? fieldRows(state.room)
        : which === "plans"
          ? Object.entries(state.panel === "common" ? g.common.plans : g.plans).map(([k, p]) => ({
              method: k,
              ...p.ratios,
            }))
          : which === "curve"
            ? curveData()
            : g.scores.main.filter((r) => r.task === state.task);
  if (rows.length)
    download(
      rows,
      which === "sensors"
        ? state.home + "-" + state.room + "-day" + (state.day + 1)
        : which === "plans"
          ? which + "-" + state.panel
          : which === "fields"
            ? "fields"
            : which + "-" + state.task,
    );
}
function change(key, value, from) {
  if (key === "day" && value === "") {
    from.value = String(state.day);
    return;
  }
  if (key === "export") {
    exportRows(value);
    return;
  }
  if (key === "retry") {
    render();
    return;
  }
  if (key === "print") {
    window.print();
    return;
  }
  let next = { ...state, [key]: value };
  if (key === "reset") next = initialState();
  if (key === "cohort" && value !== state.cohort) {
    const g = catalog.groups[value];
    next.home = g.initial;
    next.reply = g.branches.original;
    next.day = g.firstDay;
    next.truth = false;
  }
  if (key === "home") next.truth = false;
  const candidate = sanitized(next);
  if (hashFor(candidate) === hashFor(state)) return;
  const unset = candidate.home !== state.home && key === "plan";
  if (unset) candidate.truth = false;
  const top = key === "tab" || key === "reset";
  if (from && !top && from.matches("[data-set]"))
    focusAfter = `[data-set="${key}"][data-value="${CSS.escape(value)}"]`;
  if (from?.matches(".row-pick,.review") && (key === "day" || key === "plan")) jumpTo = ".controls";
  if (from && !top && from.matches("select")) focusAfter = `select[data-pick="${key}"]`;
  if (from?.id === "day-range") focusAfter = "#day-range";
  state = candidate;
  if (key === "day" || key === "room") history.replaceState(null, "", hashFor(state));
  else history.pushState(null, "", hashFor(state));
  if (top) window.scrollTo(0, 0);
  render(unset ? "该方法只评测共同子样本，已切换到参与对照的家庭。" : "");
}
function plots() {
  for (const el of document.querySelectorAll("[data-plot]")) {
    if (el.clientWidth > 0) ({ curve: learnPlot, interval: intervalPlot, intraday })[el.dataset.plot](el);
  }
}
async function render(info = "") {
  const token = ++requestId,
    g = group();
  document.documentElement.dataset.ready = "loading";
  document.title = titles[state.tab] + " · 全屋主动感知实验";
  $("#nav").innerHTML = Object.entries(titles)
    .map(([k, v]) => btn(v, "tab", k, "navlink", k === state.tab ? 'aria-current="page"' : ""))
    .join("");
  $("#population").innerHTML = select(
    "cohort",
    Object.fromEntries(
      Object.keys(catalog.groups).map((k) => [
        k,
        (k === "year" ? "年度组" : "盲测组") + " · " + comma(catalog.groups[k].config.homes) + " 户",
      ]),
    ),
    state.cohort,
    "数据组",
  );
  $("#foot").innerHTML =
    `<div>合成数据　·　${comma(g.config.homes)} 户 × ${g.config.days} 天　·　${comma(g.totals.frames)} 个家庭时点<br>本地实验回放，未接入真实设备　·　数据指纹 ${g.source.slice(0, 12)}</div>
  <div>${btn("回到初始视图", "reset", "yes")}${btn("打印本页", "print", "yes")}</div>`;
  const needsHouse = ["home", "service"].includes(state.tab);
  const notice = $("#notice"),
    main = $("#main");
  try {
    if (needsHouse) {
      const key = state.cohort + "/" + state.home;
      if (!house || currentHome !== key) {
        notice.textContent = "正在读取 " + state.home + " 的本地记录…";
        main.replaceChildren();
        const fresh = await packet(key);
        if (requestId !== token) return;
        if (fresh.key !== state.home || fresh.cohort !== state.cohort)
          throw new Error("家庭编号或数据组不匹配。");
        currentHome = key;
        house = fresh;
        secret = null;
      }
      if (state.truth && !secret) {
        const fresh = await packet(key + ".truth");
        if (requestId !== token) return;
        if (fresh.key !== state.home || fresh.cohort !== state.cohort)
          throw new Error("模拟真值的家庭编号或数据组不匹配。");
        secret = fresh;
      }
    }
    if (!state.truth) secret = null;
    notice.textContent = info;
    main.innerHTML = { compare: compareView, home: homeView, service: serviceView, method: methodView }[
      state.tab
    ]();
    if (state.tab === "method") updateFields();
    plots();
    if (focusAfter) {
      $(focusAfter)?.focus({ preventScroll: true });
      focusAfter = "";
    }
    if (jumpTo) {
      $(jumpTo)?.scrollIntoView({ block: "start" });
      jumpTo = "";
    }
    document.documentElement.dataset.ready = "ready";
  } catch (error) {
    if (requestId !== token) return;
    focusAfter = "";
    jumpTo = "";
    const msg = "无法显示 " + (needsHouse ? state.home : "实验结果") + "。" + error.message;
    notice.innerHTML = `<div class="warning">${esc(msg)} ${btn("重新读取", "retry", "yes")}</div>`;
    main.innerHTML = empty("请切换家庭或查看其他视图。") + (state.tab === "service" ? planSummary() : "");
    document.documentElement.dataset.ready = "error";
  }
}
document.addEventListener("click", (e) => {
  const control = e.target.closest("button[data-set]");
  if (control && !control.disabled) change(control.dataset.set, control.dataset.value, control);
  if (e.target.closest(".skip")) {
    e.preventDefault();
    $("#main").focus();
  }
});
document.addEventListener("change", (e) => {
  if (e.target.matches("select[data-pick]")) change(e.target.dataset.pick, e.target.value, e.target);
  if (e.target.id === "day-range") change("day", String(+e.target.value - 1), e.target);
});
document.addEventListener("input", (e) => {
  if (e.target.id === "field-search") updateFields();
  if (e.target.id === "day-range") {
    $(".date-no b").textContent = "第 " + e.target.value + " 天";
    e.target.setAttribute("aria-valuetext", "第 " + e.target.value + " 天");
  }
});
window.addEventListener("popstate", () => {
  state = fromURL();
  render();
});
let resizeFrame;
window.addEventListener("resize", () => {
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(plots);
});
window.addEventListener("beforeprint", plots);
window.addEventListener("afterprint", plots);
state = fromURL();
render();
