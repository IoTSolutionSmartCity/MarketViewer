"""Option candidates and position structures for the AI plan.

The program picks real contracts and computes every cost, floor, cap and
payoff. The AI only chooses among these structures, so it never has to
invent a strike or a premium.
"""

from __future__ import annotations

import math

EXPIRY_TARGETS = (35, 70)
PUT_RATIOS = (0.95, 0.90, 0.85)
CALL_RATIOS = (1.0, 1.05, 1.10)
SCENARIOS = (-0.30, -0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20, 0.30)
MAX_STOCK_SHARE = 0.20
RISK_PER_TRADE = 0.01
HIGH_HEDGE_COST = 0.15

STRUCTURE_NAME = {
    "stock_only": "正股 + 止损",
    "protective_put": "正股 + 保护性认沽",
    "collar": "领口：正股 + 买认沽 + 卖认购",
    "put_spread": "正股 + 认沽价差保护",
    "covered_call": "备兑：正股 + 卖认购",
    "long_call": "用认购期权代替正股",
    "reduce_half": "减仓一半",
    "cash_wait": "观望，保持现金",
}

STRUCTURE_FIT = {
    "stock_only": "看涨且波动不大，靠止损控制风险",
    "protective_put": "看涨但担心大跌；花一笔权利金换一个最低价",
    "collar": "看涨但保护太贵；卖出上方认购来补贴认沽，代价是封顶",
    "put_spread": "想要更便宜的保护；只保护一段跌幅",
    "covered_call": "震荡或慢涨，已持有；卖认购收权利金，涨过行权价的部分让出去",
    "long_call": "看涨但把握不高；最多亏权利金",
    "reduce_half": "已持有但趋势转弱；先锁定一半",
    "cash_wait": "证据不够、下跌趋势或互相矛盾",
}


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _nearest(rows: list[dict], target: float) -> dict | None:
    rows = [row for row in rows if _num(row.get("strike_price")) is not None]
    if not rows:
        return None
    return min(rows, key=lambda row: abs(float(row["strike_price"]) - target))


def pick_expiries(expiries: list[dict]) -> list[dict]:
    usable = [item for item in expiries if item["days"] >= 14]
    picked: list[dict] = []
    for target in EXPIRY_TARGETS:
        if not usable:
            break
        best = min(usable, key=lambda item: abs(item["days"] - target))
        if best not in picked:
            picked.append(best)
    return picked


def _contract(row: dict, snap: dict, price: float) -> dict:
    bid = _num(snap.get("bid_price")) or 0.0
    ask = _num(snap.get("ask_price")) or 0.0
    last = _num(snap.get("last_price")) or 0.0
    mid = (bid + ask) / 2 if bid > 0 and ask > 0 else (last or ask or bid)
    spread = (ask - bid) / mid if bid > 0 and ask > 0 and mid > 0 else None
    oi = int(_num(snap.get("option_open_interest")) or 0)
    iv = _num(snap.get("option_implied_volatility"))
    strike = float(row["strike_price"])
    multiplier = _num(snap.get("option_contract_multiplier")) or _num(snap.get("option_contract_size")) or _num(row.get("lot_size")) or 100
    return {
        "code": row["code"],
        "name": row.get("name") or row["code"],
        "type": row.get("option_type"),
        "strike": strike,
        "expiry": str(row.get("strike_time") or ""),
        "days": int(_num(snap.get("option_expiry_date_distance")) or 0),
        "bid": bid,
        "ask": ask,
        "last": last,
        "mid": mid,
        "buy_price": ask if ask > 0 else mid,
        "sell_price": bid if bid > 0 else mid,
        "spread_pct": spread,
        "iv": iv / 100 if iv and iv > 0 else None,
        "delta": _num(snap.get("option_delta")),
        "theta": _num(snap.get("option_theta")),
        "open_interest": oi,
        "volume": int(_num(snap.get("volume")) or 0),
        "multiplier": int(multiplier),
        "moneyness": strike / price - 1 if price else None,
        "liquid": bool(oi >= 100 and bid > 0 and (spread is None or spread <= 0.15)),
    }


def option_candidates(client, code: str, price: float) -> dict:
    """Puts below and calls around the price from the expiries nearest 35 and 70 days."""
    try:
        expiries = client.option_expiries(code)
    except Exception as exc:
        return {"ok": False, "note": f"读不到期权到期日：{exc}", "contracts": []}
    picked = pick_expiries(expiries)
    if not picked:
        return {"ok": False, "note": "这只股票没有可用的期权（或到期日都在 14 天内）。", "contracts": []}
    wanted: dict[str, dict] = {}
    for expiry in picked:
        try:
            chain = client.option_chain(code, expiry["date"])
        except Exception as exc:
            return {"ok": False, "note": f"读不到期权链：{exc}", "contracts": []}
        puts = [row for row in chain if row.get("option_type") == "PUT"]
        calls = [row for row in chain if row.get("option_type") == "CALL"]
        for ratio in PUT_RATIOS:
            row = _nearest(puts, price * ratio)
            if row:
                wanted[row["code"]] = row
        for ratio in CALL_RATIOS:
            row = _nearest(calls, price * ratio)
            if row:
                wanted[row["code"]] = row
    if not wanted:
        return {"ok": False, "note": "期权链是空的。", "contracts": []}
    try:
        snaps = {row.get("code"): row for row in client.snapshots(list(wanted))}
    except Exception as exc:
        return {"ok": False, "note": f"读不到期权报价（可能没有期权行情权限）：{exc}", "contracts": []}
    contracts = [_contract(row, snaps.get(code_) or {}, price) for code_, row in wanted.items()]
    contracts = [item for item in contracts if item["mid"] and item["mid"] > 0]
    if not contracts:
        return {"ok": False, "note": "期权没有有效报价（可能没有期权行情权限，或现在不在交易时段）。", "contracts": []}
    contracts.sort(key=lambda item: (item["days"], item["type"], item["strike"]))
    return {"ok": True, "note": "", "contracts": contracts, "expiries": picked}


def _pick(contracts: list[dict], kind: str, ratio: float, price: float, long_dated: bool) -> dict | None:
    pool = [item for item in contracts if item["type"] == kind]
    if not pool:
        return None
    days = sorted({item["days"] for item in pool})
    target_days = days[-1] if long_dated else days[0]
    same = [item for item in pool if item["days"] == target_days] or pool
    best = min(same, key=lambda item: abs(item["strike"] - price * ratio))
    if not best["liquid"]:
        liquid = [item for item in pool if item["liquid"] and abs(item["strike"] / price - ratio) < 0.04]
        if liquid:
            best = min(liquid, key=lambda item: abs(item["strike"] - price * ratio))
    return best


def _payoff(price: float, shares: int, legs: list[dict], move: float) -> float:
    """Profit at expiry if the stock moves by `move`. Option legs at intrinsic value."""
    end = price * (1 + move)
    total = 0.0
    for leg in legs:
        qty = leg["qty"]
        sign = 1 if leg["side"] == "BUY" else -1
        if leg["kind"] == "STOCK":
            total += sign * qty * (end - leg["price"])
            continue
        units = qty * leg["multiplier"]
        intrinsic = max(end - leg["strike"], 0.0) if leg["kind"] == "CALL" else max(leg["strike"] - end, 0.0)
        total += sign * units * (intrinsic - leg["price"])
    return total


def _leg_stock(code: str, side: str, qty: int, price: float) -> dict:
    return {"kind": "STOCK", "side": side, "code": code, "qty": int(qty), "price": float(price),
            "amount": float(qty * price), "text": f"{'买入' if side == 'BUY' else '卖出'}正股 {qty} 股"}


def _leg_option(contract: dict, side: str, contracts: int) -> dict:
    price = contract["buy_price"] if side == "BUY" else contract["sell_price"]
    kind = contract["type"]
    label = "认购" if kind == "CALL" else "认沽"
    return {
        "kind": kind, "side": side, "code": contract["code"], "qty": int(contracts),
        "price": float(price), "strike": contract["strike"], "expiry": contract["expiry"], "days": contract["days"],
        "multiplier": contract["multiplier"], "amount": float(price * contract["multiplier"] * contracts),
        "iv": contract["iv"], "delta": contract["delta"], "liquid": contract["liquid"],
        "text": f"{'买入' if side == 'BUY' else '卖出'} {contracts} 张 {contract['expiry']} 行权价 {contract['strike']:g} {label}",
    }


def _finish(sid: str, price: float, shares: int, legs: list[dict], basis: str, own: int = 0, **extra) -> dict:
    """`own` = shares already held that stay in the position (counted in the payoff, not bought)."""
    stock_value = shares * price
    premium = sum(leg["amount"] * (1 if leg["side"] == "BUY" else -1) for leg in legs if leg["kind"] != "STOCK")
    payoff_legs = legs + ([{"kind": "STOCK", "side": "BUY", "qty": own, "price": price}] if own else [])
    scenarios = []
    for move in SCENARIOS:
        pnl = _payoff(price, shares, payoff_legs, move)
        base = stock_value or own * price or abs(premium) or 1
        scenarios.append({"move": move, "pnl": pnl, "pct": pnl / base})
    curve = [{"move": m / 100, "pnl": _payoff(price, shares, payoff_legs, m / 100)} for m in range(-35, 36)]
    option_days = [leg["days"] for leg in legs if leg["kind"] != "STOCK"]
    days = min(option_days) if option_days else None
    hedge_pct = premium / stock_value if stock_value and premium else None
    out = {
        "id": sid,
        "name": STRUCTURE_NAME[sid],
        "fits": STRUCTURE_FIT[sid],
        "basis": basis,
        "shares": int(shares),
        "legs": legs,
        "stock_value": stock_value,
        "premium": premium,
        "hedge_cost_pct": hedge_pct,
        "hedge_cost_annual": (hedge_pct * 365 / days) if hedge_pct and days else None,
        "days": days,
        "liquid": all(leg.get("liquid", True) for leg in legs),
        "scenarios": scenarios,
        "curve": curve,
    }
    out.update(extra)
    return out


def position_size(price: float, atr: float, equity: float, unit: int) -> int:
    """1% of equity at risk with a 2×ATR stop, at most 20% of equity in the stock, whole units."""
    if price <= 0 or equity <= 0:
        return 0
    distance = 2 * atr if atr and atr > 0 else price * 0.08
    by_risk = equity * RISK_PER_TRADE / distance
    by_cap = equity * MAX_STOCK_SHARE / price
    shares = int(min(by_risk, by_cap) // unit) * unit
    if shares == 0 and unit * price <= equity * MAX_STOCK_SHARE * 1.5:
        shares = unit
    return shares


def build_structures(code: str, price: float, atr: float, equity: float, lot: int,
                     holding: float, options: dict) -> list[dict]:
    held = int(holding or 0)
    contracts = options.get("contracts") or [] if options.get("ok") else []
    multiplier = contracts[0]["multiplier"] if contracts else 100
    unit = max(lot, 1)
    opt_unit = unit * multiplier // math.gcd(unit, multiplier)
    new_shares = position_size(price, atr, equity, unit)
    stop = price - 2 * atr if atr else price * 0.92
    out: list[dict] = []

    shares = held or new_shares
    basis = f"按你现有的 {held} 股" if held else f"新开仓 {new_shares} 股（总资产 1% 风险、单只最多 20%）"
    if shares > 0 and not held:
        legs = [_leg_stock(code, "BUY", shares, price)]
        out.append(_finish("stock_only", price, shares, legs, basis, stop=stop,
                           max_loss=shares * (price - stop), floor=None, cap=None, breakeven=price))

    hedge_shares = held - held % opt_unit if held else (new_shares // opt_unit) * opt_unit
    if not hedge_shares and not held and opt_unit * price <= equity * MAX_STOCK_SHARE * 1.5:
        hedge_shares = opt_unit
    hedge_basis = (f"按你现有的 {hedge_shares} 股（期权一张对应 {multiplier} 股）" if held
                   else f"新开仓 {hedge_shares} 股（凑整到一张期权对应的 {multiplier} 股）")
    n = hedge_shares // multiplier if multiplier else 0
    stock_legs = [] if held else [_leg_stock(code, "BUY", hedge_shares, price)]
    own = hedge_shares if held else 0

    if contracts and n > 0:
        put = _pick(contracts, "PUT", 0.95, price, long_dated=True)
        if put:
            cost = put["buy_price"]
            legs = stock_legs + [_leg_option(put, "BUY", n)]
            out.append(_finish("protective_put", price, hedge_shares, legs, hedge_basis, own=own,
                               floor=put["strike"], cap=None, breakeven=price + cost,
                               max_loss=hedge_shares * (price - put["strike"] + cost)))
            call = _pick(contracts, "CALL", 1.10, price, long_dated=True)
            if call and call["expiry"] != put["expiry"]:
                same = [item for item in contracts if item["type"] == "CALL" and item["expiry"] == put["expiry"]]
                call = min(same, key=lambda item: abs(item["strike"] - price * 1.10)) if same else None
            if call:
                net = cost - call["sell_price"]
                legs = stock_legs + [_leg_option(put, "BUY", n), _leg_option(call, "SELL", n)]
                out.append(_finish("collar", price, hedge_shares, legs, hedge_basis, own=own,
                                   floor=put["strike"], cap=call["strike"], breakeven=price + net,
                                   max_loss=hedge_shares * (price - put["strike"] + net),
                                   max_gain=hedge_shares * (call["strike"] - price - net)))
            low = [item for item in contracts if item["type"] == "PUT" and item["expiry"] == put["expiry"]
                   and item["strike"] < put["strike"] * 0.93]
            if low:
                short = min(low, key=lambda item: abs(item["strike"] - price * 0.85))
                net = cost - short["sell_price"]
                legs = stock_legs + [_leg_option(put, "BUY", n), _leg_option(short, "SELL", n)]
                out.append(_finish("put_spread", price, hedge_shares, legs, hedge_basis, own=own,
                                   floor=put["strike"], floor_until=short["strike"], cap=None,
                                   breakeven=price + net,
                                   max_loss=None,
                                   note=f"只保护 {put['strike']:g} 到 {short['strike']:g} 这一段；跌破 {short['strike']:g} 以后又会继续亏"))
        call_cc = _pick(contracts, "CALL", 1.07, price, long_dated=False)
        if call_cc:
            legs = stock_legs + [_leg_option(call_cc, "SELL", n)]
            income = call_cc["sell_price"] * multiplier * n
            out.append(_finish("covered_call", price, hedge_shares, legs, hedge_basis, own=own,
                               floor=None, cap=call_cc["strike"], breakeven=price - call_cc["sell_price"],
                               max_loss=hedge_shares * price - income,
                               max_gain=hedge_shares * (call_cc["strike"] - price) + income))
        atm = _pick(contracts, "CALL", 1.0, price, long_dated=True)
        if atm:
            count = max(1, n)
            legs = [_leg_option(atm, "BUY", count)]
            cost = atm["buy_price"] * multiplier * count
            out.append(_finish("long_call", price, count * multiplier, legs,
                               f"{count} 张认购，相当于 {count * multiplier} 股的上涨收益",
                               floor=None, cap=None, breakeven=atm["strike"] + atm["buy_price"],
                               max_loss=cost))
    if held:
        half = (held // 2 // unit) * unit or unit
        legs = [_leg_stock(code, "SELL", half, price)]
        out.append(_finish("reduce_half", price, held - half, [], f"卖出 {half} 股，留 {held - half} 股", own=held - half,
                           floor=None, cap=None, breakeven=None, max_loss=None, sell_legs=legs))
    too_big = not held and new_shares == 0
    out.append(_finish("cash_wait", price, 0, [], "不开新仓" if not held else "现有持仓不动，不加仓", own=held,
                       floor=None, cap=None, breakeven=None, max_loss=0.0,
                       note=(f"按总资产 {equity:,.0f} 算，买一手（{unit} 股）要 {unit * price:,.0f}，"
                             f"超过了单只股票最多占 {MAX_STOCK_SHARE:.0%} 的上限，所以这里没有买入的选项。") if too_big else ""))
    return out
