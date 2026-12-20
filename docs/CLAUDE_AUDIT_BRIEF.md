# Independent Audit Dossier for Claude — `QuantFlow PROP6 v4.0.0`

> **Purpose:** Single self-contained briefing so an external reviewer (including free-tier Claude) can fully understand this repository, audit the active `PROP6` code, and judge **honestly** whether the strategy has a real, durable edge or shares any hidden flaw like the archived `v3.3.0` engine.
>
> **Public Repository:** `https://github.com/siddiqx/Trading-Bot` (branch `main`)
> **Active Engine:** `PROP6` (`v4.0.0-prop6`) — Sole Active Production Strategy
> **Safety Default:** `ENABLE_CTRADER_EXECUTION=false` (`PAPER_AUTO` — zero real-money orders placed by default)

---

## 1. History & Why We Replaced the Old Strategy (`v3.3.0` → `v4.0.0`)

Before auditing `PROP6`, know what failed before — **check `PROP6` with the exact same skepticism**:

1. **Archived Legacy Engine (`v3.3.0` CCRS 15M FX, Git tag `v3.3.0-legacy-backup`):**
   - Claimed a profitable 15M Forex mean-reversion/trend engine (`EURUSD, USDCAD, USDCHF, AUDUSD`).
   - Independent 4.7-year audit (`2021-12-30` to `2026-09-15`) proved its apparent backtest edge was a **timezone/clock bug** in `data_cache_orb.pkl` (`Europe/Athens` broker server time treated as UTC).
   - Once evaluated on true UTC (`CFG-LIVE`), `v3.3.0` **lost `-97.68R`, Profit Factor `0.813`**, and passed 2-step prop simulations `0%–9.8%` of the time.
   - All 26 rescue attempts (removing BE, widening SL, R:R sweeps, zero cost) failed; reversing the signals also lost (`-7.78R` 6m / `-9.89R` 1y).
   - 19-year G6 FX carry/momentum/value checks were flat (`-1.3%` to `+0.4%/yr`), and 21-year FX `RSI(2)` lost `-4.37%/yr` (DD `-77.4%`).
2. **Decision:** `v3.3.0` was frozen in `archives/legacy_v330_backup_20261220/` and Git tag `v3.3.0-legacy-backup`. It is **inactive** in production.

---

## 2. Repository Map (What Matters for Your Audit)

| File | Role |
| --- | --- |
| `prop6_scanner.py` | Main active CLI / GitHub Actions runner (`--dry-run`, `--test`, `--daily-brief`, `--loop`). |
| `core/prop6/config.py` | Single source of truth: 8-market universe, costs/swaps, `PACE_CONFIGS`, `CHALLENGE_RULES`, env parsing, `enable_ctrader_execution=False` default. |
| `core/prop6/strategy.py` | Indicator math (`RSI(2)`, `SMA(5/50/200)`, `ATR(14)`, 30d annualized vol), completed-bar filter (`date < today_utc`), sizing, Hard SL, soft-cap scaling, Telegram brief formatting. |
| `core/prop6/executor.py` | `PAPER_AUTO` simulated fill/SL/MTM/swap lifecycle + optional cTrader execution stub/hook. |
| `core/prop6/journal.py` | Atomic JSON state (`data/prop6_state.json`), trade journal, Cloudflare KV sync (`sync_prop6`). |
| `cloudflare_worker.js` | Edge V8 Worker (`v4.0.0-prop6-production`), fail-closed Bearer/webhook auth, KV `TRADE_LEDGER`, Telegram 6-command cockpit (`/signals`, `/plan`, `/positions`, `/equity`, `/rules`, `/menu`), **all legacy DM commands & inline buttons routed to `PROP6`**. |
| `.github/workflows/scanner.yml` | Serverless cron runner (`STRATEGY_MODE=prop6`, post-scan assertion for all 8 markets). |
| `tests/test_prop6_engine.py` | Unit tests for `PROP6` strategy, execution, Hard SL, same-bar re-entry guard, and journals. |
| `tests/test_worker_security.mjs` | Edge Worker security & command-routing regression suite (includes zero legacy `v3.3.0` leak checks). |
| `docs/SYSTEM_ARCHITECTURE.md` | Full architecture, Mermaid diagram, tech stack, security model, runbook. |
| `docs/PROP6_STRATEGY_SPEC.md` | Concise rulebook for the 8-market `PROP6` engine. |

*(Note: `market_scanner.py`, `satellite/`, `app/`, and `core/marketing/` are legacy/isolated modules kept for rollback or separate content automation; they are NOT invoked by the active `PROP6` scanner.)*

---

## 3. Exact `PROP6 v4.0.0` Rules (Verify Against Code)

### Universe (8 Universal CFD Prop Markets)
| Key | Feed Proxy | Sleeve | Entry (Completed Daily Bars `date < today_utc`) | Exit | Target Weight |
| --- | --- | --- | --- | --- | --- |
| `US500` | `SPY` | 2-Day Stock Dip Buyer | `RSI(2) < 10` & `Close > SMA(200)` | `Close >= SMA(5)` or Hard SL | `1.50x` standard / `2.00x` medfast gross split |
| `NAS100` | `QQQ` | 2-Day Stock Dip Buyer | `RSI(2) < 10` & `Close > SMA(200)` | `Close >= SMA(5)` or Hard SL | (shared across 4 indices) |
| `GER40` | `^GDAXI` | 2-Day Stock Dip Buyer | `RSI(2) < 10` & `Close > SMA(200)` | `Close >= SMA(5)` or Hard SL | (shared across 4 indices) |
| `JPN225` | `^N225` | 2-Day Stock Dip Buyer | `RSI(2) < 10` & `Close > SMA(200)` | `Close >= SMA(5)` or Hard SL | (shared across 4 indices) |
| `XAUUSD` | `GLD` | Gold Ride-the-Wave | `Close > SMA(200)` | `Close < SMA(200)` or Hard SL | `0.30x` target |
| `BTCUSD` | `BTC-USD` | Crypto Ride-the-Wave | Daily UTC `Close > SMA(50)` | Daily UTC `Close < SMA(50)` or Hard SL | `0.25x` std / `0.30x` medfast split evenly, scaled by `min(1, 40% / vol30)` |
| `ETHUSD` | `ETH-USD` | Crypto Ride-the-Wave | Daily UTC `Close > SMA(50)` | Daily UTC `Close < SMA(50)` or Hard SL | (shared across active crypto keys) |
| `SOLUSD` | `SOL-USD` | Crypto Ride-the-Wave | Daily UTC `Close > SMA(50)` | Daily UTC `Close < SMA(50)` or Hard SL | (shared across active crypto keys) |

### Risk & Execution Guards
- **Hard SL:** `entry - 2.5 × ATR(14)` (`XAUUSD` floored at `SMA200`; Crypto floored at `SMA50`).
- **Max Risk / Trade:** `<= 1.50%` of account equity (notional auto-capped).
- **Portfolio Soft Cap:** `4.00%` combined open stop-loss risk (all positions scaled down proportionally if exceeded).
- **Challenge Guards:** `1step` (`+10%` target, `-5%` daily, `-6%` static total) or `2step` (`+8%/+5%` target, `-5%` daily, `-10%` static total).
- **Assumed Friction (`core/prop6/config.py`):**
  - Indices: `1.5–3.5 bps` round-trip cost, `6.0%/yr` overnight swap.
  - Gold (`XAUUSD`): `2.0 bps` RT cost, `5.0%/yr` swap.
  - Crypto (`BTCUSD/ETHUSD/SOLUSD`): `10.0–12.0 bps` RT cost, `10.0%/yr` swap.
- **No Fixed Take-Profit:** Exits are driven by moving-average mean-reversion/trend-break rules or Hard SL.

---

## 4. Empirical Evidence Already Collected (Read Skeptically!)

> **Important:** The `research/` folder contains our local historical validation scripts/reports (not always pushed to GitHub). Below are the exact numbers from those runs — **not** guaranteed future returns, and **no live forward-test fills exist yet for `PROP6`**.

### A. 21-Year Multi-Asset Study (`2006–2026`, Yahoo Finance daily OHLC, Next-Day `Open[t+1]` fills)
- **Equity Index ETF `RSI(2)` (`M4b_EQ_RSI2_ETF_LO`, `SPY/QQQ/IWM/EFA`):**
  - `651` trades (`~31/yr`), **`71.9%` win rate**, **PF `1.85`**, positive across all 3 eras (`IS 2006–2016`, `VAL 2017–2021`, `OOS 2022–2026`).
  - Beat **`95.6%`** of 1,000 random timings (`p = 0.044`).
  - With next-day `Open[t+1]` fills + T-bill idle cash: CAGR `4.43%`, Vol `5.64%`, Excess Sharpe **`0.49` (`t = +2.25`)**, Max DD `-12.61%` (at `3x` cost: Excess Sharpe `0.44`).
  - **Honest weakness:** With `0%` idle cash (like a prop account where idle cash earns `0%`), Excess Sharpe drops to `0.22` (`t = 1.02`, OOS `-0.23` on that isolated ETF sleeve).
- **Gold `> SMA(200)` (`M1_GOLD_SMA200_LO`):**
  - 21y CAGR `7.54%`, Excess Sharpe `0.46` (`t = 2.11`), Max DD `-39.52%` (timing `p = 0.253` — primarily **gold beta + crash-drawdown cut**, NOT strong standalone timing alpha).
- **GTAA + `EQ RSI(2)` Combined (`COMBO_A`, `1.0x` max, next-day `Open[t+1]`):**
  - CAGR `6.07%`, Vol `5.69%`, Excess Sharpe **`0.76` (`t = +3.49`)**, Max DD `-9.30%`, 3-factor alpha `+2.20%/yr` (`t = +2.17`), DSR (`N=26`) `94.3%`.

### B. 12-Year Crypto Trend Study (`2015–2026`, Yahoo Finance daily OHLC, Next-Day `Open[t+1]` fills)
- **`BTC_SMA50_VOL40` (`C9`):** CAGR **`57.8%`**, Vol `31.6%`, Excess Sharpe **`1.53` (`t = 5.31`)**, Max DD **`-45.6%`** (`IS 1.84 | VAL 1.16 | OOS 1.39`, avg exposure `41.4%`).
- **`BTC_SMA50` (`C2`):** `110` trades (`9.2/yr`), **`28.2%` win rate**, avg win `+47.3%`, avg loss `-3.4%`, **PF `5.48`**, beat **`99.9%`** of 1,000 circular-shift random timings (`p = 0.0010`), DSR (`N=17`) `99.9%+`.
- **SMA Plateau (`20..200`):** All `7/7` windows positive in IS, VAL, and OOS (`ex_sh 1.11–1.37`).
- **Honest weaknesses:**
  1. Crypto is maturing — 2015–2026 CAGR is **unlikely** to repeat.
  2. `~72%` of trades are small losing whipsaws (psychologically hard).
  3. **Swap & CFD cost drag:** Prop firm crypto CFDs charge higher spreads/swaps (often `10%+/yr` financing) and cap leverage (`1:2`–`1:5`).
  4. **Jurisdiction/Tax risk:** Active crypto spot trading faces heavy taxes in some countries (e.g., India 30% VDA + 1% TDS).

---

## 5. Known Open Questions & Honest Gaps (For Claude to Audit Closely)

1. **Zero Live Forward-Test Fills:** `PROP6 v4.0.0` was just deployed to production (`PAPER_AUTO`). There are no weeks of real-world live fills/slippage yet.
2. **Proxy-vs-CFD Mismatch:** Signals read Yahoo Finance proxies (`SPY, QQQ, ^GDAXI, ^N225, GLD, BTC-USD, ETH-USD, SOL-USD`), while prop execution uses CFD symbols (`US500, NAS100, GER40, JPN225, XAUUSD, BTCUSD, ETHUSD, SOLUSD`). Check for dividend/roll/timezone gaps between `SPY/QQQ/GLD` and cash CFDs.
3. **Dataclass Default Drift:** In `core/prop6/config.py`, dataclass defaults are `account_equity=2500.0`, `initial_balance=2500.0`, while `Prop6Config.from_env()` defaults to `10000.0`.
4. **Live Broker Execution Not Demo-Verified:** `ENABLE_CTRADER_EXECUTION` is `false` in code by default; live CFD symbol IDs, contract sizes, and margin requirements on a target prop firm (e.g., The5ers / Pepperstone) have **not** been end-to-end verified on a demo account yet.
5. **Leverage & Zero-Interest Cash:** Real prop accounts earn `0%` on idle cash and charge overnight swaps. Re-evaluate whether `PROP6`'s combined 8-market return beats random/cash *specifically* under `0%` idle cash + realistic CFD swaps + `1:2`–`1:5` crypto leverage.
6. **Selection Bias Check:** Adding `GER40`, `JPN225`, `ETHUSD`, `SOLUSD` and splitting `BTC` crypto risk into 3 coins (`BTC+ETH+SOL`) increases diversification, **but** needs honest scrutiny for survivorship bias (especially `SOLUSD`, which only started in `2020`).

---

## 6. Copy-Paste Audit Prompt for Free-Tier Claude

Paste this into Claude along with this file (`docs/CLAUDE_AUDIT_BRIEF.md`) and attach `core/prop6/config.py`, `core/prop6/strategy.py`, `core/prop6/executor.py`, and `prop6_scanner.py`:

```text
You are a skeptical, brutally honest Senior Quantitative Researcher & Principal Systems Engineer.
I am sharing our trading bot's audit brief (docs/CLAUDE_AUDIT_BRIEF.md) and active engine code
(prop6_scanner.py + core/prop6/{config,strategy,executor}.py) from https://github.com/siddiqx/Trading-Bot.

Our previous strategy (v3.3.0 CCRS 15M FX) turned out to be a false edge caused by a timezone bug.
DO NOT flatter me or assume PROP6 works. Tell me the hard truth:

1. EDGE VERDICT: Based on the rules and evidence in this brief, does PROP6 genuinely have a
   real, durable edge — or is it mostly beta (equity/gold/crypto going up), survivorship bias
   (SOL/ETH/NAS100), or prop-firm unfriendly once 0% idle cash + CFD swaps + leverage caps apply?
2. CODE & LOOK-AHEAD AUDIT: Inspect strategy.py, config.py, and executor.py line by line for:
   - Any look-ahead bias (bar completion, UTC vs exchange close times, Yahoo Adj Close vs spot CFD)
   - Sizing, ATR Hard SL, soft-cap scaling, swap accounting, or same-bar exit/re-entry bugs
   - Edge cases when a market is closed, missing, or stale
3. PROP-FIRM REALITY CHECK: With -5% daily DD and -6%/-10% static total DD, how likely is this
   system to actually pass a challenge vs stall or breach? Where is the biggest hidden risk?
4. TOP 5 IMPROVEMENTS OR KILL SWITCHES: What concrete things must be fixed, tested, or removed
   before risking even a single dollar on a prop challenge?
```

---

## 7. Current Production Verification Snapshot

- **Latest Release Commit:** `6449ea7` (`origin/main`)
- **Cloudflare Worker Version:** `01dc9137-4b2b-49f0-9cd6-f26229f37374` (`120.37 KiB`, fail-closed `HTTP 401` verified on `/`, `/test_radar`, `/export_prop6`)
- **Python Test Suite:** `446 passed` (`.venv_linux/bin/pytest -q`)
- **Worker Security & Command Routing Suite:** `WORKER_SECURITY_CHECKS_OK` (`node --test tests/test_worker_security.mjs`) — verifies zero legacy `v3.3.0` leaks across all active + retired commands
- **GitHub Actions (`24/7 Cloud Market Scanner`):** Passing on `STRATEGY_MODE=prop6` (8 markets synced to KV)
