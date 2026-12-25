function planSummary() {
  const g = group(),
    set = state.panel === "common" ? g.common.plans : g.plans;
  const p = set[state.plan],
    c = p.counts,
    r = p.ratios,
    m = p.matched;
  const keys = Object.keys(plans).filter((k) => set[k]);
  const controls = tabs(
    "panel",
    {
      common: "原定 " + comma(g.common.panel.length) + " 户",
      all: g.extended.length ? "扩展至 " + comma(g.config.homes) + " 户" : "各组全部家庭",
    },
    state.panel,
    "家庭口径",
    "compact",
  );
  return `<section class="panel lower" id="policy-table">
  ${section("不同方法用起来怎么样？", "所有方案都只控制卧室空调。点击方法可以查看对应的方案记录。", controls)}
  ${table(
    ["方法", "家庭", "执行命中率", "需求覆盖率", "误开率", "用户采用率", "首次推送", "净省操作 / 户"],
    keys.map((k) => {
      const res = set[k],
        s = res.ratios;
      return [
        btn(plans[k], "plan", k, k === state.plan ? "row-pick active" : "row-pick"),
        comma(res.counts.homes),
        pct(s.accuracy),
        pct(s.coverage),
        pct(s.unwanted),
        pct(s.adoption),
        s.first_median == null ? "—" : s.first_median + " 天",
        fixed(s.savings_per_home, 1) + " 次",
      ];
    }),
  )}
  ${hint("命中要求开机意愿和模式一致，温度误差不超过 1°C。需求覆盖率的分母是全部自然开机需求。误开率的分母是自动开机次数。采用率仅以已展示的提案为分母。首次推送为有推送家庭的中位时间。")}
  <div class="strip">
   ${fact("自动执行", comma(c.actions) + " 次", comma(c.unwanted) + " 次无开机需求")}
   ${fact("用户采用", comma(c.adopted) + " / " + comma(c.exposed), comma(c.accept_update) + " 次接受更新")}
   ${fact("停用原方案", comma(c.reject_original + c.disable) + " 次", comma(c.disable) + " 次由用户主动停用")}
  </div>
  ${
    m.versions
      ? `<h3>同一版本通过审核前后</h3>
   <div class="pair-bars">${[
     ["批准前最后 6 次", m.before],
     ["批准后最初 6 次", m.after],
   ]
     .map(
       ([label, value]) =>
         `<div><span>${label}</span><div class="track"><i style="width:${value * 100}%"></i></div><b>${pct(value)}</b></div>`,
     )
     .join("")}</div>
   ${hint(`${m.homes} 户、${comma(m.versions)} 个版本，两段各取 6 次触发，均与隐藏意愿核对并按家庭等权。后减前为 ${signed((m.after - m.before) * 100, 1)} 个百分点，95% 区间为 [${signed(m.ci[0] * 100, 1)}, ${signed(m.ci[1] * 100, 1)}]。只纳入前后均有足够记录的版本。`)}`
      : ""
  }
  ${impactView()}
  <details><summary>用户选择、反馈缺失与能耗</summary>
   ${table(
     ["用户决定", "次数"],
     Object.entries(choices).map(([k, v]) => [v, comma(c[k])]),
   )}
   <p>${pct(r.missed_errors)} 的执行错误没有被外部反馈揭示。与纯手动情景相比，每户模拟用电变化 ${signed(r.delta_kwh, 2)} kWh，电费变化 ${signed(r.delta_cost, 2)} 元。</p>
   ${hint("一次手动开机与设温合计一条指令，关机另算一条。净省操作扣除改温和误开后的关机，不包含查看提案的时间。")}
   ${csvButton("plans")}
  </details>
 </section>`;
}
function trialView(trace, day, record) {
  const journal = trace.journal.filter((e) => e.day <= day);
  const current = journal.filter((e) => e.day === day);
  const opened = current.find((e) => e.kind === "candidate");
  const n = opened?.trial || record.trial;
  const list = n ? journal.filter((e) => e.trial === n) : [];
  const proposal = list.find((e) => e.kind === "candidate")?.draft;
  const offer = list.find((e) => e.kind === "offer")?.offer;
  const version = trace.versions.find((v) => v.number === record.version);
  const after = trace.versions.find((v) => v.number === record.next_version);
  const items = list.filter((e) => e.kind === "evidence").map((e) => e.item);
  const review = current.find((e) => e.kind === "review");
  const goal = catalog.rules[state.plan].gate || {};
  const half = goal.half_life || 21;
  let total = 0,
    good = 0;
  for (const item of items) {
    const w = item.weight * 2 ** ((item.day - day) / half);
    if (item.supports != null) {
      total += w;
      if (item.supports) good += w;
    }
  }
  const showPct = total ? pct(good / total) : "待验证";
  const activeBefore = version ? `V${version.number}　${ruleLabel(version.rule)}` : "当前没有已批准的自动化";
  return `<section class="panel">
  <div class="eyebrow">第 ${day + 1} 天　/　卧室空调</div>
  <div class="version-line"><span class="status">当日生效</span><h3>${activeBefore}</h3></div>
  <p>${record.action === "off" ? "系统未启动空调" : "系统启动" + actionLabel(record.action, record.target)}　·　住户${signs[record.origin]}${record.known_target ? " " + record.known_target + "°C" : ""}</p>
  ${
    proposal
      ? `<div class="rule-box">
   <div class="eyebrow">候选 #${n}　·　第 ${proposal.trained_through + 1} 天生成</div>
   <h2>${ruleLabel(proposal.rule)}</h2>
   <p>傍晚首次进入卧室时检查一次。训练依据包括 ${proposal.natural_days} 个自然决策日、${proposal.settings} 次同模式设温，可有重叠。</p>
   <div class="strip">${
     fact("外部证据命中率", showPct, "只看独立可评分事件") +
     fact("支持 / 反例权重", fixed(good, 1) + " / " + fixed(total - good, 1), "按本日折算") +
     fact("本户方案采用率", pct(record.adoption), "累计接受 / 展示")
   }</div>
   <div class="verdict">${offer ? (offer.replaces ? "提出更新" : "提出方案") : current.some((e) => e.kind === "expire") ? "本日证据不足，候选到期" : review ? "结束观察" : "后台观察中"}
   ${review ? " · 用户" + choices[review.choice] : ""}</div>
   ${review ? `<p>下个有效机会　${after ? "V" + after.number + " · " + ruleLabel(after.rule) : "保持手动控制"}</p>` : ""}
   <details><summary>输入字段与训练日期</summary><p class="codeflow">${esc(proposal.inputs.join(" · "))}</p><p>有效训练日　${proposal.origin_days.map((d) => d + 1).join("、")}</p></details>
   </div>
   ${
     items.length
       ? `<h3>候选依据</h3>${table(
           ["日期", "信号", "候选动作", "实际观察", "本日权重", "判断"],
           items
             .slice()
             .reverse()
             .map((v) => [
               btn("第 " + (v.day + 1) + " 天", "day", v.day, "row-pick"),
               signs[v.source],
               actionLabel(v.proposed.mode, v.proposed.target),
               actionLabel(v.observed.mode, v.observed.target),
               fixed(v.weight * 2 ** ((v.day - day) / half), 2),
               v.supports == null ? "仅比较" : v.supports ? "支持" : "反例",
             ]),
         )}
    ${hint("仅比较表示候选没有触发，只用于评估是否优于旧版。手动改温只为相同模式、相同条件的设温变更提供证据。系统自动开机后没有反馈的日子不计分。")}`
       : hint("该候选尚无可评分的外部证据。")
   }
  `
      : `<div class="rule-box"><h2>${review ? choices[review.choice] : "没有待审候选"}</h2>
    <p>${review ? "用户停用后需要重新积累个人记录。" : "系统继续记录外部行为。已批准的方案会保持有效，直至用户更新或停用。"}</p></div>`
  }
 </section>`;
}
function choicesList(trace, day) {
  const list = trace.journal.filter((e) => e.kind === "review");
  return `<aside class="panel history">
  ${section("全年用户选择", list.length + " 条 · 点选日期回放")}
  ${
    list.length
      ? list
          .map(
            (
              e,
            ) => `<button class="review ${e.day === day ? "chosen" : ""}" data-set="day" data-value="${e.day}">
  <span>第 ${e.day + 1} 天</span><b>${choices[e.choice]}</b>
  <small>${e.before ? "V" + e.before : "手动"} → ${e.after ? "V" + e.after : "手动"}</small></button>`,
          )
          .join("")
      : empty("本户没有用户选择记录")
  }
  <hr><p class="subtle">假设住户每天查看一次，作出选择但不给理由。日期索引包含全年结果，模型只看到当时已经发生的内容。</p>
  ${btn("回看这天的全屋状态 ↗", "tab", "home", "solid")}
 </aside>`;
}
function alternateReplies() {
  const c = group().branches,
    d = c.paths[state.reply];
  const options = Object.fromEntries(
    ["accept_update", "reject_update", "reject_original"].map((k) => [k, choices[k]]),
  );
  const selected = d.rule ? "V" + d.next_version + "　" + ruleLabel(d.rule) : "恢复手动控制";
  const follow = d.reviews[0];
  const cells = d.daily
    .slice(0, d.days)
    .map((x) => {
      const automatic = x.action !== "off";
      const type = automatic
        ? ["adjust", "quick_stop"].includes(x.observed)
          ? "adjust"
          : "auto"
        : x.observed === "manual"
          ? "manual"
          : "none";
      const label =
        "第 " +
        x.day +
        " 天 · " +
        (automatic ? "自动" + actionLabel(x.action, x.target) + " · " : "") +
        signs[x.observed];
      return `<span class="${type}" title="${esc(label)}" role="img" aria-label="${esc(label)}">${{ auto: "自", manual: "手", adjust: "改", none: "·" }[type]}</span>`;
    })
    .join("");
  return `<section class="panel lower" id="reply-case">
    ${section("同一条更新，换个选择会怎样？", "固定案例　" + c.home + " · 第 " + c.day + " 天 · 简单统计。只改当天答复，随后继续由模拟住户评审。", csvButton("reply", "导出后续轨迹"))}
    <div class="rule-pair"><p>原方案　${ruleLabel(c.prior)}</p><p>新提议　${ruleLabel(c.candidate)}</p></div>
    ${tabs("reply", options, state.reply, "模拟对更新的三种答复", "reply-tabs")}
    <div aria-live="polite"><h3>次日起　${selected}</h3>
    <div class="reply-strip">${cells}</div>
    ${hint("随后 " + d.days + " 天，从第 " + (c.day + 1) + " 天开始，每格一天。自为自动开机，改为自动开机后用户调节或关机，手为记录到的手动开机，圆点表示无已知开机记录。")}
    <div class="strip">${fact("自动开机", '<span id="reply-count">' + d.actions + "</span> 次") + fact("观察到手动开机", d.manual + " 次") + fact("自动开机后被纠正", d.adjusted + " 次")}</div>
    <p>${follow ? "用户接下来的选择在第 " + follow.day + " 天，" + choices[follow.reply] + "。" : "到观察期结束，用户没有再次评审或停用方案。"}</p></div>
    ${hint("原实验中的用户选择为“" + choices[c.original] + "”。此处为独立回放，切换选择只改变这一案例，汇总结果保持原样。")}
  </section>`;
}
function serviceView() {
  const d = houseDay();
  const g = catalog.rules[state.plan].gate || {};
  return (
    hero(
      "03",
      "系统验证规律，用户决定采用",
      `从 15 个同模式设温日开始，候选还需观察至少 ${g.validation_days || 7} 天、${g.minimum_predictions || 6} 次独立可评分预测，加权命中率达到 ${pct(g.min_precision || 0.8, 0)}。用户批准后才执行。`,
    ) +
    controls(d) +
    `<div class="journey">${trialView(d.plan, state.day, d.record)}${choicesList(d.plan, state.day)}</div>` +
    alternateReplies() +
    planSummary() +
    coverageView()
  );
}
function methodView() {
  const g = group(),
    a = g.audit,
    c = g.counts,
    tot = g.totals;
  const methods = [
    ["开机机会", c.tasks.start],
    ["手动设温", c.tasks.setpoint],
    ["完整启停", c.tasks.duration],
    ["确认达温", c.tasks.reach],
  ];
  return (
    hero(
      "04",
      "哪些记录能算作证据？",
      "所有家庭和住户都是程序生成的。只验证这套模拟机制中的学习行为，不代表真实家庭部署效果。",
    ) +
    `<div class="strip plain">${
      fact("家庭时点", comma(tot.frames), "每户每 10 分钟一帧") +
      fact("全屋采样字段", g.channels + " 项", "跨家庭并集，含设备在线状态") +
      fact("设备与操作事件", comma(tot.events), "遥测变化与手动指令分开")
    }</div>
 <div class="columns"><section class="panel">${section("有效记录的分母", "同一家庭、同一天、同一任务最多一条")}
 ${table(
   ["任务", "条数", "占家庭日"],
   methods.map(([t, n]) => [t, comma(n), pct(n / a.joined)]),
 )}
 <p>只认傍晚首次进入卧室且空调已关闭的机会。首次进入不确定、读数冲突或日志中断会弃权。完整观察到没有开机，对开机任务是一条负例，对设温不产生标签。</p>
 <p>自然行为由无自动化分支产生。按数据到达时间截取特征，填补缺测使用训练期中位数，之后的操作只用于评分。</p>
 <details><summary>未纳入的家庭日与达温记录</summary>
 ${table(
   ["触发检查", "家庭日"],
   Object.entries(c.eligibility).map(([k, v]) => [reason[k] || k, comma(v)]),
 )}
 ${table(
   ["达温观测", "家庭日"],
   Object.entries(c.reach_state).map(([k, v]) => [
     {
       unobserved: "无对应设温",
       reached: "到达目标",
       not_reached: "关机前未达温",
       interrupted: "干预或丢包",
       sensor_gap: "读数缺失",
       right_censored: "未观察到完整结束",
     }[k] || k,
     comma(v),
   ]),
 )}</details></section>
 <section class="panel">${section("采样与数据质量", "覆盖七个区域、全屋资源与室外环境")}
 ${table(
   ["指标", "计数"],
   [
     ["计划采样读数", comma(tot.scheduled)],
     ["损失读数", comma(tot.lost)],
     ["延迟时点", comma(tot.delayed)],
     ["离线时点", comma(tot.offline)],
     ["自然开机", comma(a.natural_starts)],
   ],
 )}
 <p>合成家庭有作息、来客、预算和偏好变化。盲测更换天气与行为生成机制，提高延迟、掉线和冲突频率，仍共享同一套房间与设备模拟。</p>
 <p>卧室空调在 10 分钟步长的简化热模型里运行。晨间重置室温扰动，保留墙温和账单影响。这不能替代真实设备联调或住户试用。</p>
 </section></div>
 ${fieldCatalog()}
 <section class="panel lower">${section("谁负责提出特征，谁负责检验？", "本地 Qwen3 1.7B · 固定词表与受限公式 · 分类或回归预测器")}
 <p>Qwen 从已知信号中选择和组合输入。独立试验组的前 60 户用于筛选，另外 40 户用于复核，仅统计具备所需记录的家庭。所有候选在生成盲测数据之前固定。</p>
 ${table(
   ["任务", "首次复核采用的字段或公式", "限制重复后的复核结果"],
   Object.keys(tasks).map((k) => [
     tasks[k].name,
     ...["checked", "checked_novel"].map((arm) => {
       const r = catalog.recipes[k][arm];
       return `<span class="codeflow">${esc([...r.fields, ...r.derived.map((f) => f.op + "(" + f.left + "," + f.right + ")")].join(" · "))}</span>`;
     }),
   ]),
   "wrap-table",
 )}
 <p>预测用本户历史。候选方案把学习结果转成单台空调的温度阈值、冷暖模式和固定设温。推送前的证据按时间衰减，用户采纳只增加采用次数。结果表里的命中率由独立模拟真值核验。</p>
 <p class="subtle">盲测前固定的主要比较为 TabPFN 对历史频率和设温中位数。区间按家庭配对重采样 2,000 次，显示第 2.5 至 97.5 百分位。其他模型、分组和条件比较用于探索。</p>
 <p class="codeflow">数据指纹　${g.source}</p>
 </section>`
  );
}
