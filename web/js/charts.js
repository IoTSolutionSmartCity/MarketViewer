/* Lightweight Charts wrappers: candles with state bands, synced sub charts, equity curves. */
MV.COLORS = ["#5ee6f0", "#f2b632", "#b69cff", "#7cc4ff", "#ff9f68", "#9be29b", "#ff7eb6", "#e5e7eb", "#f87171", "#a3e635"];

MV.charts = {
  base(el, k, extra = {}) {
    const intraday = MV.intraday(k || "1d");
    const chart = LightweightCharts.createChart(el, {
      autoSize: true,
      layout: { background: { color: "transparent" }, textColor: "#7d8a9b", fontFamily: "JetBrains Mono, SF Mono, Menlo, monospace", fontSize: 11 },
      grid: { vertLines: { color: "#141b25" }, horzLines: { color: "#141b25" } },
      rightPriceScale: { borderColor: "#222c3a" },
      timeScale: { borderColor: "#222c3a", timeVisible: intraday, secondsVisible: false, rightOffset: 6 },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      localization: { timeFormatter: (time) => MV.day(time, intraday), priceFormatter: (p) => MV.num(p, Math.abs(p) < 10 ? 3 : 2) },
      ...extra,
    });
    MV.state.charts.push(chart);
    return chart;
  },

  bandColor(state) {
    const up = MV.css("--up");
    const down = MV.css("--down");
    return {
      up: up + "1f",
      down: down + "1f",
      range: "rgba(94,230,240,0.07)",
      squeeze: "rgba(242,182,50,0.12)",
    }[state] || "rgba(0,0,0,0)";
  },

  candles(el, candles, opts = {}) {
    const chart = MV.charts.base(el, opts.k);
    const up = MV.css("--up");
    const down = MV.css("--down");
    let bands = null;
    if (opts.bands !== false) {
      bands = chart.addHistogramSeries({ priceScaleId: "bands", priceLineVisible: false, lastValueVisible: false, base: 0 });
      chart.priceScale("bands").applyOptions({ scaleMargins: { top: 0, bottom: 0 }, visible: false });
      bands.setData(candles.map((bar) => ({ time: bar.time, value: 1, color: MV.charts.bandColor(bar.state) })));
    }
    const pin = chart.addHistogramSeries({ priceScaleId: "pin", priceLineVisible: false, lastValueVisible: false, base: 0 });
    chart.priceScale("pin").applyOptions({ scaleMargins: { top: 0, bottom: 0 }, visible: false });
    const candle = chart.addCandlestickSeries({
      upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down,
      priceLineColor: "#5ee6f0",
    });
    candle.setData(candles.map((bar) => ({ time: bar.time, open: bar.open, high: bar.high, low: bar.low, close: bar.close })));
    let volume = null;
    if (opts.volume !== false) {
      volume = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol", priceLineVisible: false, lastValueVisible: false });
      chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
      volume.setData(candles.map((bar) => ({ time: bar.time, value: bar.volume || 0, color: (bar.close >= bar.open ? up : down) + "55" })));
    }
    chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.06, bottom: 0.2 } });
    return { chart, candle, volume, bands, pin, candles };
  },

  line(chart, points, { color, scale = "right", title = "", width = 1.4, style = 0 } = {}) {
    const series = chart.addLineSeries({
      color, lineWidth: width, lineStyle: style, priceScaleId: scale, title, priceLineVisible: false,
      lastValueVisible: false, crosshairMarkerRadius: 3,
    });
    series.setData(points || []);
    return series;
  },

  histogram(chart, points, { scale = "right", up, down } = {}) {
    const series = chart.addHistogramSeries({ priceScaleId: scale, priceLineVisible: false, lastValueVisible: false });
    series.setData((points || []).map((p) => ({ time: p.time, value: p.value, color: (p.value >= 0 ? up : down) + "aa" })));
    return series;
  },

  setMarkers(series, list) {
    const merged = new Map();
    for (const mark of list) {
      const key = `${mark.time}|${mark.position}`;
      const prev = merged.get(key);
      if (!prev) merged.set(key, { ...mark });
      else if (mark.text && !String(prev.text || "").includes(mark.text)) prev.text = `${prev.text || ""} ${mark.text}`.trim().slice(0, 40);
    }
    series.setMarkers([...merged.values()].sort((a, b) => a.time - b.time));
  },

  tradeMarks(list, label = "") {
    const up = MV.css("--up");
    const down = MV.css("--down");
    const result = (mark) => (mark.pnl !== undefined && mark.pnl !== null ? " " + MV.pct(mark.pnl, 1) : label);
    const text = {
      buy: () => `买${label}`, sell: (mark) => `卖${result(mark)}`,
      short: () => `卖空${label}`, cover: (mark) => `买回${result(mark)}`,
    };
    return list.map((mark) => {
      const below = mark.side === "buy" || mark.side === "cover";
      return {
        time: mark.time,
        position: below ? "belowBar" : "aboveBar",
        color: below ? up : down,
        shape: below ? "arrowUp" : "arrowDown",
        text: text[mark.side](mark),
      };
    });
  },

  turnMarks(turns) {
    const up = MV.css("--up");
    const down = MV.css("--down");
    return turns.map((turn) => ({
      time: turn.ts,
      position: turn.dir === "up" ? "belowBar" : "aboveBar",
      color: !turn.major ? "#56627280" : turn.dir === "up" ? up : turn.dir === "down" ? down : "#f2b632",
      shape: turn.major ? "square" : "circle",
      size: turn.major ? 1 : 0.5,
      text: "",
    }));
  },

  sync(charts) {
    let busy = false;
    for (const source of charts) {
      source.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (busy || !range) return;
        busy = true;
        for (const target of charts) if (target !== source) target.timeScale().setVisibleLogicalRange(range);
        busy = false;
      });
    }
  },

  pin(series, time) {
    series.setData(time ? [{ time, value: 1, color: "rgba(242,182,50,0.42)" }] : []);
  },

  focus(charts, candles, time, before = 70, after = 30) {
    let idx = candles.findIndex((bar) => bar.time >= time);
    if (idx < 0) idx = candles.length - 1;
    for (const chart of charts) chart.timeScale().setVisibleLogicalRange({ from: idx - before, to: idx + after });
  },

  showLast(chart, candles, bars = 260) {
    if (candles.length > bars) chart.timeScale().setVisibleLogicalRange({ from: candles.length - bars, to: candles.length + 4 });
    else chart.timeScale().fitContent();
  },

  /* Legend that follows the crosshair. entries: [{series, name, color, tip}] */
  legend(chart, el, candle, entries) {
    const paint = (param) => {
      let html = "";
      const bar = param && param.seriesData ? param.seriesData.get(candle) : null;
      if (bar && bar.open !== undefined) {
        const cls = bar.close >= bar.open ? "up" : "down";
        html += `<span class="ohlc">${MV.day(param.time, false)} 开 ${MV.num(bar.open, 3)} 高 ${MV.num(bar.high, 3)} 低 ${MV.num(bar.low, 3)} 收 <b class="${cls}">${MV.num(bar.close, 3)}</b></span>`;
      }
      for (const entry of entries) {
        const point = param && param.seriesData ? param.seriesData.get(entry.series) : null;
        const value = point ? point.value : null;
        const tip = entry.tip ? ` data-tip="${MV.esc(entry.tip)}" data-tip-title="${MV.esc(entry.name)}"` : "";
        html += `<span style="color:${entry.color}"${tip}>${MV.esc(entry.name)} ${value === null || value === undefined ? "" : MV.num(value, 3)}</span>`;
      }
      el.innerHTML = html;
    };
    chart.subscribeCrosshairMove(paint);
    paint(null);
  },

  equity(el, lines, k, extra = {}) {
    const chart = MV.charts.base(el, k, extra);
    const out = [];
    for (const line of lines) {
      out.push(MV.charts.line(chart, line.points, { color: line.color, title: line.name, width: line.width || 1.6, style: line.style || 0 }));
    }
    chart.timeScale().fitContent();
    return { chart, series: out };
  },
};
