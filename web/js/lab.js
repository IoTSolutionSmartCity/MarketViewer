/* 模拟器: pick a stock and dates, every strategy and combination runs automatically. */
MV.pages.lab = async (view, params) => {
  const lib = await MV.library();
  const names = Object.fromEntries(lib.strategies.map((s) => [s.id, s.name]));
  const prog = await MV.api("/api/progress").catch(() => ({ items: [] }));
  const local = {
    code: (params.get("code") || localStorage.getItem("mv-lab-code") || (prog.items.find((i) => i.bars_1d >= 120) || prog.items[0] || {}).code || "").toUpperCase(),
    k: params.get("k") || localStorage.getItem("mv-lab-k") || "1d",
    start: localStorage.getItem("mv-lab-start") || "",
    end: "",
    cash: Number(localStorage.getItem("mv-lab-cash") || 100000),
    tab: "all",
    shown: 25,
    turnMode: "major",
    result: null,
    detail: null,
    selected: null,
  };
  const KINDS = [["all", "全部"], ["holds", "后段有效"], ["single", "单策略"], ["filter", "加过滤"], ["backup", "进出搭配"], ["regime", "按走势切换"]];

  view.innerHTML = `
    <div class="page-head">
      <div><h1>模拟器</h1><div class="sub">用历史K线「假装交易」：选股票和日期后，自动把 ${lib.strategies.length} 个策略和它们的搭配（一共 ${lib.plan_count} 个方案）全部跑一遍，看哪个赚钱。<br>为了不被碰巧骗到，历史被切成两段：前 70% 用来挑方案，后 30% 方案没见过，用来检验。只有后段依然赚钱的才算数。</div></div>
    </div>
    <section class="card" style="margin-bottom:14px">
      <div class="row end">
        <label class="field">股票<div class="row" style="gap:6px">
          <select id="codeSel" style="min-width:200px">${prog.items.map((i) => `<option value="${MV.esc(i.code)}">${MV.esc(i.code)} ${MV.esc(i.name)}</option>`).join("")}${local.code && !prog.items.some((i) => i.code === local.code) ? `<option value="${MV.esc(local.code)}">${MV.esc(local.code)}</option>` : ""}</select>
          <div class="search" id="labSearch" style="width:200px;margin:0"><input placeholder="搜其他股票…"></div></div></label>
        <label class="field">周期<div class="seg" id="kSeg">${["1d", "1w", "1h", "30m", "15m"].map((x) => `<button class="${x === local.k ? "on" : ""}" data-k="${x}">${MV.KNAME[x]}</button>`).join("")}</div></label>
        <label class="field">开始<input type="date" id="start" value="${MV.esc(local.start)}"></label>
        <label class="field">结束<input type="date" id="end" value=""></label>
        <label class="field">快捷<div class="seg" id="preset"><button data-y="1">1年</button><button data-y="3">3年</button><button data-y="5">5年</button><button data-y="0">全部</button></div></label>
        <label class="field">本金<input type="number" id="cash" value="${local.cash}" style="width:110px"></label>
        <span class="grow"></span>
        <span class="small muted" id="runInfo"></span>
        <button class="primary" id="runBtn">重新计算</button>
      </div>
    </section>
    <div id="labBody"></div>`;

  MV.$("#codeSel").value = local.code;
  const run = async () => {
    if (!local.code) {
      MV.$("#labBody").innerHTML = `<div class="card empty">先选一只股票。没有选项的话，到总览监控一只股票并等K线下载完。</div>`;
      return;
    }
    localStorage.setItem("mv-lab-code", local.code);
    localStorage.setItem("mv-lab-k", local.k);
    localStorage.setItem("mv-lab-start", local.start);
    localStorage.setItem("mv-lab-cash", String(local.cash));
    MV.$("#labBody").innerHTML = MV.loading(`正在 ${local.code} 上运行 ${lib.plan_count} 个方案…`);
    MV.$("#runInfo").textContent = "";
    try {
      const res = await MV.api("/api/lab", { body: { code: local.code, k: local.k, start: local.start, end: local.end, cash: local.cash } });
      if (res.empty) {
        MV.$("#labBody").innerHTML = `<div class="card warn"><h2>K线不够</h2><p class="help">${MV.esc(res.message)}</p><p><a href="${MV.stockLink(local.code)}">打开个股页</a> 查看下载情况。</p></div>`;
        return;
      }
      local.result = res;
      local.detail = res.detail;
      local.selected = res.best ? res.best.id : null;
      MV.$("#runInfo").textContent = `${res.ranking.length} 个方案 · ${MV.num(res.seconds, 2)} 秒${res.clipped ? " · 只用最近 8000 根" : ""}`;
      paint();
    } catch (error) {
      MV.$("#labBody").innerHTML = `<div class="card warn"><p class="error">${MV.esc(error.message)}</p></div>`;
    }
  };
  let timer = null;
  const later = () => { clearTimeout(timer); timer = setTimeout(run, 350); };

  MV.$("#codeSel").onchange = (e) => { local.code = e.target.value; later(); };
  MV.searchBox(MV.$("#labSearch"), (item) => {
    local.code = item.code;
    const sel = MV.$("#codeSel");
    if (![...sel.options].some((o) => o.value === item.code)) sel.insertAdjacentHTML("beforeend", `<option value="${MV.esc(item.code)}">${MV.esc(item.code)} ${MV.esc(item.name || "")}</option>`);
    sel.value = item.code;
    run();
  });
  MV.$$("#kSeg button").forEach((b) => b.onclick = () => {
    local.k = b.dataset.k;
    MV.$$("#kSeg button").forEach((x) => x.classList.toggle("on", x === b));
    later();
  });
  MV.$("#start").onchange = (e) => { local.start = e.target.value; later(); };
  MV.$("#end").onchange = (e) => { local.end = e.target.value; later(); };
  MV.$("#cash").onchange = (e) => { local.cash = Number(e.target.value) || 100000; later(); };
  MV.$$("#preset button").forEach((b) => b.onclick = () => {
    const years = Number(b.dataset.y);
    if (!years) local.start = "";
    else {
      const d = new Date();
      d.setFullYear(d.getFullYear() - years);
      local.start = d.toISOString().slice(0, 10);
    }
    local.end = "";
    MV.$("#start").value = local.start;
    MV.$("#end").value = "";
    run();
  });
  MV.$("#runBtn").onclick = run;

  const verdict = (row) => {
    if (row.score <= -1e8) return `<span class="tag bad" data-tip="前 70% 里成交少于 3 笔，没法判断。">笔数太少</span>`;
    if (row.holds && (row.test.n || 0) < 3) return `<span class="tag amber" data-tip="后段是赚钱的，但只成交了 ${row.test.n} 笔，可能只是碰巧。证据不够。">后段赚钱 · 只有 ${row.test.n} 笔</span>`;
    if (row.holds && row.beats_hold) return `<span class="tag ok" data-tip="前段排名靠前，后段依然赚钱，而且跑赢一直持有。">后段有效 · 跑赢持有</span>`;
    if (row.holds) return `<span class="tag ok" data-tip="前段排名靠前，后段依然赚钱。">后段有效</span>`;
    if ((row.train.ret || 0) > 0) return `<span class="tag amber" data-tip="只在用来排名的前 70% 好看，后 30% 不赚钱。很可能是碰巧。">只在前段好看</span>`;
    return `<span class="tag bad">不赚钱</span>`;
  };

  const paint = () => {
    const r = local.result;
    const holdsN = r.ranking.filter((x) => x.holds).length;
    const beatN = r.ranking.filter((x) => x.beats_hold).length;
    MV.$("#labBody").innerHTML = `
      <div class="kpis">
        <div class="kpi"><div class="label">区间</div><div class="value" style="font-size:14px;margin-top:6px">${MV.day(r.first_ts)} → ${MV.day(r.last_ts)}</div><div class="hint">${MV.num(r.n, 0)} 根${MV.esc(MV.KNAME[r.k])}</div></div>
        <div class="kpi"><div class="label" data-tip="分界点之前用来给方案排名，之后的K线方案从没见过，用来检验。">前 70% | 后 30% 分界 ⓘ</div><div class="value" style="font-size:16px;margin-top:4px">${MV.day(r.split_ts)}</div></div>
        <div class="kpi"><div class="label" data-tip="什么都不做，买入后一直拿着的收益。方案要比它好才有意义。">一直持有（前段 / 后段）ⓘ</div><div class="value" style="font-size:17px"><span class="${MV.cls(r.hold.train)}">${MV.pct(r.hold.train, 1)}</span> / <span class="${MV.cls(r.hold.test)}">${MV.pct(r.hold.test, 1)}</span></div></div>
        <div class="kpi"><div class="label">后段依然赚钱</div><div class="value">${holdsN}<span class="muted" style="font-size:13px"> / ${r.ranking.length}</span></div></div>
        <div class="kpi"><div class="label">后段跑赢持有</div><div class="value">${beatN}</div></div>
      </div>
      <div class="grid cols-main">
        <div class="stack">
          <section class="card flush">
            <div class="toolbar"><b id="planTitle"></b><span class="grow"></span>
              <span class="small muted">转折点</span>
              <div class="seg" id="labTurn"><button data-v="major" class="on">重要</button><button data-v="all">全部</button><button data-v="none">关</button></div>
              <button class="sm ghost" id="labFit">⤢ 全部</button></div>
            <div class="chart-box"><div class="legend" id="labLegend"></div><div class="chart mid" id="labChart"></div></div>
            <div class="chart-box"><div class="legend" id="eqLegend"></div><div class="chart eq" id="eqChart"></div></div>
            <div class="state-key"><span class="k-up">上涨趋势</span><span class="k-down">下跌趋势</span><span class="k-range">震荡</span><span class="k-squeeze">收口</span>
              <span>▲▼ 重要转折</span><span class="cyan">│ 前70%/后30% 分界</span><span>下图：<b class="cyan">方案资金</b> vs <b class="amber">一直持有</b></span></div>
          </section>
          <section class="card flush">
            <div class="card-head"><h2>方案排名</h2><span class="sub">按前 70% 的「收益 − 0.5 × 最大回撤」排序；点一行在图上看它的买卖点</span></div>
            <div class="toolbar"><div class="tabs" id="kindTabs"></div></div>
            <div class="table-wrap" style="max-height:620px" id="ranking"></div>
            ${MV.banner(r.disclaimer)}
          </section>
        </div>
        <div class="stack">
          <section class="card glow">
            <div class="card-head"><h2>这只股票的规律</h2></div>
            <ul class="patterns">${r.patterns.map((p) => `<li>${MV.esc(p)}</li>`).join("")}</ul>
          </section>
          <section class="card" id="planCard"></section>
          <section class="card flush">
            <div class="card-head"><h2>单策略 × 走势</h2><span class="sub">后 30% 里每笔平均收益（笔数）</span></div>
            <div class="table-wrap" id="heat"></div>
          </section>
          <section class="card flush">
            <div class="card-head"><h2>这个方案的交易</h2><span class="sub">点一笔跳到图上</span></div>
            <div class="table-wrap" style="max-height:360px" id="trades"></div>
          </section>
        </div>
      </div>`;
    MV.$$("#labTurn button").forEach((b) => b.onclick = () => {
      local.turnMode = b.dataset.v;
      MV.$$("#labTurn button").forEach((x) => x.classList.toggle("on", x === b));
      paintChart(true);
    });
    local.tab = local.result.ranking.some((x) => x.holds) ? "holds" : "all";
    paintTabs();
    paintRanking();
    paintHeat();
    paintChart();
  };

  const paintTabs = () => {
    const r = local.result;
    const count = (key) => key === "all" ? r.ranking.length : key === "holds" ? r.ranking.filter((x) => x.holds).length : r.ranking.filter((x) => x.kind === key).length;
    MV.$("#kindTabs").innerHTML = KINDS.map(([key, label]) => `<button class="tab ${local.tab === key ? "on" : ""}" data-t="${key}">${label}<span class="count">${count(key)}</span></button>`).join("");
    MV.$$("#kindTabs .tab").forEach((b) => b.onclick = () => { local.tab = b.dataset.t; local.shown = 25; paintTabs(); paintRanking(); });
  };

  const paintRanking = () => {
    const r = local.result;
    const rows = r.ranking.filter((x) => local.tab === "all" || (local.tab === "holds" ? x.holds : x.kind === local.tab));
    const hold = r.hold.test;
    MV.$("#ranking").innerHTML = `<table><thead><tr><th>#</th><th>方案</th>
      <th class="num" data-tip="前 70%（用来排名）的收益">前段收益</th><th class="num" data-tip="最大回撤：账面资金从最高点往下掉得最多的一次。越小越安稳。">前段回撤 ⓘ</th><th class="num">笔数</th>
      <th class="num" data-tip="后 30%（方案没见过）的收益，这才是重点">后段收益</th><th class="num" data-tip="赚钱的笔数占全部笔数的比例。胜率低也可能赚钱（少数几笔赚得多），所以要和收益一起看。">胜率 ⓘ</th><th class="num">笔数</th>
      <th class="num" data-tip="后段收益减去一直持有的收益">vs 持有</th><th>结论</th></tr></thead><tbody>
      ${rows.slice(0, local.shown).map((row) => `<tr class="click ${row.id === local.selected ? "sel" : ""}" data-id="${MV.esc(row.id)}">
        <td class="muted">${r.ranking.indexOf(row) + 1}</td>
        <td class="wrap" style="min-width:240px">${MV.esc(row.label)} <span class="tag violet">${MV.esc(row.kind_name)}</span></td>
        <td class="num ${MV.cls(row.train.ret)}">${MV.pct(row.train.ret, 1)}</td>
        <td class="num muted">${MV.pct(row.train.max_dd, 1, false)}</td>
        <td class="num muted">${MV.num(row.train.n, 0)}</td>
        <td class="num ${MV.cls(row.test.ret)}"><b>${MV.pct(row.test.ret, 1)}</b></td>
        <td class="num muted">${MV.pct(row.test.win_rate, 0, false)}</td>
        <td class="num muted">${MV.num(row.test.n, 0)}</td>
        <td class="num ${MV.cls(row.test.ret !== null && hold !== null ? row.test.ret - hold : null)}">${row.test.ret !== null && hold !== null ? MV.pct(row.test.ret - hold, 1) : "—"}</td>
        <td>${verdict(row)}</td></tr>`).join("")}
      </tbody></table>
      ${rows.length > local.shown ? `<div style="padding:10px 14px"><button class="sm" id="more">再显示 ${Math.min(25, rows.length - local.shown)} 个（共 ${rows.length}）</button></div>` : ""}`;
    MV.$$("#ranking tr.click").forEach((tr) => tr.onclick = () => select(tr.dataset.id));
    if (MV.$("#more")) MV.$("#more").onclick = () => { local.shown += 25; paintRanking(); };
  };

  const select = async (id) => {
    const row = local.result.ranking.find((x) => x.id === id);
    if (!row) return;
    local.selected = id;
    paintRanking();
    MV.$("#planTitle").innerHTML = `<span class="spinner"></span> ${MV.esc(row.label)}`;
    try {
      local.detail = await MV.api("/api/lab/plan", { body: { code: local.code, k: local.k, spec: row.spec, start: local.start, end: local.end, cash: local.cash } });
      paintChart(true);
    } catch (error) { MV.toast(error.message, true); }
  };

  const paintHeat = () => {
    const r = local.result;
    const states = ["up", "down", "range", "squeeze", "neutral"];
    const max = Math.max(0.01, ...Object.values(r.single_states).flatMap((s) => Object.values(s).map((c) => Math.abs(c.avg))));
    const up = MV.css("--up");
    const down = MV.css("--down");
    MV.$("#heat").innerHTML = `<table class="heat"><thead><tr><th>策略</th>${states.map((s) => `<th class="num">${MV.STATE_NAME[s]}</th>`).join("")}</tr></thead><tbody>
      ${r.singles.map((row) => {
        const cells = r.single_states[row.id] || {};
        return `<tr><td>${MV.esc(names[row.id] || row.id)}</td>${states.map((s) => {
          const c = cells[s];
          if (!c) return `<td class="cell muted">·</td>`;
          const alpha = Math.round(Math.min(1, Math.abs(c.avg) / max) * 60 + 10).toString(16).padStart(2, "0");
          return `<td class="cell" style="background:${(c.avg >= 0 ? up : down) + alpha}" data-tip="${MV.esc(names[row.id])} 在「${MV.STATE_NAME[s]}」开仓的 ${c.n} 笔，平均每笔 ${MV.pct(c.avg)}">${MV.pct(c.avg, 1)}<span class="muted"> ${c.n}</span></td>`;
        }).join("")}</tr>`;
      }).join("")}</tbody></table>
      <p class="small muted" style="padding:8px 14px;margin:0">看哪种走势下哪个策略能赚：例如震荡格子里回归类是绿色，就说明这只股票震荡时适合低买高卖。</p>`;
  };

  const paintChart = (keepRange = false) => {
    const r = local.result;
    const d = local.detail;
    let range = null;
    if (keepRange && MV.state.charts[0]) range = MV.state.charts[0].timeScale().getVisibleLogicalRange();
    MV.cleanup();
    if (!d) return;
    MV.$("#planTitle").textContent = d.label;
    const main = MV.charts.candles(MV.$("#labChart"), r.candles, { k: local.k });
    MV.charts.legend(main.chart, MV.$("#labLegend"), main.candle, []);
    const marks = MV.charts.tradeMarks(d.markers);
    if (local.turnMode !== "none") marks.push(...MV.charts.turnMarks(r.turns.filter((t) => local.turnMode === "all" || t.major)));
    if (r.split_ts) marks.push({ time: r.split_ts, position: "aboveBar", color: "#5ee6f0", shape: "arrowDown", text: "后30%从这里开始" });
    MV.charts.setMarkers(main.candle, marks);
    const eq = MV.charts.equity(MV.$("#eqChart"), [
      { name: "方案", color: "#5ee6f0", points: d.equity, width: 1.8 },
      { name: "一直持有", color: "#f2b632", points: d.hold, width: 1.2, style: 2 },
    ], local.k);
    if (r.split_ts) {
      const split = eq.series[0];
      split.setMarkers([{ time: r.split_ts, position: "aboveBar", color: "#5ee6f0", shape: "arrowDown", text: "分界" }]);
    }
    MV.charts.legend(eq.chart, MV.$("#eqLegend"), null, [
      { series: eq.series[0], name: "方案", color: "#5ee6f0" },
      { series: eq.series[1], name: "持有", color: "#f2b632" },
    ]);
    MV.charts.sync([main.chart, eq.chart]);
    if (range) main.chart.timeScale().setVisibleLogicalRange(range);
    else main.chart.timeScale().fitContent();
    MV.$("#labFit").onclick = () => main.chart.timeScale().fitContent();
    paintPlan();
    paintTrades([main.chart, eq.chart]);
  };

  const paintPlan = () => {
    const d = local.detail;
    const row = local.result.ranking.find((x) => x.id === d.id) || {};
    MV.$("#planCard").innerHTML = `
      <div class="card-head"><h2>${row.id === (local.result.best || {}).id ? "最佳方案" : "选中的方案"}</h2><span class="grow"></span><span class="tag violet">${MV.esc(d.kind_name)}</span></div>
      <div style="font-weight:600;font-size:14px">${MV.esc(d.label)}</div>
      <div class="plan-grid" style="margin-top:10px">
        <div><div class="k">前段收益</div><div class="v ${MV.cls((row.train || {}).ret)}">${MV.pct((row.train || {}).ret, 1)}</div></div>
        <div><div class="k">后段收益</div><div class="v ${MV.cls((row.test || {}).ret)}">${MV.pct((row.test || {}).ret, 1)}</div></div>
        <div><div class="k">全程收益</div><div class="v ${MV.cls(d.stats.ret)}">${MV.pct(d.stats.ret, 1)}</div></div>
        <div><div class="k">全程最大回撤</div><div class="v">${MV.pct(d.stats.max_dd, 1, false)}</div></div>
        <div><div class="k">成交笔数 / 胜率</div><div class="v">${MV.num(d.stats.n, 0)} / ${MV.pct(d.stats.win_rate, 0, false)}</div></div>
        <div><div class="k">现在</div><div class="v">${d.open ? `<span class="tag up">持有中 ${MV.pct(d.open.pnl_pct, 1)}</span>` : `<span class="tag">空仓</span>`}</div></div>
      </div>
      <div class="row" style="margin-top:12px">
        <button class="sm primary" id="planAnchor" data-tip="从最新一根K线开始跟踪这个方案的收益。">⚓ 加锚点</button>
        <button class="sm" id="planSim" data-tip="加锚点并接到模拟账户自动交易。">接到模拟交易</button>
      </div>`;
    const add = async () => MV.api("/api/anchors", { body: { code: local.code, k: local.k, spec: d.spec, source: "lab", note: "模拟器" } });
    MV.$("#planAnchor").onclick = async () => {
      try { await add(); MV.toast("已加锚点，在总览和个股页可以看到它的收益"); } catch (error) { MV.toast(error.message, true); }
    };
    MV.$("#planSim").onclick = async () => {
      try {
        const anchor = await add();
        const buyNow = confirm("在模拟账户按这个方案自动交易。\n\n要不要现在就按最新收盘价买入？\n确定 = 现在买入；取消 = 等下一个买入信号");
        const res = await MV.api("/api/anchors/simulate", { body: { id: anchor.id, buy_now: buyNow } });
        MV.toast(res.order ? "已在模拟账户下单并开启自动规则" : "已开启模拟账户自动规则");
        if (res.note) MV.toast(res.note, true);
      } catch (error) { MV.toast(error.message, true); }
    };
  };

  const paintTrades = (charts) => {
    const d = local.detail;
    const list = d.trades.slice().reverse();
    MV.$("#trades").innerHTML = list.length ? `<table><thead><tr><th>买入</th><th>卖出</th><th class="num">收益</th><th>开仓时走势</th></tr></thead><tbody>
      ${list.map((t) => `<tr class="click" data-ts="${t.entry_ts}"><td>${MV.day(t.entry_ts)} <span class="muted">${MV.num(t.entry, 3)}</span></td>
        <td>${MV.day(t.exit_ts)} <span class="muted">${MV.num(t.exit, 3)}</span></td>
        <td class="num ${MV.cls(t.pnl_pct)}">${MV.pct(t.pnl_pct, 1)}</td><td>${MV.stateTag(t.state)}</td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">这个方案在区间里没有完成的交易。</div>`;
    MV.$$("#trades tr.click").forEach((tr) => tr.onclick = () => MV.charts.focus(charts, local.result.candles, Number(tr.dataset.ts), 60, 60));
  };

  run();
};
