/* 选股: daily trend scan, K-line coverage, and the Futu watchlist. */
MV.pages.pick = async (view) => {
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
      <div><h1>选股</h1><div class="sub">每天用强势回踩扫已有日线的股票。出现趋势就列在上面；没有的话，改列最接近、之后可能走出趋势的。</div></div>
      <span class="grow"></span>
      <a class="btn sm ghost" href="#/dash">回监控列表</a>
    </div>
    <section class="card" id="scanCard" style="margin-bottom:14px">
      <div class="card-head"><h2>今天的扫描</h2><span class="sub" id="scanSub">正在看日线…</span><span class="grow"></span>
        <button class="sm" id="scanAgain">再扫一次</button></div>
      <div id="scanBody">${MV.loading()}</div>
    </section>
    <div class="grid cols-2">
      <section class="card flush" id="progressCard">
        <div class="card-head"><h2>K线</h2><span class="grow"></span><span class="sub" id="progSummary">查看每只股票的日期</span></div>
        <div id="progBody"></div>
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
    </div>`;

  const tagOf = (status) => status === "match" ? "ok" : status === "hold" || status === "near" ? "amber" : "";
  const paintScan = (data) => {
    const sub = MV.$("#scanSub");
    if (sub) sub.textContent = `扫了 ${data.scanned} 只${data.as_of ? ` · 日线到 ${MV.day(data.as_of)}` : ""}`;
    const showingLater = !(data.active && data.active.length);
    const rows = showingLater ? (data.later || []) : data.active;
    const missing = (row) => (row.missing || []).length ? `<div class="muted small">还差：${row.missing.map(MV.esc).join("、")}</div>` : "";
    const body = MV.$("#scanBody");
    body.innerHTML = `<p class="small">${MV.esc(data.headline || "")}</p>
      <p class="small muted">${MV.esc(data.note || "")} 只扫已经下载了日线的监控股票。自选里还没监控的，勾选后下载，下一次扫描才会出现。</p>
      ${rows.length ? `<table><thead><tr><th>股票</th><th>现在</th><th class="num">价格</th><th class="num">波幅</th><th>条件</th></tr></thead><tbody>
        ${rows.map((row) => `<tr class="click" data-code="${MV.esc(row.code)}">
          <td><span class="code-cell mono">${MV.esc(row.code)}</span> <span class="name-cell">${MV.esc(row.name)}</span></td>
          <td><span class="tag ${showingLater ? "amber" : tagOf(row.status)}">${MV.esc(showingLater ? "接近趋势" : (row.status_name || ""))}</span>${row.trend_n ? ` <span class="muted small">${row.trend_n}/5</span>` : ""}</td>
          <td class="num">${MV.num(row.price, 3)}</td>
          <td class="num">${row.adr === null || row.adr === undefined ? "—" : MV.pct(row.adr, 1, false)}</td>
          <td>${missing(row) || `<span class="muted small">${(row.checks || []).filter((item) => !item.ok).map((item) => item.text).join("、") || "8 条都过了"}</span>`}</td>
        </tr>`).join("")}
      </tbody></table>` : `<div class="empty">没有可推荐的股票。</div>`}`;
    MV.$$("#scanBody tr.click").forEach((tr) => tr.onclick = () => MV.go(MV.stockLink(tr.dataset.code)));
  };
  const loadScan = async () => {
    try { paintScan(await MV.api("/api/scan")); }
    catch (error) {
      const body = MV.$("#scanBody");
      if (body) body.innerHTML = `<p class="error small">${MV.esc(error.message)}</p>`;
    }
  };
  MV.$("#scanAgain").onclick = loadScan;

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
      MV.$("#watchList").innerHTML = `<div class="empty">${MV.state.status && MV.state.status.connected ? "富途自选是空的。" : "还没连接 OpenD。<a href='#/connect'>去连接</a> 后这里会列出你的富途自选。"}</div>`;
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
  const selectedItems = (monitored) => {
    const index = new Map();
    for (const g of local.groups) for (const s of g.stocks) index.set(s.code, s);
    return [...local.sel].map((code) => {
      const s = index.get(code) || { code };
      return { code, name: s.name, lot_size: s.lot_size, monitored };
    });
  };
  MV.$("#refreshWatch").onclick = () => loadWatch(true);
  MV.$("#selAll").onchange = (event) => {
    for (const s of visible()) {
      if (event.target.checked) local.sel.add(s.code); else local.sel.delete(s.code);
    }
    paintWatch();
  };
  MV.$("#watchFilter").oninput = (event) => { local.filter = event.target.value.trim(); paintWatch(); };
  MV.$("#monitorBtn").onclick = async () => {
    const items = selectedItems(true);
    await MV.api("/api/monitor", { body: { items } });
    MV.toast(`已加入监控 ${items.length} 只，开始下载K线。`);
    local.sel.clear();
    await loadWatch();
    loadProgress();
  };
  MV.$("#unmonitorBtn").onclick = async () => {
    const items = selectedItems(false);
    await MV.api("/api/monitor", { body: { items } });
    MV.toast(`已取消监控 ${items.length} 只，K线已删除。`);
    local.sel.clear();
    await loadWatch();
    loadScan();
  };

  const PHASE = { "1d": "日线", "1m": "1分钟", cover: "补日线", backfill: "补1分钟" };
  const rangeText = (first, last, n) => (first && last ? `${first} → ${last}<div class="muted">${MV.num(n, 0)} 根</div>` : `<span class="muted">还没有</span>`);
  const loadProgress = async () => {
    let data;
    try { data = await MV.api("/api/progress"); } catch (_e) { return; }
    if (!MV.$("#progSummary")) return;
    const act = data.active;
    const speed = act ? `${act.code} ${PHASE[act.phase] || ""} · ${MV.num(act.rows, 0)} 根${act.rate ? ` · ${act.rate} 根/秒` : ""}` : "现在没有在下载";
    MV.$("#progSummary").textContent = data.total ? `${data.done}/${data.total} 已有日线 · ${speed}` : "还没有监控的股票";
    if (!MV.$("#coverForm")) {
      MV.$("#progBody").innerHTML = `
        <div class="prog-panel">
          <p class="small" id="progSpeed"></p>
          <p class="small muted" id="progMeta"></p>
          <p class="small amber" id="progErr" hidden></p>
          <form id="coverForm" class="row">
            <label class="field">从<input id="coverStart" type="date" value="${MV.esc(data.coverage_start || "")}"></label>
            <label class="field">到<input id="coverEnd" type="date" value="${MV.esc(data.coverage_end || "")}"></label>
            <button class="primary" type="submit">补全这个范围</button>
          </form>
          <p class="small muted">日线如果晚于开始日，就从开始日补到已有的第一根之前。1 分钟线也往这个日期补，直到没有更早的数据。</p>
          <div class="table-wrap" id="progTable"></div>
        </div>`;
      MV.$("#coverForm").onsubmit = async (event) => {
        event.preventDefault();
        try {
          await MV.api("/api/progress/coverage", { body: { start: MV.$("#coverStart").value, end: MV.$("#coverEnd").value } });
          MV.toast("开始补这个日期范围里缺的K线");
          loadProgress();
        } catch (error) { MV.toast(error.message, true); }
      };
    }
    MV.$("#progSpeed").textContent = speed;
    MV.$("#progMeta").textContent = `最新K线每 ${data.interval_minutes} 分钟检查一次。${data.last_ok ? `上次成功 ${MV.ago(data.last_ok)}。` : "还没有成功更新过。"}`;
    const err = MV.$("#progErr");
    err.hidden = !data.error;
    err.textContent = data.error || "";
    MV.$("#progTable").innerHTML = data.items.length ? `<table><thead><tr><th>股票</th><th>日线</th><th>1分钟</th><th>状态</th></tr></thead><tbody>
      ${data.items.map((item) => {
        const gap = data.coverage_start && item.first_1d && item.first_1d > data.coverage_start;
        const state = item.status === "downloading" ? `${PHASE[item.phase] || "下载中"}${item.rate ? ` · ${item.rate} 根/秒` : ""}` : item.status === "error" ? "暂停，稍后重试" : item.status === "waiting" ? "排队" : "已有";
        return `<tr><td><a href="${MV.stockLink(item.code)}">${MV.esc(item.name)}</a><div class="mono muted small">${MV.esc(item.code)}</div></td>
          <td>${rangeText(item.first_1d, item.last_1d, item.bars_1d)}${gap ? `<div class="amber small">还没到 ${MV.esc(data.coverage_start)}</div>` : ""}</td>
          <td>${rangeText(item.first_1m, item.last_1m, item.bars_1m)}</td>
          <td class="${item.status === "downloading" ? "cyan" : item.status === "error" ? "amber" : "muted"}">${MV.esc(state)}</td></tr>`;
      }).join("")}</tbody></table>` : `<div class="empty">还没有监控的股票。</div>`;
  };

  await Promise.all([loadScan(), loadWatch(), loadProgress()]);
  MV.every(loadProgress, 2000);
};
