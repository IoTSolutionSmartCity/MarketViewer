/* Shared helpers, routing, tooltips, search. Everything lives on window.MV. */
const MV = (window.MV = {
  pages: {},
  state: {
    k: localStorage.getItem("mv-k") || "1d",
    charts: [],
    timers: [],
    status: null,
    library: null,
    page: "dash",
    params: new URLSearchParams(),
  },
  KS: ["1m", "5m", "15m", "30m", "1h", "1d", "1w", "1mo"],
  KNAME: { "1m": "1分", "5m": "5分", "15m": "15分", "30m": "30分", "1h": "1小时", "1d": "日线", "1w": "周线", "1mo": "月线" },
  STATE_NAME: { up: "上涨趋势", down: "下跌趋势", range: "震荡", squeeze: "收口", neutral: "不明" },
  PAGE_NAME: { dash: "总览", pick: "选股", stock: "个股", lab: "模拟器", library: "策略库", trade: "交易", connect: "连接", settings: "设置" },
});

MV.esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
MV.num = (value, digits = 2) => {
  if (value === null || value === undefined || value === "" || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
};
MV.pct = (value, digits = 2, sign = true) => {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const n = Number(value) * 100;
  return (sign && n > 0 ? "+" : "") + n.toFixed(digits) + "%";
};
MV.cls = (value) => {
  const n = Number(value);
  if (!n || Number.isNaN(n)) return "";
  return n > 0 ? "up" : "down";
};
MV.day = (ts, withTime = false) => {
  if (!ts) return "—";
  const d = new Date(Number(ts) * 1000);
  const p = (n) => String(n).padStart(2, "0");
  const s = `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`;
  return withTime ? `${s} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}` : s;
};
MV.ago = (ts) => {
  if (!ts) return "还没有";
  const sec = Date.now() / 1000 - Number(ts);
  if (sec < 90) return "刚刚";
  if (sec < 3600) return `${Math.round(sec / 60)} 分钟前`;
  if (sec < 86400) return `${Math.round(sec / 3600)} 小时前`;
  return `${Math.round(sec / 86400)} 天前`;
};
MV.intraday = (k) => k.endsWith("m") || k === "1h";
MV.css = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();
MV.$ = (sel, root = document) => root.querySelector(sel);
MV.$$ = (sel, root = document) => [...root.querySelectorAll(sel)];
MV.view = () => document.querySelector("#view");

MV.api = async (path, options = {}) => {
  const res = await fetch(path, {
    method: options.method || (options.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json" },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.error || res.statusText);
  return data;
};

MV.toast = (text, err = false) => {
  const box = document.querySelector("#toast");
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = text;
  box.appendChild(el);
  setTimeout(() => el.remove(), err ? 6000 : 3200);
};
MV.note = (text) => {
  const el = document.querySelector("#note");
  el.hidden = !text;
  el.textContent = text || "";
};
MV.banner = (text) => `<div class="banner">${MV.esc(text || "这是这段历史里的结果，不是对以后的预测。")}</div>`;
MV.loading = (text = "计算中…") => `<div class="loading"><span class="spinner"></span>${MV.esc(text)}</div>`;
MV.stateTag = (state) => `<span class="state ${MV.esc(state || "neutral")}">${MV.esc(MV.STATE_NAME[state] || "未算")}</span>`;
MV.envTag = (env) => (env === "REAL" ? `<span class="tag real">真实</span>` : `<span class="tag sim">模拟</span>`);
MV.assetTag = (asset) => `<span class="tag">${asset === "OPTION" ? "期权" : "股票"}</span>`;
MV.go = (hash) => { location.hash = hash; };
MV.stockLink = (code) => `#/stock?code=${encodeURIComponent(code)}`;

MV.every = (fn, ms) => {
  const id = setInterval(fn, ms);
  MV.state.timers.push(id);
  return id;
};
MV.cleanup = () => {
  for (const id of MV.state.timers) clearInterval(id);
  MV.state.timers = [];
  for (const chart of MV.state.charts) {
    try { chart.remove(); } catch (_e) { /* gone */ }
  }
  MV.state.charts = [];
  MV.state.live = null;
};

MV.library = async () => {
  if (!MV.state.library) MV.state.library = await MV.api("/api/library");
  return MV.state.library;
};

MV.spark = (values, width = 90, height = 26) => {
  const pts = (values || []).filter((v) => v !== null && v !== undefined);
  if (pts.length < 2) return `<svg class="spark" width="${width}" height="${height}"></svg>`;
  const lo = Math.min(...pts);
  const hi = Math.max(...pts);
  const span = hi - lo || 1;
  const step = width / (pts.length - 1);
  const d = pts.map((v, i) => `${i ? "L" : "M"}${(i * step).toFixed(1)},${(height - 2 - ((v - lo) / span) * (height - 4)).toFixed(1)}`).join("");
  const color = pts[pts.length - 1] >= pts[0] ? "var(--up)" : "var(--down)";
  return `<svg class="spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><path d="${d}" fill="none" stroke="${color}" stroke-width="1.4"/></svg>`;
};

/* Tooltips: any element with data-tip (and optional data-tip-title). */
(() => {
  const tip = document.querySelector("#tip");
  let current = null;
  const place = (event) => {
    const pad = 14;
    const rect = tip.getBoundingClientRect();
    let x = event.clientX + pad;
    let y = event.clientY + pad;
    if (x + rect.width > window.innerWidth - 8) x = event.clientX - rect.width - pad;
    if (y + rect.height > window.innerHeight - 8) y = event.clientY - rect.height - pad;
    tip.style.left = `${Math.max(8, x)}px`;
    tip.style.top = `${Math.max(8, y)}px`;
  };
  document.addEventListener("mouseover", (event) => {
    const el = event.target.closest("[data-tip]");
    if (el === current) return;
    current = el;
    if (!el) { tip.hidden = true; return; }
    const title = el.getAttribute("data-tip-title");
    tip.innerHTML = (title ? `<b>${MV.esc(title)}</b>` : "") + MV.esc(el.getAttribute("data-tip"));
    tip.hidden = false;
    place(event);
  });
  document.addEventListener("mousemove", (event) => { if (current) place(event); });
  document.addEventListener("scroll", () => { tip.hidden = true; current = null; }, true);
})();

/* Search box with live results. onPick(result) decides what happens. */
MV.searchBox = (root, onPick, extra) => {
  const input = root.querySelector("input");
  let box = null;
  let items = [];
  let active = -1;
  let seq = 0;
  const close = () => { if (box) box.remove(); box = null; active = -1; };
  const paint = () => {
    if (!box) {
      box = document.createElement("div");
      box.className = "results";
      root.appendChild(box);
    }
    if (!items.length) {
      box.innerHTML = `<div class="result muted">没有找到。输入带市场的完整代码再按回车，例如 HK.00700 或 US.AAPL。</div>`;
      return;
    }
    box.innerHTML = items.map((item, i) => `
      <div class="result ${i === active ? "active" : ""}" data-i="${i}">
        <span class="code">${MV.esc(item.code)}</span>
        <span>${MV.esc(item.name || "")}</span>
        ${item.monitored ? `<span class="tag sim">监控中</span>` : ""}
        <span class="src">${MV.esc(item.source || "")}</span>
      </div>`).join("");
    box.querySelectorAll(".result[data-i]").forEach((el) => {
      el.onmousedown = (event) => { event.preventDefault(); pick(items[Number(el.dataset.i)]); };
    });
  };
  const pick = (item) => {
    if (!item) return;
    close();
    input.value = "";
    input.blur();
    onPick(item);
  };
  let timer = null;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { close(); return; }
    timer = setTimeout(async () => {
      const mine = ++seq;
      try {
        const data = await MV.api(`/api/search?q=${encodeURIComponent(q)}`);
        if (mine !== seq) return;
        items = data.results || [];
        active = items.length ? 0 : -1;
        paint();
      } catch (error) { MV.toast(error.message, true); }
    }, 180);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" && items.length) { active = (active + 1) % items.length; paint(); event.preventDefault(); }
    if (event.key === "ArrowUp" && items.length) { active = (active - 1 + items.length) % items.length; paint(); event.preventDefault(); }
    if (event.key === "Escape") close();
    if (event.key === "Enter") {
      if (box && items[active]) pick(items[active]);
      else if (/^[A-Za-z]{2,}\.[\w.-]+$/.test(input.value.trim())) pick({ code: input.value.trim().toUpperCase(), name: "" });
    }
  });
  input.addEventListener("blur", () => setTimeout(close, 120));
  if (extra) extra(input);
};

MV.paintStatus = (status) => {
  if (!status) return;
  MV.state.status = { ...(MV.state.status || {}), ...status };
  const dot = document.querySelector("#connDot");
  const text = document.querySelector("#connText");
  dot.className = "dot " + (status.connected ? "on" : "off");
  text.textContent = status.connected ? "OpenD 已连接" : "OpenD 未连接";
  const t = status.trading;
  if (t) {
    const flags = [];
    if (t.killed) flags.push(`<span class="tag amber">已急停</span>`);
    if (t.loss_stopped) flags.push(`<span class="tag amber">亏损停止</span>`);
    if (t.env === "REAL" && t.real_auto_enabled) flags.push(`<span class="tag real">真实自动</span>`);
    document.querySelector("#modeLine").innerHTML = MV.envTag(t.env) + MV.assetTag(t.asset) + flags.join("");
  }
  const up = status.updater;
  if (up) {
    const job = up.job;
    const phaseName = { "1d": "日线", "1m": "1分钟", cover: "补日线", backfill: "补1分钟" };
    const label = job ? `${job.code} · ${phaseName[job.phase] || "K线"} · ${job.rows || 0} 根${job.rate ? ` · ${job.rate}/秒` : ""}` : (up.task || "空闲");
    document.querySelector("#sideProgress").textContent = up.last_error ? `出错：${up.last_error}` : label;
    document.querySelector("#sideBar").classList.toggle("live", !!job);
    document.querySelector("#sideBar > i").style.width = job ? "100%" : "0%";
  }
};

MV.route = () => {
  const raw = location.hash || "#/dash";
  const [path, query = ""] = raw.replace(/^#\/?/, "").split("?");
  const page = MV.pages[path] ? path : "dash";
  MV.state.page = page;
  MV.state.params = new URLSearchParams(query);
  MV.note("");
  MV.cleanup();
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page || (page === "stock" && a.dataset.page === "dash")));
  const crumbs = document.querySelector("#crumbs");
  if (page === "stock") {
    const code = MV.state.params.get("code") || "";
    crumbs.innerHTML = `<a href="#/dash">总览</a> / <b>${MV.esc(code)}</b>`;
  } else {
    crumbs.innerHTML = `<b>${MV.esc(MV.PAGE_NAME[page])}</b>`;
  }
  const view = MV.view();
  view.classList.remove("fill-page");
  view.innerHTML = MV.loading("加载中…");
  window.scrollTo(0, 0);
  MV.pages[page](view, MV.state.params).catch((error) => {
    view.innerHTML = `<div class="card warn"><h2>出错了</h2><p class="error">${MV.esc(error.message)}</p></div>`;
  });
};
