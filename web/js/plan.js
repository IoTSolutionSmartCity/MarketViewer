/* AI 投资方案: market view, volume, switchable timing plans on the chart, hedged structures, order prefill. */
MV.planPanel = (root, opts) => {
  const { code, k } = opts;
  const DIR = { up: ["看涨", "up"], down: ["看跌", "down"], range: ["震荡", ""], unclear: ["不明", "amber"] };
  const CONF = { high: "把握高", medium: "把握中", low: "把握低" };
  const LEVEL = { standard: "标准仓位", light: "轻仓", none: "不开新仓" };
  const STEPS = [
    [0, "整理K线、指标和走势状态"], [2, "回测择时方案（前 70% 选、后 30% 验）"], [5, "读取期权到期日、期权链和报价"],
    [9, "计算仓位结构、对冲成本和情景盈亏"],
  ];
  if (MV.state.status && MV.state.status.ai_ready) STEPS.push([12, "AI 正在分析（通常 1-2 分钟）"]);
  let res = null;
  let planSel = null;
  let structSel = null;
  let timer = null;

  const head = (extra = "") => `<div class="card-head"><h2>投资方案</h2>
    <span class="sub">方向判断 + 买卖规则 + 买多少 + 怎么执行</span><span class="grow"></span>${extra}</div>`;

  const idle = () => {
    root.innerHTML = head() + `<div class="plan-empty">
      <p>把这只股票的走势、成交量、波动、全部买卖方案的历史测试、期权报价和你的持仓放在一起，给出一份完整的做法：</p>
      <ul><li>现在偏涨、偏跌还是来回震荡，把握多大</li><li>按哪套买卖规则操作（可以在几个候选之间切换，买卖点会画到图上）</li>
      <li>买多少、怎么买：只买股票，还是再加一份期权当保险，或者先不动</li><li>亏到哪里要卖、涨到哪里可以卖、出现什么情况说明判断错了</li></ul>
      <button class="primary" id="planGo">✦ 生成投资方案</button>
      <span class="small muted">${MV.state.status && MV.state.status.ai_ready ? "使用设置页里的 AI 模型" : "还没设置 AI，会按程序里的固定规则给方案。<a href='#/settings'>去设置 AI</a>"}</span></div>`;
    MV.$("#planGo", root).onclick = run;
  };

  const loading = () => {
    const started = Date.now();
    const paint = () => {
      const sec = (Date.now() - started) / 1000;
      const box = MV.$("#planSteps", root);
      if (!box || !document.body.contains(root)) { clearInterval(timer); return; }
      box.innerHTML = STEPS.map(([at, text], i) => {
        const next = STEPS[i + 1] ? STEPS[i + 1][0] : Infinity;
        const cls = sec >= next ? "done" : sec >= at ? "now" : "";
        return `<li class="${cls}">${cls === "done" ? "✓" : cls === "now" ? '<span class="spinner"></span>' : "·"} ${MV.esc(text)}</li>`;
      }).join("") + `<li class="muted small">已用 ${Math.floor(sec)} 秒</li>`;
    };
    root.innerHTML = head() + `<ol class="plan-steps" id="planSteps"></ol>`;
    paint();
    clearInterval(timer);
    timer = setInterval(paint, 500);
  };

  const run = async () => {
    loading();
    try {
      res = await MV.api("/api/ai/plan", { body: { code } });
      clearInterval(timer);
      if (document.body.contains(root)) paint();
    } catch (error) {
      clearInterval(timer);
      root.innerHTML = head() + `<p class="error">${MV.esc(error.message)}</p><button id="planGo">重试</button>`;
      MV.$("#planGo", root).onclick = run;
    }
  };

  const money = (x, cur) => (x === null || x === undefined ? "—" : `${MV.num(x, 0)} ${cur}`);

  const payoff = (s, price) => {
    const pts = s.curve || [];
    if (!pts.length) return "";
    const w = 300, h = 120, pad = 14;
    const ys = pts.map((p) => p.pnl);
    let lo = Math.min(0, ...ys), hi = Math.max(0, ...ys);
    if (hi === lo) { hi += 1; lo -= 1; }
    const X = (m) => pad + ((m + 0.35) / 0.7) * (w - pad * 2);
    const Y = (v) => 8 + (1 - (v - lo) / (hi - lo)) * (h - 22);
    const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p.move).toFixed(1)},${Y(p.pnl).toFixed(1)}`).join("");
    const area = `${d}L${X(0.35)},${Y(0)}L${X(-0.35)},${Y(0)}Z`;
    const id = `pf${Math.random().toString(36).slice(2, 8)}`;
    const vline = (move, label, color) => (move < -0.35 || move > 0.35 ? "" :
      `<line x1="${X(move)}" x2="${X(move)}" y1="6" y2="${h - 14}" stroke="${color}" stroke-dasharray="3 3"/><text x="${X(move)}" y="${h - 3}" text-anchor="middle" class="pl" fill="${color}">${label}</text>`);
    return `<svg class="payoff" viewBox="0 0 ${w} ${h}">
      <defs><clipPath id="${id}u"><rect x="0" y="0" width="${w}" height="${Y(0)}"/></clipPath><clipPath id="${id}d"><rect x="0" y="${Y(0)}" width="${w}" height="${h}"/></clipPath></defs>
      <path d="${area}" fill="var(--up)" opacity=".18" clip-path="url(#${id}u)"/><path d="${area}" fill="var(--down)" opacity=".18" clip-path="url(#${id}d)"/>
      <line x1="${pad}" x2="${w - pad}" y1="${Y(0)}" y2="${Y(0)}" stroke="#3a4658"/>
      ${vline(0, "现价", "#7d8a9b")}${s.floor ? vline(s.floor / price - 1, `保护 ${s.floor}`, "var(--cyan)") : ""}${s.cap ? vline(s.cap / price - 1, `封顶 ${s.cap}`, "var(--amber)") : ""}
      <path d="${d}" fill="none" stroke="var(--text)" stroke-width="1.6"/>
      <text x="${pad}" y="${h - 3}" class="pl">-35%</text><text x="${w - pad}" y="${h - 3}" text-anchor="end" class="pl">+35%</text></svg>`;
  };

  const structCard = (s, ctx, plan, rule) => {
    const cur = ctx.currency;
    const legs = s.legs.length ? s.legs : s.sell_legs || [];
    const tags = (s.id === plan.structure.id ? `<span class="tag sim">${res.ai ? "AI 选择" : "建议"}</span>` : "")
      + (res.ai && s.id === rule.structure.id ? `<span class="tag violet">程序规则</span>` : "") + (s.liquid ? "" : `<span class="tag amber" data-tip="有期权腿的未平仓量少于 100、没有买价，或买卖价差超过 15%。成交可能吃亏。">流动性差</span>`);
    const pick = (move) => s.scenarios.find((x) => Math.abs(x.move - move) < 1e-9);
    return `<div class="sx-main">
      <div class="sx-title"><b>${MV.esc(s.name)}</b>${tags}</div>
      <p class="small muted">${MV.esc(s.fits)} · ${MV.esc(s.basis)}</p>
      ${legs.length ? `<table class="g-table legs"><thead><tr><th>动作</th><th>合约</th><th class="num">数量</th><th class="num">价格</th><th class="num">金额</th><th></th></tr></thead><tbody>
        ${legs.map((l, i) => `<tr><td class="${l.side === "BUY" ? "up" : "down"}">${l.side === "BUY" ? "买入" : "卖出"}</td>
          <td>${l.kind === "STOCK" ? `正股 ${MV.esc(l.code)}` : `${l.kind === "CALL" ? "认购" : "认沽"} ${MV.esc(String(l.strike))} · ${MV.esc(l.expiry)}（${l.days} 天）<div class="mono small muted">${MV.esc(l.code)}${l.iv ? ` · IV ${(l.iv * 100).toFixed(0)}%` : ""}${l.delta !== null && l.delta !== undefined ? ` · Δ ${MV.num(l.delta, 2)}` : ""}</div>`}</td>
          <td class="num">${MV.num(l.qty, 0)}${l.kind === "STOCK" ? " 股" : " 张"}</td><td class="num">${MV.num(l.price, 3)}</td><td class="num">${MV.num(l.amount, 0)}</td>
          <td><button class="sm" data-leg="${i}" data-tip="把这条腿填进右侧下单框，预览后再确认。">填入下单</button></td></tr>`).join("")}</tbody></table>` : `<p class="muted small">不需要下单。</p>`}
      <div class="sx-metrics">
        <div><span class="k">期权净${s.premium >= 0 ? "支出" : "收入"}</span><b>${money(Math.abs(s.premium), cur)}</b></div>
        <div><span class="k" data-tip="期权净支出 ÷ 正股市值。年化 = 按剩余天数折算成一年的成本。">对冲成本 ⓘ</span><b>${s.hedge_cost_pct ? MV.pct(s.hedge_cost_pct, 2, false) : "—"}${s.hedge_cost_annual ? ` <span class="muted">年化 ${MV.pct(Math.abs(s.hedge_cost_annual), 1, false)}</span>` : ""}</b></div>
        <div><span class="k">保护价</span><b class="cyan">${s.floor ? MV.num(s.floor, 2) + (s.floor_until ? ` → ${s.floor_until}` : "") : "—"}</b></div>
        <div><span class="k">封顶价</span><b class="amber">${s.cap ? MV.num(s.cap, 2) : "不封顶"}</b></div>
        <div><span class="k">盈亏平衡</span><b>${s.breakeven ? MV.num(s.breakeven, 3) : "—"}</b></div>
        <div><span class="k">最大亏损</span><b class="down">${s.max_loss !== null && s.max_loss !== undefined ? money(s.max_loss, cur) : "见右图"}</b></div>
      </div>
      ${s.note ? `<p class="small amber">${MV.esc(s.note)}</p>` : ""}
    </div>
    <div class="sx-side">
      ${payoff(s, ctx.price)}
      <div class="sx-scen">${[-0.2, -0.1, 0.1, 0.2].map((m) => { const x = pick(m); return x ? `<div><span class="k">到期${m > 0 ? "涨" : "跌"} ${Math.abs(m * 100)}%</span><b class="${MV.cls(x.pnl)}">${MV.num(x.pnl, 0)}</b></div>` : ""; }).join("")}</div>
      <p class="small muted">到期时的盈亏（${cur}），期权按内在价值，不含手续费。</p>
    </div>`;
  };

  const showPlan = async (p, why = "") => {
    planSel = p ? p.id : null;
    MV.$$(".pl-tab", root).forEach((b) => b.classList.toggle("on", b.dataset.id === (planSel || "wait")));
    const box = MV.$("#plDetail", root);
    if (!p) {
      box.innerHTML = `<p class="muted small">观望：不按任何择时方案操作，等更清楚的信号。${MV.esc(why)}</p>`;
      opts.onMarks(null);
      return;
    }
    const t = p.test || {};
    box.innerHTML = `<div class="pl-stats">
        <div><span class="k" data-tip="把历史分成两段：前 70% 用来挑规则，后 30% 规则没见过，用来检验。后 30% 还赚钱才值得信。">后 30% 收益 ⓘ</span><b class="${MV.cls(t.ret)}">${MV.pct(t.ret, 1)}</b></div>
        <div><span class="k">笔数 / 胜率</span><b>${MV.num(t.n, 0)} / ${MV.pct(t.win_rate, 0, false)}</b></div>
        <div><span class="k" data-tip="照这套规则做，账面资金从最高点往下掉得最多的一次。越小越安稳。">最大回撤 ⓘ</span><b class="down">${MV.pct(t.max_dd, 1, false)}</b></div>
        <div><span class="k">前 70% 收益</span><b class="${MV.cls(p.train && p.train.ret)}">${MV.pct(p.train && p.train.ret, 1)}</b></div>
        <div><span class="k">现在</span><b class="${p.open ? "up" : ""}">${MV.esc(p.now)}</b></div>
      </div>
      ${why ? `<p class="small">${MV.esc(why)}</p>` : ""}
      <div class="row"><span class="small muted" id="plMarkNote">${k === "1d" ? "正在把买卖点画到图上…" : "图上现在不是日线，切到日线才能对上这些买卖点。"}</span><span class="grow"></span>
        <button class="sm" id="plAnchor" data-tip="从现在开始跟踪：如果按这个方案操作能赚多少。">⚓ 加锚点</button>
        <a class="btn sm ghost" href="#/lab?code=${encodeURIComponent(code)}&k=1d">在模拟器里看</a></div>`;
    MV.$("#plAnchor", root).onclick = () => opts.addAnchor(p.spec, res.ai ? "ai" : "rule", `AI 方案：${p.label}`);
    if (k !== "1d") return;
    try {
      const detail = await MV.api("/api/lab/plan", { body: { code, k: "1d", spec: p.spec } });
      if (planSel !== p.id) return;
      opts.onMarks(detail.markers, p.label);
      const note = MV.$("#plMarkNote", root);
      if (note) note.textContent = `图上的买卖箭头已切换为「${p.label}」（全部历史，共 ${detail.trades.length} 笔）。`;
    } catch (error) { MV.toast(error.message, true); }
  };

  const showStruct = (sid) => {
    structSel = sid;
    const ctx = res.context;
    const s = ctx.structures.find((x) => x.id === sid) || ctx.structures[0];
    MV.$$(".sx-tab", root).forEach((b) => b.classList.toggle("on", b.dataset.id === s.id));
    const box = MV.$("#sxDetail", root);
    box.innerHTML = structCard(s, ctx, res.plan, res.rule);
    const legs = s.legs.length ? s.legs : s.sell_legs || [];
    MV.$$("[data-leg]", box).forEach((b) => b.onclick = () => {
      const l = legs[Number(b.dataset.leg)];
      opts.fillOrder({ code: l.code, side: l.side, qty: l.qty, price: l.price, option: l.kind !== "STOCK" });
    });
  };

  const paint = () => {
    const ctx = res.context;
    const plan = res.plan;
    const rule = res.rule;
    const mv = plan.market_view;
    const [dirName, dirCls] = DIR[mv.direction] || DIR.unclear;
    const struct = ctx.structures.find((s) => s.id === plan.structure.id) || ctx.structures[ctx.structures.length - 1];
    const plans = ctx.plans || [];
    const byId = Object.fromEntries(plans.map((p) => [p.id, p]));
    const alt = Object.fromEntries((plan.timing.alternatives || []).map((a) => [a.id, a.switch_when]));
    const order = [plan.timing.primary, ...Object.keys(alt), ...plans.map((p) => p.id)].filter((id, i, arr) => id && arr.indexOf(id) === i);
    const acct = ctx.account || {};
    const agree = res.agree || {};
    const ruleDir = (DIR[rule.market_view.direction] || DIR.unclear)[0];
    const ex = plan.execution || {};
    root.innerHTML = head(`${res.ai ? `<span class="tag violet">${MV.esc(res.model)}</span>` : `<span class="tag">程序规则</span>`}
        <span class="small muted">${MV.ago(res.created)} · 用时 ${res.seconds} 秒</span>
        <button class="sm ghost" id="planPrompt" data-tip="查看发给 AI 的完整提示词，可复制到其他 AI。">提示词</button>
        <button class="sm" id="planGo">↻ 重新分析</button>`) + `
      ${(res.issues || []).map((x) => `<div class="banner">${MV.esc(x)}</div>`).join("")}
      <div class="verdict">
        <div class="v-dir ${dirCls}">${dirName}</div>
        <div class="v-main">
          <div class="v-tags"><span class="tag">${CONF[mv.confidence] || ""}</span>${mv.horizon ? `<span class="tag">${MV.esc(mv.horizon)}</span>` : ""}
            <span class="tag sim">${MV.esc(struct.name)}</span><span class="tag">${LEVEL[plan.position.level] || ""}</span>
            ${res.ai ? `<span class="small ${agree.direction ? "muted" : "amber"}" data-tip="程序用固定规则独立算出的方向和结构，用来交叉检查 AI。">${agree.direction ? "✓ 程序规则也判断为" : "⚠ 程序规则判断为"}「${ruleDir}」${agree.structure ? "，结构一致" : `，结构选「${MV.esc((ctx.structures.find((s) => s.id === rule.structure.id) || {}).name || "")}」`}</span>` : ""}</div>
          <div class="v-sum">${MV.esc(plan.summary)}</div>
        </div>
      </div>
      <div class="grid cols-2 plan-two">
        <div class="pv-box"><h3 data-tip="绿色是支持上涨的理由，红色是支持下跌的理由。哪边多、哪边硬，方向就偏哪边。">看涨和看跌的理由 ⓘ</h3>
          <ul class="pv-list">${(mv.bull_points || []).map((x) => `<li class="bull">${MV.esc(x)}</li>`).join("")}${(mv.bear_points || []).map((x) => `<li class="bear">${MV.esc(x)}</li>`).join("")}</ul></div>
        <div class="pv-box"><h3>成交量与波动 <span class="tag ${/上涨/.test(plan.volume_view.verdict) ? "up" : /下跌|背离/.test(plan.volume_view.verdict) ? "down" : ""}">${MV.esc(plan.volume_view.verdict)}</span></h3>
          <p class="small">${MV.esc(plan.volume_view.detail)}</p>
          <ul class="pv-list plain">${ctx.volume.lines.slice(1, 4).map((x) => `<li>${MV.esc(x)}</li>`).join("")}${ctx.volatility.lines.slice(0, 2).map((x) => `<li>${MV.esc(x)}</li>`).join("")}</ul></div>
      </div>
      <div class="pv-box"><h3>买卖规则 <span class="small muted">什么时候买、什么时候卖。点一下切换，图上的买卖点跟着变</span></h3>
        <div class="pl-tabs">
          ${order.map((id) => {
            const p = byId[id];
            if (!p && id !== "wait") return "";
            const badge = id === plan.timing.primary ? `<i class="b main">主选</i>` : alt[id] !== undefined ? `<i class="b alt">备选</i>` : "";
            return `<button class="pl-tab" data-id="${MV.esc(id)}">${badge}${MV.esc(p ? p.label : "观望")}${p ? ` <span class="${MV.cls(p.test.ret)}">${MV.pct(p.test.ret, 0)}</span>` : ""}</button>`;
          }).join("")}
          ${order.includes("wait") ? "" : `<button class="pl-tab" data-id="wait">观望</button>`}
        </div>
        <div id="plDetail"></div>
      </div>
      <div class="pv-box"><h3>买多少、怎么买 <span class="small muted">按${MV.esc(acct.label || "估算资金")}、总资产 ${MV.num(acct.equity, 0)} ${MV.esc(ctx.currency)} 计算${ctx.holding ? `；已持有 ${MV.num(ctx.holding, 0)} 股` : "；目前未持有"}</span></h3>
        ${ctx.options.ok ? "" : `<p class="small amber">期权：${MV.esc(ctx.options.note)}</p>`}
        <div class="sx-tabs">${ctx.structures.map((s) => `<button class="sx-tab" data-id="${s.id}">${s.id === plan.structure.id ? "★ " : ""}${MV.esc(s.name)}</button>`).join("")}</div>
        <div class="sx-detail" id="sxDetail"></div>
        ${plan.structure.why || plan.structure.hedge_logic ? `<div class="sx-why"><p><b>为什么：</b>${MV.esc(plan.structure.why)}</p>${plan.structure.hedge_logic ? `<p><b>对冲逻辑：</b>${MV.esc(plan.structure.hedge_logic)}</p>` : ""}</div>` : ""}
      </div>
      <div class="pv-box"><h3>执行计划</h3>
        <div class="exec">
          <div><span class="k">进场</span><p>${MV.esc(ex.entry)}</p></div>
          <div><span class="k">止损</span><p class="down">${MV.esc(ex.stop)}</p></div>
          <div><span class="k">止盈</span><p class="up">${MV.esc(ex.take_profit)}</p></div>
          <div><span class="k">仓位</span><p>${LEVEL[plan.position.level] || ""}：${MV.esc(plan.position.why)}</p></div>
        </div>
        ${(ex.invalidation || []).length ? `<p class="small amber"><b>判断错了的信号：</b>${ex.invalidation.map(MV.esc).join("；")}</p>` : ""}
        ${plan.if_holding ? `<p class="small"><b>如果已经持有：</b>${MV.esc(plan.if_holding)}</p>` : ""}
        ${(plan.risks || []).length ? `<ul class="pv-list plain risk">${plan.risks.map((x) => `<li>${MV.esc(x)}</li>`).join("")}</ul>` : ""}
      </div>
      ${res.raw ? `<details class="small"><summary class="muted">AI 原始输出</summary><pre class="raw">${MV.esc(res.raw)}</pre></details>` : ""}
      ${MV.banner("这是基于历史数据和当前报价的分析，不是对未来的保证。期权可能在到期时归零；下单前请自己确认。")}`;
    MV.$("#planGo", root).onclick = run;
    MV.$("#planPrompt", root).onclick = () => MV.showPrompt(res.prompt);
    MV.$$(".pl-tab", root).forEach((b) => b.onclick = () => {
      const id = b.dataset.id;
      const why = id === plan.timing.primary ? plan.timing.why : alt[id] ? `切换条件：${alt[id]}` : "";
      showPlan(byId[id] || null, why);
    });
    MV.$$(".sx-tab", root).forEach((b) => b.onclick = () => showStruct(b.dataset.id));
    showStruct(structSel || plan.structure.id);
    const first = byId[plan.timing.primary] || null;
    showPlan(first, plan.timing.why);
  };

  (async () => {
    idle();
    try {
      const last = await MV.api(`/api/ai/plan?code=${encodeURIComponent(code)}`);
      if (!last.empty && document.body.contains(root)) { res = last; paint(); }
    } catch (_e) { /* keep idle */ }
  })();
  return { run };
};

MV.showPrompt = (prompt) => {
  const wrap = document.createElement("div");
  wrap.className = "g-wrap";
  wrap.innerHTML = `<div class="g-shade"></div><aside class="g-drawer wide" role="dialog" aria-label="提示词">
    <div class="g-head"><div><div class="g-kicker">发给 AI 的完整内容</div><h2>投资方案提示词</h2></div><span class="grow"></span>
      <button class="sm" id="pCopy">复制全部</button><button class="sm ghost" id="pClose" aria-label="关闭">✕</button></div>
    <div class="g-body"><h4>系统提示（规则）</h4><pre class="raw">${MV.esc(prompt.system)}</pre><h4>用户提示（资料 + 决策规则 + 输出格式）</h4><pre class="raw">${MV.esc(prompt.user)}</pre></div></aside>`;
  document.body.appendChild(wrap);
  const close = () => wrap.remove();
  wrap.querySelector(".g-shade").onclick = close;
  wrap.querySelector("#pClose").onclick = close;
  wrap.querySelector("#pCopy").onclick = async () => {
    try { await navigator.clipboard.writeText(prompt.full); MV.toast("已复制"); } catch (_e) { MV.toast("复制失败", true); }
  };
};
