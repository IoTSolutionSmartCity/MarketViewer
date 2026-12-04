/* 策略库: strategy cards; clicking one explains it on a real stock with narrated trades. */
const WORDS = [
  ["看图", [
    ["K线", "一根K线代表一段时间（一天、一小时、一分钟…），记了四个价格：开盘、最高、最低、收盘。颜色表示这段时间是涨还是跌。"],
    ["均线（MA / EMA）", "最近 N 根收盘价的平均，可以当成「这段时间大家的平均买入成本」。价格在均线上方，说明这批人多数在赚钱。"],
    ["趋势 / 震荡", "趋势 = 价格朝一个方向走。震荡 = 在一个区间里来回。两种情况适合的买卖方法正好相反，所以先分清现在是哪一种。"],
    ["收口", "最近波动特别小，像弹簧被压住。之后常常会有一段大行情，但往哪边走事先不知道。"],
    ["金叉 / 死叉", "快的线从下往上穿过慢的线叫金叉，表示短期在变强。反过来叫死叉，表示短期在变弱。"],
    ["背离", "价格创了新高，但指标没有跟着创新高（或者反过来）。意思是涨或跌的力气在变小，可能要转向。"],
    ["放量 / 缩量", "成交量比平时多叫放量，比平时少叫缩量。上涨时放量更可信，没有量的上涨容易回落。"],
    ["转折点", "走势可能变方向的那一天。程序按固定规则标出来，点一下能看到当天的具体数字和原因。"],
    ["ATR（平均波动）", "这只股票平时一天上下动多少。用来定止损放多远：放得比平时的波动还近，很容易被正常抖动碰到。"],
  ]],
  ["策略和测试", [
    ["策略", "一套写死的买卖规则，例如「短均线升到长均线上面就买，跌回下面就卖」。它不猜未来，只是照规则做。"],
    ["信号", "策略在某一根K线上说「买」「卖」或「不动（观望）」。大多数日子都是观望。"],
    ["回测 / 模拟器", "拿历史K线假装照规则交易一遍，看结果。过去赚钱不代表以后赚钱，但过去都不赚钱的规则更不用考虑。"],
    ["前 70% / 后 30%", "把历史切成两段。前 70% 用来挑规则，后 30% 规则没见过，用来检验。只在前段好看的规则多半是碰巧。"],
    ["平均每笔（期望值）", "按这套规则做，平均每一笔赚或亏百分之多少，已经扣了手续费。正数才值得考虑。"],
    ["胜率", "赚钱的笔数占全部笔数的比例。胜率低也可能赚钱（少数几笔赚得很多），所以要和平均每笔一起看。"],
    ["最大回撤", "账面资金从最高点往下掉得最多的一次。它告诉你最难受的时候要扛多大的亏损。"],
    ["样本少", "成交不到 30 笔。次数太少时，结果好坏很可能只是运气，不能当结论。"],
    ["一直持有", "什么都不做，买入后一直拿着。任何策略都要和它比，比不过就没有意义。"],
    ["换挡表", "每种走势配一套进出组合：上涨时用一套，震荡时用另一套。走势确认变了，就换到那种走势对应的那一套。"],
    ["走势确认", "新的走势要连续出现几根收盘才算数。只出现一两根就变回去的，当成抖动，不换。"],
    ["逐段检验", "把后一半历史切成几段。每一段开始前，只用更早的K线重新挑一次规则，再拿去做这一段。这样得到的成绩，规则事先都没见过。"],
    ["自动交易", "在个股页选好策略后，程序按信号在模拟或真实账户下单，并持续检查新的K线。"],
  ]],
  ["下单和风险", [
    ["模拟账户 / 真实账户", "模拟账户用的是假钱，规则和真实市场一样，用来练习。真实账户用真钱，本程序默认锁住，要输入交易密码才能打开。"],
    ["止损", "事先定好的认错价。跌到这里就卖，把亏损限制在能接受的范围里。"],
    ["仓位", "这一笔买多少。本程序的建议数量按「万一止损，亏掉的大约是总资产的 1%」来算。"],
    ["限价 / 市价", "限价 = 只在你给的价格或更好的价格成交，可能买不到。市价 = 马上按当时的价格成交，价格可能比你看到的差一点。"],
    ["滑点", "实际成交价和你看到的价格之间的差。买得急、成交量小的时候差得更多。"],
    ["自动规则", "让程序按某个策略的信号自己下单。默认只在模拟账户里运行。"],
    ["当日亏损上限", "一天最多允许亏多少。亏到这条线，所有自动交易马上关掉，等你手动恢复。不设时，模拟账户仍会自动跑，真实账户不会。"],
    ["急停", "左下角的红色按钮。一按就关掉全部自动交易，并撤掉程序挂出去还没成交的订单。"],
    ["期权（认购 / 认沽）", "一份合约。认购 = 以后能按约定价格买入的权利，看涨时用。认沽 = 以后能按约定价格卖出的权利，可以当成给股票买的保险。买期权最多亏掉付出去的权利金。"],
    ["做空", "先借股票卖出，以后再买回来还。跌了赚钱，涨了亏钱。买股票最多亏掉本金，做空的亏损没有上限，还要付借股费。个股页的「考虑做空」打开后，分析会把卖空也算进去；自动下单仍然不会替你卖空。"],
    ["OpenD", "富途提供的一个小程序。行情、自选和下单都要经过它，所以要先打开并登录，这个网站才有数据。"],
  ]],
];
MV.pages.library = async (view, params) => {
  const lib = await MV.library();
  const sid = params.get("s");
  if (sid) return strategyDetail(view, lib, sid, (params.get("code") || "").toUpperCase());
  const tab = params.get("tab") || "strategies";
  view.innerHTML = `
    <div class="page-head"><div><h1>策略库</h1><div class="sub">点开任意一个策略，会用你本地已有的一只股票，一笔一笔讲它为什么买、为什么卖。</div></div>
      <span class="grow"></span>
      <div class="seg" id="libTabs"><button data-t="strategies">策略</button><button data-t="indicators">指标</button><button data-t="states">走势判断</button><button data-t="words">名词解释</button></div></div>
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
  if (tab === "words") {
    body.innerHTML = WORDS.map(([title, list]) => `<h3 style="margin:6px 0 10px">${title}</h3>
      <div class="strategy-cards" style="margin-bottom:18px">${list.map(([word, text]) => `<section class="card"><b>${word}</b><p class="help" style="margin-top:6px;color:var(--text-2)">${text}</p></section>`).join("")}</div>`).join("");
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
