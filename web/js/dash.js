/* 总览: the monitored list fills the page. Picking stocks and K-line downloads live on 选股. */
MV.pages.dash = async (view) => {
  const ACTION = {
    buy: ["买入", "up"], sell: ["卖出", "down"], hold: ["继续持有", "ok"], flat: ["空仓等待", ""],
    short: ["卖空", "down"], cover: ["买回", "up"], hold_short: ["继续做空", "amber"],
  };
  view.classList.add("fill-page");
  view.innerHTML = `
    <div class="page-head">
      <div><h1>监控中</h1><div class="sub" id="monSub">点一行打开个股页</div></div>
      <span class="grow"></span>
      <a class="btn sm" href="#/pick">选股和K线</a>
      <button class="sm" id="briefBtn" data-tip="让 AI 按每只监控股票的走势和适配策略写一份简报。">AI 简报</button>
    </div>
    <div class="search big" id="dashSearch" style="margin-bottom:12px"><input placeholder="搜索任意股票：700 / HK.00700 / AAPL / 腾讯 —— 回车直接打开" autocomplete="off"></div>
    <div id="steps"></div>
    <section class="card flush monitor-card">
      <div id="monitor" class="table-wrap">${MV.loading()}</div>
    </section>
    <section class="card" id="briefCard" hidden style="margin-top:14px"><div class="card-head"><h2>AI 简报</h2></div><pre class="text ai-text" id="briefText"></pre></section>
    <section class="card flush" id="books" style="margin-top:14px"></section>`;

  MV.searchBox(MV.$("#dashSearch"), (item) => MV.go(MV.stockLink(item.code)));

  const loadOverview = async () => {
    let data;
    try { data = await MV.api("/api/overview"); } catch (error) { MV.note(error.message); return; }
    if (!MV.$("#monitor")) return;
    const t = data.trading || {};
    const steps = [
      [data.connected, "连接富途 OpenD", "行情、自选和模拟账户都从它来。", "#/connect", "去连接"],
      [data.rows.length > 0, "选股票并下载K线", "在选股页的富途自选里打勾，点「监控并下载K线」。", "#/pick", "去选股"],
      [false, "点一只股票看分析", "个股页先用大白话说现在怎么样，再给买卖规则和止损。", "", ""],
      [false, "先在模拟账户里试", "模拟器里看哪套规则在历史上有效，再接到模拟交易。不花真钱。", "#/lab", "打开模拟器"],
    ];
    MV.$("#steps").innerHTML = data.connected && data.rows.length ? "" : `<section class="card glow" style="margin-bottom:12px">
      <div class="card-head"><h2>第一次用？按这四步来</h2></div>
      <ol class="steps">${steps.map(([done, title, text, href, link]) => `<li class="${done ? "done" : ""}"><b>${done ? "✓ " : ""}${title}</b><span>${text}${href ? ` <a href="${href}">${link} →</a>` : ""}</span></li>`).join("")}</ol></section>`;
    const sub = MV.$("#monSub");
    if (sub) sub.textContent = data.quote_error ? `行情：${data.quote_error}` : data.fit_error ? `计算出错：${data.fit_error}` : data.fit_pending ? `还有 ${data.fit_pending} 只在计算走势和策略…` : `${data.rows.length} 只 · 点一行打开个股页`;
    if (data.fit_pending) setTimeout(() => { if (MV.state.page === "dash" && MV.$("#monitor")) loadOverview(); }, 4000);
    MV.$("#monitor").innerHTML = data.rows.length ? `<table><thead><tr>
        <th>股票</th><th>近30根</th><th class="num">最新</th><th class="num">涨跌</th>
        <th data-tip="现在是在涨、在跌、来回震荡，还是波动很小在蓄力。按日线判断，连续几根确认之后才算。">走势 ⓘ</th>
        <th data-tip="这种走势下，换挡表选的那一套进出组合。带「没通过」的是检验期没有跑赢一直持有，只当参考。">这种走势用哪套 ⓘ</th>
        <th data-tip="按那一套，上一根日线走完之后该做什么。大多数日子是继续持有或空仓等待。">动作 ⓘ</th>
        <th data-tip="走势是不是快要变了。变了就要换成另一套组合。">换挡 ⓘ</th><th data-tip="交易所现在是开盘、午休还是收盘。">时段</th><th data-tip="本地K线上次更新的时间。">更新</th></tr></thead><tbody>
      ${data.rows.map((r) => `<tr class="click" data-code="${MV.esc(r.code)}">
        <td><span class="code-cell mono">${MV.esc(r.code)}</span> <span class="name-cell">${MV.esc(r.name)}</span> ${r.holding ? `<span class="tag amber">持仓</span>` : ""}</td>
        <td>${MV.spark(r.spark)}</td>
        <td class="num">${MV.num(r.last, 3)}</td>
        <td class="num ${MV.cls(r.change)}">${MV.pct(r.change)}</td>
        <td>${r.switch ? `${MV.stateTag(r.switch.regime)} <span class="muted small">${r.switch.regime_bars} 根</span>` : r.state ? MV.stateTag(r.state) : `<span class="muted">${r.last === null || r.last === undefined ? "还没有K线" : "K线不够或在计算"}</span>`}</td>
        <td class="wrap combo">${r.switch ? `${MV.esc(r.switch.plan_label)}${r.switch.verified ? "" : ` <span class="tag" data-tip="换挡表在检验期没有做到比一直持有更好，只当参考，不会拿来自动下单。">没通过</span>`}` : `<span class="muted">${r.state ? "日线不到一年，还不能检验" : "—"}</span>`}</td>
        <td>${r.switch ? `<span class="tag ${ACTION[r.switch.action][1]}">${ACTION[r.switch.action][0]}</span>` : `<span class="muted">—</span>`}</td>
        <td>${r.switch && r.switch.pending ? `<span class="tag amber" data-tip="最近 ${r.switch.pending.count} 根已经是「${MV.esc(r.switch.pending.state_name)}」，连续满 ${r.switch.pending.need} 根就换成「${MV.esc(r.switch.pending.label)}」。">可能换 ${r.switch.pending.count}/${r.switch.pending.need}</span>` : r.switch && r.switch.regime_bars <= 5 ? `<span class="tag sim">刚换 ${r.switch.regime_bars} 根</span>` : `<span class="muted">—</span>`}</td>
        <td class="muted">${MV.esc(r.session || "")}</td>
        <td class="muted">${MV.ago(r.last_update)}</td>
      </tr>`).join("")}</tbody></table>` : `<div class="empty">还没有监控的股票。<a href="#/pick">去选股页</a>从富途自选里加入。</div>`;
    MV.$$("#monitor tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
    paintBooks(data);
  };

  const paintBooks = (data) => {
    const box = MV.$("#books");
    if (!box) return;
    const t = data.trading || {};
    const mode = t.env === "REAL" ? "真实" : "模拟";
    const marketOf = (code) => (String(code || "").startsWith("HK.") ? "HK" : String(code || "").startsWith("US.") ? "US" : "");
    const kindName = { STOCK: "股票", OPTION: "期权", STOCK_AND_OPTION: "股票和期权" };
    const ccy = { HK: "HKD", US: "USD" };
    const moneyOf = (row) => {
      const named = Number(row.available_funds);
      const cash = Number.isFinite(named) ? named : Number(row.cash);
      return Number.isFinite(cash) ? cash : null;
    };
    const sideName = (side) => (String(side || "").includes("BUY") ? "买入" : String(side || "").includes("SELL") ? "卖出" : side || "—");
    const one = (market, title) => {
      const held = (data.positions || []).filter((row) => marketOf(row.code) === market);
      const hangs = (data.orders || []).filter((row) => marketOf(row.code) === market);
      const accounts = (data.funds || []).filter((row) => (row.markets || []).includes(market));
      const value = held.reduce((sum, row) => sum + (Number(row.market_val) || 0), 0);
      const today = held.reduce((sum, row) => sum + (Number(row.today_pl_val) || 0), 0);
      const head = accounts.map((row) => {
        const account = (t.accounts || []).find((item) => item.acc_id === row.acc_id) || {};
        const cash = moneyOf(row);
        return `<span>${MV.esc(kindName[account.sim_acc_type] || "账户")} ${MV.esc(row.acc_id)} · 现金 ${cash === null ? "—" : MV.num(cash)} ${ccy[market]} · 总资产 ${MV.num(row.total_assets)}</span>`;
      }).join("<br>") || `<span class="muted">没有这个市场的${mode}账户</span>`;
      const pos = held.length ? `<table><thead><tr><th>代码</th><th>名称</th><th class="num">数量</th><th class="num">现价</th><th class="num">金额</th><th class="num">盈亏</th><th class="num">今日</th></tr></thead><tbody>
        ${held.map((row) => `<tr class="click" data-code="${MV.esc(row.code)}"><td class="code-cell">${MV.esc(row.code)}</td><td class="name-cell">${MV.esc(row.stock_name)}</td><td class="num">${MV.num(row.qty, 0)}</td><td class="num">${MV.num(row.nominal_price, 3)}</td><td class="num">${MV.num(row.market_val)}</td><td class="num ${MV.cls(row.pl_val)}">${MV.num(row.pl_val)}</td><td class="num ${MV.cls(row.today_pl_val)}">${MV.num(row.today_pl_val)}</td></tr>`).join("")}
        <tr><td colspan="4">合计</td><td class="num">${MV.num(value)}</td><td></td><td class="num ${MV.cls(today)}">${MV.num(today)}</td></tr>
      </tbody></table>` : `<div class="empty">没有持仓。</div>`;
      const book = hangs.length ? `<table><thead><tr><th>代码</th><th>方向</th><th class="num">数量</th><th class="num">价格</th><th class="num">金额</th><th>状态</th></tr></thead><tbody>
        ${hangs.map((row) => `<tr class="click" data-code="${MV.esc(row.code)}"><td class="code-cell">${MV.esc(row.code)}</td><td class="${String(row.side).includes("BUY") ? "up" : "down"}">${sideName(row.side)}</td><td class="num">${MV.num(row.qty, 0)}</td><td class="num">${MV.num(row.price, 3)}</td><td class="num">${MV.num((Number(row.qty) || 0) * (Number(row.price) || 0))}</td><td class="muted">${MV.esc(row.status || "")}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">没有挂单。</div>`;
      return `<div class="book"><div class="card-head"><h2>${title}</h2><span class="sub">${mode}</span></div><div class="small" style="padding:0 14px 8px">${head}</div><h3 style="padding:0 14px">持仓</h3><div class="table-wrap">${pos}</div><h3 style="padding:8px 14px 0">挂单</h3><div class="table-wrap">${book}</div></div>`;
    };
    box.innerHTML = `<div class="card-head"><h2>${mode}账户</h2><span class="sub">${data.connected ? "按香港、美国分开。往下滚才看得到，上面的列表保持整屏。" : "连接 OpenD 后显示"}</span>${data.order_error ? `<span class="small amber">${MV.esc(data.order_error)}</span>` : ""}</div>
      <div class="grid cols-2 books">${one("HK", "香港")}${one("US", "美国")}</div>`;
    MV.$$("#books tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
  };

  MV.$("#briefBtn").onclick = async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    MV.$("#briefCard").hidden = false;
    MV.$("#briefText").innerHTML = MV.loading("AI 正在写简报…");
    try {
      const data = await MV.api("/api/ai/brief", { body: {} });
      MV.$("#briefText").textContent = data.text + "\n\n" + data.disclaimer;
    } catch (error) { MV.$("#briefText").textContent = error.message; }
    btn.disabled = false;
  };

  await loadOverview();
  MV.every(loadOverview, 30000);
};
