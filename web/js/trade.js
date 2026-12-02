/* 交易: safety switches, auto rules, positions, open orders, order log, manual ticket. */
MV.pages.trade = async (view) => {
  const [status, book, rules, cfg, lib] = await Promise.all([
    MV.api("/api/status"), MV.api("/api/orders/open"), MV.api("/api/rules"), MV.api("/api/config"), MV.library(),
  ]);
  const t = status.trading;
  view.innerHTML = `
    <div class="page-head"><div><h1>交易</h1><div class="sub">当前 ${t.env === "REAL" ? "真实" : "模拟"}账户 · ${t.asset === "OPTION" ? "期权" : "股票"}。账户号码按代码的市场自动选。</div></div>
      <span class="grow"></span>${MV.envTag(t.env)}${MV.assetTag(t.asset)}<a class="btn sm" href="#/connect">切换模式</a></div>
    ${book.error ? `<p class="note" style="margin:0 0 12px;border-radius:8px">${MV.esc(book.error)}</p>` : ""}
    <div class="grid cols-3" style="margin-bottom:14px">
      <section class="card">
        <h2>当日亏损上限</h2>
        <form id="limitForm" class="row" style="margin-top:10px"><input name="daily_loss_limit" type="number" step="any" value="${MV.esc(cfg.daily_loss_limit || 0)}" style="width:130px"><button type="submit">保存</button></form>
        <p class="help" style="margin-top:8px">大于 0 之后自动交易才会运行。每个账户单独计算，按该账户自己的货币；任何一个账户当天亏到这条线，所有自动规则关闭，直到你手动恢复。读不到账户盈亏时，自动交易暂停。</p>
        <p style="margin:8px 0 0">今日盈亏（最差的账户）<b class="num ${MV.cls(t.today_pl)}">${MV.num(t.today_pl)}</b></p>
        ${t.auto_note ? `<p class="small amber" style="margin:6px 0 0">${MV.esc(t.auto_note)}</p>` : ""}
      </section>
      <section class="card">
        <h2>安全开关</h2>
        <div class="stack" style="gap:8px;margin-top:10px">
          <div class="spread"><span>真实账户</span>${t.env === "REAL" ? `<span class="tag real">使用中</span>` : `<span class="tag">未使用</span>`}</div>
          <div class="spread"><span data-tip="真实账户的自动交易是单独的第二道开关，每次启动都是关的。">真实自动交易 ⓘ</span>
            <button class="sm ${t.real_auto_enabled ? "danger" : ""}" id="realAuto">${t.real_auto_enabled ? "开 · 点击关闭" : "关"}</button></div>
          <div class="spread"><span>急停</span><span class="row">${t.killed ? `<span class="tag amber">生效</span><button class="sm" id="resumeKill">解除</button>` : `<span class="tag">未触发</span>`}</span></div>
          <div class="spread"><span>亏损停止</span><span class="row">${t.loss_stopped ? `<span class="tag amber">生效</span><button class="sm" id="resumeLoss">解除</button>` : `<span class="tag">未触发</span>`}</span></div>
        </div>
      </section>
      <section class="card" id="ticket"></section>
    </div>
    <section class="card flush" style="margin-bottom:14px">
      <div class="card-head"><h2>自动规则</h2><span class="sub">每 20 秒检查一次上一根完成K线的信号。锚点的「接到模拟交易」也会出现在这里。</span></div>
      <form id="ruleForm" class="toolbar">
        <input name="code" placeholder="HK.00700" required style="width:130px">
        <select name="strategy">${lib.strategies.map((s) => `<option value="${s.id}">${MV.esc(s.name)}</option>`).join("")}</select>
        <select name="k">${MV.KS.map((k) => `<option value="${k}" ${k === "1d" ? "selected" : ""}>${MV.KNAME[k]}</option>`).join("")}</select>
        <select name="trd_env"><option value="SIMULATE">模拟</option><option value="REAL">真实</option></select>
        <button type="submit">添加规则</button>
      </form>
      <div class="table-wrap" id="rules"></div>
    </section>
    <div class="grid cols-2" style="margin-bottom:14px">
      <section class="card flush"><div class="card-head"><h2>持仓</h2></div><div class="table-wrap">${positions(book.positions || [])}</div></section>
      <section class="card flush"><div class="card-head"><h2>未完成订单</h2></div><div class="table-wrap">${openOrders(book.open || [])}</div></section>
    </div>
    <section class="card flush"><div class="card-head"><h2>本程序的下单记录</h2></div><div class="table-wrap" style="max-height:420px">${logRows(book.log || [])}</div></section>`;

  const paintRules = (list) => {
    MV.$("#rules").innerHTML = list.length ? `<table><thead><tr><th>代码</th><th>方案</th><th>周期</th><th>账户</th><th>上次信号</th><th>状态</th><th></th></tr></thead><tbody>
      ${list.map((r) => `<tr><td class="code-cell"><a href="${MV.stockLink(r.code)}">${MV.esc(r.code)}</a></td><td class="wrap">${MV.esc(r.label || r.strategy)}</td><td>${MV.esc(MV.KNAME[r.k] || r.k)}</td>
        <td>${MV.envTag(r.trd_env)}</td><td class="muted">${r.last_signal_ts ? MV.day(r.last_signal_ts, true) : "—"}</td>
        <td>${r.enabled ? `<span class="tag ok">开</span>` : `<span class="tag">关</span>`}</td>
        <td><button class="sm" data-toggle='${MV.esc(JSON.stringify({ code: r.code, spec: r.spec || r.strategy, k: r.k, trd_env: r.trd_env, enabled: !r.enabled }))}'>${r.enabled ? "关闭" : "打开"}</button></td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">还没有自动规则。</div>`;
    MV.$$("#rules [data-toggle]").forEach((b) => b.onclick = async () => {
      try { paintRules(await MV.api("/api/rules", { body: JSON.parse(b.dataset.toggle) })); } catch (error) { MV.toast(error.message, true); }
    });
  };
  paintRules(rules);

  MV.$("#limitForm").onsubmit = async (e) => {
    e.preventDefault();
    await MV.api("/api/config", { body: { daily_loss_limit: Number(new FormData(e.target).get("daily_loss_limit")) } });
    MV.toast("已保存亏损上限");
  };
  MV.$("#realAuto").onclick = async () => {
    if (!t.real_auto_enabled && !confirm("打开后，真实账户的规则会自动下单。确定吗？")) return;
    try { await MV.api("/api/trading/real-auto", { body: { enabled: !t.real_auto_enabled } }); MV.route(); } catch (error) { MV.toast(error.message, true); }
  };
  if (MV.$("#resumeKill")) MV.$("#resumeKill").onclick = async () => { await MV.api("/api/trading/resume", { body: { kind: "kill" } }); MV.route(); };
  if (MV.$("#resumeLoss")) MV.$("#resumeLoss").onclick = async () => { await MV.api("/api/trading/resume", { body: { kind: "loss" } }); MV.route(); };
  MV.$("#ruleForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      paintRules(await MV.api("/api/rules", { body: { code: String(f.get("code")).toUpperCase(), strategy: f.get("strategy"), k: f.get("k"), trd_env: f.get("trd_env"), enabled: true } }));
      MV.toast("规则已添加");
    } catch (error) { MV.toast(error.message, true); }
  };
  MV.orderTicket(MV.$("#ticket"), { trading: t });
};

function positions(rows) {
  if (!rows.length) return `<div class="empty">没有持仓。</div>`;
  return `<table><thead><tr><th>代码</th><th>名称</th><th class="num">数量</th><th class="num">成本</th><th class="num">现价</th><th class="num">盈亏</th><th class="num">盈亏比</th></tr></thead><tbody>
    ${rows.map((p) => `<tr><td class="code-cell"><a href="${MV.stockLink(p.code)}">${MV.esc(p.code)}</a></td><td class="name-cell">${MV.esc(p.stock_name)}</td><td class="num">${MV.num(p.qty, 0)}</td><td class="num">${MV.num(p.cost_price, 3)}</td><td class="num">${MV.num(p.nominal_price, 3)}</td><td class="num ${MV.cls(p.pl_val)}">${MV.num(p.pl_val)}</td><td class="num ${MV.cls(p.pl_ratio)}">${MV.num(p.pl_ratio)}%</td></tr>`).join("")}
  </tbody></table>`;
}
function openOrders(rows) {
  if (!rows.length) return `<div class="empty">没有未完成订单。</div>`;
  return `<table><thead><tr><th>代码</th><th>方向</th><th class="num">数量</th><th class="num">价格</th><th>状态</th><th>账户</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="code-cell">${MV.esc(r.code)}</td><td>${MV.esc(r.trd_side)}</td><td class="num">${MV.num(r.qty, 0)}</td><td class="num">${MV.num(r.price, 3)}</td><td>${MV.esc(r.order_status)}</td><td class="muted">${MV.esc(r.acc_id)}</td></tr>`).join("")}
  </tbody></table>`;
}
function logRows(rows) {
  if (!rows.length) return `<div class="empty">还没有记录。</div>`;
  const SRC = { manual: "手动", auto: "自动", anchor: "锚点" };
  return `<table><thead><tr><th>时间</th><th>代码</th><th>方向</th><th class="num">数量</th><th class="num">价格</th><th>账户</th><th>来源</th><th>原因</th><th>状态</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="muted">${MV.esc(new Date(r.ts * 1000).toLocaleString("zh-CN"))}</td><td class="code-cell">${MV.esc(r.code)}</td><td class="${r.side === "BUY" ? "up" : "down"}">${r.side === "BUY" ? "买" : "卖"}</td><td class="num">${MV.num(r.qty, 0)}</td><td class="num">${MV.num(r.price, 3)}</td><td>${MV.envTag(r.trd_env)} <span class="muted">${MV.esc(r.acc_id)}</span></td><td>${MV.esc(SRC[r.source] || r.source)}</td><td class="wrap small">${MV.esc(r.reason || "")}</td><td>${MV.esc(r.status)}</td></tr>`).join("")}
  </tbody></table>`;
}
