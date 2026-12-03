/* 总览: search, monitored stocks, watchlist with bulk select, download progress, anchors. */
MV.pages.dash = async (view) => {
  const local = {
    group: localStorage.getItem("mv-group") || "全部",
    market: "all",
    kind: "all",
    filter: "",
    sel: new Set(),
    groups: [],
  };
  view.innerHTML = `
    <div class="page-head">
      <div><h1>总览</h1><div class="sub">搜索或点选股票进入个股页；左边是正在监控的股票，右边从富途自选里挑选并下载K线。</div></div>
    </div>
    <div id="steps"></div>
    <div class="search big" id="dashSearch" style="margin-bottom:16px"><input placeholder="搜索任意股票：700 / HK.00700 / AAPL / 腾讯 —— 回车直接打开" autocomplete="off"></div>
    <div class="kpis" id="kpis">${MV.loading()}</div>
    <div class="grid cols-dash">
      <div class="stack">
        <section class="card flush">
          <div class="card-head"><h2>监控中</h2><span class="sub" id="monSub"></span><span class="grow"></span>
            <button class="sm" id="briefBtn" data-tip="让 AI 按每只监控股票的走势和适配策略写一份简报。">AI 简报</button></div>
          <div id="monitor" class="table-wrap">${MV.loading()}</div>
        </section>
        <section class="card" id="briefCard" hidden><div class="card-head"><h2>AI 简报</h2></div><pre class="text ai-text" id="briefText"></pre></section>
        <section class="card flush">
          <div class="card-head"><h2>锚点</h2><span class="sub">不花钱的跟踪：从加锚点那天开始，假设按该方案操作，到现在赚了多少</span></div>
          <div id="anchors" class="table-wrap"></div>
        </section>
        <section class="card flush">
          <div class="card-head"><h2>持仓</h2><span class="sub" id="posSub"></span></div>
          <div id="positions" class="table-wrap"></div>
        </section>
      </div>
      <div class="stack">
        <section class="card flush" id="progressCard">
          <div class="card-head"><h2>K线下载进度</h2><span class="grow"></span><span class="sub num" id="progNum"></span></div>
          <div style="padding:0 14px 12px">
            <div class="bar big" id="progBar"><i style="width:0%"></i></div>
            <div class="small muted" id="progTask" style="margin-top:6px"></div>
            <div class="prog-list" id="progList"></div>
          </div>
        </section>
        <section class="card flush">
          <div class="card-head"><h2>富途自选</h2><span class="grow"></span>
            <button class="sm ghost" id="refreshWatch" data-tip="重新从富途读取自选分组。">↻ 刷新</button></div>
          <div style="padding:0 14px 10px" class="stack">
            <div class="tabs" id="groupTabs"></div>
            <div class="chips" id="typeChips"></div>
            <input id="watchFilter" placeholder="在这个分组里筛选…">
          </div>
          <div class="watch-list" id="watchList">${MV.loading("读取自选…")}</div>
          <div class="watch-bar">
            <label class="check"><input type="checkbox" id="selAll">全选</label>
            <span class="small muted" id="selCount">已选 0</span>
            <span class="grow"></span>
            <button class="sm" id="unmonitorBtn" disabled>取消监控</button>
            <button class="sm primary" id="monitorBtn" disabled>监控并下载K线</button>
          </div>
        </section>
      </div>
    </div>`;

  MV.searchBox(MV.$("#dashSearch"), (item) => MV.go(MV.stockLink(item.code)));

  const visible = () => {
    const group = local.groups.find((g) => g.group_name === local.group) || local.groups[0];
    if (!group) return [];
    const text = local.filter.toLowerCase();
    return group.stocks.filter((s) =>
      (local.market === "all" || s.market_name === local.market) &&
      (local.kind === "all" || s.type_name === local.kind) &&
      (!text || s.code.toLowerCase().includes(text) || (s.name || "").toLowerCase().includes(text)));
  };

  const paintWatch = () => {
    const tabs = MV.$("#groupTabs");
    if (!local.groups.length) {
      tabs.innerHTML = "";
      MV.$("#typeChips").innerHTML = "";
      MV.$("#watchList").innerHTML = `<div class="empty">${MV.state.status && MV.state.status.connected ? "富途自选是空的。" : "还没连接 OpenD。<a href='#/connect'>去连接</a> 后这里会列出你的富途自选。"}<br>也可以直接用上面的搜索框找股票。</div>`;
      return;
    }
    if (!local.groups.some((g) => g.group_name === local.group)) local.group = local.groups[0].group_name;
    tabs.innerHTML = local.groups.map((g) => `<button class="tab ${g.group_name === local.group ? "on" : ""}" data-g="${MV.esc(g.group_name)}">${MV.esc(g.group_name)}<span class="count">${g.count}</span></button>`).join("");
    tabs.querySelectorAll(".tab").forEach((el) => el.onclick = () => {
      local.group = el.dataset.g;
      localStorage.setItem("mv-group", local.group);
      local.market = "all";
      local.kind = "all";
      paintWatch();
    });
    const group = local.groups.find((g) => g.group_name === local.group);
    const markets = [...new Set(group.stocks.map((s) => s.market_name))].filter(Boolean);
    const kinds = [...new Set(group.stocks.map((s) => s.type_name))].filter(Boolean);
    const chip = (key, value, label, count) => `<span class="chip ${local[key] === value ? "on" : ""}" data-k="${key}" data-v="${MV.esc(value)}">${MV.esc(label)}${count !== undefined ? ` <span class="muted num">${count}</span>` : ""}</span>`;
    MV.$("#typeChips").innerHTML =
      chip("market", "all", "全部市场") + markets.map((m) => chip("market", m, m, group.stocks.filter((s) => s.market_name === m).length)).join("") +
      `<span style="width:8px"></span>` +
      chip("kind", "all", "全部类型") + kinds.map((t) => chip("kind", t, t, group.stocks.filter((s) => s.type_name === t).length)).join("");
    MV.$$("#typeChips .chip").forEach((el) => el.onclick = () => { local[el.dataset.k] = el.dataset.v; paintWatch(); });
    const rows = visible();
    MV.$("#watchList").innerHTML = rows.length ? rows.map((s) => `
      <div class="watch-row ${local.sel.has(s.code) ? "sel" : ""}" data-code="${MV.esc(s.code)}">
        <input type="checkbox" ${local.sel.has(s.code) ? "checked" : ""}>
        <span class="code">${MV.esc(s.code)}</span>
        <span class="name" title="${MV.esc(s.name)}">${MV.esc(s.name)}</span>
        <span class="row" style="gap:4px">
          ${s.holding ? `<span class="tag amber">持仓</span>` : ""}
          ${s.monitored ? `<span class="tag sim">监控</span>` : ""}
          <span class="tag">${MV.esc(s.type_name)}</span>
          <a class="btn sm ghost" href="${MV.stockLink(s.code)}" data-tip="打开个股页">↗</a>
        </span>
      </div>`).join("") : `<div class="empty">这个筛选下没有股票。</div>`;
    MV.$$("#watchList .watch-row").forEach((el) => {
      el.onclick = (event) => {
        if (event.target.closest("a")) return;
        const code = el.dataset.code;
        if (local.sel.has(code)) local.sel.delete(code); else local.sel.add(code);
        paintWatch();
      };
    });
    const all = rows.length > 0 && rows.every((s) => local.sel.has(s.code));
    const some = rows.some((s) => local.sel.has(s.code));
    const selAll = MV.$("#selAll");
    selAll.checked = all;
    selAll.indeterminate = some && !all;
    MV.$("#selCount").textContent = `已选 ${local.sel.size}${rows.length ? ` / 本列表 ${rows.length}` : ""}`;
    MV.$("#monitorBtn").disabled = local.sel.size === 0;
    MV.$("#unmonitorBtn").disabled = local.sel.size === 0;
  };

  MV.$("#selAll").onchange = (event) => {
    for (const s of visible()) {
      if (event.target.checked) local.sel.add(s.code); else local.sel.delete(s.code);
    }
    paintWatch();
  };
  MV.$("#watchFilter").oninput = (event) => { local.filter = event.target.value.trim(); paintWatch(); };

  const selectedItems = (monitored) => {
    const index = new Map();
    for (const g of local.groups) for (const s of g.stocks) index.set(s.code, s);
    return [...local.sel].map((code) => {
      const s = index.get(code) || { code };
      return { code, name: s.name, lot_size: s.lot_size, monitored };
    });
  };
  MV.$("#monitorBtn").onclick = async () => {
    const items = selectedItems(true);
    await MV.api("/api/monitor", { body: { items } });
    MV.toast(`已加入监控 ${items.length} 只，开始下载K线。`);
    local.sel.clear();
    await loadWatch();
    loadProgress();
    loadOverview();
  };
  MV.$("#unmonitorBtn").onclick = async () => {
    const items = selectedItems(false);
    await MV.api("/api/monitor", { body: { items } });
    MV.toast(`已取消监控 ${items.length} 只。本地K线保留。`);
    local.sel.clear();
    await loadWatch();
    loadOverview();
  };

  const loadWatch = async (refresh = false) => {
    try {
      const data = await MV.api(`/api/watchlist${refresh ? "?refresh=1" : ""}`);
      local.groups = data.groups || [];
    } catch (error) {
      MV.$("#watchList").innerHTML = `<div class="empty error">${MV.esc(error.message)}</div>`;
      return;
    }
    paintWatch();
  };
  MV.$("#refreshWatch").onclick = () => loadWatch(true);

  const STATUS = { downloading: ["下载中", "cyan"], waiting: ["排队", "muted"], done: ["完成", "up"], error: ["暂停重试", "amber"] };
  const loadProgress = async () => {
    let data;
    try { data = await MV.api("/api/progress"); } catch (_e) { return; }
    const card = MV.$("#progressCard");
    if (!card) return;
    MV.$("#progNum").textContent = data.total ? `${data.done}/${data.total} · ${Math.round(data.percent * 100)}%` : "";
    MV.$("#progBar > i").style.width = `${Math.round((data.total ? data.percent : 0) * 100)}%`;
    MV.$("#progBar").classList.toggle("live", !!data.active);
    const act = data.active;
    MV.$("#progTask").textContent = data.error ? `出错：${data.error}` : act
      ? `正在下载 ${act.code} 的${act.phase === "1d" ? "日线" : act.phase === "1m" ? "1分钟线" : "更早的1分钟历史"}，已收到 ${act.rows || 0} 根`
      : data.total ? (data.done === data.total ? "全部下载完成，之后每隔一段时间自动更新。" : MV.state.status && !MV.state.status.connected ? "还没连接 OpenD，连上之后才会开始下载。" : "排队中…") : "还没有监控的股票。在下面勾选后点「监控并下载K线」。";
    MV.$("#progList").innerHTML = data.items.map((item) => {
      const [label, color] = STATUS[item.status];
      const width = item.status === "done" ? 100 : item.status === "downloading" ? (item.phase === "1d" ? 30 : 70) : 0;
      return `<div class="prog-row">
        <a class="mono small" href="${MV.stockLink(item.code)}">${MV.esc(item.code)}</a>
        <div><div class="bar ${item.status === "downloading" ? "live" : ""}"><i style="width:${width}%"></i></div></div>
        <span class="small ${color}" style="text-align:right">${label}${item.backfilling ? "·补历史" : ""} <span class="muted num" data-tip="日线根数 / 1分钟根数">${item.bars_1d}/${item.bars_1m}</span></span>
      </div>`;
    }).join("");
  };

  const loadOverview = async () => {
    let data;
    try { data = await MV.api("/api/overview"); } catch (error) { MV.note(error.message); return; }
    if (!MV.$("#kpis")) return;
    const t = data.trading || {};
    const byCurrency = (list, field) => {
      const sums = {};
      for (const item of list || []) sums[item.currency || ""] = (sums[item.currency || ""] || 0) + (Number(item[field]) || 0);
      return Object.entries(sums);
    };
    const money = (list, field, colored) => byCurrency(list, field).map(([cur, v]) =>
      `<span class="${colored ? MV.cls(v) : ""}">${MV.num(v, 0)}</span>${cur ? ` <span class="muted" style="font-size:12px">${MV.esc(cur)}</span>` : ""}`).join("<br>");
    const steps = [
      [data.connected, "连接富途 OpenD", "行情、自选和模拟账户都从它来。", "#/connect", "去连接"],
      [data.rows.length > 0, "选股票并下载K线", "在右边「富途自选」里打勾，点「监控并下载K线」；或者用搜索框找一只。", "", ""],
      [false, "点一只股票看分析", "个股页先用大白话说现在怎么样，再给买卖规则和止损。", "", ""],
      [false, "先在模拟账户里试", "模拟器里看哪套规则在历史上有效，再接到模拟交易。不花真钱。", "#/lab", "打开模拟器"],
    ];
    MV.$("#steps").innerHTML = data.connected && data.rows.length ? "" : `<section class="card glow" style="margin-bottom:16px">
      <div class="card-head"><h2>第一次用？按这四步来</h2></div>
      <ol class="steps">${steps.map(([done, title, text, href, link]) => `<li class="${done ? "done" : ""}"><b>${done ? "✓ " : ""}${title}</b><span>${text}${href ? ` <a href="${href}">${link} →</a>` : ""}</span></li>`).join("")}</ol></section>`;
    const holdN = (data.positions || []).filter((p) => Number(p.qty) > 0).length;
    const anchorPl = (data.anchors || []).map((a) => a.perf && a.perf.ret).filter((v) => v !== null && v !== undefined);
    MV.$("#kpis").innerHTML = `
      <div class="kpi"><div class="label">账户</div><div class="value" style="font-size:16px;margin-top:6px">${MV.envTag(t.env)} ${MV.assetTag(t.asset)}</div><div class="hint">${(t.accounts || []).length} 个账户 · 按市场自动选</div></div>
      <div class="kpi"><div class="label">总资产（${t.env === "REAL" ? "真实" : "模拟"}）</div><div class="value">${data.funds && data.funds.length ? money(data.funds, "total_assets") : "—"}</div><div class="hint">${data.connected ? "各市场账户合计，不同货币分开算" : "未连接"}</div></div>
      <div class="kpi"><div class="label">今日盈亏</div><div class="value">${data.positions && data.positions.length ? money(data.positions, "today_pl_val", true) : "—"}</div><div class="hint">${holdN} 个持仓</div></div>
      <div class="kpi"><div class="label">监控</div><div class="value">${data.rows.length}</div><div class="hint">只股票</div></div>
      <div class="kpi"><div class="label" data-tip="锚点 = 不花钱的跟踪。从某一天开始记账：如果真按某套规则买卖，到现在赚了还是亏了。">锚点 ⓘ</div><div class="value">${(data.anchors || []).length}</div><div class="hint">${anchorPl.length ? `平均 ${MV.pct(anchorPl.reduce((a, b) => a + b, 0) / anchorPl.length)}` : "还没有"}</div></div>`;
    MV.$("#monSub").textContent = data.quote_error ? `行情：${data.quote_error}` : data.fit_error ? `计算出错：${data.fit_error}` : data.fit_pending ? `还有 ${data.fit_pending} 只在计算走势和策略…` : "点一行打开个股页";
    if (data.fit_pending) setTimeout(() => { if (MV.state.page === "dash" && MV.$("#kpis")) loadOverview(); }, 4000);
    MV.$("#monitor").innerHTML = data.rows.length ? `<table><thead><tr>
        <th>股票</th><th>近30根</th><th class="num">最新</th><th class="num">涨跌</th>
        <th data-tip="现在是在涨、在跌、来回震荡，还是波动很小在蓄力。按日线判断。">走势 ⓘ</th>
        <th data-tip="在现在这种走势下，历史上平均每笔赚得最多的一套买卖规则。">更贴的策略 ⓘ</th>
        <th data-tip="这套规则在上一根走完的日线上说的是买、卖，还是不动（观望）。大多数日子都是观望。">信号 ⓘ</th><th data-tip="交易所现在是开盘、午休还是收盘。">时段</th><th data-tip="本地K线上次更新的时间。">更新</th></tr></thead><tbody>
      ${data.rows.map((r) => `<tr class="click" data-code="${MV.esc(r.code)}">
        <td><span class="code-cell mono">${MV.esc(r.code)}</span> <span class="name-cell">${MV.esc(r.name)}</span> ${r.holding ? `<span class="tag amber">持仓</span>` : ""}</td>
        <td>${MV.spark(r.spark)}</td>
        <td class="num">${MV.num(r.last, 3)}</td>
        <td class="num ${MV.cls(r.change)}">${MV.pct(r.change)}</td>
        <td>${r.state ? MV.stateTag(r.state) : `<span class="muted">${r.last === null || r.last === undefined ? "还没有K线" : "K线不够或在计算"}</span>`}</td>
        <td>${MV.esc(r.strategy_name || "—")}${r.too_few ? ` <span class="tag" data-tip="成交少于 30 笔，结论不可靠。">样本少</span>` : ""}</td>
        <td><span class="tag ${r.signal === "买入" ? "up" : r.signal === "卖出" ? "down" : ""}">${MV.esc(r.signal || "—")}</span></td>
        <td class="muted">${MV.esc(r.session || "")}</td>
        <td class="muted">${MV.ago(r.last_update)}</td>
      </tr>`).join("")}</tbody></table>` : `<div class="empty">还没有监控的股票。用上面的搜索，或在右边富途自选里勾选。</div>`;
    MV.$$("#monitor tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
    MV.$("#anchors").innerHTML = MV.anchorTable(data.anchors || [], true);
    MV.wireAnchors(MV.$("#anchors"), loadOverview);
    MV.$("#posSub").textContent = (data.funds || []).map((f) => `${f.acc_id}（${(f.markets || []).join("/")}）`).join("，");
    MV.$("#positions").innerHTML = (data.positions || []).length ? `<table><thead><tr><th>代码</th><th>名称</th><th class="num">数量</th><th class="num">成本</th><th class="num">现价</th><th class="num">盈亏</th><th class="num">今日</th></tr></thead><tbody>
      ${data.positions.map((p) => `<tr class="click" data-code="${MV.esc(p.code)}"><td class="code-cell">${MV.esc(p.code)}</td><td class="name-cell">${MV.esc(p.stock_name)}</td><td class="num">${MV.num(p.qty, 0)}</td><td class="num">${MV.num(p.cost_price, 3)}</td><td class="num">${MV.num(p.nominal_price, 3)}</td><td class="num ${MV.cls(p.pl_val)}">${MV.num(p.pl_val)}</td><td class="num ${MV.cls(p.today_pl_val)}">${MV.num(p.today_pl_val)}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">${data.connected ? "当前模式没有持仓。" : "连接 OpenD 后显示持仓。"}</div>`;
    MV.$$("#positions tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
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

  await Promise.all([loadOverview(), loadWatch(), loadProgress()]);
  MV.every(loadProgress, 2000);
  MV.every(loadOverview, 30000);
};

/* Anchor table, shared by 总览 and 个股. */
MV.anchorTable = (anchors, withCode) => {
  if (!anchors.length) return `<div class="empty">还没有锚点。在个股页让 AI 总结后点「加锚点」，或在模拟器里给某个方案加锚点。</div>`;
  return `<table><thead><tr>${withCode ? "<th>股票</th>" : ""}<th>方案</th><th>开始</th><th class="num">起点价</th><th class="num">K线数</th>
    <th class="num" data-tip="从锚点下一根开盘买入，之后按方案信号买卖，到现在的收益。">方案收益</th>
    <th class="num" data-tip="同一时间买入后一直拿着不动的收益，用来对比。">一直持有</th><th>状态</th><th>来源</th><th></th></tr></thead><tbody>
    ${anchors.map((a) => {
      const p = a.perf || {};
      return `<tr>
        ${withCode ? `<td><a class="mono" href="${MV.stockLink(a.code)}">${MV.esc(a.code)}</a></td>` : ""}
        <td class="wrap" style="min-width:180px">${MV.esc(a.label)} <span class="tag violet">${MV.esc(a.kind_name || "")}</span></td>
        <td class="muted">${MV.day(a.start_ts, MV.intraday(a.k))} · ${MV.esc(MV.KNAME[a.k] || a.k)}</td>
        <td class="num">${MV.num(a.start_price, 3)}</td>
        <td class="num">${MV.num(p.bars, 0)}</td>
        <td class="num ${MV.cls(p.ret)}">${MV.pct(p.ret)}</td>
        <td class="num ${MV.cls(p.hold)}">${MV.pct(p.hold)}</td>
        <td class="muted">${MV.esc(p.status || "")}</td>
        <td class="muted">${MV.esc(a.source === "ai" ? "AI" : a.source === "lab" ? "模拟器" : a.source === "rule" ? "适配表" : "手动")}</td>
        <td><button class="sm" data-sim="${a.id}" data-tip="在模拟账户建立一条自动规则，按这个方案的信号买卖；可以选择马上按现价买入。">接到模拟交易</button>
            <button class="sm ghost" data-close="${a.id}" data-tip="停止跟踪这个锚点。">✕</button></td>
      </tr>`;
    }).join("")}</tbody></table>`;
};

MV.wireAnchors = (root, reload) => {
  root.querySelectorAll("[data-close]").forEach((btn) => btn.onclick = async () => {
    await MV.api("/api/anchors/close", { body: { id: Number(btn.dataset.close) } });
    MV.toast("锚点已关闭");
    reload();
  });
  root.querySelectorAll("[data-sim]").forEach((btn) => btn.onclick = async () => {
    const buyNow = confirm("接到模拟账户：会建立一条自动规则，之后按方案信号自动买卖（只用模拟账户）。\n\n要不要现在就按最新收盘价在模拟账户买入？\n确定 = 现在买入并跟随；取消 = 只跟随之后的信号");
    try {
      const data = await MV.api("/api/anchors/simulate", { body: { id: Number(btn.dataset.sim), buy_now: buyNow } });
      MV.toast(data.order ? "已在模拟账户下单，并开启自动规则" : "已开启模拟账户自动规则");
      if (data.note) MV.toast(data.note, true);
    } catch (error) { MV.toast(error.message, true); }
  });
};
