function ranking() {
  const t = tasks[state.task],
    g = group();
  const rows = g.scores.main
    .filter((m) => m.task === state.task)
    .sort((a, b) => a.loss - b.loss || a.model.localeCompare(b.model));
  const p = rows.find((r) => r.model === "tabpfn"),
    base = rows.find((r) => r.model === t.control);
  const controls = [t.control, "forest"];
  const pairs = controls.map((k) => g.pairs.find((v) => v.task === state.task && v.control === k));
  const upper = 1.04 * Math.max(...rows.map((r) => r.loss));
  const bands = rows
    .map((r, i) => {
      const selected = r.model === "tabpfn",
        cls = selected ? "focus" : r.model === t.control ? "reference" : "";
      return `<div class="barrow ${cls}"><span class="model">${labelModel(r.model, state.task)}</span><div class="track"><i style="width:${(100 * r.loss) / upper}%"></i></div><strong>${fixed(r.loss, t.places)}</strong><span class="rate">${rawMetric(r)}</span></div>`;
    })
    .join("");
  const diff = pairs[0].all.delta;
  const speed = p.median_ms,
    unit = t.unit;
  const help = pairs[1].all.ci;
  const insight =
    help[0] <= 0 && help[1] >= 0
      ? "与随机森林的差异区间跨过零，这批家庭尚未分出稳定高下。"
      : help[1] < 0
        ? "相对随机森林，TabPFN 的配对误差更低。"
        : "相对 TabPFN，随机森林的配对误差更低。";
  return `<div class="comparison">
 <article class="panel rank">
 ${section(t.title + (unit ? "（" + unit.trim() + "）" : ""), "按家庭等权取平均，误差越小越好。", csvButton("rank"))}
 <div class="barrow head"><span>模型</span><span></span><span>误差</span><span>${t.measure}</span></div>
 ${bands}
 </article>
 <aside class="panel aside">
 <div class="eyebrow">TabPFN　/　配对结果</div>
 <h2>相比${labelModel(base.model, state.task)}，误差${diff < 0 ? "降低" : "上升"}</h2>
 <div class="big">${fixed(Math.abs(diff), t.places)}<small>${unit || " Brier"}</small></div>
 <div class="subtle">${comma(p.homes)} 户 · 每户随后 14 条 · 含常量回退</div>
 <div id="intervals" class="figure" data-plot="interval"></div>
 <div class="caption">线段为按家庭配对重采样的 95% 区间。负值代表 TabPFN 误差更小。</div>
 <p class="takeaway">${insight}</p>
 <div class="mini-facts">${
   fact("实际调用", comma(p.fitted) + " 户", comma(p.homes - p.fitted) + " 户回退") +
   fact("每户耗时中位数", fixed(speed, 0) + " ms", "CPU · 一次预测 14 条")
 }</div>
 </aside></div>
 <p class="note">${t.detail}</p>
 ${state.task === "setpoint" ? `<div class="strip">${fact("TabPFN · 取整后完全命中", pct(p.exact_degree))}${fact("取整后误差不超过 1°C", pct(p.rounded_within_one))}${fact("取整后平均绝对误差", fixed(p.rounded_mae, 2) + "°C")}</div>` : ""}
 <details><summary>查看全部模型的耗时与回退数量</summary>
 ${table(
   ["模型", "误差", "有模型输出", "回退户数", "中位耗时", "P95 耗时"],
   rows.map((r) => [
     labelModel(r.model, state.task),
     scoreLabel(r.loss),
     comma(r.fitted),
     comma(r.homes - r.fitted),
     fixed(r.median_ms, 2) + " ms",
     fixed(r.p95_ms, 2) + " ms",
   ]),
 )}
 ${hint("耗时包含拟合和同户一次 14 条推理，按实际运行模型的家庭统计。统计量可以直接从单值历史计算。计时受机器并行负载影响。")}
 </details>`;
}
function intervalPlot(el) {
  const w = Math.max(248, el.clientWidth),
    h = 154,
    t = tasks[state.task],
    left = 10,
    right = w - 10;
  const items = [t.control, "forest"].map((k) =>
    group().pairs.find((v) => v.task === state.task && v.control === k),
  );
  const vals = items.flatMap((item) => item.all.ci);
  const extent = Math.max(...vals.map(Math.abs), 0.00001);
  const lo = Math.min(0, ...vals) - 0.07 * extent,
    hi = Math.max(0, ...vals) + 0.07 * extent;
  const X = (x) => left + ((right - left) * (x - lo)) / (hi - lo);
  let marks = "";
  for (let i = 0; i < items.length; i++) {
    const item = items[i],
      y = 16 + 62 * i,
      [a, b] = item.all.ci,
      m = item.all.delta;
    marks += textAt(1, y, "对比" + labelModel(item.control, state.task), "direct", "start");
    marks += textAt(
      w - 1,
      y + 20,
      signed(m, t.places) + "  [" + signed(a, t.places) + ", " + signed(b, t.places) + "]",
      "ci-value",
      "end",
    );
    marks += line(left, y + 38, right, y + 38) + line(X(0), y + 28, X(0), y + 48, "zero");
    marks += line(X(a), y + 38, X(b), y + 38, "ci") + " " + point(X(m), y + 38, 4.7, "primary");
  }
  marks += textAt(X(0), h - 7, "0", "tick");
  el.innerHTML = svg(w, h, "TabPFN 减去参照模型的平均误差和配对 95% 区间", marks);
}
function curveData() {
  const chosen = group().scores[state.curve];
  if (!chosen) return [];
  return chosen.filter(
    (r) => r.task === state.task && [tasks[state.task].control, "forest", "tabpfn"].includes(r.model),
  );
}
function learnPlot(el) {
  const rows = curveData();
  if (!rows.length) return;
  const w = el.clientWidth,
    h = w < 550 ? 247 : 284,
    margin = { left: 46, right: 16, top: 21, bottom: 33 };
  const inner = h - margin.top - margin.bottom;
  const min = Math.min(...rows.map((r) => r.loss)),
    max = Math.max(...rows.map((r) => r.loss));
  const spread = Math.max(max - min, 0.001);
  const lo = Math.max(0, min - 0.095 * spread),
    hi = max + 0.14 * spread;
  const ns = [...new Set(rows.map((r) => r.n))].sort((a, b) => a - b);
  const X = (n) => margin.left + (Math.log(n) / Math.log(ns.at(-1))) * (w - margin.left - margin.right);
  const Y = (v) => h - margin.bottom - ((v - lo) / (hi - lo)) * inner;
  let marks = "";
  for (let k = 0; k < 5; k++) {
    const v = lo + ((hi - lo) * k) / 4,
      y = Y(v);
    marks +=
      line(margin.left, y, w - margin.right, y) +
      textAt(margin.left - 8, y + 4, fixed(v, hi > 3 ? 1 : hi < 0.5 ? 3 : 2), "tick", "end");
  }
  marks += line(X(15), margin.top, X(15), h - margin.bottom, "vguide");
  let prior = -100;
  for (const n of ns) {
    const x = X(n);
    if (
      (x - prior < 30 && n !== 15) ||
      (n !== 15 && Math.abs(x - X(15)) < 30) ||
      (n !== ns.at(-1) && Math.abs(X(ns.at(-1)) - x) < 29)
    )
      continue;
    marks += textAt(x, h - 10, String(n), n === 15 ? "direct" : "tick");
    prior = x;
  }
  for (const [model, cls] of [
    [tasks[state.task].control, "stat"],
    ["forest", "alt"],
    ["tabpfn", "main"],
  ]) {
    const samples = rows.filter((r) => r.model === model).sort((a, b) => a.n - b.n);
    const coords = samples.map((r) => [X(r.n), Y(r.loss)]);
    marks += path(coords, "curve " + cls);
    marks += coords.map(([x, y], i) => point(x, y, samples[i].n === 15 ? 4.5 : 3, "node " + cls)).join("");
  }
  el.innerHTML = svg(w, h, `历史有效记录数与${tasks[state.task].loss}，横轴按对数比例排列`, marks);
}
function curves() {
  const t = tasks[state.task],
    rows = curveData();
  if (!rows.length) return "";
  const labels = [t.control, "forest", "tabpfn"],
    modelNames = labels.map((m) => labelModel(m, state.task));
  const keys = [...new Set(rows.map((r) => r.n))].sort((a, b) => a - b);
  const cells = keys.map((n) => {
    const group = rows.filter((r) => r.n === n);
    return [
      n + " 条",
      comma(group[0].homes),
      ...labels.map((m) => fixed(group.find((r) => r.model === m).loss, t.places)),
    ];
  });
  const toggle =
    group().scores.matched && ["start", "setpoint"].includes(state.task)
      ? tabs(
          "curve",
          { curves: "从第 1 条开始", matched: "固定测试日期" },
          state.curve,
          "学习曲线窗口",
          "compact",
        )
      : "";
  return `<section class="panel lower">
 ${section("多看几条记录，误差会变小吗？", t.loss + (t.unit ? "（" + t.unit.trim() + "）" : "") + " · 横轴为历史条数，采用对数刻度", toggle)}
 <div class="key"><span class="dot stat">${modelNames[0]}</span><span class="dot alt">随机森林</span><span class="dot main">TabPFN</span></div>
 <div class="figure" data-plot="curve"></div>
 ${hint(state.curve === "matched" ? "同一户都在第 100 条之后测试，分别取最近 1 至 100 条历史。每种样本量都用相同的未来 14 条。" : "每个点用前 N 条预测随后 14 条。时间和可评家庭会随 N 变化。此处按固定种子抽取至多 256 户，与主实验的家庭数可能不同。")}
 <details><summary>各样本量的误差和可评家庭数</summary>${table(["历史", "户数", ...modelNames], cells)}${csvButton("curve")}</details>
 </section>`;
}
const armLabels = {
  minimal: "仅室温",
  core: "基础 5 项",
  rich: "人工 22 项",
  select: "Qwen 选取",
  create: "Qwen 组合",
  checked: "首轮复核后",
  novel: "禁止重复候选",
  checked_novel: "限制重复并复核",
  oracle: "隐藏变量参照",
};
function diagnostics() {
  const g = group(),
    t = tasks[state.task];
  if (!["start", "setpoint"].includes(state.task)) return "";
  const feat = (g.scores.features || []).filter((r) => r.task === state.task);
  const whole = (g.scores.breadth || []).filter((r) => r.task === state.task && r.features === "whole");
  const width = (g.scores.width || []).filter((r) => r.task === state.task);
  const stress = (g.scores.challenge || []).filter((r) => r.task === state.task);
  const models = ["linear", "forest", "tabpfn"];
  const labels = ["输入条件", "户数", ...models.map((m) => names[m])];
  const pivot = (rows, arms, field = "features") =>
    table(
      labels,
      Object.entries(arms)
        .filter(([k]) => rows.some((r) => r[field] === k))
        .map(([k, v]) => {
          const lines = rows.filter((r) => r[field] === k);
          return [
            v,
            lines[0].homes,
            ...models.map((m) => fixed(lines.find((r) => r.model === m)?.loss, t.places)),
          ];
        }),
    );
  return `<section class="panel lower">
 ${section("全屋信号该选哪些？", "每户 15 条 · " + t.loss + (t.unit ? "（" + t.unit.trim() + "）" : "") + " · 越低越好")}
 ${feat.length ? pivot([...feat, ...whole], { ...armLabels, whole: "基础 + 全屋读数" }) : ""}
 ${g.breadth ? breadthDetails(g.breadth) : ""}
 ${hint("Qwen 根据采样字段含义提出特征，在独立试验组中筛选、复核。隐藏变量参照仅用于诊断，真实助手无法获得。各臂的训练日与测试日配对。")}
 ${width.length ? `<details><summary>输入字段从 1 项增加到 25 项</summary>${pivot(width, { k1: "1 项", k2: "2 项", k3: "3 项", k5: "5 项", k8: "8 项", k10: "10 项", extra5: "5 项 + 5 个其他读数", extra10: "5 项 + 10 个其他读数", extra20: "5 项 + 20 个其他读数", rich: "人工 22 项" })}</details>` : ""}
 ${
   stress.length
     ? `<details><summary>纯随机干扰与传感器缺失</summary>${pivot(
         stress.filter((r) => r.group === "stress"),
         {
           clean: "原始采样",
           noise_5: "加 5 列随机数",
           noise_10: "加 10 列随机数",
           noise_20: "加 20 列随机数",
           "missing_0.1": "额外缺失 10%",
           "missing_0.3": "额外缺失 30%",
         },
         "arm",
       )}</details>`
     : ""
 }
 ${
   state.task === "setpoint" && stress.length
     ? `<details><summary>已经知道模式时，混合 15 次和同模式 15 次的区别</summary>${["cool", "heat"]
         .map(
           (m) =>
             `<h3>${modes[m]}</h3>${pivot(
               stress.filter((r) => r.group === m),
               { mixed: "最近 15 次", specific: "同模式 15 次" },
               "arm",
             )}`,
         )
         .join(
           "",
         )}${hint("仅纳入该模式下集齐 29 次有效设温的家庭。用相同的之后 14 次同模式操作评分。")}${uniqueHistories()}</details>`
     : ""
 }
 </section>`;
}
function compareView() {
  const g = group(),
    timing = g.audit.timing;
  const total = g.scores.main.find((m) => m.task === state.task).homes;
  return (
    hero(
      "01",
      "15 条记录，能学到什么？",
      `${comma(total)} 户各自用前 15 条有效记录学习，预测同一家庭随后 14 条。${state.cohort === "blind" ? "本组改变了天气、个人偏好生成方式和采样故障率。" : "每户独立学习，训练与测试按时间分开。"}`,
      `<div class="margin-note"><b>${timing.target_day}</b> 天<br><span>攒齐 15 次设温的中位时间</span></div>`,
    ) +
    tabs(
      "task",
      Object.fromEntries(Object.entries(tasks).map(([k, v]) => [k, v.name])),
      state.task,
      "预测任务",
      "tasks",
    ) +
    ranking() +
    populationView() +
    strata() +
    jointView() +
    curves() +
    diagnostics()
  );
}
