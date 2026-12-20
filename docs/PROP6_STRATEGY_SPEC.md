# PROP6 — "The Prop-Firm All-Rounder" (`v4.0.0-prop6`)

> **Status:** Active default engine (`STRATEGY_MODE=prop6` in `.github/workflows/scanner.yml`).  
> **Safety Default:** `ENABLE_CTRADER_EXECUTION=false` (`PAPER_AUTO` mode — zero live real-money orders).  
> **Legacy Backup:** Complete SHA-256 verified backup of `v3.3.0` CCRS (`312` files, `4.61 MB`) lives in `archives/legacy_v330_backup_20261220/` with `MANIFEST.json` and `RESTORE_GUIDE.md`.

## 1. Universal CFD Prop Universe
| Key | CFD Name | Proxy Data Feed | Engine Rule |
|---|---|---|---|
| `US500` | `US500` (`SPX500`) | `SPY` | 2-Day Stock Dip Buyer (`RSI(2) < 10 & > SMA200`, exit `>= SMA5`) |
| `NAS100` | `NAS100` (`USTEC`) | `QQQ` | 2-Day Stock Dip Buyer (`RSI(2) < 10 & > SMA200`, exit `>= SMA5`) |
| `GER40` | `GER40` (`DE40`) | `^GDAXI` | 2-Day Stock Dip Buyer (`RSI(2) < 10 & > SMA200`, exit `>= SMA5`) |
| `JPN225` | `JPN225` (`JP225`) | `^N225` | 2-Day Stock Dip Buyer (`RSI(2) < 10 & > SMA200`, exit `>= SMA5`) |
| `XAUUSD` | `XAUUSD` (`GOLD`) | `GLD` | Gold Ride-the-Wave (`Close > SMA200`, `0.30x` target) |
| `BTCUSD` | `BTCUSD` | `BTC-USD` | Bitcoin Ride-the-Wave (`Close > SMA50`, `VOL40` scaled, max `0.25x`/`0.30x`) |

## 2. Hard Risk Guards & Execution
- **Completed D1 bars only** (`date < today_utc` — zero look-ahead).
- **Hard Protective SL:** `entry - 2.5 × ATR(14)` (`XAUUSD` floored at `SMA200`; `BTCUSD` floored at `SMA50`).
- **Per-Position Risk Cap:** Auto-shrinks notional so worst stop-loss `<= 1.50%` of account equity.
- **Daily Soft Cap:** Auto-scales all open sizes proportionally if combined stop risk exceeds `4.00%`.
- **Prop Challenge Guard:** `-5.0%` daily DD, `-6.0%` static total DD (`1step`) or `-10.0%` static total DD (`2step`).
- **Lot Safety:** `compute_safe_broker_lots()` floor-truncates to broker step and refuses to round up past `1.50%` risk.

## 3. Telegram Commands (Cloudflare Edge Worker)
- `/prop6` (or `/signals`): Live `PROP6` signal dashboard across all 6 markets.
- `/plan [2500|5000|10000]`: Exact position sizing, hard SL levels, risk `%`, and `-5%` guard status.
- `/positions`: Open `PROP6` positions, MTM PnL, and accrued swaps.
- `/equity`: Forward equity curve, challenge stage (`STEP_1` / `STEP_2` / `FUNDED`), Max DD, and closed stats.
- `/rules`: Plain-English `PROP6` rulebook.
- Legacy commands (`/active`, `/radar`, `/history`, `/performance`, `/strategy`, `/status`, `/update`) remain available.

## 4. Instant Rollback to Legacy `v3.3.0`
Set GitHub Secret `STRATEGY_MODE=ccrs` (runs untouched `market_scanner.py`). Full byte-for-byte backup manifest is in `archives/legacy_v330_backup_20261220/RESTORE_GUIDE.md`.
