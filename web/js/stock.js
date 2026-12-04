/* 个股: chart with explained indicator lines, state bands, turning points, AI summary, anchors, order ticket. */
const OVERLAY = ["sma5", "sma10", "sma20", "sma60", "ema9", "ema21", "ema50", "ema20", "boll_mid", "boll_up", "boll_low"];
const SUB_SCALE = { dif: "macd", dea: "macd", macd: "macd", rsi14: "osc", k: "osc", d: "osc", j: "osc", atr14: "atr", adx: "adx", obv: "obv", cmf: "cmf", vol_ratio: "vr" };
const LINE_COLOR = {
  sma5: "#e5e7eb", sma10: "#f2b632", sma20: "#5ee6f0", sma60: "#b69cff",
  ema9: "#e5e7eb", ema21: "#5ee6f0", ema50: "#b69cff", ema20: "#ff9f68",
  boll_mid: "#7cc4ff", boll_up: "#7cc4ff", boll_low: "#7cc4ff",
  dif: "#5ee6f0", dea: "#f2b632", macd: "#888", rsi14: "#b69cff", k: "#5ee6f0", d: "#f2b632", j: "#ff7eb6",
  atr14: "#9be29b", adx: "#f2b632", obv: "#7cc4ff", cmf: "#ff9f68", vol_ratio: "#e5e7eb",
};
const REF_LINES = { rsi14: [70, 30, 50], k: [80, 20], adx: [25, 20], cmf: [0.1, -0.1], vol_ratio: [1.5] };
const TURN_RULE = {
  state: "走势由 ADX、20 和 60 均线、近 20 根的高低点一起决定。这几样从一种组合变成另一种，就记一次切换。",
  one_two_three: "转跌要先有一个高点，反抽没超过它，再收盘跌破中间的低点。转涨相反。",
  macd_div: "价格创了新高或新低，MACD 的 DIF 没有一起创。动能和价格不一致。",
  rsi_div: "价格创了新高或新低，RSI 没有一起创。和 MACD 背离是同一类事。",
  swing_break: "收盘越过上一个已经确认的摆动高点或低点。摆动点要等后面两根K线确认，所以不会用到当时还不知道的价格。",
};
const NOW_FAMILIES = [
  ["state", "大方向"], ["ma", "和平均成本比"], ["macd", "涨跌的力气"], ["rsi", "涨过头还是跌过头"],
  ["boll", "在近期价格区间的哪里"], ["vr", "买卖的人多不多"], ["cmf", "钱在进还是在出"], ["atr", "平时动多少"],
];

MV.pages.stock = async (view, params) => {
  const code = (params.get("code") || "").toUpperCase();
  if (!code) { MV.go("#/dash"); return; }
  const k = params.get("k") || MV.state.k;
  const lib = await MV.library();
  const data = await MV.api(`/api/stock?code=${encodeURIComponent(code)}&k=${k}`);
  const trading = (MV.state.status && MV.state.status.trading) || (await MV.api("/api/status")).trading;
  const kbar = `<div class="seg" id="kbar">${MV.KS.map((x) => `<button class="${x === k ? "on" : ""}" data-k="${x}">${MV.KNAME[x]}</button>`).join("")}</div>`;

  if (data.empty) {
    view.innerHTML = `
      <div class="page-head"><div><h1>${MV.esc(code)} <span class="muted" style="font-weight:400">${MV.esc(data.name || "")}</span></h1>
      <div class="sub">本地K线 ${data.count} 根${data.first ? `（${data.first} 到 ${data.last}）` : ""}</div></div><span class="grow"></span>${kbar}</div>
      <div class="card glow"><h2>还没有足够的K线</h2><p class="help" style="margin:8px 0 12px">${MV.esc(data.message)}</p>
        ${data.monitored ? `<p class="muted">已在监控，下载进度见总览右侧。</p>` : `<button class="primary" id="monitorNow">监控这只股票并下载K线</button>`}
      </div>`;
    wireK(view, code);
    const btn = MV.$("#monitorNow");
    if (btn) btn.onclick = async () => {
      await MV.api("/api/monitor", { body: { items: [{ code, name: data.name, monitored: true }] } });
      MV.toast("已加入监控，开始下载。下载完成后刷新本页。");
      MV.go("#/dash");
    };
    return;
  }

  const lines = lib.lines;
  const active = new Set(JSON.parse(localStorage.getItem("mv-lines") || '["sma20","sma60","boll_up","boll_low","macd","dif","dea"]'));
  const groups = {};
  for (const [name, doc] of Object.entries(lines)) (groups[doc.group] = groups[doc.group] || []).push(name);
  const cur = data.current;
  const strategyNames = Object.fromEntries(lib.strategies.map((s) => [s.id, s.name]));
  let markMode = localStorage.getItem("mv-marks") || "current";
  let turnMode = localStorage.getItem("mv-turns") || "major";
  let selectedTurn = null;
  let planMarks = null;

  view.innerHTML = `
    <div class="page-head">
      <div>
        <div class="quote">
          <h1>${MV.esc(code)} <span class="muted" style="font-weight:400">${MV.esc(data.name)}</span></h1>
          <span class="px ${MV.cls(data.change)}">${MV.num(data.price, 3)}</span>
          <span class="chg ${MV.cls(data.change)}">${MV.pct(data.change)}</span>
          ${MV.stateTag(data.state)}
        </div>
        <div class="sub">本地K线 ${MV.num(data.count, 0)} 根 · ${data.first} 到 ${data.last} · 更新 ${MV.ago(data.last_update)}${data.clipped ? " · 计算只用最近 8000 根" : ""}</div>
      </div>
      <span class="grow"></span>
      ${data.monitored ? "" : `<button id="monitorNow">加入监控</button>`}
      <button id="buyNow" class="primary" data-tip="用当前模式的账户买入。模拟账户不花真钱。">买入</button>
      <button id="sellNow" data-tip="卖出你账户里已有的股数。">卖出</button>
      <a class="btn" href="#/lab?code=${encodeURIComponent(code)}&k=${k}" data-tip="把所有策略和搭配在这只股票上跑一遍，找它的规律。">⚗ 在模拟器里找规律</a>
      <button class="primary" id="planBtn" data-tip="把走势、成交量、历史测试和你的持仓放在一起，给出方向、买卖规则、买多少和止损。没设置 AI 也能用。">✦ 生成投资方案</button>
    </div>
    <div class="row" style="margin-bottom:12px">${kbar}</div>
    <div class="grid cols-main">
      <div class="stack">
        <section class="card flush">
          <div class="toolbar" id="chipBar">
            ${Object.entries(groups).map(([g, names]) => `<div class="chip-group"><span class="gname" data-fam="${MV.esc(MV.guide.family(names[0]) || "")}" data-tip="点这里看这组指标的详细解释，用的是这只股票自己的数字。">${MV.esc(g)} ⓘ</span>${names.map((n) =>
              `<span class="chip ${active.has(n) ? "on" : ""}" data-line="${n}" data-tip="${MV.esc(lines[n].text)}" data-tip-title="${MV.esc(lines[n].label)}"><span class="sw" style="background:${LINE_COLOR[n]}"></span>${MV.esc(lines[n].label)}</span>`).join("")}</div>`).join("")}
          </div>
          <div class="toolbar">
            <span class="small muted">买卖点</span>
            <select id="markSel">
              <option value="current">对照：${MV.esc(cur.name)}（不下单）</option>
              <option value="none">不显示</option>
              ${lib.strategies.map((s) => `<option value="${s.id}">${MV.esc(s.name)}</option>`).join("")}
            </select>
            <span class="sep"></span>
            <span class="small muted" data-tip="大方块 = 重要转折（1-2-3、背离、趋势切换），小圆点 = 次要（突破前高前低等）。▲ 偏多，▼ 偏空。">转折点 ⓘ</span>
            <div class="seg" id="turnSeg">
              <button data-v="major" class="${turnMode === "major" ? "on" : ""}">只看重要</button>
              <button data-v="all" class="${turnMode === "all" ? "on" : ""}">全部</button>
              <button data-v="none" class="${turnMode === "none" ? "on" : ""}">关</button>
            </div>
            <span class="grow"></span>
            <button class="sm ghost" id="fitAll" data-tip="显示全部K线">⤢ 全部</button>
          </div>
          <div class="chart-box"><div class="legend" id="legend"></div><div class="turn-callout" id="turnCallout" hidden></div><div class="chart" id="chart"></div></div>
          <div class="chart-box" id="subBox"><div class="legend" id="subLegend"></div><div class="chart sub" id="sub"></div></div>
          <div class="state-key">
            <span class="muted">背景色 = 当时的走势：</span>
            <span class="k-up" data-tip="ADX>25，价格在20、60均线上方，高低点抬高。适合趋势类策略。">上涨趋势</span>
            <span class="k-down" data-tip="ADX>25，价格在两条均线下方，高低点降低。只做多的策略应该空仓。">下跌趋势</span>
            <span class="k-range" data-tip="ADX<20，没有方向。适合回归类策略（布林、RSI、KDJ）。">震荡</span>
            <span class="k-squeeze" data-tip="布林带宽处于近半年最窄的20%，常常是大行情前的安静期。">收口</span>
            <span>无色 = 不明</span>
          </div>
        </section>
        <section class="card" id="switchCard">
          <div class="card-head"><h2>什么时候换策略</h2><span class="sub">走势一变就换上一套组合。用哪一套，只看前 70% 的日线；后 30% 用来检查这次更换还赚不赚钱</span></div>
          <div id="switchBody">${MV.loading("正在按走势计算每套组合…")}</div>
        </section>
        <section class="card" id="planCard"></section>
        <section class="card" id="aiCard">
          <div class="card-head"><h2>问 AI</h2><span class="sub">${MV.state.status && MV.state.status.ai_ready ? "文字总结，可以继续追问" : "还没设置 AI —— 会先用程序规则给建议，<a href='#/settings'>去设置</a>"}</span>
            <span class="grow"></span><a class="btn sm ghost" href="#/settings?prompt=${encodeURIComponent(code)}" data-tip="查看发给 AI 的完整提示词，可以复制到任何 AI 里用。">查看提示词</a>
            <button class="sm" id="aiBtn" data-tip="把这只股票的指标、走势、转折点、适配表整理好交给 AI，让它用文字说明现在适合哪个策略。">✦ 写一段总结</button></div>
          <div id="aiBody" class="muted small">点「✦ 写一段总结」生成。AI 会说明现在属于哪种行情、哪个策略最贴，并给出失效条件和要盯的价位。</div>
          <div class="chat" id="chat"></div>
          <form class="row" id="chatForm" style="margin-top:10px"><input class="grow" name="q" placeholder="继续问 AI，例如：如果跌破 20 日线怎么办？"><button type="submit">提问</button></form>
        </section>
        <section class="card flush">
          <div class="card-head"><h2>策略适配表</h2><span class="sub">单个策略的对照，不拿来下单。· 后面是笔数，✓ = 笔数够多。只用后 30% 的K线，● 是现在的走势</span></div>
          <div class="table-wrap" id="fit"></div>
          ${MV.banner(data.disclaimer)}
        </section>
      </div>
      <div class="stack">
        <section class="card glow" id="nowCard"></section>
        <section class="card" id="applied">
          <div class="card-head"><h2>这只股票用的组合</h2><span class="sub">日线模拟验证通过才用，不用手选</span></div>
          <div id="appliedBody">${MV.loading("正在用日线把全部进出搭配跑一遍…")}</div>
        </section>
        <section class="card flush">
          <div class="card-head"><h2>转折点</h2><span class="sub">走势可能变方向的日子 · 点一下跳到图上那一天并看原因</span></div>
          <div class="turn-explain" id="turnExplain" hidden></div>
          <div class="turns" id="turnList"></div>
        </section>
        <section class="card" id="ticket"></section>
        <section class="card" id="pullCard">
          <div class="card-head"><h2>强势回踩检查</h2><span class="sub">专门找「涨得强、刚回落到均线」的买点</span><span class="grow"></span>
            <button class="sm" id="showPull" data-tip="在图上打开 9/21/50 均线，并把买卖点换成这套策略。">在图上看</button></div>
          <div id="pullBody">${MV.loading("正在核对监控的股票…")}</div>
        </section>
      </div>
    </div>`;

  const paintSwitch = (map) => {
    const box = MV.$("#switchBody");
    if (!box) return;
    if (map.empty) { box.innerHTML = `<p class="muted">${MV.esc(map.message || "日线不够")}</p>`; return; }
    const verdict = (rule) => (rule.train_bars < 20 ? `<span class="tag">前段日子太少</span>` : rule.confirmed ? `<span class="tag ok">后段仍更好</span>` : `<span class="tag amber">后段没保住</span>`);
    box.innerHTML = `
      <p>现在是<b>${MV.esc(map.now_state_name)}</b>，换挡表用「${MV.esc(map.now_label)}」。</p>
      <p class="small muted">整张换挡表：前段 ${MV.pct(map.train_ret, 1)}，后段 <b class="${MV.cls(map.test_ret)}">${MV.pct(map.test_ret, 1)}</b>。同一段后段里一直持有是 ${MV.pct(map.hold_test, 1)}，${map.test_ret > map.hold_test ? "换挡表跑赢了一直持有" : "换挡表没有跑赢一直持有"}。前段挑出的单一最好组合（${MV.esc(map.single_label)}）后段是 ${MV.pct(map.single_test, 1)}。分界 ${MV.esc(map.split)}。</p>
      <div class="table-wrap"><table><thead><tr><th>信号</th><th>换成</th><th class="num">前段</th><th class="num">后段</th><th class="num">后段一直持有</th><th>检验</th></tr></thead><tbody>
        ${map.rules.map((rule) => `<tr><td>${MV.esc(rule.signal)}</td><td>${MV.esc(rule.label)}</td><td class="num ${MV.cls(rule.train_ret)}">${MV.pct(rule.train_ret, 1)}</td><td class="num ${MV.cls(rule.test_ret)}">${MV.pct(rule.test_ret, 1)}</td><td class="num ${MV.cls(rule.hold_test)}">${MV.pct(rule.hold_test, 1)}</td><td>${verdict(rule)}</td></tr>`).join("")}
      </tbody></table></div>
      <h3 style="margin:14px 0 6px">每一段里，事后看哪套最赚</h3>
      <p class="small muted">「换挡表会用」是只看前 70% 定下来的。「事后最好」要等这段走完才知道，用来对照，不能当成当时就能选中。点一行跳到那段的开头。</p>
      <div class="table-wrap"><table><thead><tr><th>时间</th><th>走势</th><th>事后最好</th><th>换挡表会用</th></tr></thead><tbody>
        ${map.segments.map((seg) => `<tr class="click" data-ts="${seg.start_ts}"><td class="mono">${MV.esc(seg.start)} → ${MV.esc(seg.end)}</td><td>${MV.stateTag(seg.state)} <span class="muted">${seg.bars} 根</span></td><td>${MV.esc(seg.best_label)} <b class="${MV.cls(seg.best_ret)}">${MV.pct(seg.best_ret, 1)}</b></td><td>${MV.esc(seg.mapped_label)} <span class="${MV.cls(seg.mapped_ret)}">${MV.pct(seg.mapped_ret, 1)}</span>${seg.in_test ? ` <span class="tag">后段</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`;
    MV.$$("#switchBody tr.click").forEach((tr) => tr.onclick = () => {
      const charts = [main.chart].concat(sub ? [sub.chart] : []);
      MV.charts.focus(charts, data.candles, Number(tr.dataset.ts), 20, 50);
      MV.$("#chart").scrollIntoView({ behavior: "smooth", block: "center" });
    });
  };
  MV.api(`/api/switchmap?code=${encodeURIComponent(code)}`).then(paintSwitch).catch((error) => {
    const box = MV.$("#switchBody");
    if (box) box.innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`;
  });

  wireK(view, code);
  if (MV.$("#monitorNow")) MV.$("#monitorNow").onclick = async () => {
    await MV.api("/api/monitor", { body: { items: [{ code, name: data.name, monitored: true }] } });
    MV.toast("已加入监控");
    MV.$("#monitorNow").remove();
  };
  MV.$("#markSel").value = markMode === "current" || markMode === "none" || strategyNames[markMode] ? markMode : "current";

  /* charts */
  let main = null;
  let sub = null;
  const draw = () => {
    MV.cleanup();
    sub = null;
    main = MV.charts.candles(MV.$("#chart"), data.candles, { k });
    const entries = [];
    for (const name of OVERLAY) {
      if (!active.has(name) || !data.indicators[name]) continue;
      const series = MV.charts.line(main.chart, data.indicators[name], { color: LINE_COLOR[name], width: name.startsWith("boll") ? 1 : 1.4, style: name === "boll_mid" ? 2 : 0 });
      entries.push({ series, name: lines[name].label, color: LINE_COLOR[name], tip: lines[name].text });
    }
    MV.charts.legend(main.chart, MV.$("#legend"), main.candle, entries);
    paintMarks();
    const subs = Object.keys(SUB_SCALE).filter((n) => active.has(n) && data.indicators[n]);
    MV.$("#subBox").hidden = subs.length === 0;
    if (subs.length) {
      sub = { chart: MV.charts.base(MV.$("#sub"), k, { rightPriceScale: { borderColor: "#222c3a", scaleMargins: { top: 0.1, bottom: 0.08 } } }) };
      const scales = [...new Set(subs.map((n) => SUB_SCALE[n]))];
      const subEntries = [];
      const up = MV.css("--up");
      const down = MV.css("--down");
      for (const name of subs) {
        const scale = SUB_SCALE[name] === scales[0] ? "right" : SUB_SCALE[name];
        let series;
        if (name === "macd") series = MV.charts.histogram(sub.chart, data.indicators[name], { scale, up, down });
        else series = MV.charts.line(sub.chart, data.indicators[name], { color: LINE_COLOR[name], scale });
        for (const level of REF_LINES[name] || []) {
          series.createPriceLine({ price: level, color: "#3a4658", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
        }
        subEntries.push({ series, name: lines[name].label, color: LINE_COLOR[name] === "#888" ? "#9aa5b4" : LINE_COLOR[name], tip: lines[name].text });
      }
      // Same bar times as the main chart, so logical-range sync lines up even where indicators start late.
      MV.charts.line(sub.chart, data.candles.map((b) => ({ time: b.time, value: 0 })), { color: "rgba(0,0,0,0)", scale: "pad" });
      sub.chart.priceScale("pad").applyOptions({ visible: false });
      MV.charts.legend(sub.chart, MV.$("#subLegend"), null, subEntries);
      MV.charts.sync([main.chart, sub.chart]);
    }
    for (const chart of [main.chart].concat(sub ? [sub.chart] : [])) MV.charts.showLast(chart, data.candles, MV.intraday(k) ? 300 : 260);
    if (k === "1m") MV.state.live = { code, series: main.candle };
  };
  const paintMarks = () => {
    const marks = [];
    const sid = markMode === "current" ? cur.strategy : markMode;
    if (markMode === "plan" && planMarks) marks.push(...MV.charts.tradeMarks(planMarks));
    else if (sid !== "none" && data.markers[sid]) marks.push(...MV.charts.tradeMarks(data.markers[sid]));
    if (turnMode !== "none") marks.push(...MV.charts.turnMarks(data.turns.filter((t) => turnMode === "all" || t.major)));
    if (selectedTurn) {
      marks.push({
        time: selectedTurn.ts, position: "aboveBar", color: "#f2b632", shape: "circle", size: 2,
        text: selectedTurn.kind_name || "",
      });
    }
    MV.charts.setMarkers(main.candle, marks);
    if (main.pin) MV.charts.pin(main.pin, selectedTurn ? selectedTurn.ts : null);
  };
  MV.$$("#chipBar .chip").forEach((chip) => chip.onclick = () => {
    const name = chip.dataset.line;
    if (active.has(name)) active.delete(name); else active.add(name);
    chip.classList.toggle("on", active.has(name));
    localStorage.setItem("mv-lines", JSON.stringify([...active]));
    const range = main.chart.timeScale().getVisibleLogicalRange();
    draw();
    if (range) main.chart.timeScale().setVisibleLogicalRange(range);
  });
  MV.$("#markSel").onchange = (event) => {
    markMode = event.target.value;
    if (markMode !== "plan") localStorage.setItem("mv-marks", markMode);
    paintMarks();
  };
  MV.$$("#chipBar .gname[data-fam]").forEach((el) => el.onclick = () => MV.guide.open(el.dataset.fam, data));
  MV.$$("#turnSeg button").forEach((b) => b.onclick = () => {
    turnMode = b.dataset.v;
    localStorage.setItem("mv-turns", turnMode);
    MV.$$("#turnSeg button").forEach((x) => x.classList.toggle("on", x === b));
    paintMarks();
    paintTurns();
  });
  MV.$("#fitAll").onclick = () => main.chart.timeScale().fitContent();
  draw();

  /* turning points */
  const paintTurns = () => {
    const list = data.turns.filter((t) => turnMode !== "major" || t.major).slice().reverse();
    MV.$("#turnList").innerHTML = list.length ? list.map((t, i) => `
      <div class="turn ${t.major ? "major" : ""} ${selectedTurn === t ? "on" : ""}" data-i="${i}">
        <span class="when">${MV.day(t.ts, MV.intraday(k))}</span>
        <span><span class="${t.dir === "up" ? "up" : t.dir === "down" ? "down" : ""}">${t.dir === "up" ? "▲" : t.dir === "down" ? "▼" : "◆"}</span> ${MV.esc(t.text)}<div class="kind">${MV.esc(t.kind_name)}</div></span>
      </div>`).join("") : `<div class="empty">这段时间没有${turnMode === "major" ? "重要" : ""}转折点。</div>`;
    MV.$$("#turnList .turn").forEach((el) => el.onclick = () => openTurn(list[Number(el.dataset.i)]));
  };
  const openTurn = (turn) => {
    selectedTurn = turn;
    paintTurns();
    paintMarks();
    const bar = data.candles.find((item) => item.time === turn.ts);
    const charts = [main.chart].concat(sub ? [sub.chart] : []);
    MV.charts.focus(charts, data.candles, turn.ts, 40, 18);
    if (bar && main.candle) {
      try { main.chart.setCrosshairPosition(bar.close, bar.time, main.candle); } catch (_e) { /* older chart build */ }
    }
    const explain = `<div class="k">${MV.day(turn.ts, MV.intraday(k))} · ${MV.esc(turn.kind_name)}</div>
      <b>${MV.esc(turn.text)}</b>
      <p>${MV.esc(turn.why || "")}</p>
      <p class="muted">${MV.esc(TURN_RULE[turn.kind] || "")}</p>`;
    const box = MV.$("#turnExplain");
    box.hidden = false;
    box.innerHTML = explain;
    const callout = MV.$("#turnCallout");
    callout.hidden = false;
    callout.innerHTML = `<b>${MV.esc(turn.kind_name)}</b><p>${MV.esc(turn.why || turn.text)}</p>`;
    MV.$("#chart").scrollIntoView({ behavior: "smooth", block: "center" });
  };
  paintTurns();

  MV.$("#showPull").onclick = () => {
    if (k !== "1d") {
      for (const name of ["ema9", "ema21", "ema50"]) active.add(name);
      localStorage.setItem("mv-lines", JSON.stringify([...active]));
      localStorage.setItem("mv-marks", "ema_pullback");
      localStorage.setItem("mv-k", "1d");
      MV.state.k = "1d";
      MV.go(`#/stock?code=${encodeURIComponent(code)}&k=1d`);
      return;
    }
    for (const name of ["ema9", "ema21", "ema50"]) active.add(name);
    localStorage.setItem("mv-lines", JSON.stringify([...active]));
    markMode = "ema_pullback";
    localStorage.setItem("mv-marks", markMode);
    MV.$("#markSel").value = "ema_pullback";
    MV.$$("#chipBar .chip").forEach((chip) => chip.classList.toggle("on", active.has(chip.dataset.line)));
    const range = main.chart.timeScale().getVisibleLogicalRange();
    draw();
    if (range) main.chart.timeScale().setVisibleLogicalRange(range);
  };
  const paintPull = (screen) => {
    const mine = (screen.rows || []).find((row) => row.code === code) || { status: "no", status_name: "没有日线", checks: [] };
    const tag = mine.status === "match" ? "ok" : mine.status === "near" || mine.status === "hold" ? "amber" : "";
    const others = (screen.rows || []).filter((row) => row.code !== code);
    MV.$("#pullBody").innerHTML = `
      <p class="small muted">${MV.esc(screen.note || "")}</p>
      <div class="pull-now"><span class="tag ${tag}">${MV.esc(mine.status_name || "")}</span>
        ${mine.ema9 ? `<span class="mono small">EMA9 ${MV.num(mine.ema9, 3)} · 21 ${MV.num(mine.ema21, 3)} · 50 ${MV.num(mine.ema50, 3)} · 波幅 ${MV.pct(mine.adr, 1, false)}</span>` : ""}</div>
      ${mine.checks && mine.checks.length ? `<p class="small muted" style="margin:8px 0 0">8 条全部打勾才算买点：</p><ul class="checks">${mine.checks.map((item) => `<li class="${item.ok ? "ok" : ""}">${item.ok ? "✓" : "✗"} ${MV.esc(item.text)}</li>`).join("")}</ul>` : ""}
      ${others.length ? `<table class="pull-table"><thead><tr><th>监控的股票</th><th>现在</th><th class="num">波幅</th></tr></thead><tbody>
        ${others.map((row) => `<tr class="click" data-code="${MV.esc(row.code)}"><td>${MV.esc(row.name)} <span class="muted mono">${MV.esc(row.code)}</span></td><td><span class="tag ${row.status === "match" ? "ok" : row.status === "near" || row.status === "hold" ? "amber" : ""}">${MV.esc(row.status_name)}</span></td><td class="num">${MV.pct(row.adr, 1, false)}</td></tr>`).join("")}
      </tbody></table>` : `<p class="small muted">没有其他监控中的股票。</p>`}`;
    MV.$$("#pullBody tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
  };
  MV.api(`/api/screen/pullback?code=${encodeURIComponent(code)}`).then(paintPull).catch((error) => {
    MV.$("#pullBody").innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`;
  });

  /* fit pivot */
  const states = ["ALL", "up", "down", "range", "squeeze", "neutral"];
  const byStrategy = {};
  for (const row of data.fit) (byStrategy[row.strategy] = byStrategy[row.strategy] || {})[row.state] = row;
  MV.$("#fit").innerHTML = `<table><thead><tr><th>策略</th>${states.map((s) => `<th class="num" style="${s === data.state ? "color:var(--cyan)" : ""}">${s === "ALL" ? "全部" : MV.STATE_NAME[s]}${s === data.state ? " ●" : ""}</th>`).join("")}<th>参数</th></tr></thead><tbody>
    ${Object.entries(byStrategy).map(([sid, cells]) => `<tr>
      <td data-tip="${MV.esc((lib.strategies.find((s) => s.id === sid) || {}).summary || "")}">${MV.esc(strategyNames[sid] || sid)}</td>
      ${states.map((s) => {
        const c = cells[s];
        if (!c || !c.n) return `<td class="num muted">—</td>`;
        return `<td class="num ${MV.cls(c.expectancy)}" style="${s === data.state ? "background:#0f2226" : ""}" data-tip="${c.n} 笔，胜率 ${MV.pct(c.win_rate, 0, false)}，最大回撤 ${MV.pct(c.max_dd, 1, false)}${c.too_few ? "。少于 30 笔，结论不可靠" : ""}">${MV.pct(c.expectancy)}<span class="muted"> ·${c.n}</span>${c.too_few ? "" : " ✓"}</td>`;
      }).join("")}
      <td class="muted small">${MV.esc(Object.entries((cells.ALL || {}).params || {}).map(([a, b]) => `${a}=${b}`).join(" "))}</td>
    </tr>`).join("")}</tbody></table>`;

  let applied = null;
  const paintApplied = (rules, note) => {
    const mine = (rules || []).filter((rule) => rule.code === code);
    const running = mine.map((rule) => `<div class="spread"><span>${MV.envTag(rule.trd_env)} ${MV.esc(rule.label || rule.strategy)} · ${MV.esc(MV.KNAME[rule.k] || rule.k)} ${rule.enabled ? `<span class="tag ok">盯着</span>` : `<span class="tag">已停</span>`}</span>${rule.enabled ? `<button class="sm" data-stop='${MV.esc(JSON.stringify({ code: rule.code, spec: rule.spec || rule.strategy, k: rule.k, trd_env: rule.trd_env }))}'>停止</button>` : ""}</div>`).join("");
    const pairNote = `<p class="small muted" style="margin:8px 0 0">一套组合同一时间是一个进场配一个出场。模拟器已经把这些两两搭配都比过，不是只有一对。走势从上涨换成震荡时，左边「什么时候换策略」会换成另一套，那是另一对。图上的转折点只标可能转向的日子，不参与搭配。</p>`;
    let body;
    if (!applied) {
      body = `<p class="muted small">还没有结果。</p>`;
    } else if (!applied.ok) {
      body = `<p>${MV.esc(applied.message || "没有验证通过的组合。")}</p>${pairNote}<p class="small muted">没有通过的组合，这里不会自动下单。</p>`;
    } else {
      const t = applied.test || {};
      const train = applied.train || {};
      body = `
        <p class="small muted">用前 70% 的日线排名，后 30% 还要赚钱，并且跑赢一直持有，才用在这只股票上。${applied.passed} 套通过，用其中前段排名最前的这一套。</p>
        <div style="font-size:16px;font-weight:600;margin-top:8px">${MV.esc(applied.label)}</div>
        <span class="tag violet">${MV.esc(applied.kind_name || "")}</span>
        <div class="plan-grid" style="margin-top:10px">
          <div><div class="k">后 30% 收益</div><div class="v ${MV.cls(t.ret)}">${MV.pct(t.ret, 1)}</div></div>
          <div><div class="k">后段笔数 / 胜率</div><div class="v">${MV.num(t.n, 0)} / ${MV.pct(t.win_rate, 0, false)}</div></div>
          <div><div class="k">前 70% 收益</div><div class="v ${MV.cls(train.ret)}">${MV.pct(train.ret, 1)}</div></div>
          <div><div class="k">后段一直持有</div><div class="v ${MV.cls(applied.hold_test)}">${MV.pct(applied.hold_test, 1)}</div></div>
        </div>
        ${pairNote}
        <div class="row" style="margin-top:10px">
          <div class="seg" id="autoEnv"><button type="button" data-v="SIMULATE" class="on">模拟</button><button type="button" data-v="REAL">真实</button></div>
          <button class="primary" id="autoStart">按这套自动跑</button>
        </div>
        <p class="small muted" style="margin:8px 0 0">自动下单看日线，每 20 秒检查上一根已经走完的K线。模拟账户马上开始；真实账户还要先解锁，并在交易页打开自动交易和亏损上限。同一只股票上以前手选的规则会停掉。</p>`;
    }
    MV.$("#appliedBody").innerHTML = body + (note ? `<p class="small amber" style="margin:8px 0 0">${MV.esc(note)}</p>` : "") + (running ? `<div class="stack" style="gap:6px;margin-top:10px">${running}</div>` : "");
    let env = "SIMULATE";
    MV.$$("#autoEnv button").forEach((b) => b.onclick = () => {
      env = b.dataset.v;
      MV.$$("#autoEnv button").forEach((x) => x.classList.toggle("on", x === b));
    });
    if (MV.$("#autoStart")) MV.$("#autoStart").onclick = async () => {
      if (env === "REAL" && !confirm(`用真实账户按验证过的组合自动买卖 ${code}。这会花真钱。确定吗？`)) return;
      try {
        const res = await MV.api("/api/applied/start", { body: { code, trd_env: env } });
        paintApplied(res.rules, res.note);
        MV.toast(env === "REAL" ? "已开始，真实账户会按这套自动下单" : "已开始，模拟账户会按这套自动检查并下单");
      } catch (error) { MV.toast(error.message, true); }
    };
    MV.$$("#applied [data-stop]").forEach((b) => b.onclick = async () => {
      const body = JSON.parse(b.dataset.stop);
      try {
        const list = await MV.api("/api/rules", { body: { ...body, enabled: false } });
        paintApplied(list, "已停止");
      } catch (error) { MV.toast(error.message, true); }
    });
  };

  /* plain-language reading of the latest bar */
  const now = MV.guide.readings(data, null, NOW_FAMILIES.map(([fam]) => fam)).out;
  const plain = Object.fromEntries(NOW_FAMILIES);
  const strong = now.filter((r) => r.tone === "up").length;
  const weak = now.filter((r) => r.tone === "down").length;
  MV.$("#nowCard").innerHTML = `
    <div class="card-head"><h2>现在怎么样</h2><span class="sub">用大白话读最新这根${MV.esc(MV.KNAME[k])} · 点一行看详细解释</span></div>
    <p class="now-line">偏强的迹象 <b class="up">${strong}</b> 项，偏弱的迹象 <b class="down">${weak}</b> 项，其余是中性。${strong > weak + 1 ? "整体偏强。" : weak > strong + 1 ? "整体偏弱。" : "强弱差不多，方向不明确。"}</p>
    <div class="now-rows">${now.map((r) => `<div class="now-row" data-fam="${r.fam}">
      <span class="now-dot ${r.tone || ""}"></span>
      <div><b>${MV.esc(plain[r.fam])}</b> <span class="muted small">${MV.esc(r.label)} ${MV.esc(r.value)}</span><p>${MV.esc(r.text)}</p></div>
    </div>`).join("")}</div>
    <p class="small muted" style="margin:10px 0 0">这些只是在描述已经发生的价格，不是在预测明天。</p>`;
  MV.$$("#nowCard .now-row").forEach((el) => el.onclick = () => MV.guide.open(el.dataset.fam, data));

  /* verified combination */
  const showAppliedMarks = async (plan) => {
    if (!plan || !plan.ok || k !== "1d") return;
    if ((localStorage.getItem("mv-marks") || "current") !== "current" && markMode !== "current") return;
    try {
      const detail = await MV.api("/api/lab/plan", { body: { code, k: "1d", spec: plan.spec } });
      const sel = MV.$("#markSel");
      if (!sel || !document.body.contains(sel)) return;
      const old = sel.querySelector('option[value="plan"]');
      if (old) old.remove();
      planMarks = detail.markers || null;
      sel.insertAdjacentHTML("afterbegin", `<option value="plan">验证过的组合</option>`);
      markMode = "plan";
      sel.value = "plan";
      paintMarks();
    } catch (_error) { /* chart marks are optional */ }
  };
  Promise.all([
    MV.api("/api/rules"),
    MV.api(`/api/applied?code=${encodeURIComponent(code)}`),
  ]).then(([rules, plan]) => {
    applied = plan;
    paintApplied(rules, "");
    showAppliedMarks(plan);
  }).catch((error) => {
    const box = MV.$("#appliedBody");
    if (box) box.innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`;
  });

  const ticket = MV.orderTicket(MV.$("#ticket"), { code, price: data.price, qty: cur.qty, trading });
  const tradeThis = (side) => {
    ticket.setSide(side);
    if (side === "SELL" && ticket.canSell > 0) ticket.setQty(ticket.canSell);
    if (side === "BUY" && ticket.coverQty > 0) ticket.setQty(ticket.coverQty);
    MV.$("#ticket").scrollIntoView({ behavior: "smooth", block: "center" });
  };
  MV.$("#buyNow").onclick = () => tradeThis("BUY");
  MV.$("#sellNow").onclick = () => tradeThis("SELL");
  const asked = (params.get("side") || "").toUpperCase();
  if (asked === "BUY" || asked === "SELL") ticket.whenHeld(() => tradeThis(asked));
  const planPanel = MV.planPanel(MV.$("#planCard"), {
    code, k,
    onMarks: (markers, label) => {
      const sel = MV.$("#markSel");
      const old = sel.querySelector('option[value="plan"]');
      if (old) old.remove();
      planMarks = markers || null;
      if (planMarks) {
        sel.insertAdjacentHTML("afterbegin", `<option value="plan">投资方案：${MV.esc(label)}</option>`);
        markMode = "plan";
      } else if (markMode === "plan") {
        markMode = localStorage.getItem("mv-marks") || "current";
      }
      sel.value = markMode;
      paintMarks();
    },
    fillOrder: ticket.fill,
  });
  MV.$("#planBtn").onclick = () => {
    MV.$("#planCard").scrollIntoView({ behavior: "smooth", block: "start" });
    planPanel.run();
  };

  /* AI */
  const chat = [];
  MV.$("#aiBtn").onclick = async () => {
    const body = MV.$("#aiBody");
    body.className = "";
    body.innerHTML = MV.loading("正在整理资料并询问 AI…");
    MV.$("#aiCard").scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const res = await MV.api("/api/ai/summary", { body: { code, k } });
      const sid = res.strategy;
      const pickName = sid && sid !== "wait" ? strategyNames[sid] : null;
      body.innerHTML = `<div class="ai-text">${MV.esc(res.text)}</div>
        <div class="ai-pick">
          ${pickName ? `<span>${res.ai ? "AI" : "程序"}提到：<b class="cyan">${MV.esc(pickName)}</b></span>`
            : `<span class="muted">${res.ai ? "AI 建议观望，或没有给出可识别的策略。" : "程序没有找到可靠的单一策略。"}</span>`}
          <span class="small muted">自动下单只用右侧验证过的组合，不按这段文字下单。</span>
        </div>
        <p class="small muted" style="margin:8px 0 0">${MV.esc(res.disclaimer)}</p>`;
      chat.length = 0;
      chat.push({ role: "assistant", content: res.text });
    } catch (error) {
      body.innerHTML = `<p class="error">${MV.esc(error.message)}</p>`;
    }
  };
  MV.$("#chatForm").onsubmit = async (event) => {
    event.preventDefault();
    const input = event.target.q;
    const q = input.value.trim();
    if (!q) return;
    input.value = "";
    const box = MV.$("#chat");
    box.insertAdjacentHTML("beforeend", `<div class="bubble user">${MV.esc(q)}</div><div class="bubble" id="pending">${MV.loading("思考中…")}</div>`);
    try {
      const res = await MV.api("/api/ai/chat", { body: { code, k, question: q, history: chat } });
      chat.push({ role: "user", content: q }, { role: "assistant", content: res.text });
      MV.$("#pending").outerHTML = `<div class="bubble">${MV.esc(res.text)}</div>`;
    } catch (error) {
      MV.$("#pending").outerHTML = `<div class="bubble error">${MV.esc(error.message)}</div>`;
    }
    box.scrollTop = box.scrollHeight;
  };
};

function wireK(view, code) {
  MV.$$("#kbar button", view).forEach((b) => b.onclick = () => {
    MV.state.k = b.dataset.k;
    localStorage.setItem("mv-k", b.dataset.k);
    MV.go(`#/stock?code=${encodeURIComponent(code)}&k=${b.dataset.k}`);
  });
}

/* Order ticket. Account is picked by the server from the current mode and the code's market. */
MV.orderTicket = (root, { code = "", price = "", qty = "", trading }) => {
  const env = trading ? trading.env : "SIMULATE";
  const asset = trading ? trading.asset : "STOCK";
  root.innerHTML = `
    <div class="card-head"><h2>下单</h2><span class="sub">${env === "REAL" ? "真实账户，用的是真钱" : "模拟账户，不花真钱"}</span><span class="grow"></span>${MV.envTag(env)}${MV.assetTag(asset)}
      <a class="small" href="#/connect" data-tip="账户模式在连接页切换。">切换</a></div>
    <form id="orderForm" class="stack" style="gap:10px">
      <div class="seg" id="sideSeg"><button type="button" class="on" data-v="BUY">买入</button><button type="button" data-v="SELL">卖出</button></div>
      <label class="field">${asset === "OPTION" ? "期权代码（例如 US.AAPL260116C200000）" : "代码"}
        <input name="code" value="${MV.esc(asset === "OPTION" ? "" : code)}" placeholder="${asset === "OPTION" ? "US.AAPL260116C200000" : "HK.00700"}" required></label>
      <div class="grid cols-2" style="gap:8px">
        <label class="field">数量<input name="qty" type="number" step="any" min="0" value="${MV.esc(asset === "OPTION" ? 1 : qty || "")}" required></label>
        <label class="field">价格<input name="price" type="number" step="any" min="0" value="${MV.esc(price ? Number(price).toFixed(3) : "")}" required></label>
      </div>
      <label class="field">类型<select name="order_type"><option value="NORMAL">限价</option><option value="MARKET">市价</option></select></label>
      <button type="submit" class="${env === "REAL" ? "danger" : "primary"}">预览订单</button>
      <p class="small muted" id="posNote">正在读取持仓…</p>
      <div id="preview"></div>
    </form>`;
  let side = "BUY";
  const setSide = (value) => {
    side = value;
    MV.$$("#sideSeg button", root).forEach((x) => x.classList.toggle("on", x.dataset.v === value));
  };
  MV.$$("#sideSeg button", root).forEach((b) => b.onclick = () => setSide(b.dataset.v));
  MV.$("#orderForm", root).onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    const body = { code: form.get("code"), side, qty: Number(form.get("qty")), price: Number(form.get("price")), order_type: form.get("order_type") };
    const box = MV.$("#preview", root);
    try {
      const p = await MV.api("/api/orders/preview", { body });
      box.innerHTML = `<div class="card ${p.trd_env === "REAL" ? "warn" : ""}" style="padding:10px">
        <div class="plan-grid">
          <div><div class="k">账户</div><div class="v">${MV.envTag(p.trd_env)} ${MV.esc(p.acc_id || "未找到")}</div></div>
          <div><div class="k">方向</div><div class="v ${p.side === "BUY" ? "up" : "down"}">${p.side === "BUY" ? "买入" : "卖出"} ${MV.num(p.qty, 0)}</div></div>
          <div><div class="k">金额</div><div class="v">${MV.num(p.notional)}</div></div>
          <div><div class="k">估计费用</div><div class="v">${MV.num(p.estimated_cost)}</div></div>
        </div>
        <p class="small ${p.trd_env === "REAL" ? "down" : "cyan"}" style="margin:8px 0">${MV.esc(p.warning)}</p>
        <button type="button" class="${p.trd_env === "REAL" ? "danger" : "primary"}" id="confirmOrder">确认下单</button></div>`;
      MV.$("#confirmOrder", root).onclick = async () => {
        if (p.trd_env === "REAL" && !confirm(`真实账户下单：${p.side} ${p.code} ${p.qty} @ ${p.price}\n确定吗？`)) return;
        try {
          const res = await MV.api("/api/orders", { body: { ...body, confirmed: true, reason: "手动下单" } });
          box.innerHTML = `<p class="cyan small">已提交，订单号 ${MV.esc(res.order_id || "")}</p>`;
          MV.toast("订单已提交");
        } catch (error) { box.innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`; }
      };
    } catch (error) {
      box.innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`;
    }
  };
  const heldNote = { canSell: 0, coverQty: 0, loaded: false, wait: null };
  MV.api("/api/orders/open").then((book) => {
    const held = (book.positions || []).find((row) => row.code === code);
    const qtyHeld = held ? Number(held.qty) || 0 : 0;
    const can = held ? Number(held.can_sell_qty ?? held.qty) || 0 : 0;
    heldNote.canSell = can > 0 ? can : 0;
    heldNote.coverQty = qtyHeld < 0 ? Math.abs(qtyHeld) : 0;
    const market = code.startsWith("HK.") ? "HK" : code.startsWith("US.") ? "US" : "";
    const fund = (book.funds || []).find((row) => (row.markets || []).includes(market));
    const cash = fund ? (Number.isFinite(Number(fund.available_funds)) ? Number(fund.available_funds) : Number(fund.cash)) : null;
    const cashText = cash === null || Number.isNaN(cash) ? "" : `这个市场的模拟现金 ${MV.num(cash)}。`;
    const note = MV.$("#posNote", root);
    if (note) {
    if (qtyHeld > 0) note.textContent = `持有 ${MV.num(qtyHeld, 0)} 股，可卖 ${MV.num(heldNote.canSell, 0)}。点「卖出」会填上可卖数量。${cashText}`;
    else if (qtyHeld < 0) note.textContent = `空头 ${MV.num(qtyHeld, 0)} 股。点「买入」会填上平仓数量。${cashText}`;
    else note.textContent = `账户里没有这只股票。卖出需要先有持仓。${cashText}${cash !== null && cash < 0 ? "现金是负的，新的买入会被拒绝。" : ""}`;
    }
    heldNote.loaded = true;
    if (heldNote.wait) heldNote.wait();
  }).catch(() => {
    const note = MV.$("#posNote", root);
    if (note) note.textContent = "";
    heldNote.loaded = true;
    if (heldNote.wait) heldNote.wait();
  });
  return {
    get canSell() { return heldNote.canSell; },
    get coverQty() { return heldNote.coverQty; },
    setSide,
    setQty(qty) {
      const form = MV.$("#orderForm", root);
      if (form) form.qty.value = qty;
    },
    whenHeld(fn) {
      if (heldNote.loaded) fn();
      else heldNote.wait = fn;
    },
    fill(leg) {
      const form = MV.$("#orderForm", root);
      form.code.value = leg.code;
      form.qty.value = leg.qty;
      form.price.value = Number(leg.price).toFixed(3);
      setSide(leg.side);
      MV.$("#preview", root).innerHTML = "";
      root.scrollIntoView({ behavior: "smooth", block: "center" });
      if (leg.option && asset !== "OPTION") MV.toast("这是期权。要先到连接页把「交易什么」切到期权，才能下这一单。", true);
      else MV.toast("已填入下单框，点「预览订单」检查后再确认。");
    },
  };
};
