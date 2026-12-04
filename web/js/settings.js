/* 设置: AI endpoint, the full AI prompt, update interval, colors, backtest costs. */
MV.pages.settings = async (view, params) => {
  const cfg = await MV.api("/api/config");
  const prog = await MV.api("/api/progress").catch(() => ({ items: [] }));
  const costs = cfg.costs || {};
  const field = (key, label) => `<label class="field">${MV.esc(label)}<input name="cost_${key}" type="number" step="any" value="${MV.esc(costs[key])}"></label>`;
  const promptCode = (params.get("prompt") || (prog.items.find((i) => i.bars_1d >= 30) || {}).code || "").toUpperCase();
  view.innerHTML = `
    <div class="page-head"><div><h1>设置</h1></div></div>
    <div class="grid cols-2" style="align-items:start">
      <form id="settings" class="stack">
        <section class="card">
          <div class="card-head"><h2>AI</h2></div>
          <p class="help">任何兼容 OpenAI 的接口都行，例如 DeepSeek（https://api.deepseek.com，模型 deepseek-chat）或通义千问。密钥只存在本机 config.json，页面只显示末四位。</p>
          <div class="grid cols-2" style="gap:8px;margin-top:10px">
            <label class="field">地址<input name="ai_base_url" value="${MV.esc(cfg.ai_base_url || "")}" placeholder="https://api.deepseek.com"></label>
            <label class="field">模型<input name="ai_model" value="${MV.esc(cfg.ai_model || "")}" placeholder="deepseek-chat"></label>
          </div>
          <label class="field" style="margin-top:8px">密钥<input name="ai_key" type="password" placeholder="${cfg.ai_key_set ? MV.esc(cfg.ai_key_masked) + "（留空不改）" : "还没有"}" autocomplete="off"></label>
        </section>
        <section class="card">
          <div class="card-head"><h2>更新和颜色</h2></div>
          <div class="row end">
            <label class="field">K线更新间隔（分钟）<input name="update_interval_minutes" type="number" min="1" value="${MV.esc(cfg.update_interval_minutes)}" style="width:120px"></label>
            <label class="check"><input name="up_is_red" type="checkbox" ${cfg.up_is_red ? "checked" : ""}>涨用红色（港股习惯）</label>
          </div>
        </section>
        <section class="card">
          <div class="card-head"><h2>回测费用</h2><span class="sub">模拟器和适配表按这里扣费</span></div>
          <div class="grid cols-2" style="gap:8px">
            ${field("hk_commission_rate", "港股佣金比例")}${field("hk_min_commission", "港股最低佣金")}
            ${field("hk_platform", "港股平台费（每笔）")}${field("hk_stamp_rate", "港股印花税率（买卖都收）")}
            ${field("hk_slippage_bps", "港股滑点 bp")}${field("us_per_share", "美股每股佣金")}
            ${field("us_min", "美股最低佣金")}${field("us_platform_per_share", "美股每股平台费")}
            ${field("us_slippage_bps", "美股滑点 bp")}${field("short_borrow_rate", "做空借股年费率（只用于模拟器，0.03 = 3%）")}
          </div>
        </section>
        <div><button class="primary" type="submit">保存设置</button></div>
      </form>
      <section class="card">
        <div class="card-head"><h2>给 AI 的完整提示词</h2><span class="grow"></span>
          <select id="promptCode">${prog.items.map((i) => `<option value="${MV.esc(i.code)}">${MV.esc(i.code)} ${MV.esc(i.name)}</option>`).join("")}</select>
          <button class="sm" id="copyPrompt">复制</button></div>
        <p class="help">这就是「AI 总结」发出去的全部内容：规则、带含义的数据、一步一步的思考顺序、固定的输出格式。能力弱的模型也能照着答。可以复制到任何聊天 AI 里使用。</p>
        <textarea class="prompt-box" id="promptBox" readonly style="margin-top:10px">${promptCode ? "加载中…" : "先在总览监控一只股票并下载K线，这里会生成它的提示词。"}</textarea>
      </section>
    </div>`;

  MV.$("#settings").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const costsOut = {};
    for (const [key, value] of f.entries()) if (key.startsWith("cost_")) costsOut[key.slice(5)] = Number(value);
    await MV.api("/api/config", { body: {
      ai_base_url: f.get("ai_base_url"), ai_model: f.get("ai_model"), ai_key: f.get("ai_key"),
      update_interval_minutes: Number(f.get("update_interval_minutes")), up_is_red: f.get("up_is_red") === "on", costs: costsOut,
    } });
    MV.applyColor(f.get("up_is_red") === "on");
    MV.api("/api/status").then(MV.paintStatus).catch(() => {});
    MV.toast("设置已保存");
  };
  const sel = MV.$("#promptCode");
  if (promptCode && ![...sel.options].some((o) => o.value === promptCode)) sel.insertAdjacentHTML("afterbegin", `<option value="${MV.esc(promptCode)}">${MV.esc(promptCode)}</option>`);
  sel.value = promptCode;
  const loadPrompt = async () => {
    if (!sel.value) return;
    try {
      const p = await MV.api(`/api/ai/prompt?code=${encodeURIComponent(sel.value)}&k=1d`);
      MV.$("#promptBox").value = p.full;
    } catch (error) { MV.$("#promptBox").value = error.message; }
  };
  sel.onchange = loadPrompt;
  MV.$("#copyPrompt").onclick = async () => {
    try { await navigator.clipboard.writeText(MV.$("#promptBox").value); MV.toast("已复制"); }
    catch (_e) { MV.$("#promptBox").select(); document.execCommand("copy"); MV.toast("已复制"); }
  };
  loadPrompt();
};
