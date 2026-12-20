# QuantFlow PROP6 — Multi-Asset Systematic Prop-Firm Engine (`v4.0.0`)

![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.15-blue?logo=python)
![Cloudflare Workers](https://img.shields.io/badge/Cloudflare_Workers-Edge_KV_Gateway-orange?logo=cloudflare)
![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-24%2F7_Serverless_Cron-black?logo=githubactions)
![Telegram Bot](https://img.shields.io/badge/Telegram_Bot-6_Command_Cockpit-2CA5E0?logo=telegram)
![cTrader Open API](https://img.shields.io/badge/cTrader-Optional_TLS_Protobuf-green)
![Version](https://img.shields.io/badge/Active_Engine-v4.0.0--prop6-success)
![Safety Default](https://img.shields.io/badge/Default_Mode-PAPER__AUTO_(Zero_Live_Risk)-brightgreen)

Production serverless trading system, risk-capped position sizer, forward paper-trading ledger, and Telegram cockpit built around **one single validated active strategy: `PROP6` ("The Prop-Firm All-Rounder")** across **8 universal CFD prop-firm markets**.

> **Legacy `v3.3.0` CCRS (15M FX) is ARCHIVED.**  
> Independent 4.7-year validation showed `v3.3.0` had no statistical edge (`-97.68R`, PF `0.813`). A complete SHA-256 verified backup (`312` files) is preserved locally in `archives/legacy_v330_backup_20261220/` and remotely at Git tag **`v3.3.0-legacy-backup`**.

---

## 1. Active Strategy Universe (8 Markets — Single Active Engine)

| Sleeve | Markets (Broker CFD / Feed Proxy) | Entry Rule (Completed D1 Bars Only) | Exit Rule | Risk Budget |
|---|---|---|---|---|
| **2-Day Stock Dip Buyer** | `US500` (`SPY`), `NAS100` (`QQQ`), `GER40` (`^GDAXI`), `JPN225` (`^N225`) | `RSI(2) < 10` **AND** `Close > SMA(200)` | `Close >= SMA(5)` **OR** Hard SL | `1.50x` standard / `2.00x` med-fast gross split |
| **Gold Ride-the-Wave** | `XAUUSD` (`GLD`) | `Close > SMA(200)` | `Close < SMA(200)` **OR** Hard SL | `0.30x` target (floored at `SMA200`) |
| **Crypto Ride-the-Wave** | `BTCUSD` (`BTC-USD`), `ETHUSD` (`ETH-USD`), `SOLUSD` (`SOL-USD`) | Daily UTC `Close > SMA(50)` | Daily UTC `Close < SMA(50)` **OR** Hard SL | `0.25x` standard / `0.30x` med-fast split evenly, scaled by `min(1, 40% / vol30)` |

- **Hard Risk Guards (Always Active):**
  - Protective Stop-Loss: `entry - 2.5 × ATR(14)` (`XAUUSD` floored at `SMA200`, Crypto floored at `SMA50`).
  - Per-trade max loss: **`<= 1.50%`** of account equity (auto-reduces notional when volatile).
  - Portfolio daily soft cap: **`4.00%`** combined open stop risk (auto-scales all sizes proportionally).
  - Prop challenge guard: **`-5.0%` daily DD**, **`-6.0%` static total DD (`1step`)** or **`-10.0%` static total DD (`2step`)**.
  - **No fake close-bar fills or look-ahead:** strictly evaluates `date < today_utc`.

---

## 2. Clean 6-Command Telegram Cockpit

| Command | Purpose |
|---|---|
| `/signals` | Live `BUY` / `HOLD` / `WAIT` / `CASH` status across all 8 markets |
| `/plan` *(or `/plan 5000`)* | Exact position size, Hard SL, risk `$`, and daily guard for your `$10,000` (or custom) balance |
| `/positions` | Active open positions, live MTM PnL, and accrued daily swaps |
| `/equity` *(or `/equity 10500`)* | Challenge stage, Max DD, closed trade stats, and **instant balance override** |
| `/rules` | Plain-English strategy rulebook |
| `/menu` | Clean inline button menu |

*(Additional operator endpoints `/status`, `/update`, `/id`, `/who` remain available silently without cluttering the `/` menu.)*

---

## 3. Production Architecture & Documentation

- **Independent Audit Dossier (Start Here for External Review / Claude):** [`docs/CLAUDE_AUDIT_BRIEF.md`](docs/CLAUDE_AUDIT_BRIEF.md)
- **Full System Architecture & Tech Stack Report:** [`docs/SYSTEM_ARCHITECTURE.md`](docs/SYSTEM_ARCHITECTURE.md)
- **Active Strategy Specification:** [`docs/PROP6_STRATEGY_SPEC.md`](docs/PROP6_STRATEGY_SPEC.md)
- **Legacy Research & Validation Archive:** `research/` (read-only evidence reports: `validation_20261219/`, `multi_asset_edge_20261219/`, `crypto_edge_20261220/`, `fx_carry_20261220/`, `v330_rescue_20261220/`)
- **Legacy Backup & Rollback Guide:** `archives/legacy_v330_backup_20261220/RESTORE_GUIDE.md`

---

## 4. Quick Commands

```bash
# Run complete automated test suite (Python + Edge Worker security checks)
.venv_linux/bin/pytest -q && node --check cloudflare_worker.js && node --test tests/test_worker_security.mjs

# Execute live read-only dry-run of the active 8-market engine
python prop6_scanner.py --dry-run

# Force a clean Telegram daily brief (paper mode)
python prop6_scanner.py --daily-brief

# Deploy Cloudflare Edge Worker
npx wrangler deploy
```

---

## 5. Safety & Financial Disclaimers

- **Zero real-money trades by default:** `ENABLE_CTRADER_EXECUTION=false` runs full automated paper trading (`PAPER_AUTO`) with spread/swap accounting and immutable journals.
- **No fabricated performance:** Every backtest figure in `research/` reflects historical simulations with realistic spreads, swaps, next-day `Open` fills, and strict chronological `IS / VAL / OOS` splits. Historical results never guarantee future returns.
- **Verify broker specs before live capital:** Confirm exact symbol names, overnight swap rates, static vs. trailing drawdown terms, weekend holding rules, and `0.01` lot minimums on your target prop firm's demo account.
