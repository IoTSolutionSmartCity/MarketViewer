/* 指标说明: a side drawer that explains an indicator family with the stock's own live numbers. */
MV.guide = (() => {
  const LINE_FAMILY = {
    sma5: "ma", sma10: "ma", sma20: "ma", sma60: "ma", ema9: "ma", ema21: "ma", ema50: "ma", ema20: "ma",
    boll_mid: "boll", boll_up: "boll", boll_low: "boll",
    dif: "macd", dea: "macd", macd: "macd", rsi14: "rsi", k: "kdj", d: "kdj", j: "kdj",
    atr14: "atr", adx: "adx", obv: "obv", cmf: "cmf", vol_ratio: "vr",
  };
  const ORDER = ["macd", "ma", "boll", "rsi", "kdj", "adx", "atr", "vr", "obv", "cmf", "state"];

  /* ---- data access ---- */
  const index = (data) => {
    if (data._ix) return data._ix;
    const pos = new Map(data.candles.map((bar, i) => [bar.time, i]));
    const at = {};
    for (const [name, points] of Object.entries(data.indicators || {})) {
      const arr = new Array(data.candles.length).fill(null);
      for (const p of points) { const i = pos.get(p.time); if (i !== undefined) arr[i] = p.value; }
      at[name] = arr;
    }
    const vol = data.candles.map((b) => b.volume || 0);
    const vol20 = vol.map((_v, i) => (i >= 20 ? vol.slice(i - 20, i).reduce((a, b) => a + b, 0) / 20 : null));
    data._ix = { pos, at, vol20 };
    return data._ix;
  };
  const ctxAt = (data, time) => {
    const ix = index(data);
    let i = time !== undefined && time !== null ? ix.pos.get(time) : undefined;
    if (i === undefined) i = data.candles.length - 1;
    const v = (name, j = i) => {
      const arr = ix.at[name];
      const x = arr ? arr[j] : null;
      return x === null || x === undefined || Number.isNaN(x) ? null : x;
    };
    return { data, i, bar: data.candles[i], prev: data.candles[i - 1], v, vol20: ix.vol20[i] };
  };
  const crosses = (c, a, b, limit = 4, look = 400) => {
    const out = [];
    for (let j = c.i; j > Math.max(0, c.i - look) && out.length < limit; j -= 1) {
      const x1 = c.v(a, j), y1 = c.v(b, j), x0 = c.v(a, j - 1), y0 = c.v(b, j - 1);
      if ([x1, y1, x0, y0].some((x) => x === null)) continue;
      if (x0 <= y0 && x1 > y1) out.push({ j, kind: "gold" });
      else if (x0 >= y0 && x1 < y1) out.push({ j, kind: "dead" });
    }
    return out;
  };
  const f = (x, d = 2) => MV.num(x, d);
  const tone = (good) => (good === null ? "" : good ? "up" : "down");

  /* ---- mini chart from the stock's own data ---- */
  const mini = (c, series, { bars = 60, levels = [], hist = null, marks = [] } = {}) => {
    const from = Math.max(0, c.i - bars + 1);
    const idx = [];
    for (let j = from; j <= c.i; j += 1) idx.push(j);
    const values = [];
    for (const s of series) for (const j of idx) { const x = c.v(s.name, j); if (x !== null) values.push(x); }
    if (hist) for (const j of idx) { const x = c.v(hist, j); if (x !== null) values.push(x); }
    values.push(...levels);
    if (values.length < 2) return "";
    const w = 400, h = 130, pad = 6;
    let lo = Math.min(...values), hi = Math.max(...values);
    if (hi === lo) hi = lo + 1;
    const X = (k) => pad + (k / Math.max(1, idx.length - 1)) * (w - pad * 2);
    const Y = (x) => pad + (1 - (x - lo) / (hi - lo)) * (h - pad * 2);
    let svg = "";
    for (const level of levels) svg += `<line x1="0" x2="${w}" y1="${Y(level)}" y2="${Y(level)}" stroke="#3a4658" stroke-dasharray="3 3"/><text x="${w - 2}" y="${Y(level) - 2}" text-anchor="end" class="lv">${level}</text>`;
    if (hist) {
      const zero = Y(Math.max(lo, Math.min(hi, 0)));
      const bw = Math.max(1, (w - pad * 2) / idx.length - 1);
      idx.forEach((j, k) => {
        const x = c.v(hist, j);
        if (x === null) return;
        svg += `<rect x="${X(k) - bw / 2}" width="${bw}" y="${Math.min(zero, Y(x))}" height="${Math.abs(Y(x) - zero)}" fill="${x >= 0 ? "var(--up)" : "var(--down)"}" opacity=".5"/>`;
      });
    }
    for (const s of series) {
      let d = "";
      idx.forEach((j, k) => { const x = c.v(s.name, j); if (x !== null) d += `${d ? "L" : "M"}${X(k).toFixed(1)},${Y(x).toFixed(1)}`; });
      svg += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="1.6"/>`;
    }
    for (const m of marks) {
      const k = m.j - from;
      if (k < 0) continue;
      const y = Y(c.v(series[0].name, m.j));
      svg += `<circle cx="${X(k)}" cy="${y}" r="4.5" fill="none" stroke="${m.kind === "gold" ? "var(--up)" : "var(--down)"}" stroke-width="2"/>`
        + `<text x="${X(k)}" y="${m.kind === "gold" ? y + 16 : y - 9}" text-anchor="middle" class="mk ${m.kind}">${m.kind === "gold" ? "金叉" : "死叉"}</text>`;
    }
    const legend = series.map((s) => `<span><i style="background:${s.color}"></i>${MV.esc(s.label)}</span>`).join("")
      + (hist ? `<span><i style="background:var(--up);opacity:.6"></i>柱</span>` : "");
    return `<div class="g-mini"><div class="g-mini-legend">${legend}<span class="muted">最近 ${idx.length} 根</span></div>
      <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${svg}</svg></div>`;
  };

  /* ---- families: text + live reading ---- */
  const F = {};
  F.macd = {
    title: "MACD：DIF、DEA 和柱子",
    lines: ["dif", "dea", "macd"],
    brief(c) {
      const dif = c.v("dif"), dea = c.v("dea"), hist = c.v("macd"), hist0 = c.v("macd", c.i - 1);
      if (dif === null || dea === null) return [];
      const cross = crosses(c, "dif", "dea", 1, 1)[0];
      let text = dif > dea ? "短期的力气向上（DIF 在 DEA 上方）" : "短期的力气向下（DIF 在 DEA 下方）";
      if (cross) text = cross.kind === "gold" ? "今天金叉：短期的力气刚由弱转强" : "今天死叉：短期的力气刚由强转弱";
      text += dif > 0 ? "；中期偏强（0 轴上方）" : "；中期偏弱（0 轴下方）";
      if (hist !== null && hist0 !== null) text += Math.abs(hist) > Math.abs(hist0) ? "，力度在加大" : "，力度在减小";
      return [{ label: "MACD", value: `DIF ${f(dif, 3)} / DEA ${f(dea, 3)} / 柱 ${f(hist, 3)}`, text, tone: tone(dif > dea), event: cross ? (cross.kind === "gold" ? "MACD 金叉" : "MACD 死叉") : "" }];
    },
    body(c) {
      const dif = c.v("dif"), dea = c.v("dea"), hist = c.v("macd");
      const list = crosses(c, "dif", "dea", 4);
      const rows = list.map((x) => {
        const close = c.data.candles[x.j].close;
        const after = c.bar.close / close - 1;
        return `<tr><td>${MV.day(c.data.candles[x.j].time)}</td><td class="${x.kind === "gold" ? "up" : "down"}">${x.kind === "gold" ? "金叉" : "死叉"}</td>
          <td>${c.v("dif", x.j) > 0 ? "0 轴上方" : "0 轴下方"}</td><td class="num ${MV.cls(after)}">${MV.pct(after)}</td></tr>`;
      }).join("");
      const recent = list.filter((x) => c.i - x.j <= 60);
      return `
        ${mini(c, [{ name: "dif", label: "DIF 快线", color: "#5ee6f0" }, { name: "dea", label: "DEA 慢线", color: "#f2b632" }], { hist: "macd", levels: [0], marks: recent })}
        <div class="g-sec"><h4>三样东西</h4>
          <dl class="g-dl">
            <dt><b class="cyan">DIF</b>（快线）</dt><dd>= 12 日 EMA − 26 日 EMA。短期平均价比长期平均价高多少。<b>DIF &gt; 0</b>：12 日均线在 26 日均线上方，中期偏多；数值越大，涨得越猛。</dd>
            <dt><b class="amber">DEA</b>（慢线 / 信号线）</dt><dd>= DIF 的 9 日 EMA。它是把 DIF 再平滑一次，所以比 DIF 慢半拍。</dd>
            <dt><b>MACD 柱</b></dt><dd>= 2 ×（DIF − DEA）（富途口径）。柱在 0 上方 = DIF 高于 DEA。<b>柱子变长</b> = 动能在加强，<b>柱子缩短</b> = 动能在减弱，通常比交叉早几根K线出现。</dd>
          </dl></div>
        <div class="g-sec"><h4>怎么看</h4><ul class="g-list">
          <li><b class="up">金叉</b>：DIF 从下往上穿过 DEA，短期动能转强。<b>在 0 轴上方的金叉更可靠</b>；0 轴下方的金叉往往只是下跌中的反弹。</li>
          <li><b class="down">死叉</b>：DIF 从上往下穿过 DEA，短期动能转弱。0 轴下方的死叉说明跌势在延续。</li>
          <li><b>0 轴</b>：DIF 上穿 0 轴 = 12 日均线升上 26 日均线，中期由空转多；下穿则相反。</li>
          <li><b>背离</b>：价格创新高但 DIF 没创新高 = 顶背离（涨不动了）；价格创新低但 DIF 没创新低 = 底背离（跌不动了）。</li>
          <li><b>局限</b>：震荡行情里会频繁金叉死叉、来回打脸。配合 ADX &gt; 25 或价格在 60 均线上方一起看。</li>
        </ul></div>
        <div class="g-sec"><h4>这只股票最近的交叉</h4>${rows ? `<table class="g-table"><thead><tr><th>日期</th><th>交叉</th><th>位置</th><th class="num">到 ${MV.day(c.bar.time)} 涨跌</th></tr></thead><tbody>${rows}</tbody></table>` : `<p class="muted">最近没有交叉。</p>`}</div>
        <div class="g-now">现在：DIF ${f(dif, 3)}，DEA ${f(dea, 3)}，柱 ${f(hist, 3)}。${dif === null ? "" : (dif > dea ? "DIF 在 DEA 上方（短期向上）" : "DIF 在 DEA 下方（短期向下）") + "，" + (dif > 0 ? "在 0 轴上方（中期偏多）。" : "在 0 轴下方（中期偏空）。")}</div>`;
    },
  };
  F.ma = {
    title: "均线（MA / EMA）",
    lines: ["sma5", "sma10", "sma20", "sma60", "ema20"],
    brief(c) {
      const s20 = c.v("sma20"), s60 = c.v("sma60"), close = c.bar.close;
      if (s20 === null) return [];
      const text = `收盘价比最近 20 根的平均价${close > s20 ? "高" : "低"}${s60 !== null ? `，比 60 根的平均价${close > s60 ? "高" : "低"}` : ""}${s60 !== null ? (s20 > s60 ? "；短期平均价在长期之上（多头排列）" : "；短期平均价在长期之下（空头排列）") : ""}`;
      return [{ label: "均线", value: `MA20 ${f(s20, 3)}${s60 !== null ? ` / MA60 ${f(s60, 3)}` : ""}`, text, tone: tone(close > s20) }];
    },
    body(c) {
      const close = c.bar.close;
      const names = [["sma5", "5 日"], ["sma10", "10 日"], ["sma20", "20 日"], ["sma60", "60 日"], ["ema20", "20 日 EMA"]];
      const rows = names.map(([n, l]) => { const x = c.v(n); return x === null ? "" : `<tr><td>${l}</td><td class="num">${f(x, 3)}</td><td class="num ${MV.cls(close / x - 1)}">${MV.pct(close / x - 1)}</td></tr>`; }).join("");
      const s20 = c.v("sma20"), s20b = c.v("sma20", c.i - 5);
      return `
        <div class="g-sec"><p>均线 = 最近 N 根收盘价的平均值，可以理解为“最近 N 天买入的人的平均成本”。收盘在均线上方，说明这批人整体赚钱，更愿意拿着。</p>
        <ul class="g-list">
          <li><b>MA（SMA）</b>：简单平均，每天权重一样。<b>EMA</b>：越近的日子权重越大，转向更快。</li>
          <li><b>多头排列</b>：5 &gt; 10 &gt; 20 &gt; 60，短期成本高于长期，趋势向上；<b>空头排列</b>反过来。</li>
          <li><b>均线金叉</b>：短均线上穿长均线（例如 20 上穿 60）是趋势转多的常用信号，但比 MACD 更慢。</li>
          <li><b>局限</b>：震荡时价格会反复穿越均线；均线是“过去的平均”，永远比价格慢。</li>
        </ul></div>
        <div class="g-sec"><h4>现在（收盘 ${f(close, 3)}）</h4><table class="g-table"><thead><tr><th>均线</th><th class="num">数值</th><th class="num">收盘偏离</th></tr></thead><tbody>${rows}</tbody></table>
        ${s20 !== null && s20b !== null ? `<p class="small">20 日均线最近 5 根${s20 > s20b ? "<b class='up'>向上</b>" : "<b class='down'>向下</b>"}（${MV.pct(s20 / s20b - 1)}）。</p>` : ""}</div>`;
    },
  };
  F.boll = {
    title: "布林带（BOLL）",
    lines: ["boll_mid", "boll_up", "boll_low"],
    brief(c) {
      const up = c.v("boll_up"), low = c.v("boll_low");
      if (up === null || low === null || up === low) return [];
      const b = (c.bar.close - low) / (up - low);
      const text = b > 1 ? "冲出了近期价格区间的上边：很强，也可能过热" : b < 0 ? "跌出了近期价格区间的下边：很弱，也可能跌过头" : `在近期价格区间的 ${(b * 100).toFixed(0)}% 位置（0% 是下边，100% 是上边）`;
      return [{ label: "布林", value: `上 ${f(up, 3)} / 下 ${f(low, 3)}`, text, tone: b > 1 ? null : b < 0 ? null : tone(b >= 0.5) }];
    },
    body(c) {
      const up = c.v("boll_up"), low = c.v("boll_low"), mid = c.v("boll_mid");
      const widths = [];
      for (let j = Math.max(0, c.i - 120); j <= c.i; j += 1) { const u = c.v("boll_up", j), l = c.v("boll_low", j), m = c.v("boll_mid", j); if (u !== null && m) widths.push((u - l) / m); }
      const wNow = up !== null && mid ? (up - low) / mid : null;
      const rank = wNow !== null && widths.length > 20 ? widths.filter((x) => x < wNow).length / widths.length : null;
      const b = up !== null && up !== low ? (c.bar.close - low) / (up - low) : null;
      return `
        <div class="g-sec"><ul class="g-list">
          <li><b>中轨</b> = 20 日均线；<b>上轨 / 下轨</b> = 中轨 ± 2 倍标准差。大约 95% 的收盘价落在带内。</li>
          <li><b>%B</b> = 收盘在带里的位置：0 = 下轨，100% = 上轨。震荡时碰上轨偏贵、碰下轨偏便宜（回归类策略）。</li>
          <li><b>趋势里</b>价格会沿着上轨（或下轨）走，这时碰上轨不是卖点，是强势。</li>
          <li><b>收口</b>：带宽缩到近半年最窄，常常是大行情前的安静期；之后向哪边突破，往往就走哪边。</li>
        </ul></div>
        <div class="g-now">现在：上轨 ${f(up, 3)}，中轨 ${f(mid, 3)}，下轨 ${f(low, 3)}；%B ${b === null ? "—" : (b * 100).toFixed(0) + "%"}；带宽 ${wNow === null ? "—" : (wNow * 100).toFixed(1) + "%"}${rank === null ? "" : `，在近 120 根里处于 ${(rank * 100).toFixed(0)}% 分位${rank < 0.2 ? "（收口）" : ""}`}。</div>`;
    },
  };
  F.rsi = {
    title: "RSI 相对强弱",
    lines: ["rsi14"],
    brief(c) {
      const r = c.v("rsi14");
      if (r === null) return [];
      const text = r >= 70 ? "涨得太急，短期容易歇一歇（超买，高于 70）" : r <= 30 ? "跌得太急，短期容易反弹（超卖，低于 30）" : r >= 50 ? "偏强，没有过热（50 到 70 之间）" : "偏弱，没有跌过头（30 到 50 之间）";
      return [{ label: "RSI14", value: f(r, 1), text, tone: r >= 70 || r <= 30 ? null : tone(r >= 50), event: r >= 70 ? "RSI 超买" : r <= 30 ? "RSI 超卖" : "" }];
    },
    body(c) {
      const r = c.v("rsi14");
      return `${mini(c, [{ name: "rsi14", label: "RSI14", color: "#b69cff" }], { levels: [70, 50, 30] })}
        <div class="g-sec"><ul class="g-list">
          <li>RSI = 最近 14 根里“上涨幅度”占“总波动幅度”的比例，0 到 100。</li>
          <li><b>&gt; 70 超买</b>：短期涨得太急；<b>&lt; 30 超卖</b>：跌得太急。震荡行情里可以反着做（RSI 回归策略）。</li>
          <li><b>50 是强弱分界</b>：趋势向上时 RSI 通常在 40-80 之间来回，跌不破 40 说明强。</li>
          <li><b>背离</b>：价格新低但 RSI 没新低 = 底背离，下跌动能在减弱。</li>
          <li><b>局限</b>：强势股可以长时间超买，单靠“超买就卖”会卖飞。</li>
        </ul></div>
        <div class="g-now">现在 RSI14 = ${f(r, 1)}。</div>`;
    },
  };
  F.kdj = {
    title: "KDJ 随机指标",
    lines: ["k", "d", "j"],
    brief(c) {
      const k = c.v("k"), d = c.v("d");
      if (k === null || d === null) return [];
      const cross = crosses(c, "k", "d", 1, 1)[0];
      let text = k > 80 ? "高位（>80）" : k < 20 ? "低位（<20）" : "中间区域";
      text += k > d ? "，K 在 D 上方" : "，K 在 D 下方";
      if (cross) text = (cross.kind === "gold" ? "今天 KDJ 金叉，" : "今天 KDJ 死叉，") + text;
      return [{ label: "KDJ", value: `K ${f(k, 1)} / D ${f(d, 1)} / J ${f(c.v("j"), 1)}`, text, tone: tone(k > d), event: cross ? (cross.kind === "gold" ? "KDJ 金叉" : "KDJ 死叉") : "" }];
    },
    body(c) {
      return `${mini(c, [{ name: "k", label: "K", color: "#5ee6f0" }, { name: "d", label: "D", color: "#f2b632" }, { name: "j", label: "J", color: "#ff7eb6" }], { levels: [80, 20], marks: crosses(c, "k", "d", 6).filter((x) => c.i - x.j <= 60) })}
        <div class="g-sec"><ul class="g-list">
          <li>RSV = 收盘在最近 9 根最高最低之间的位置（0-100）；<b>K</b> = RSV 的平滑，<b>D</b> = K 的平滑，<b>J</b> = 3K − 2D（最敏感）。</li>
          <li><b>低位金叉</b>（K 在 20 附近上穿 D）是震荡行情里的买点参考；<b>高位死叉</b>（80 附近）是卖点参考。</li>
          <li>J 大于 100 或小于 0 说明非常极端，常常很快回来。</li>
          <li><b>局限</b>：KDJ 很灵敏，信号多、假信号也多，趋势行情里会钝化。</li>
        </ul></div>
        <div class="g-now">现在 K ${f(c.v("k"), 1)}，D ${f(c.v("d"), 1)}，J ${f(c.v("j"), 1)}。</div>`;
    },
  };
  F.adx = {
    title: "ADX 趋势强度",
    lines: ["adx"],
    brief(c) {
      const a = c.v("adx");
      if (a === null) return [];
      return [{ label: "ADX", value: f(a, 1), text: a > 25 ? "有明显的方向（高于 25），但它不说是涨还是跌" : a < 20 ? "没有方向，来回震荡（低于 20）" : "方向不明显（20 到 25 之间）", tone: null }];
    },
    body(c) {
      const a = c.v("adx");
      return `${mini(c, [{ name: "adx", label: "ADX", color: "#f2b632" }], { levels: [25, 20] })}
        <div class="g-sec"><ul class="g-list">
          <li>ADX 只说<b>趋势有多强</b>，不说方向。涨得猛和跌得猛，ADX 都会高。</li>
          <li><b>&gt; 25</b>：有趋势，适合均线、MACD、海龟这类趋势策略；<b>&lt; 20</b>：没趋势，适合布林、RSI、KDJ 这类回归策略。</li>
          <li>本软件的“走势状态”就是用 ADX 加上均线方向判断的。</li>
        </ul></div>
        <div class="g-now">现在 ADX = ${f(a, 1)}。</div>`;
    },
  };
  F.atr = {
    title: "ATR 平均波动",
    lines: ["atr14"],
    brief(c) {
      const a = c.v("atr14");
      if (a === null) return [];
      return [{ label: "ATR14", value: f(a, 3), text: `平时一根K线大约动 ${(a / c.bar.close * 100).toFixed(2)}%；止损参考放在 ${f(c.bar.close - 2 * a, 3)}（两倍波动之外）`, tone: null }];
    },
    body(c) {
      const a = c.v("atr14");
      return `<div class="g-sec"><ul class="g-list">
          <li>ATR = 最近 14 根K线“真实波幅”的平均（包括跳空）。它衡量<b>这只股票平时一天能动多少</b>。</li>
          <li><b>用途：定止损和仓位</b>。止损放在 2 倍 ATR 外，正常波动不会扫到你；仓位 = 愿意亏的钱 ÷ 止损距离。</li>
          <li>ATR 突然变大，说明市场开始激动（常见于突破或恐慌）。</li>
        </ul></div>
        <div class="g-now">现在 ATR14 = ${f(a, 3)}（股价的 ${a === null ? "—" : (a / c.bar.close * 100).toFixed(2)}%）。2 倍 ATR 止损参考：${a === null ? "—" : f(c.bar.close - 2 * a, 3)}。</div>`;
    },
  };
  F.vr = {
    title: "成交量与量比",
    lines: ["vol_ratio"],
    brief(c) {
      const vr = c.v("vol_ratio");
      const r20 = c.vol20 ? (c.bar.volume || 0) / c.vol20 : null;
      if (vr === null && r20 === null) return [];
      const big = r20 !== null && r20 >= 2;
      const text = r20 === null ? "" : r20 >= 2 ? "成交是平时的两倍以上（放巨量），有大事发生" : r20 >= 1.3 ? "成交比平时多（放量）" : r20 <= 0.7 ? "成交比平时少（缩量）" : "成交量和平时差不多";
      return [{ label: "成交量", value: `${MV.num(c.bar.volume, 0)}（${r20 === null ? "—" : r20.toFixed(2) + " 倍 20 日均量"}）`, text, tone: null, event: big ? "放巨量" : "" }];
    },
    body(c) {
      const r20 = c.vol20 ? (c.bar.volume || 0) / c.vol20 : null;
      return `<div class="g-sec"><ul class="g-list">
          <li><b>量比</b> = 这根成交量 ÷ 前 5 根平均成交量。&gt; 1.5 明显放量，&lt; 0.7 明显缩量。</li>
          <li><b>放量上涨</b>：买盘积极，上涨更可信；<b>缩量上涨</b>：跟的人少，容易涨不动。</li>
          <li><b>放量下跌</b>：有人急着卖，要小心；<b>缩量下跌</b>：卖压在减弱，常见于回调末段。</li>
          <li>突破前高时要有量配合；没有量的突破容易是假突破。</li>
        </ul></div>
        <div class="g-now">这根成交量 ${MV.num(c.bar.volume, 0)}，是前 20 根平均的 ${r20 === null ? "—" : r20.toFixed(2)} 倍；量比 ${f(c.v("vol_ratio"), 2)}。</div>`;
    },
  };
  F.obv = {
    title: "OBV 能量潮",
    lines: ["obv"],
    brief(c) {
      const o = c.v("obv"), o20 = c.v("obv", c.i - 20), p20 = c.data.candles[c.i - 20];
      if (o === null || o20 === null || !p20) return [];
      const up = o > o20, pup = c.bar.close > p20.close;
      return [{ label: "OBV", value: up ? "20 根上升" : "20 根下降", text: up === pup ? "和价格同向" : up ? "价跌量升：可能有资金承接" : "价涨量跌：上涨缺量", tone: tone(up) }];
    },
    body(c) {
      return `${mini(c, [{ name: "obv", label: "OBV", color: "#7cc4ff" }])}
        <div class="g-sec"><ul class="g-list">
          <li>OBV 把成交量累加：收涨那天加上当天成交量，收跌那天减去。它表示“资金在进还是在出”。</li>
          <li>只看<b>方向</b>，不看数值大小。OBV 和价格一起创新高 = 健康上涨。</li>
          <li><b>背离</b>：价格涨、OBV 不涨，说明上涨没有量能支持。</li>
        </ul></div>`;
    },
  };
  F.cmf = {
    title: "CMF 资金流",
    lines: ["cmf"],
    brief(c) {
      const x = c.v("cmf");
      if (x === null) return [];
      return [{ label: "CMF", value: f(x, 3), text: x > 0.1 ? "买的人更主动，钱在流入" : x < -0.1 ? "卖的人更主动，钱在流出" : "买卖力量差不多", tone: Math.abs(x) < 0.05 ? null : tone(x > 0) }];
    },
    body(c) {
      return `${mini(c, [{ name: "cmf", label: "CMF", color: "#ff9f68" }], { levels: [0.1, 0, -0.1] })}
        <div class="g-sec"><ul class="g-list">
          <li>CMF 看最近 20 根，每天收盘靠近最高价算“流入”、靠近最低价算“流出”，再按成交量加权。范围 −1 到 1。</li>
          <li><b>&gt; 0.1</b> 资金持续流入；<b>&lt; −0.1</b> 持续流出。</li>
          <li>价格新高但 CMF 下降，说明大资金没跟。</li>
        </ul></div>
        <div class="g-now">现在 CMF = ${f(c.v("cmf"), 3)}。</div>`;
    },
  };
  F.state = {
    title: "走势状态（背景色）",
    lines: [],
    brief(c) {
      const text = {
        up: "一段时间以来高点和低点都在抬高，方向向上",
        down: "一段时间以来高点和低点都在降低，方向向下",
        range: "没有方向，在一个价格区间里来回",
        squeeze: "最近波动特别小，像在蓄力，往哪边走还不知道",
      }[c.bar.state] || "方向不清楚，几种信号对不上";
      return [{ label: "走势", value: MV.STATE_NAME[c.bar.state] || "不明", text, tone: c.bar.state === "up" ? "up" : c.bar.state === "down" ? "down" : null }];
    },
    body(c) {
      return `<div class="g-sec"><ul class="g-list">
          <li><b class="up">上涨趋势</b>：ADX &gt; 25，价格在 20、60 均线上方，高点低点都在抬高。适合趋势策略。</li>
          <li><b class="down">下跌趋势</b>：ADX &gt; 25，价格在两条均线下方，高低点都在降低。只做多的策略应该空仓。</li>
          <li><b class="cyan">震荡</b>：ADX &lt; 20，没有方向。适合布林、RSI、KDJ 这类回归策略。</li>
          <li><b class="amber">收口</b>：布林带宽在近半年最窄的 20%，常常是大行情前的安静期。</li>
        </ul></div>
        <div class="g-now">${MV.day(c.bar.time)} 的状态：${MV.STATE_NAME[c.bar.state] || "不明"}。</div>`;
    },
  };

  /* ---- drawer ---- */
  let drawer = null;
  const close = () => { if (drawer) drawer.remove(); drawer = null; document.removeEventListener("keydown", onKey); };
  const onKey = (event) => { if (event.key === "Escape") close(); };
  const strategiesFor = async (fam) => {
    const lib = await MV.library();
    const key = { ma: /^ma_|adx_trend/, macd: /macd/, boll: /boll/, rsi: /rsi/, kdj: /kdj/, adx: /adx/, atr: /turtle/, vr: /volume|squeeze/ }[fam];
    return key ? lib.strategies.filter((s) => key.test(s.id)) : [];
  };
  const open = async (fam, data, time) => {
    if (!F[fam]) fam = "macd";
    close();
    const c = ctxAt(data, time);
    drawer = document.createElement("div");
    drawer.className = "g-wrap";
    drawer.innerHTML = `<div class="g-shade"></div><aside class="g-drawer" role="dialog" aria-label="指标说明">
      <div class="g-head"><div><div class="g-kicker">${MV.esc(data.name || "")} · ${MV.esc(data.code || "")} · ${MV.day(c.bar.time)}</div><h2>${MV.esc(F[fam].title)}</h2></div>
        <span class="grow"></span><button class="sm ghost" id="gClose" aria-label="关闭">✕</button></div>
      <div class="g-tabs">${ORDER.map((id) => `<button class="${id === fam ? "on" : ""}" data-f="${id}">${MV.esc(F[id].title.split(/[（：(]/)[0])}</button>`).join("")}</div>
      <div class="g-body">
        <div class="g-reading">${F[fam].brief(c).map((r) => `<div><span class="k">${MV.esc(r.label)}</span><b class="${r.tone || ""}">${MV.esc(r.value)}</b><span class="t">${MV.esc(r.text)}</span></div>`).join("") || `<span class="muted">这根K线还没有足够的数据计算。</span>`}</div>
        ${F[fam].body(c)}
        <div class="g-sec" id="gStrats"></div>
        <p class="small muted">数值按 ${MV.day(c.bar.time)} 这根K线计算${time ? "（图上悬停的位置）" : "（最新一根）"}。指标描述的是过去，不保证以后。</p>
      </div></aside>`;
    document.body.appendChild(drawer);
    drawer.querySelector(".g-shade").onclick = close;
    drawer.querySelector("#gClose").onclick = close;
    drawer.querySelectorAll(".g-tabs button").forEach((b) => b.onclick = () => open(b.dataset.f, data, time));
    document.addEventListener("keydown", onKey);
    const list = await strategiesFor(fam);
    const box = drawer && drawer.querySelector("#gStrats");
    if (box && list.length) box.innerHTML = `<h4>用到它的策略</h4><ul class="g-list">${list.map((s) => `<li><b>${MV.esc(s.name)}</b>：${MV.esc(s.summary)}</li>`).join("")}</ul>`;
  };

  const readings = (data, time, families) => {
    const c = ctxAt(data, time);
    const out = [];
    for (const fam of families) if (F[fam]) out.push(...F[fam].brief(c).map((r) => ({ ...r, fam })));
    return { c, out };
  };

  return { open, close, readings, ctxAt, index, family: (line) => LINE_FAMILY[line], LINE_FAMILY, ORDER, F };
})();
