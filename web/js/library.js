/* 策略库: strategy cards; clicking one explains it on a real stock with narrated trades. */
MV.pages.library = async (view, params) => {
  const lib = await MV.library();
  const sid = params.get("s");
  if (sid) return strategyDetail(view, lib, sid, (params.get("code") || "").toUpperCase());
  const tab = params.get("tab") || "strategies";
  view.innerHTML = `
    <div class="page-head"><div><h1>策略库</h1><div class="sub">点开任意一个策略，会用你本地已有的一只股票，一笔一笔讲它为什么买、为什么卖。</div></div>
      <span class="grow"></span>
      <div class="seg" id="libTabs"><button data-t="strategies">策略</button><button data-t="indicators">指标</button><button data-t="states">走势判断</button></div></div>
    <div id="libBody"></div>`;
  MV.$$("#libTabs button").forEach((b) => {
    b.classList.toggle("on", b.dataset.t === tab);
    b.onclick = () => MV.go(`#/library?tab=${b.dataset.t}`);
  });
  const body = MV.$("#libBody");
  if (tab === "indicators") {
    body.innerHTML = `<section class="card flush"><div class="table-wrap"><table><thead><tr><th>指标</th><th>分组</th><th>参数</th><th>公式</th><th>用法</th><th>什么时候会失灵</th></tr></thead><tbody>
      ${lib.indicators.map((d) => `<tr><td><b>${MV.esc(d.name)}</b></td><td class="muted">${MV.esc(d.group)}</td><td class="mono small">${MV.esc(d.params)}</td>
        <td class="wrap small" style="min-width:220px">${MV.esc(d.formula)}</td><td class="wrap small" style="min-width:220px">${MV.esc(d.use)}</td><td class="wrap small amber" style="min-width:180px">${MV.esc(d.fails)}</td></tr>`).join("")}
      </tbody></table></div></section>`;
    return;
  }
  if (tab === "states") {
    body.innerHTML = `<div class="grid cols-2">${lib.states.map((s) => `<section class="card"><div class="card-head">${MV.stateTag(s.id)}</div><p class="help">${MV.esc(s.rule)}</p></section>`).join("")}
      <section class="card"><h2>过滤条件</h2><p class="help" style="margin-top:6px">模拟器里会把这些条件加到每个策略上试一遍：</p>
      <ul class="patterns" style="margin-top:8px">${Object.values(lib.filters).map((f) => `<li><span><b>${MV.esc(f.name)}</b> — ${MV.esc(f.why)}</span></li>`).join("")}</ul></section></div>`;
    return;
  }
  const groups = {};
  for (const s of lib.strategies) (groups[s.group] = groups[s.group] || []).push(s);
  body.innerHTML = Object.entries(groups).map(([g, list]) => `
    <h3 style="margin:6px 0 10px">${MV.esc(g)}类</h3>
    <div class="strategy-cards" style="margin-bottom:18px">${list.map((s) => `
      <a class="card s-card" href="#/library?s=${s.id}">
        <div class="spread"><b style="color:var(--text)">${MV.esc(s.name)}</b><span class="tag">${MV.esc(s.group)}</span></div>
        <p>${MV.esc(s.summary)}</p>
        <p class="small amber">失灵：${MV.esc(s.fails)}</p>
        <p class="small cyan" style="margin-top:10px">用真实股票讲解 →</p>
      </a>`).join("")}</div>`).join("");
};

async function strategyDetail(view, lib, sid, code) {
  const s = lib.strategies.find((x) => x.id === sid);
  if (!s) { MV.go("#/library"); return; }
  const prog = await MV.api("/api/progress").catch(() => ({ items: [] }));
  const ex = await MV.api(`/api/strategy/example?strategy=${sid}&code=${encodeURIComponent(code)}`);
  const usedCode = ex.code || code;
  view.innerHTML = `
    <div class="page-head">
      <div><div class="sub"><a href="#/library">策略库</a> / ${MV.esc(s.group)}类</div><h1>${MV.esc(s.name)}</h1></div>
      <span class="grow"></span>
      <label class="field">用哪只股票讲解<select id="exCode">${prog.items.map((i) => `<option value="${MV.esc(i.code)}">${MV.esc(i.code)} ${MV.esc(i.name)}</option>`).join("")}</select></label>
    </div>
    ${ex.empty ? `<div class="card warn"><p class="help">${MV.esc(ex.message)}</p></div>` : `
    <div class="grid cols-main">
      <div class="stack">
        <section class="card glow">
          <h2>这个策略在做什么</h2>
          <p class="help" style="margin-top:8px;color:var(--text-2);font-size:13.5px;line-height:1.8">${MV.esc(ex.how || s.summary)}</p>
          <div class="row" style="margin-top:10px">${Object.entries(ex.params || {}).map(([a, b]) => `<span class="tag">${MV.esc(a)} = ${MV.esc(b)}</span>`).join("")}</div>
        </section>
        <section class="card flush">
          <div class="card-head"><h2>${MV.esc(usedCode)} 最近 ${ex.candles.length} 根日线</h2><span class="sub">箭头是这个策略的买卖点，线是它用到的指标</span>
            <span class="grow"></span><a class="btn sm" href="${MV.stockLink(usedCode)}">打开个股页</a></div>
          <div class="chart-box"><div class="legend" id="exLegend"></div><div class="chart mid" id="exChart"></div></div>
          <div class="chart-box" id="exSubBox"><div class="legend" id="exSubLegend"></div><div class="chart sub" id="exSub"></div></div>
        </section>
      </div>
      <div class="stack">
        <section class="card">
          <h2>在这只股票上的结果</h2>
          <div class="plan-grid" style="margin-top:10px">
            <div><div class="k">完成交易</div><div class="v">${ex.summary.n} 笔</div></div>
            <div><div class="k">赚钱的</div><div class="v">${ex.summary.wins} 笔</div></div>
            <div><div class="k">每笔收益加总</div><div class="v ${MV.cls(ex.summary.total)}">${MV.pct(ex.summary.total, 1)}</div></div>
            <div><div class="k">最好 / 最差</div><div class="v"><span class="up">${ex.best ? MV.pct(ex.best.pnl_pct, 1) : "—"}</span> / <span class="down">${ex.worst ? MV.pct(ex.worst.pnl_pct, 1) : "—"}</span></div></div>
          </div>
          <p class="small amber" style="margin:10px 0 0">失灵的时候：${MV.esc(s.fails)}</p>
        </section>
        <section class="card">
          <div class="card-head"><h2>一笔一笔讲</h2><span class="sub">点一笔跳到图上</span></div>
          <div class="stack" style="gap:8px" id="stories">
            ${ex.stories.length ? ex.stories.slice().reverse().map((st) => `
              <div class="story" data-ts="${st.entry_ts}">
                <div class="spread"><span class="mono small muted">${MV.day(st.entry_ts)} → ${MV.day(st.exit_ts)}</span><b class="num ${MV.cls(st.pnl_pct)}">${MV.pct(st.pnl_pct, 1)}</b></div>
                <div class="leg"><span class="tag up">买</span><span>${MV.esc(st.buy)}</span></div>
                <div class="leg"><span class="tag down">卖</span><span>${MV.esc(st.sell)}</span></div>
              </div>`).join("") : `<div class="empty">最近这段时间没有完成的交易。换一只股票试试。</div>`}
          </div>
          <p class="small muted" style="margin:10px 0 0">${MV.esc(ex.disclaimer)}</p>
        </section>
      </div>
    </div>`}`;
  const sel = MV.$("#exCode");
  if (usedCode && ![...sel.options].some((o) => o.value === usedCode)) sel.insertAdjacentHTML("afterbegin", `<option value="${MV.esc(usedCode)}">${MV.esc(usedCode)}</option>`);
  sel.value = usedCode;
  sel.onchange = () => MV.go(`#/library?s=${sid}&code=${encodeURIComponent(sel.value)}`);
  if (ex.empty) return;

  const candles = ex.candles.map((c) => ({ ...c, state: "neutral" }));
  const main = MV.charts.candles(MV.$("#exChart"), candles, { k: "1d", bands: false });
  const entries = [];
  const subLines = Object.entries(ex.lines).filter(([, l]) => !l.overlay);
  let i = 0;
  for (const [name, line] of Object.entries(ex.lines)) {
    if (!line.overlay) continue;
    const color = MV.COLORS[i++ % MV.COLORS.length];
    entries.push({ series: MV.charts.line(main.chart, line.points, { color }), name, color });
  }
  MV.charts.legend(main.chart, MV.$("#exLegend"), main.candle, entries);
  MV.charts.setMarkers(main.candle, MV.charts.tradeMarks(ex.markers));
  const charts = [main.chart];
  MV.$("#exSubBox").hidden = !subLines.length;
  if (subLines.length) {
    const sub = MV.charts.base(MV.$("#exSub"), "1d");
    MV.charts.line(sub, candles.map((b) => ({ time: b.time, value: 0 })), { color: "rgba(0,0,0,0)", scale: "pad" });
    sub.priceScale("pad").applyOptions({ visible: false });
    const subEntries = [];
    subLines.forEach(([name, line], j) => {
      const color = MV.COLORS[(i + j) % MV.COLORS.length];
      subEntries.push({ series: MV.charts.line(sub, line.points, { color }), name, color });
    });
    MV.charts.legend(sub, MV.$("#exSubLegend"), null, subEntries);
    MV.charts.sync([main.chart, sub]);
    charts.push(sub);
  }
  main.chart.timeScale().fitContent();
  MV.$$("#stories .story").forEach((el) => el.onclick = () => MV.charts.focus(charts, candles, Number(el.dataset.ts), 40, 40));
}
