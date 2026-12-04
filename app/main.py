"""Local API. Binds to 127.0.0.1 and refuses other hosts and foreign origins."""

from __future__ import annotations

import asyncio
import queue
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .advisor import agreement, build_context, build_plan_prompt, parse_plan, public_context, rule_plan
from .ai import AI, AIError
from .options import option_candidates
from .config import Config
from .examples import strategy_example
from .futu_client import FutuClient, FutuError, probe
from .plans import spec_id, spec_label, validate
from .prompt import build_prompt, parse_strategy, rule_pick
from .service import (
    DISCLAIMER,
    LAST_STATE,
    anchors_with_perf,
    brief_text,
    compute_fit,
    dashboard_hint,
    forget_code,
    applied_plan,
    lab,
    lab_plan,
    latest_lab,
    library,
    make_anchor,
    normalize_code,
    normalize_watchlist,
    progress,
    search_local,
    daily_scan,
    screen_pullback,
    session_name,
    stock_view,
)
from .store import Store
from .switchmap import cached_switch_map, forget_switch_map, short_terms, switch_brief
from .strategies import BY_ID
from .trader import Trader
from .updater import Updater
from .util import json_safe, parse_time_key

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
KS = ("1m", "5m", "15m", "30m", "1h", "1d", "1w", "1mo")
WATCH_TTL = 120


def _auto_connect(state) -> None:
    cfg = state.config.data
    if not probe(cfg["opend_host"], int(cfg["opend_port"]), 1.0):
        return
    result = state.client.connect(cfg["opend_host"], int(cfg["opend_port"]), bool(cfg["encrypt"]), cfg.get("rsa_file") or "")
    if result.get("ok") and state.client.trade is not None:
        try:
            state.trader.refresh_accounts()
        except FutuError:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    if app.state.auto_connect:
        await asyncio.to_thread(_auto_connect, app.state)
    app.state.updater.start()
    app.state.trader.start()
    yield
    app.state.updater.stop()
    app.state.trader.stop()
    app.state.client.close()


def _host_ok(host: str) -> bool:
    return host.split(":")[0] in ("127.0.0.1", "localhost")


def _origin_ok(origin: str) -> bool:
    parsed = urlparse(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")


def _bound(value, is_end: bool = False):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    ts = parse_time_key(value)
    if is_end and len(str(value).strip()) <= 10:
        ts += 86400 - 1
    return ts


def _trim_position(row: dict) -> dict:
    keep = (
        "code", "stock_name", "qty", "can_sell_qty", "cost_price", "nominal_price",
        "pl_val", "pl_ratio", "today_pl_val", "market_val", "currency",
    )
    return {key: row.get(key) for key in keep}


def _trim_funds(row: dict) -> dict:
    if not row:
        return {}
    keep = ("total_assets", "cash", "market_val", "unrealized_pl", "realized_pl", "available_funds", "currency")
    return {key: row.get(key) for key in keep}


class NoCacheStatic(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if path.endswith((".js", ".css", ".html")) or path in ("", "."):
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(config_path=None, db_path=None, auto_connect: bool = True) -> FastAPI:
    config = Config(Path(config_path) if config_path else None)
    store = Store(Path(db_path) if db_path else None)
    client = FutuClient()
    updater = Updater(client, store, config)
    trader = Trader(client, store, config)
    ai = AI(config)
    live: queue.Queue = queue.Queue(maxsize=500)
    watch_cache = {"at": 0.0, "groups": []}
    plan_cache: dict[str, dict] = {}

    def on_push(rows):
        for row in rows:
            code = row.get("code")
            if not code or row.get("ts") is None:
                continue
            try:
                store.upsert_candles(code, "1m", [row])
            except Exception:
                pass
            try:
                live.put_nowait({
                    "type": "kline",
                    "code": code,
                    "bar": {
                        "time": int(row["ts"]),
                        "open": row.get("o"),
                        "high": row.get("h"),
                        "low": row.get("l"),
                        "close": row.get("c"),
                        "volume": row.get("v") or 0,
                    },
                })
            except queue.Full:
                pass

    client.set_push(on_push)
    app = FastAPI(title="MarketViewer", lifespan=lifespan)
    app.state.config = config
    app.state.store = store
    app.state.client = client
    app.state.updater = updater
    app.state.trader = trader
    app.state.ai = ai
    app.state.live = live
    app.state.auto_connect = auto_connect

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not _host_ok(request.headers.get("host", "")):
            return JSONResponse({"detail": "只接受本机访问"}, status_code=403)
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("origin")
            if origin and not _origin_ok(origin):
                return JSONResponse({"detail": "拒绝来自其他网站的请求"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(PermissionError)
    async def _permission(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    @app.exception_handler(FutuError)
    async def _futu(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(AIError)
    async def _ai(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(KeyError)
    async def _key(_request, exc):
        return JSONResponse({"detail": f"没有这个策略：{exc}"}, status_code=404)

    @app.exception_handler(ValueError)
    async def _value(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    def dump(payload):
        return json_safe(payload)

    async def _json(request: Request) -> dict:
        try:
            data = await request.json()
        except Exception:
            return {}
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象")
        return data

    def costs() -> dict:
        return config.data["costs"]

    def watch_groups(refresh: bool = False) -> list[dict]:
        if client.connected and (refresh or time.time() - watch_cache["at"] > WATCH_TTL or not watch_cache["groups"]):
            watch_cache["groups"] = client.watchlist()
            watch_cache["at"] = time.time()
        return normalize_watchlist(watch_cache["groups"], store)

    def mode_funds() -> tuple[list[dict], list[dict], str]:
        """Funds and positions of every account in the current mode (模拟/真实)."""
        if not client.connected or client.trade is None:
            return [], [], ""
        if not trader.accounts:
            try:
                trader.refresh_accounts()
            except FutuError as exc:
                return [], [], str(exc)
        funds, positions, error = [], [], ""
        for account in trader.mode_accounts():
            acc_id = str(account.get("acc_id"))
            markets = account.get("trdmarket_auth") or []
            try:
                funds.append({"acc_id": acc_id, "markets": markets, **_trim_funds(client.funds(trader.env, acc_id))})
                for row in client.positions(trader.env, acc_id):
                    positions.append({**_trim_position(row), "acc_id": acc_id})
            except FutuError as exc:
                error = str(exc)
        return funds, positions, error

    def cash_base() -> float:
        funds, _positions, _error = mode_funds() if trader.env == "SIMULATE" else ([], [], "")
        total = 0.0
        for row in funds:
            try:
                total = max(total, float(row.get("total_assets") or 0))
            except (TypeError, ValueError):
                pass
        return total or 100_000.0

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/status")
    def status():
        return dump({
            "connected": client.connected,
            "error": client.error,
            "trade_error": client.trade_error,
            "updater": updater.snapshot(),
            "trading": trader.public_state(),
            "ai_ready": ai.ready(),
        })

    @app.get("/api/config")
    def get_config():
        return dump(config.public())

    @app.post("/api/config")
    async def save_config(request: Request):
        config.update(await _json(request))
        return dump(config.public())

    @app.post("/api/connect")
    async def connect(request: Request):
        body = await _json(request)
        patch = {}
        if body.get("host"):
            patch["opend_host"] = str(body["host"]).strip()
        if body.get("port"):
            patch["opend_port"] = int(body["port"])
        if "encrypt" in body:
            patch["encrypt"] = bool(body["encrypt"])
        if "rsa_file" in body:
            patch["rsa_file"] = str(body.get("rsa_file") or "")
        if patch:
            config.update(patch)
        cfg = config.data
        result = client.connect(cfg["opend_host"], int(cfg["opend_port"]), bool(cfg["encrypt"]), cfg.get("rsa_file") or "")
        if result.get("ok") and client.trade is not None:
            try:
                trader.refresh_accounts()
            except FutuError as exc:
                result["trade_error"] = str(exc)
        watch_cache["at"] = 0
        result["trading"] = trader.public_state()
        return dump(result)

    @app.post("/api/disconnect")
    def disconnect():
        client.close()
        return {"ok": True}

    @app.post("/api/mode")
    async def set_mode(request: Request):
        body = await _json(request)
        trader.set_mode(body.get("env"), body.get("asset"))
        return dump(trader.public_state())

    @app.post("/api/unlock")
    async def unlock(request: Request):
        body = await _json(request)
        trader.unlock(str(body.get("password") or ""))
        return dump(trader.public_state())

    @app.post("/api/trading/real-auto")
    async def set_real_auto(request: Request):
        body = await _json(request)
        trader.set_real_auto(bool(body.get("enabled")))
        return dump(trader.public_state())

    @app.post("/api/trading/resume")
    async def resume(request: Request):
        body = await _json(request)
        trader.resume(str(body.get("kind") or ""))
        return dump(trader.public_state())

    @app.post("/api/kill")
    def kill():
        return dump(trader.kill())

    @app.get("/api/watchlist")
    def watchlist(refresh: int = 0):
        if not client.connected:
            return dump({"connected": False, "groups": normalize_watchlist([], store)})
        return dump({"connected": True, "groups": watch_groups(bool(refresh))})

    @app.get("/api/search")
    def search(q: str = ""):
        q = q.strip()
        if not q:
            return {"results": []}
        groups = normalize_watchlist(watch_cache["groups"], store)
        results = search_local(q, groups, store)
        code = normalize_code(q)
        if code and all(row["code"] != code for row in results):
            if client.connected:
                try:
                    rows = client.snapshots([code])
                    if rows:
                        row = rows[0]
                        results.insert(0, {
                            "code": code, "name": row.get("name") or code,
                            "lot_size": row.get("lot_size") or 0,
                            "last": row.get("last_price"), "monitored": False, "source": "富途",
                        })
                except FutuError:
                    pass
            else:
                results.append({"code": code, "name": code, "monitored": False, "source": "未验证（未连接）"})
        return dump({"results": results[:20]})

    @app.post("/api/monitor")
    async def monitor(request: Request):
        body = await _json(request)
        items = body.get("items")
        if not items:
            items = [body]
        for item in items:
            code = str(item.get("code") or "").strip()
            if not code:
                continue
            if not re.match(r"^[A-Za-z]{2,}\.[\w.\-]+$", code):
                raise ValueError(f"「{code}」不是股票代码。代码要带市场，例如 HK.00700 或 US.AAPL")
            monitored = 1 if item.get("monitored", True) else 0
            store.upsert_stock(
                code,
                item.get("name"),
                int(item["lot_size"]) if item.get("lot_size") else None,
                monitored,
            )
            if not monitored:
                updater.drop(code)
                store.drop_history(code)
                forget_code(code)
                plan_cache.pop(code, None)
        return dump({"monitored": len(store.stocks(monitored_only=True))})

    @app.get("/api/progress")
    def get_progress():
        data = progress(store, updater.snapshot())
        data["coverage_start"] = config.data.get("coverage_start") or ""
        data["coverage_end"] = config.data.get("coverage_end") or ""
        data["interval_minutes"] = config.data.get("update_interval_minutes") or 15
        return dump(data)

    @app.post("/api/progress/coverage")
    async def set_coverage(request: Request):
        body = await _json(request)
        saved = updater.set_coverage(str(body.get("start") or ""), str(body.get("end") or ""))
        return dump(saved)

    @app.get("/api/overview")
    def overview():
        monitored = store.stocks(monitored_only=True)
        fit_error = ""
        last_bar = {stock["code"]: store.bounds(stock["code"], "1d") for stock in monitored}
        todo = [
            stock for stock in monitored
            if (last_bar[stock["code"]].get("n") or 0) >= 80
            and ((stock["code"], "1d") not in LAST_STATE or not store.fit(stock["code"], "1d")
                 or ((last_bar[stock["code"]].get("n") or 0) >= 240
                     and switch_brief(stock["code"], last_bar[stock["code"]].get("last")) is None))
        ]
        fitted = 0
        deadline = time.time() + 3
        for stock in todo:
            if fitted and time.time() > deadline:
                break
            try:
                compute_fit(store, stock["code"], "1d", costs(), int(stock.get("lot_size") or 0))
                cached_switch_map(store, stock["code"], costs())
            except Exception as exc:
                fit_error = str(exc)
                break
            fitted += 1
        quotes, sessions, quote_error = {}, {}, ""
        if client.connected and monitored:
            codes = [stock["code"] for stock in monitored]
            try:
                for row in client.snapshots(codes):
                    quotes[row.get("code")] = row
            except FutuError as exc:
                quote_error = str(exc)
            try:
                for row in client.market_states(codes):
                    sessions[row.get("code")] = row.get("market_state")
            except FutuError:
                pass
        rows = []
        for stock in monitored:
            quote = quotes.get(stock["code"]) or {}
            last = quote.get("last_price")
            prev = quote.get("prev_close_price")
            candles = store.candles(stock["code"], "1d")[-30:]
            if last is None and candles:
                last = candles[-1]["c"]
                prev = candles[-2]["c"] if len(candles) > 1 else None
            change = None
            if last is not None and prev not in (None, 0):
                change = (float(last) - float(prev)) / float(prev)
            rows.append({
                "code": stock["code"],
                "name": stock.get("name") or quote.get("name") or stock["code"],
                "holding": bool(stock.get("holding")),
                "last": last,
                "change": change,
                "spark": [row["c"] for row in candles],
                "session": session_name(sessions.get(stock["code"])),
                "last_update": stock.get("last_update"),
                **dashboard_hint(store, stock["code"]),
                "switch": switch_brief(stock["code"], last_bar[stock["code"]].get("last")),
            })
        funds, positions, fund_error = mode_funds()
        orders, order_error = [], ""
        if client.connected and client.trade is not None:
            done = {"FILLED_ALL", "CANCELLED_ALL", "CANCELLED_PART", "FAILED", "DISABLED", "DELETED", "FILL_CANCELLED"}
            for account in trader.mode_accounts():
                acc_id = str(account.get("acc_id"))
                try:
                    for row in client.orders(trader.env, acc_id):
                        if str(row.get("order_status") or "") in done:
                            continue
                        orders.append({
                            "code": row.get("code"),
                            "name": row.get("stock_name"),
                            "side": row.get("trd_side"),
                            "status": row.get("order_status"),
                            "qty": row.get("qty"),
                            "price": row.get("price"),
                            "dealt_qty": row.get("dealt_qty"),
                            "acc_id": acc_id,
                            "markets": [m for m in (account.get("trdmarket_auth") or []) if m in ("HK", "US")],
                        })
                except FutuError as exc:
                    order_error = str(exc)
        return dump({
            "connected": client.connected,
            "error": client.error,
            "quote_error": quote_error or fund_error,
            "fit_error": fit_error,
            "fit_pending": 0 if fit_error else len(todo) - fitted,
            "rows": rows,
            "funds": funds,
            "positions": positions,
            "orders": orders,
            "order_error": order_error,
            "trading": trader.public_state(),
            "disclaimer": DISCLAIMER,
        })

    @app.get("/api/stock")
    def stock(code: str, k: str = "1d"):
        if k not in KS:
            raise ValueError("不支持的周期")
        view = stock_view(store, code, k, costs(), cash_base())
        return dump(view)

    @app.get("/api/applied")
    async def applied(code: str):
        """The daily combination this stock may use, after the later 30% still beat buy-and-hold."""
        code = str(code or "").strip().upper()
        if not code:
            raise ValueError("先选股票")
        return dump(await asyncio.to_thread(applied_plan, store, code, costs(), 100_000))

    @app.post("/api/applied/start")
    async def start_applied(request: Request):
        """Turn on the verified daily combination. Other rules for this stock are stopped."""
        body = await _json(request)
        code = str(body.get("code") or "").strip().upper()
        env = str(body.get("trd_env") or "SIMULATE")
        if not code:
            raise ValueError("先选股票")
        if env not in ("SIMULATE", "REAL"):
            raise ValueError("账户类型只能是模拟或真实")
        if env == "REAL":
            if trader.env != "REAL" or not trader.unlocked:
                raise PermissionError("真实账户要先在连接页解锁，并把模式切到真实。")
            if not trader.real_auto_enabled:
                raise PermissionError("真实账户的自动交易开关是关的。先到交易页打开，才会用真钱自动下单。")
            if not float(config.data.get("daily_loss_limit") or 0):
                raise PermissionError("真实账户自动交易要先在交易页设置当日亏损上限。")
        plan = await asyncio.to_thread(applied_plan, store, code, costs(), 100_000)
        if not plan.get("ok"):
            raise PermissionError(plan.get("message") or "这只股票还没有验证通过的组合")
        spec = validate(plan["spec"])
        sid = spec_id(spec)
        for rule in store.rules():
            if rule.get("code") == code and rule.get("enabled") and not (rule.get("strategy") == sid and rule.get("k") == "1d"):
                store.save_rule(
                    code, rule["strategy"], rule.get("k") or "1d", False, rule.get("trd_env") or "SIMULATE",
                    rule.get("acc_id") or "", rule.get("spec"), rule.get("label"),
                )
        store.save_rule(code, sid, "1d", True, env, "", spec, plan.get("label") or spec_label(spec))
        rule = next(row for row in store.rules() if row["code"] == code and row["strategy"] == sid and row["k"] == "1d")
        await asyncio.to_thread(trader._rule, rule)
        return dump({"rules": store.rules(), "plan": plan, "note": trader.status.get("auto_note") or ""})

    @app.post("/api/stock/short")
    async def set_short(request: Request):
        """Turn short plans on or off for one stock's analysis, and ask Futu for its borrow fee."""
        body = await _json(request)
        code = str(body.get("code") or "").strip().upper()
        if not store.stock(code):
            raise ValueError("本地没有这只股票，先监控它")
        note = ""
        terms = None
        if body.get("on"):
            if client.connected and client.trade is not None:
                try:
                    terms = await asyncio.to_thread(client.short_terms, code)
                except FutuError as exc:
                    note = f"没有从富途读到这只股票的做空条件（{exc}），先按设置页的借股费率算。"
            else:
                note = "还没连接 OpenD，读不到富途的借股费率，先按设置页的费率算。"
        store.set_short(code, bool(body.get("on")), terms)
        forget_switch_map(code)
        return dump({**short_terms(store, code, costs()), "note": note})

    def lab_costs(code: str, short: bool) -> dict:
        """Short tests charge this stock's own borrow fee when Futu has reported one."""
        if not short:
            return costs()
        return {**costs(), "short_borrow_rate": short_terms(store, code, costs())["rate"]}

    @app.get("/api/switchmap")
    async def switchmap(code: str):
        return dump(await asyncio.to_thread(cached_switch_map, store, code, costs()))

    @app.get("/api/scan")
    def scan():
        return dump(daily_scan(store))

    @app.get("/api/screen/pullback")
    def pullback_screen(code: str = ""):
        return dump(screen_pullback(store, code))

    @app.get("/api/library")
    def get_library():
        return dump(library())

    @app.get("/api/strategy/example")
    def get_example(strategy: str, code: str = "", k: str = "1d"):
        if strategy not in BY_ID:
            raise KeyError(strategy)
        candidates = [code] if code else []
        candidates += [row["code"] for row in store.stocks(monitored_only=True)]
        candidates += [row["code"] for row in store.stocks()]
        for candidate in dict.fromkeys(candidates):
            result = strategy_example(store, strategy, candidate, k, costs())
            if not result.get("empty"):
                result["name"] = (store.stock(candidate) or {}).get("name") or candidate
                return dump(result)
        return dump({"empty": True, "message": "本地还没有任何股票有足够的K线。先在总览监控一只股票并下载。"})

    @app.post("/api/lab")
    async def run_lab_route(request: Request):
        body = await _json(request)
        code = str(body.get("code") or "")
        k = str(body.get("k") or "1d")
        if not code:
            raise ValueError("先选股票")
        if k not in KS:
            raise ValueError("不支持的周期")
        result = await asyncio.to_thread(
            lab, store, code, k, lab_costs(code, bool(body.get("short"))), float(body.get("cash") or 100_000),
            _bound(body.get("start")), _bound(body.get("end"), True), bool(body.get("short")),
        )
        return dump(result)

    @app.post("/api/lab/plan")
    async def lab_plan_route(request: Request):
        body = await _json(request)
        code = str(body.get("code") or "")
        result = await asyncio.to_thread(
            lab_plan, store, code, str(body.get("k") or "1d"),
            body.get("spec") or {}, lab_costs(code, True), float(body.get("cash") or 100_000),
            _bound(body.get("start")), _bound(body.get("end"), True), bool(body.get("short")),
        )
        return dump(result)

    @app.get("/api/anchors")
    def get_anchors(code: str = ""):
        return dump(anchors_with_perf(store, costs(), code or None))

    @app.post("/api/anchors")
    async def add_anchor(request: Request):
        body = await _json(request)
        anchor = make_anchor(
            store, str(body.get("code") or ""), str(body.get("k") or "1d"),
            body.get("spec") or {}, str(body.get("source") or "manual"), str(body.get("note") or ""),
        )
        return dump(anchor)

    @app.post("/api/anchors/close")
    async def close_anchor(request: Request):
        body = await _json(request)
        store.close_anchor(int(body.get("id") or 0))
        return {"ok": True}

    @app.post("/api/anchors/simulate")
    async def simulate_anchor(request: Request):
        """Hook an anchor to the 模拟 account: a rule that follows its signals, and optionally a buy now."""
        body = await _json(request)
        anchor = store.anchor(int(body.get("id") or 0))
        if not anchor:
            raise ValueError("没有这个锚点")
        spec = validate(anchor["spec"])
        store.save_rule(anchor["code"], spec_id(spec), anchor["k"], True, "SIMULATE", "", spec, spec_label(spec))
        order = None
        if body.get("buy_now"):
            order = trader.enter_now(anchor["code"], anchor["k"], spec_label(spec))
        note = "" if float(config.data.get("daily_loss_limit") or 0) > 0 else "还要到交易页设置「当日亏损上限」，自动交易才会运行。"
        return dump({"ok": True, "order": order, "rules": store.rules(), "note": note})

    @app.get("/api/orders")
    def order_log():
        return dump(store.orders())

    @app.get("/api/orders/open")
    def open_orders():
        live_orders, error = [], ""
        if client.connected and client.trade is not None:
            for account in trader.mode_accounts():
                try:
                    for row in client.orders(trader.env, str(account.get("acc_id"))):
                        live_orders.append({**row, "acc_id": str(account.get("acc_id"))})
                except FutuError as exc:
                    error = str(exc)
        _funds, positions, fund_error = mode_funds()
        return dump({
            "open": live_orders, "log": store.orders(), "positions": positions, "funds": _funds,
            "error": error or fund_error, "trading": trader.public_state(),
        })

    @app.get("/api/rules")
    def rules():
        return dump(store.rules())

    @app.post("/api/rules")
    async def save_rule(request: Request):
        body = await _json(request)
        spec = validate(body.get("spec") or str(body.get("strategy") or ""))
        env = str(body.get("trd_env") or "SIMULATE")
        if env not in ("SIMULATE", "REAL"):
            raise ValueError("账户类型只能是模拟或真实")
        store.save_rule(
            str(body.get("code") or ""), spec_id(spec), str(body.get("k") or "1d"),
            bool(body.get("enabled")), env, "", spec, spec_label(spec),
        )
        return dump(store.rules())

    @app.post("/api/rules/start")
    async def start_rule(request: Request):
        """Turn on automatic orders for one stock and check the latest bar immediately."""
        body = await _json(request)
        spec = validate(body.get("spec") or str(body.get("strategy") or ""))
        env = str(body.get("trd_env") or "SIMULATE")
        code = str(body.get("code") or "").strip().upper()
        k = str(body.get("k") or "1d")
        if not code:
            raise ValueError("先选股票")
        if env == "REAL":
            if trader.env != "REAL" or not trader.unlocked:
                raise PermissionError("真实账户要先在连接页解锁，并把模式切到真实。")
            if not trader.real_auto_enabled:
                raise PermissionError("真实账户的自动交易开关是关的。先到交易页打开，才会用真钱自动下单。")
            if not float(config.data.get("daily_loss_limit") or 0):
                raise PermissionError("真实账户自动交易要先在交易页设置当日亏损上限。")
        store.save_rule(code, spec_id(spec), k, True, env, "", spec, spec_label(spec))
        rule = next(row for row in store.rules() if row["code"] == code and row["strategy"] == spec_id(spec) and row["k"] == k)
        await asyncio.to_thread(trader._rule, rule)
        return dump({"rules": store.rules(), "note": trader.status.get("auto_note") or ""})

    def _order_args(body: dict) -> dict:
        return {
            "code": str(body.get("code") or "").strip().upper(),
            "side": str(body.get("side") or ""),
            "qty": body.get("qty") or 0,
            "price": body.get("price") or 0,
            "order_type": str(body.get("order_type") or "NORMAL"),
            "trd_env": trader.env,
        }

    @app.post("/api/orders/preview")
    async def preview_order(request: Request):
        return dump(trader.preview(**_order_args(await _json(request))))

    @app.post("/api/orders")
    async def place_order(request: Request):
        body = await _json(request)
        result = trader.place(
            **_order_args(body),
            reason=str(body.get("reason") or "手动下单"),
            confirmed=bool(body.get("confirmed")),
            source="manual",
        )
        return dump(result)

    @app.post("/api/subscribe")
    async def subscribe(request: Request):
        body = await _json(request)
        client.subscribe_1m(str(body.get("code") or ""))
        return {"ok": True}

    def _prompt_for(code: str, k: str) -> dict:
        prompt = build_prompt(store, code, k, latest_lab(code, k))
        if not prompt.get("ok"):
            raise ValueError(prompt.get("error") or "无法生成提示词")
        return prompt

    @app.get("/api/ai/prompt")
    def ai_prompt(code: str, k: str = "1d"):
        prompt = _prompt_for(code, k)
        return dump({"system": prompt["system"], "user": prompt["user"], "full": prompt["full"]})

    @app.post("/api/ai/summary")
    async def ai_summary(request: Request):
        body = await _json(request)
        code = str(body.get("code") or "")
        k = str(body.get("k") or "1d")
        prompt = _prompt_for(code, k)
        local = rule_pick(store, code, k, prompt["state"])
        if not ai.ready():
            return dump({
                "ai": False,
                "text": "还没有设置 AI。下面是程序按适配表给出的建议：\n" + local["reason"],
                "strategy": local["strategy"],
                "local": local,
                "disclaimer": DISCLAIMER,
            })
        text = await asyncio.to_thread(ai.summary, prompt)
        picked = parse_strategy(text, prompt["allowed"])
        return dump({"ai": True, "text": text, "strategy": picked, "local": local, "disclaimer": DISCLAIMER})

    def plan_account(code: str) -> dict:
        currency = "USD" if code.startswith("US.") else "HKD"
        out = {"currency": currency, "label": "", "equity": None, "qty": 0, "option_positions": []}
        if not client.connected or client.trade is None:
            return out
        acc_id = trader.resolve(trader.env, code, "STOCK")
        if not acc_id:
            return out
        out["label"] = f"{'模拟' if trader.env == 'SIMULATE' else '真实'}账户 {acc_id}"
        try:
            out["equity"] = float(client.funds(trader.env, acc_id, currency=currency).get("total_assets") or 0) or None
            symbol = code.split(".", 1)[1]
            for row in client.positions(trader.env, acc_id):
                held = row.get("code") or ""
                if held == code:
                    out.update(qty=float(row.get("qty") or 0), cost=row.get("cost_price"), pl=row.get("pl_val"))
                elif held.startswith(code.split(".")[0] + "." + symbol) and float(row.get("qty") or 0):
                    out["option_positions"].append(f"{held} {row.get('qty')} 张")
        except (FutuError, TypeError, ValueError) as exc:
            out["error"] = str(exc)
        return out

    def build_plan(code: str) -> dict:
        started = time.time()
        meta = store.stock(code)
        if not meta:
            raise ValueError("本地没有这只股票，先在总览监控它")
        lab_result = lab(store, code, "1d", costs(), 100_000, None, None)
        account = plan_account(code)
        price = float(store.candles(code, "1d")[-1]["c"]) if store.candles(code, "1d") else 0
        options = option_candidates(client, code, price) if client.connected and price else {
            "ok": False, "note": "没有连接 OpenD，读不到期权报价", "contracts": []}
        ctx = build_context(store, code, costs(), account, options, lab_result)
        rule = rule_plan(ctx)
        prompt = build_plan_prompt(store, code, ctx)
        out = {"code": code, "name": ctx["name"], "context": public_context(ctx), "rule": rule,
               "prompt": prompt, "ai": False, "issues": [], "raw": "", "model": "", "created": int(time.time())}
        if ai.ready():
            try:
                raw = ai.plan(prompt)
                out["raw"] = raw
                plan, issues = parse_plan(raw, ctx, rule)
                out.update(ai=True, plan=plan, issues=issues, model=config.data.get("ai_model") or "")
            except (AIError, ValueError) as exc:
                out["issues"] = [f"AI 没给出可用结果（{exc}），下面是程序规则的方案"]
                out["plan"] = rule
        else:
            out["issues"] = ["还没设置 AI（设置页填 DeepSeek 地址、密钥和模型），下面是程序规则的方案"]
            out["plan"] = rule
        out["agree"] = agreement(out["plan"], rule)
        out["seconds"] = round(time.time() - started, 1)
        plan_cache[code] = out
        return out

    @app.post("/api/ai/plan")
    async def ai_plan(request: Request):
        body = await _json(request)
        code = str(body.get("code") or "")
        return dump(await asyncio.to_thread(build_plan, code))

    @app.get("/api/ai/plan")
    def last_plan(code: str):
        return dump(plan_cache.get(code) or {"empty": True})

    @app.post("/api/ai/brief")
    async def brief():
        text = await asyncio.to_thread(ai.brief, brief_text(store))
        return {"text": text, "disclaimer": DISCLAIMER}

    @app.post("/api/ai/chat")
    async def chat(request: Request):
        body = await _json(request)
        code = str(body.get("code") or "")
        prompt = _prompt_for(code, str(body.get("k") or "1d"))
        answer = await asyncio.to_thread(ai.chat, prompt, body.get("history") or [], str(body.get("question") or ""))
        return {"text": answer, "disclaimer": DISCLAIMER}

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not _host_ok(sock.headers.get("host", "")):
            await sock.close(code=1008)
            return
        origin = sock.headers.get("origin")
        if origin and not _origin_ok(origin):
            await sock.close(code=1008)
            return
        await sock.accept()
        try:
            while True:
                while True:
                    try:
                        item = live.get_nowait()
                    except queue.Empty:
                        break
                    await sock.send_json(json_safe(item))
                await sock.send_json(json_safe({
                    "type": "status",
                    "connected": client.connected,
                    "updater": updater.snapshot(),
                    "trading": trader.public_state(),
                }))
                await asyncio.sleep(1.0)
        except WebSocketDisconnect:
            return

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/", NoCacheStatic(directory=str(WEB), html=True), name="web")
    return app


app = create_app()
