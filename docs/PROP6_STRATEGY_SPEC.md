# PROP6 — "The Prop-Firm All-Rounder" (`v4.0.0-prop6`)

> **Status:** SOLE ACTIVE production strategy (`STRATEGY_MODE=prop6` in `.github/workflows/scanner.yml`).  
> **Safety Default:** `ENABLE_CTRADER_EXECUTION=false` (`PAPER_AUTO` — zero live real-money orders).  
> **Legacy Backup:** Complete SHA-256 backup of `v3.3.0` CCRS (`312` files) in `archives/legacy_v330_backup_20261220/` and Git tag `v3.3.0-legacy-backup`.

## 1. 8-Market Universal CFD Prop Universe
| Key | CFD Name | Proxy Feed | Engine | Rule |
|---|---|---|---|---|
| `US500` | `US500` (`SPX500`) | `SPY` | 2-Day Stock Dip Buyer | `RSI(2) < 10 & > SMA200`; exit `>= SMA5` |
| `NAS100` | `NAS100` (`USTEC`) | `QQQ` | 2-Day Stock Dip Buyer | `RSI(2) < 10 & > SMA200`; exit `>= SMA5` |
| `GER40` | `GER40` (`DE40`) | `^GDAXI` | 2-Day Stock Dip Buyer | `RSI(2) < 10 & > SMA200`; exit `>= SMA5` |
| `JPN225` | `JPN225` (`JP225`) | `^N225` | 2-Day Stock Dip Buyer | `RSI(2) < 10 & > SMA200`; exit `>= SMA5` |
| `XAUUSD` | `XAUUSD` (`GOLD`) | `GLD` | Gold Ride-the-Wave | `Close > SMA200` (`0.30x` target) |
| `BTCUSD` | `BTCUSD` | `BTC-USD` | Crypto Ride-the-Wave | `Close > SMA50`, `VOL40` scaled |
| `ETHUSD` | `ETHUSD` | `ETH-USD` | Crypto Ride-the-Wave | `Close > SMA50`, `VOL40` scaled |
| `SOLUSD` | `SOLUSD` | `SOL-USD` | Crypto Ride-the-Wave | `Close > SMA50`, `VOL40` scaled |

*(Crypto budget: `0.25x` standard / `0.30x` med-fast split evenly across non-excluded crypto symbols. Exclude any unavailable broker symbol with `PROP6_EXCLUDE_SYMBOLS=SOLUSD`.)*

## 2. Risk Guards & Defaults
- **Default Account:** `$10,000` (`PROP6_ACCOUNT_EQUITY` / Telegram `/equity <AMT>` override).
- **Hard Protective SL:** `entry - 2.5 × ATR(14)` (`XAUUSD` floored at `SMA200`; Crypto floored at `SMA50`).
- **Max Risk per Trade:** `<= 1.50%` of account equity (auto-caps notional).
- **Daily Soft Cap:** `4.00%` combined open stop-loss risk (auto-scales all sizes proportionally).
- **Challenge Rules:** `1step` (`+10%`, `-5%` daily, `-6%` static total) or `2step` (`+8%/+5%`, `-5%` daily, `-10%` static total).
- **Take-Profit:** None on purpose — trailing moving average exits lock in profits automatically when trends reverse.

## 3. Clean 6-Command Telegram Menu
- `/signals` — Live `BUY` / `HOLD` / `WAIT` / `CASH` status across all 8 markets
- `/plan` *(or `/plan 5000`)* — Exact sizing, Hard SL, risk `$`, and daily guard
- `/positions` — Open positions, live MTM PnL, and accrued swaps
- `/equity` *(or `/equity 10500`)* — Challenge stage, Max DD, closed stats, and instant balance override
- `/rules` — Plain-English strategy rules
- `/menu` — Main button panel
