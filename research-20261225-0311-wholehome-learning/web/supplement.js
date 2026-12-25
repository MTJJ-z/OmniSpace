const collectionLabels = {
  telemetry: "传感器与设备",
  calendar: "日历或电价",
  profile: "家庭配置",
  health: "网关状态",
};
const labelsForUnits = {
  bool: "是 / 否",
  zone: "区域编号",
  mode: "模式编号",
  index: "序号",
  count: "数量",
  level: "档位",
  CNY: "元",
  "CNY/kWh": "元/kWh",
};
function fieldName(key, device, attribute) {
  return key === "home.battery.flow" ? "充放电功率" : attributes[attribute] || attribute;
}
function allFields() {
  const filter = ($("#field-search")?.value || "").trim().toLocaleLowerCase();
  const list = group().directory.fields;
  return list
    .map((c) => ({
      ...c,
      zone_name: rooms[c.room],
      device_name: deviceName[c.device],
      attribute_name: fieldName(c.channel, c.device, c.attribute),
    }))
    .filter((c) =>
      [c.channel, c.zone_name, c.device_name, c.attribute_name, c.unit]
        .join(" ")
        .toLowerCase()
        .includes(filter),
    );
}
function updateFields() {
  const fields = allFields(),
    tableBody = $("#field-body");
  if (!tableBody) return;
  $("#field-size").textContent = comma(fields.length) + " 项";
  tableBody.innerHTML =
    fields
      .map(
        (c) => `<tr>
   <th scope="row">${c.zone_name}　${c.device_name} · ${c.attribute_name}<small>${esc(c.channel)}</small></th>
   <td>${collectionLabels[c.source]}</td><td>${labelsForUnits[c.unit] || esc(c.unit)}</td>
   <td>${comma(c.homes)}</td><td>${comma(c.varying_homes)}</td><td>${c.period_minutes} 分</td>
   <td>${comma(c.observed)}</td><td>${pct(c.missing, 2)}</td></tr>`,
      )
      .join("") || '<tr><td colspan="8">没有匹配的采样字段。可以试试“厨房”或“空调”。</td></tr>';
}
function fieldCatalog() {
  const g = group(),
    d = g.directory;
  return `<section class="panel lower">
  ${section("全屋都采了哪些信号？", comma(d.points) + " 条实际读数，不含网关状态。记录了 " + comma(d.edges.person) + " 条模拟个人指令和 " + comma(d.edges.device) + " 条设备状态变化。", csvButton("fields", "导出所选字段"))}
  <div class="filter"><label for="field-search">按房间、设备或字段搜索</label>
  <input type="search" id="field-search" placeholder="例如 浴霸、温度、pv" autocomplete="off"><span id="field-size" role="status"></span></div>
  <div class="scroll inspector" tabindex="0" aria-label="全屋采样目录">
  <table><thead><tr>${["区域 / 信号", "来源", "单位", "安装户数", "有变化户数", "周期", "有效读数", "缺测率"].map((t) => `<th scope="col">${t}</th>`).join("")}</tr></thead><tbody id="field-body"></tbody></table></div>
  ${hint("缺测率按已安装设备的计划采样次数计算。未安装的设备和非采样时刻不算丢包。有变化户数指同一家庭在观测期内出现过不同值。家庭月预算在户内固定。")}
  </section>`;
}

function strata() {
  const g = group();
  if (state.task !== "setpoint") return "";
  const rows = g.personal.filter((r) => r.task === "setpoint" && r.control === "median");
  const find = (model, group) => rows.find((r) => r.model === model && r.group === group);
  const all = find("tabpfn", "all");
  const names = { one_mode: "仅一种模式", both_modes: "两种模式都有", all: "全部家庭" };
  const pivot = (data, labels) =>
    table(
      ["前 15 条的模式", "户数", "中位数", "TabPFN", "TabPFN 胜出户占比"],
      Object.entries(labels).map(([k, label]) => {
        const tab = data.find((r) => r.group === k && r.model === "tabpfn"),
          control = data.find((r) => r.group === k && r.model === "median");
        return [label, comma(tab.homes), fixed(control.loss, 3), fixed(tab.loss, 3), pct(tab.win)];
      }),
    );
  const local = {
    median: "个人中位数",
    indoor5: "室温最接近的 5 次",
    mode_median: "按冷暖模式取中位数",
    routed: "按历史模式数选模型",
    forest: "随机森林",
    tabpfn: "TabPFN",
  };
  const rep = g.replication.filter(
    (r) => r.task === "setpoint" && r.control === "tabpfn" && r.group === "all",
  );
  return `<section class="panel lower">
 ${section("哪些家庭的设温预测改善了？", "对每户分别计算 14 次设温的平均绝对误差（°C），误差更低的一方胜出。")}
 <div class="strip">${fact("TabPFN 胜出", pct(all.win), "与个人中位数比较") + fact("两者持平", pct(all.tie), "误差差值不超过百万分之一度") + fact("个人中位数胜出", pct(1 - all.win - all.tie), "按户比较")}</div>
 ${pivot(rows, names)}
 ${hint("根据训练期真实手动操作中的冷暖模式分组。做设温预测时，不会提前知道当天模式。")}
 <details><summary>后来首次换模式时，误差有多大？</summary>
 ${pivot(rows, { same_mode: "前后同模式", new_mode: "以后出现新模式" })}
 ${hint("此处只拆分训练期仅有一种模式的家庭。事后用测试期的模式解释误差，不能预先据此挑选模型。")}</details>
 ${
   rep.length
     ? `<details><summary>在 ${comma(rep[0].homes)} 户新家庭上复验更简单的统计方法</summary>
 ${table(
   ["方法", "平均误差", "取整后 ±1°C", "减去 TabPFN", "配对 95% 区间"],
   Object.entries(local).map(([k, label]) => {
     const v = rep.find((v) => v.model === k);
     return [
       label,
       fixed(v.loss, 3),
       pct(v.hit),
       k === "tabpfn" ? "—" : signed(v.delta, 3),
       k === "tabpfn" ? "—" : "[" + signed(v.lower, 3) + ", " + signed(v.upper, 3) + "]",
     ];
   }),
 )}
 <p>另取相同生成机制、不同随机种子的家庭。事先固定以室温最接近的 5 次历史设温中位数对比 TabPFN，其他方法用作补充。各户都有 15 次历史，随后预测 14 次。</p>
 ${hint("分模式法按今天室温最接近的历史模式温度中位数选取冷暖，再取该模式的设温中位数。按历史模式数选模型时，两种模式都出现才用 TabPFN。后两种方法额外使用历史操作模式。")}
 </details>`
     : ""
 }</section>`;
}
function uniqueHistories() {
  const rows = group().extra.modes.filter((r) => ["median", "tabpfn"].includes(r.model));
  return `<h3>只看两种选法实际选出不同历史的家庭</h3>
 ${table(
   ["模式", "方法", "户数", "混合", "同模式", "同模式减混合", "95% 区间"],
   rows.map((r) => [
     modes[r.group],
     names[r.model],
     r.different,
     fixed(r.mixed, 3),
     fixed(r.specific, 3),
     signed(r.delta, 3),
     "[" + signed(r.lower, 3) + ", " + signed(r.upper, 3) + "]",
   ]),
 )}
 ${hint("这项事后分析只保留训练日期确实不同、预测日期相同的家庭。数值为设温平均绝对误差（°C）。")}`;
}

function coverageView() {
  const d = group().extra.coverage,
    labels = {
      no_cue: "缺少有效触发",
      no_approval: "无已批准方案",
      not_triggered: "未到触发条件",
      mode_miss: "冷暖不符",
      target_miss: "设温偏差",
      successful: "成功满足",
    };
  return `<section class="panel lower">
 ${section("哪些需求没有被自动化满足？", "固定查看简单统计方案，按全部 " + comma(d.natural) + " 次自然开机需求计算。")}
 <div class="pair-bars funnel">${Object.entries(labels)
   .map(
     ([k, v]) =>
       `<div><span>${v}</span><div class="track"><i style="width:${100 * d.share[k]}%"></i></div><b>${pct(d.share[k], d.share[k] < 0.01 ? 3 : 1)}</b><small>${comma(d.counts[k])} 次</small></div>`,
   )
   .join("")}</div>
 ${hint("每次需求只计入一项。无已批准方案包括首次评审结束前 " + comma(d.no_approval.before_review) + " 次、评审后尚未首次采用 " + comma(d.no_approval.before_accept) + " 次、停用后等待重新批准 " + comma(d.no_approval.after_stop) + " 次。另有 " + comma(d.unwanted) + " 次无需求却开机，单独统计。")}
 ${group().outcomes ? evidenceDetails(group().outcomes) : ""}
 </section>`;
}
function evidenceDetails(report) {
  const c = report.comparison,
    stages = report.statistics_stages,
    cal = report.statistics_screen_by_version;
  const dates = stages.offered.cumulative;
  const heads = { candidate: "形成候选", offered: "收到推送", approved: "用户接受", executed: "自动开机" };
  const intervals = {
    "80to90": "80% 至不足 90%",
    "90to100": "90% 至不足 100%",
    100: "100%",
    all: "全部版本",
  };
  return `<details><summary>第 15 天有多少户真的用上了自动化？</summary>
 ${table(
   ["截至", "形成候选", "收到推送", "用户接受", "自动开机"],
   dates.map((r, i) => [
     "第 " + r.day + " 天",
     ...Object.keys(heads).map((k) => pct(stages[k].cumulative[i].fraction)),
   ]),
 )}
 ${hint("全体 " + comma(report.households) + " 户中至少达到过该阶段一次的比例，按自然日累计。首次自动开机必须晚于首次同意。")}
 </details>
 <details><summary>外部证据全部支持，就一定能持续命中吗？</summary>
 ${table(
   ["推送前加权命中率", "版本数", "批准前 6 次", "批准后 6 次", "执行满 6 次的中位天数"],
   Object.entries(intervals)
     .filter(([k]) => cal[k])
     .map(([k, label]) => [
       label,
       comma(cal[k].n),
       pct(cal[k].before),
       pct(cal[k].after),
       cal[k].next_six_median_days + " 天",
     ]),
 )}
 ${hint("只分析简单统计方案中前后都具备足够记录的获批版本。两段均用模拟隐藏意愿核验，这里按版本等权，上方对照按家庭等权。小样本组不能代表长期表现。")}
 </details>
 <details><summary>TabPFN 与简单统计满足的是同一批需求吗？</summary>
 <div class="strip">${fact("共同命中", comma(c.both_hit) + " 次", "同一户同一天") + fact("仅简单统计命中", comma(c.only_statistics_hit) + " 次") + fact("仅 TabPFN 命中", comma(c.only_tabpfn_hit) + " 次")}</div>
 <p>共有 ${comma(c.more_for_statistics)} 户使用简单统计时命中次数更多，${comma(c.more_for_tabpfn)} 户使用 TabPFN 时更多，${comma(c.same_hit_count)} 户命中次数相同。两种方法共在 ${comma(c.both_on)} 个家庭日同时触发，其中 ${comma(c.different_command)} 个家庭日选择的指令不同。</p>
 ${hint("对照使用扩展后全部 " + comma(report.households) + " 户，逐日比较同一户在两条模拟分支上首次自动下发的模式与设温，统一按自然开机意愿评分。")}
 </details>`;
}
function impactView() {
  const g = group();
  if (state.plan === "statistics") return "";
  const extended = state.panel === "all" && g.extended.length;
  if (state.panel === "all" && !extended) return "";
  const effects = (extended ? g.extended.filter((r) => r.panel === "full") : g.extra.service).filter(
    (r) => r.plan === state.plan,
  );
  const labels = {
    accuracy: "执行命中率",
    coverage: "需求覆盖率",
    unwanted: "误开率",
    adoption: "用户采用率",
    savings_per_home: "净省操作次数 / 户",
    delta_cost: "电费变化 / 户",
  };
  return `<details><summary>${plans[state.plan]} 和简单统计相差多少？</summary>
 ${table(
   ["指标", "简单统计", "本方案", "差异", "配对 95% 区间"],
   effects.map((r) => {
     const rate = !["delta_cost", "savings_per_home"].includes(r.metric);
     const fmt = (v) => (rate ? pct(v) : fixed(v, 2));
     const diff = (v) => signed(v * (rate ? 100 : 1), 2);
     return [
       labels[r.metric],
       fmt(r.statistics),
       fmt(r.arm),
       diff(r.delta),
       "[" + diff(r.lower) + ", " + diff(r.upper) + "]",
     ];
   }),
 )}
 ${hint("差异为本方案减去简单统计，前四项单位为百分点。按户配对重采样，每次重新计算全组累计比率。净省操作不计审阅成本，电费按模拟电价计算，单位为元。")}
 </details>`;
}
