# MarketViewer plan

Status: approved 2026-12-02 with route A (OpenD). No application code exists yet. Section 11 holds the technical notes for whoever builds it.

## 1. What it is

A website that runs on your own PC, in Chinese, with a dark coder-style theme. It connects to FUTU, stores price history locally, tests many strategies on that history, shows which strategy fitted which stock in which period, marks the turning points, and can place orders (simulation by default).

It shows what worked in the past. It cannot promise future results, and every screen that shows a backtest will say so.

## 2. Your answers so far

| Topic | Decision |
|---|---|
| Markets | HK stocks, US stocks, crypto ETFs and crypto-related shares first. Crypto coins, options and futures later (section 9). |
| Watchlist size | 20 to 100 stocks |
| Smallest candle | 1 minute |
| Trading | Manual and automatic, you choose per strategy. Real account locked by default. |
| Auto-trade safety | Daily loss limit and a kill switch button |
| AI | Explain signals, daily brief, chat about a stock. Any OpenAI-compatible link (DeepSeek, Qwen, others). |
| Language | Chinese |
| FUTU account | Futu / Futubull (富途牛牛) |
| OpenD | Runs on another PC |
| This PC | Your own, free to install |

## 3. What the FUTU research found

FUTU now has two ways in. This is the one decision I need from you before building.

| | A. OpenD + futu-api (what your readme asks for) | B. New FUTU WebAPI |
|---|---|---|
| What it is | The OpenD program plus the Python library `futu-api` | A web API at `webapi.futunn.com`, no local program |
| Still maintained | Yes. Latest library 10.12.7208, released 2026-10-29. | Yes. New, changes often (one breaking change on 2026-11-18). |
| Documentation | The old OpenD doc site now returns "not found". I would work from the library's own source code, which I have downloaded. | Full, at open.futunn.com |
| Login | You log in to OpenD yourself. Real trading needs your trade password to unlock. | You approve the app once in the browser, or create an app key in the FUTU console. |
| Moving to another PC | Install OpenD there, or point the website to the PC that runs it | Copy the folder, approve again |
| Simulation orders | More order types | Limit and market orders only |
| Quotas | Separate from B | Separate from A |

Recommendation: A, as you asked. It is the mature route, and you already run OpenD. All FUTU calls will live in one file, so switching to B later means rewriting that file only.

Because OpenD is on another PC, that OpenD must be set to accept network connections and to use an encryption key file. I will write the exact steps on the connection page. I did not find these steps in the current FUTU site, so I will take them from the library source and test them with you.

Limits that shape the design (from open.futunn.com; the OpenD numbers will be read from the live connection, which reports your real quota):

| Limit | Value |
|---|---|
| Stocks whose history you may download | 100 if assets are under HKD 10,000; 300 from HKD 10,000; 1000 from HKD 500,000; 2000 from HKD 5,000,000 |
| How long a stock holds a history slot | The new site says 7 days. The older OpenD rule was 30 days. The app will read the real figure. |
| Live subscriptions | Same four levels: 100 / 300 / 1000 / 2000. One stock with one candle size uses one. |
| Options | Separate, smaller pool: 20 / 60 / 200 / 400 |
| US pre-market, after-hours, overnight | Available for minute candles |
| How far back 1-minute history goes | Not stated anywhere I could read. The app will download as far as FUTU returns and show the first date it got. |
| Simulation trading | HK and US stocks, options and futures. Not crypto. |
| Crypto | Quotes yes. Real trading is listed for moomoo US and SG, not clearly for Futu HK. |

## 4. How it is built

| Part | Choice | Why |
|---|---|---|
| Server | Python 3.12 with FastAPI | `futu-api` is a Python library; one language for data, strategies and server |
| Storage | One SQLite file in the project folder | Built into Python, one file to copy to another PC |
| Calculations | pandas and numpy | Your research file already writes the formulas this way |
| Web pages | Plain HTML, CSS and JavaScript, no build step | Fewer moving parts; runs by starting one program |
| Charts | TradingView Lightweight Charts (free, open source), stored locally | Made for candles, markers and indicators |
| Settings | One local file `config.json` | Holds the OpenD address, AI link and key, limits |

The website listens on this PC only (127.0.0.1). It controls a trading account, so other devices on the network must not reach it.

## 5. Data and the update queue

- Stored candle sizes: 1 minute and 1 day. Every other size (5m, 15m, 1h, week, month) is computed from these, so each stock costs FUTU requests for two sizes only.
- First download per stock: daily history as far back as FUTU gives, then 1-minute history as far back as FUTU gives. Saved once, never requested again.
- Every 15 minutes: one small request per stock for the candles since the last saved one.
- One queue sends all FUTU requests, with a speed limit below FUTU's. Order: your holdings first, then the stocks you selected, the one waiting longest first. First downloads run behind the 15-minute updates so they never block them.
- The dashboard shows for each stock when it was last updated, plus the quota used and left.
- The stock open on the detail page also gets live 1-minute pushes, so its chart moves without waiting 15 minutes.
- Prices are adjusted for splits and dividends before any indicator is calculated.

## 6. Pages

| Page | What it does |
|---|---|
| 连接 Connection | OpenD address, port, key file. Connection test. Account list with simulation or real marked. Real-trading switch, off by default. Unlock for real trading: password typed each session, never saved. |
| 总览 Dashboard | Account value, cash, holdings with profit and loss. Your FUTU watchlist groups; tick the stocks to monitor. For each monitored stock: price, current market state, the strategy that fits best now, latest signal, last update time. |
| 个股 Stock detail | Main chart with a candle-size switch (1m to month), indicators on and off, strategy signals as markers, market-state bands as background colors, turning points marked. A table of every strategy's result on this stock by period. A "current strategy" panel: what it says now, entry, stop, target, position size. Order ticket. AI explanation and chat. |
| 模拟器 Simulator | Pick stock, candle size, dates, one or more strategies, settings and costs. Shows trades on the chart, account curve, statistics, and a list of points to watch. |
| 策略库 Strategies | Every strategy and indicator with its formula, settings, and when it fails (from your research file). |
| 交易 Trading | Open orders, order history, auto-trade on or off per stock and strategy, daily loss limit, kill switch (also always visible in the top bar). |
| 设置 Settings | AI link, key and model. Update interval. Costs used in backtests. |

Theme: near-black background, monospace numbers, green and red for up and down (switchable, since HK and mainland habits are opposite to US), cyan and amber for highlights and warnings.

## 7. Indicators, strategies, turning points

Indicators: all 21 in your CSV file (SMA, EMA, WMA, MACD, RSI, KDJ, BOLL, ATR, Donchian, ADX, OBV, MFI, CMF, volume ratio, turnover, CCI, WR, ROC, TRIX, PSY, BIAS). Each one gets a test against hand-calculated values.

Strategies in the first version, all from your research file and public sources:

| Group | Strategy |
|---|---|
| Trend | Two moving averages crossing |
| Trend | MACD cross above the zero line |
| Trend | Donchian 20-day breakout with 10-day exit (Turtle) |
| Trend | Any trend entry filtered by ADX above 25 |
| Reversion | Bollinger lower band buy, middle band exit |
| Reversion | RSI below 30 buy, above 70 sell |
| Reversion | KDJ low cross with volume |
| Breakout | Bollinger squeeze then breakout |
| Combined | One trend + one swing + one volume indicator agreeing (your file's "cross-group" rule) |

Chart patterns (head and shoulders, cup and handle, and so on) are not in the first version. Your own file rates them hard to define and easy to fool yourself with. They can come later as rules with thresholds.

Market state for every candle, on every candle size:

| State | Rule (starting values, adjustable) |
|---|---|
| Up trend | ADX above 25, price above the 20 and 60 averages, higher highs and lows |
| Down trend | ADX above 25, the reverse |
| Range | ADX below 20 |
| Squeeze | Bollinger band width in its lowest 20% of the last 6 months |

A turning point is a candle where the state changes, or where one of these appears: the 1-2-3 reversal from your file, a MACD or RSI divergence, a break of the last swing low or high. Each is marked on the chart with its reason.

Fit table: for each stock, candle size, strategy and market state, the app stores return, win rate, average win against average loss, largest drop, number of trades and expected result per trade. This answers "which strategy fits which stock in which period".

Rules that keep the tests honest:

- A signal on one candle trades at the next candle's open.
- Costs and slippage are subtracted (adjustable; HK and US fee tables differ).
- Settings are tuned on the earlier part of the history and judged on the later part.
- Results from fewer than 30 trades are shown greyed as "too few to trust".

## 8. Trading

- Default: simulation account only. The real account needs the switch on the connection page and an unlock each session.
- Manual: order ticket on the stock page, with a confirm step that shows account, side, amount and price.
- Automatic: switched on per stock and strategy. Simulation by default. Real-account auto-trading has its own second switch.
- Daily loss limit: when the day's loss reaches it, auto-trading stops and stays off until you turn it on again.
- Kill switch: stops all auto-trading and cancels the open orders the app placed.
- Every order the app sends is written to a local log with the reason.
- During development I test orders on the simulation account only. I will not place real-account orders; you do the first real one yourself.

## 9. Build order

| Phase | Contents | You can check |
|---|---|---|
| 1 | Connection page, account and holdings, watchlist selection, history download, update queue, main chart with indicators | Your stocks appear and stay updated |
| 2 | Strategies, market states, turning points, fit table, simulator | A strategy's past trades on any stock |
| 3 | Manual trading, then automatic trading with loss limit and kill switch | Orders on the simulation account |
| 4 | AI settings, signal explanation, daily brief, chat | Text answers about a stock |
| 5 | Options, futures, crypto coins | Depends on what your account allows |

Phase 5 is last because options and futures need their own contract handling and quota, and crypto has no simulation account and unclear trading support for Futu HK accounts.

## 10. What I still need from you

1. Route: decided, A (OpenD).
2. The address and port of the PC that runs OpenD, and whether it is on the same home network as this PC.
3. Roughly which FUTU asset level you are at (section 3). At the lowest level, 100 stocks is the whole history quota.
4. Whether automatic trading on the real account is wanted from the start, or simulation only until you have watched it for a while.

## 11. Build notes (for the coding tool)

### This PC

- Python 3.12.10 and Node 26 are installed. `pip.exe` is blocked by Windows Smart App Control, which is switched on. Always use `python -m pip`.
- A `.venv` folder already exists in this project with futu-api 10.12.7208, fastapi, uvicorn, numpy, pytest and httpx. All of these load.
- pandas 3.1.2 does NOT load: Smart App Control blocks one of its files (`pandas/_libs/index`). futu-api needs pandas and exits on import without it. Try an older, widely used release first (`python -m pip install "pandas<3"`), then check with `python -c "import pandas, futu"`. Do not switch Smart App Control off to get past this.
- The old OpenD documentation site returns "not found". Read the library source in `.venv/Lib/site-packages/futu/` instead; the function comments there are the documentation.

### Suggested files

| File | Job |
|---|---|
| `app/futu_client.py` | The only file that imports `futu`. Connect, watchlist, accounts, candles, quota, later orders. |
| `app/store.py` | SQLite: candles and monitored stocks |
| `app/updater.py` | Background thread: the request queue |
| `app/indicators.py` | The 21 indicators as functions on pandas Series |
| `app/strategies.py`, `app/backtest.py` | Phase 2 |
| `app/main.py` | FastAPI routes; serves `web/` |
| `web/` | `index.html`, `app.js`, `style.css`, Lightweight Charts file stored locally |
| `tests/` | pytest |
| `config.json`, `data/market.db` | Created at run time; keep out of version control |

### FUTU calls (signatures checked in the 10.12.7208 source)

| Need | Call |
|---|---|
| Encrypted remote connection | `SysConfig.enable_proto_encrypt(True)`, `SysConfig.set_init_rsa_file(path)` before creating a context |
| Quotes | `OpenQuoteContext(host, port, is_encrypt=None, is_async_connect=False)` |
| Watchlist groups | `get_user_security_group(group_type=UserSecurityGroupType.ALL)` |
| Stocks in a group | `get_user_security(group_name)` |
| History candles | `request_history_kline(code, start, end, ktype, autype, fields, max_count, page_req_key, extended_time)`; returns `(ret, data, page_req_key)`; loop until the key is `None` |
| History quota | `get_history_kl_quota(get_detail=False)` |
| Live candles | `subscribe(code_list, subtype_list, ...)` |
| Accounts | `OpenSecTradeContext(...).get_acc_list()`; each row says simulation or real |
| Funds, positions | `accinfo_query(trd_env, acc_id, ...)`, `position_list_query(trd_env=, acc_id=, ...)` |
| Real-trade unlock | `unlock_trade(password=..., is_unlock=True)` |
| Orders (phase 3) | `place_order(price, qty, code, trd_side, order_type, trd_env=TrdEnv.SIMULATE, acc_id=...)`. Note the library's default is `TrdEnv.REAL`: always pass `trd_env` explicitly. |

Not verified, from memory of the old documentation: history requests are limited to 60 per 30 seconds, and a page holds up to 1000 candles. Keep the queue at about one request per 0.6 seconds and confirm against the live connection.

The context constructor may block while it retries an unreachable address. Test the address with a plain socket and a short timeout before creating a context.

### Storage

```sql
CREATE TABLE candles (
  code TEXT, k TEXT, ts INTEGER,
  o REAL, h REAL, l REAL, c REAL, v REAL, turnover_rate REAL,
  PRIMARY KEY (code, k, ts)
) WITHOUT ROWID;

CREATE TABLE stocks (
  code TEXT PRIMARY KEY, name TEXT, monitored INTEGER, holding INTEGER,
  last_update INTEGER, backfilled_1m INTEGER
);
```

- `k` is `'1m'` or `'1d'` only. `ts` is the exchange's wall-clock time stored as if it were UTC seconds, which is what the chart library expects.
- Other candle sizes: group the stored rows (minute sizes by clock bucket, week and month from daily) and take first open, highest high, lowest low, last close, summed volume.

### Queue logic

1. If not connected, wait.
2. Pick the monitored stock whose `last_update` is older than 15 minutes; holdings first, then the oldest. Fetch daily candles from 5 days before the last stored day (or from 1990 if none) and 1-minute candles from the last stored day (or the last 7 days if none).
3. If no stock is due, pick one with `backfilled_1m = 0` and fetch the 30 days before its earliest stored 1-minute candle. An empty answer means the history is complete; set `backfilled_1m = 1`.
4. Sleep 0.6 seconds after every request.

Adjusted prices: stored candles use forward adjustment. After a dividend or split FUTU changes all earlier prices. When a fetch overlaps stored candles (other than the newest one, which may have been incomplete) and a close differs, delete that stock's candles and download again.

US pre-market and after-hours candles: leave out at first (`extended_time=False`), since they distort indicators that assume one session.

### Indicator conventions (so numbers match FUTU and Chinese software)

- EMA: `ewm(span=n, adjust=False)`.
- Wilder smoothing (RSI, ATR, ADX): seed with the simple average of the first n values, then `prev*(n-1)/n + x/n`.
- KDJ: K and D start at 50; `K = 2/3*K_prev + 1/3*RSV`.
- BOLL: population standard deviation (`ddof=0`).
- MACD bar = `2*(DIF-DEA)`.
- CMF: when high equals low, treat the bar's money-flow value as 0 to avoid dividing by zero.
- Volume ratio on finished candles: volume divided by the average volume of the previous 5 candles.
- Turnover rate comes from the candle field `turnover_rate`; it is not computed.

### Security rules

- Server binds to `127.0.0.1` only. Reject requests whose `Host` is not `127.0.0.1` or `localhost`, and POST requests whose `Origin` is another site; otherwise any web page open in the browser could send orders.
- Trade password: memory only, never written to `config.json` or logs.
- AI key: stored in `config.json`, never sent back to the browser in full.
- Real trading and real auto-trading are two separate switches, both off on every start.
