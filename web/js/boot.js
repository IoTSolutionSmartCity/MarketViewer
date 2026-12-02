/* Start-up: color, global search, kill switch, live socket, router. */
MV.applyColor = (redUp) => {
  document.body.classList.toggle("red-up", redUp);
  document.querySelector("#colorToggle").textContent = redUp ? "涨红" : "涨绿";
};

document.querySelector("#colorToggle").onclick = async () => {
  const redUp = !document.body.classList.contains("red-up");
  MV.applyColor(redUp);
  try { await MV.api("/api/config", { body: { up_is_red: redUp } }); } catch (error) { MV.toast(error.message, true); }
  MV.route();
};

document.querySelector("#kill").onclick = async () => {
  if (!confirm("急停会关掉所有自动交易，并撤销本程序挂出的未完成订单。")) return;
  try {
    const result = await MV.api("/api/kill", { body: {} });
    MV.toast(`已急停，尝试撤销 ${result.cancelled} 笔订单。`);
  } catch (error) { MV.toast(error.message, true); }
};

MV.searchBox(document.querySelector("#topSearch"), (item) => MV.go(MV.stockLink(item.code)));

function connectSocket() {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "status") MV.paintStatus(msg);
    if (msg.type === "kline" && MV.state.live && msg.code === MV.state.live.code) {
      try { MV.state.live.series.update(msg.bar); } catch (_e) { /* older bar */ }
    }
  };
  socket.onclose = () => setTimeout(connectSocket, 2000);
}

window.addEventListener("hashchange", MV.route);
MV.api("/api/config").then((cfg) => MV.applyColor(!!cfg.up_is_red)).catch(() => {});
MV.api("/api/status").then(MV.paintStatus).catch(() => {});
connectSocket();
MV.route();
