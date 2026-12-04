/* 连接: OpenD address, then only two choices: 模拟/真实 and 股票/期权. */
MV.pages.connect = async (view) => {
  const [cfg, status] = await Promise.all([MV.api("/api/config"), MV.api("/api/status")]);
  const t = status.trading;
  view.innerHTML = `
    <div class="page-head"><div><h1>连接</h1><div class="sub">先连上富途 OpenD，再选账户模式。默认用模拟账户，不花真钱。账户号码不用选，下单时按股票所在市场自动匹配。</div></div></div>
    <div class="grid cols-2">
      <section class="card">
        <div class="card-head"><h2>OpenD</h2><span class="grow"></span><span class="conn-pill"><span class="dot ${status.connected ? "on" : "off"}"></span>${status.connected ? "已连接" : "未连接"}</span></div>
        <form id="connForm" class="stack" style="gap:10px">
          <div class="grid cols-2" style="gap:8px">
            <label class="field">主机<input name="host" value="${MV.esc(cfg.opend_host)}" required></label>
            <label class="field">端口<input name="port" type="number" value="${MV.esc(cfg.opend_port)}" required></label>
          </div>
          <details><summary class="small">远程 OpenD（加密）</summary>
            <p class="help" style="margin:8px 0">OpenD 放在另一台电脑时：那台要允许局域网连接并生成密钥文件，把密钥拷到这台电脑，填路径并勾选加密。本机连接不用管。</p>
            <div class="row"><label class="field grow">密钥文件<input name="rsa_file" value="${MV.esc(cfg.rsa_file || "")}" placeholder="本机连接留空"></label>
            <label class="check"><input name="encrypt" type="checkbox" ${cfg.encrypt ? "checked" : ""}>加密</label></div>
          </details>
          <div class="row"><button class="primary" type="submit">${status.connected ? "重新连接" : "连接"}</button>${status.connected ? `<button type="button" id="disconnect">断开</button>` : ""}</div>
          <p class="small ${status.error || status.trade_error ? "amber" : "muted"}" id="connMsg" style="margin:0">${MV.esc(status.error || status.trade_error || "程序只监听 127.0.0.1，交易密码只留在内存里。")}</p>
          ${status.connected ? `<p class="small" style="margin:0">已经连上了。下一步：<a href="#/dash">回总览挑股票并下载K线 →</a></p>` : `<p class="small muted" style="margin:0">OpenD 是富途的行情网关程序，要先在电脑上打开并登录富途账号，这里才连得上。默认端口 11111。</p>`}
        </form>
      </section>
      <section class="card">
        <div class="card-head"><h2>账户模式</h2></div>
        <div class="stack" style="gap:14px">
          <div><h3>用哪个账户</h3><div class="seg big" id="envSeg">
            <button data-v="SIMULATE" class="${t.env === "SIMULATE" ? "on sim" : ""}">模拟</button>
            <button data-v="REAL" class="${t.env === "REAL" ? "on real" : ""}">真实</button></div></div>
          <div><h3>交易什么</h3><div class="seg big" id="assetSeg">
            <button data-v="STOCK" class="${t.asset === "STOCK" ? "on" : ""}">股票</button>
            <button data-v="OPTION" class="${t.asset === "OPTION" ? "on" : ""}">期权</button></div></div>
          <form id="unlockForm" class="row" ${t.unlocked ? "hidden" : ""}>
            <input name="password" type="password" placeholder="交易密码（切换到真实账户需要）" autocomplete="off" style="flex:1">
            <button type="submit">解锁</button>
          </form>
          ${t.unlocked ? `<p class="small cyan" style="margin:0">本次已解锁。重启程序后需要重新解锁。</p>` : ""}
          <div>
            <h3>自动匹配到的账户</h3>
            <p class="small muted" style="margin:0 0 8px">只用香港和美国。股票单进股票账户，期权单进期权账户。内地账户不使用。</p>
            ${t.accounts.length ? `<table><thead><tr><th>账户</th><th>市场</th><th>类型</th></tr></thead><tbody>
              ${t.accounts.map((a) => `<tr><td class="mono">${MV.esc(a.acc_id)}</td><td>${MV.esc((a.markets || []).join(" / "))}</td><td>${MV.envTag(a.trd_env)} <span class="muted small">${MV.esc({ STOCK: "股票", OPTION: "期权", STOCK_AND_OPTION: "股票和期权" }[a.sim_acc_type] || a.sim_acc_type || "")}</span></td></tr>`).join("")}
            </tbody></table>` : `<p class="muted small">${status.connected ? "这个模式下没有找到账户。" : "连接后显示。"}</p>`}
          </div>
        </div>
      </section>
    </div>`;

  MV.$("#connForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    MV.$("#connMsg").innerHTML = `<span class="spinner"></span> 连接中…`;
    try {
      const res = await MV.api("/api/connect", { body: { host: f.get("host"), port: Number(f.get("port")), rsa_file: f.get("rsa_file") || "", encrypt: f.get("encrypt") === "on" } });
      MV.toast(res.ok ? "已连接 OpenD" : (res.error || "连接失败"), !res.ok);
      MV.route();
    } catch (error) { MV.$("#connMsg").textContent = error.message; }
  };
  if (MV.$("#disconnect")) MV.$("#disconnect").onclick = async () => { await MV.api("/api/disconnect", { body: {} }); MV.route(); };
  const setMode = async (body) => {
    try {
      const state = await MV.api("/api/mode", { body });
      MV.paintStatus({ trading: state });
      MV.route();
    } catch (error) { MV.toast(error.message, true); }
  };
  MV.$$("#envSeg button").forEach((b) => b.onclick = () => {
    if (b.dataset.v === "REAL" && !t.unlocked) { MV.toast("先在下面输入交易密码解锁", true); MV.$("#unlockForm input").focus(); return; }
    if (b.dataset.v === "REAL" && !confirm("切到真实账户后，手动下单会用真钱。确定吗？")) return;
    setMode({ env: b.dataset.v });
  });
  MV.$$("#assetSeg button").forEach((b) => b.onclick = () => setMode({ asset: b.dataset.v }));
  MV.$("#unlockForm").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await MV.api("/api/unlock", { body: { password: e.target.password.value } });
      e.target.password.value = "";
      MV.toast("已解锁，可以切换到真实账户");
      MV.route();
    } catch (error) { MV.toast(error.message, true); }
  };
};
