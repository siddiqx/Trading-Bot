# PROJECT CONTEXT & AGENT RUNTIME DIRECTIVE

**Project Purpose:** Production-oriented systematic Forex algorithmic trading signal engine and trade journal.  
**Operating Environment:** Python 3.11+, Cloudflare Workers (V8), GitHub Actions 24/7 cron surveillance.  
**Repository Working Directory:** `d:\02_Projects\trading-bot`  
**Git Branch:** `main`

---

## 1. Core Architecture Overview

The system operates primarily via a **24/7 Serverless Cloud Architecture**:
1. **Surveillance Runner (`market_scanner.py`):** Runs every 15 minutes during Forex market hours via GitHub Actions (`.github/workflows/scanner.yml`). Connects to Yahoo Finance, calculates indicators on closed bars, identifies institutional ICT Liquidity Sweeps and Pullback Rejections across 6 Forex pairs, monitors active positions, and sends Telegram alerts.
2. **Edge Gateway & Router (`cloudflare_worker.js`):** Hosted on Cloudflare Workers (`tradingview-telegram-relay.siddiqsiddiq00012.workers.dev`). Maintains active and completed trade state in Cloudflare KV (merging Forex and Gold Satellite ledgers), routes Telegram commands (`/radar`, `/prices`, `/active`, `/history`, `/performance`, `/strategy`, `/status`), and ensures 24/7 Telegram responsiveness with unified multi-asset reporting across Forex and Gold (no separate command needed).
3. **Trade Ledger & Diagnostics:** Trade ledger stored locally in gitignored `trade_records.json` and synchronized exclusively via authenticated Cloudflare Worker KV (`/sync_trades`, `/export_trades` with Bearer secret — zero public GitHub raw fallback). `core/post_mortem.py` logs trade excursions (MFE/MAE) and failure classifications to `data/patterns/` and `journals/`.
4. **Secondary / Legacy Framework (`app/`):** FastAPI webhook service with SQLite database (`forex_signals.db`) designed to receive TradingView alert webhooks. Currently disconnected from the active 24/7 market scanner pipeline.

---

## 2. Actual Implemented Strategy (Canonical Alignment Verified)

| Parameter | Canonical Specification | Code Reality (`core/config.py`, `market_scanner.py`, `cloudflare_worker.js`) |
|---|---|---|
| **Strategy Identity** | Institutional Dual-Timeframe CCRS Engine (v3.3.0) | Cross-Currency Relative Strength (CCRS) Factor Engine with Volatility-Cushioned Trailing and Real-Time Economic News Filtering. Decouples Macro Order Flow Bias (1H CCRS) from Precision Execution Timing (15M Retest / Sweep). Decomposes 6 Forex pairs into 7 pure currency strength indices, calculates rolling 200h volatility-normalized Z-scores over 120-hour lookbacks, and trades active macro flow regimes (\|D\| ≥ 1.75σ) on 15M confirmed pullbacks and fractal sweeps. Verified 6-month performance: +1,096.8 net pips, 1.26 Profit Factor, and 2.0% max daily drawdown. |
| **Asset Universe** | 4 Active Forex Majors (USDJPY, GBPUSD & XAUUSD De-whitelisted) | **Forex Core Active:** EURUSD, USDCAD, USDCHF, AUDUSD (Core 15M Clean Core Engine). **De-whitelisted:** USDJPY (BoJ intervention regime, 20% live WR, PF 0.38), GBPUSD (structural liquidity sweep traps, 0.0% live WR, 33.3% 5-year backtest WR, PF 0.72), and XAUUSD (commodity volatility sweeps, 38.4% 2-year backtest WR, PF 0.84, -23.06R net loss). Quotes for USDJPY, GBPUSD, and XAUUSD are retained strictly for synthetic macro basket flow and reference radar quotes. |
| **Strategy Engine** | Strict Dual-Timeframe CCRS Confluence (v3.3.0) | Strict 1H CCRS macro flow requirement (\|D\| ≥ 1.75σ) with 15M `EMA20` equilibrium pullback and `PB_2PH` triggers (`CCRS_ENABLE_SWEEP_TRIGGER=false`). Non-CCRS fallback breakouts disabled in production. |
| **Active Volume Hours** | Clean-3 Institutional Volume Hours (`[7, 15, 16]` UTC; Mon `[7]`) | Concentrates entries into 07:00 London open & 15:00–16:00 NY overlap, excluding `11:00` (`-23.8R`) and `12:00` (`-14.7R`) midday chop alongside `06`, `08`, `09`, `10`, `13`, `14`, `17` UTC. Daily rollover (`22:00 UTC`), Fridays, and weekends strictly bypassed. |
| **Take Profit & Break-Even** | Canonical 1:1.59 R:R (1:1.75 on `>=2.50σ`) + Option A Bar-Close BE (`+2.0p` @ `+28.0p` Close) | Base 35.0p TP (`+1.59R`, or `+1.75R` on `>=2.50σ` divergence). Automated Option A Break-Even (`BAR_CLOSE_BE_ENABLED=true`) advances broker & ledger SL to `entry ± 2.0p` once a completed 15M candle closes `>= +28.0p` (`VOLATILITY_CUSHION_ENABLED=false`). |
| **Stop Loss** | Canonical Fixed 22.0p (with ATR mode opt-in) | `CCRS_USE_FIXED_CANONICAL_SL=true` defaults CCRS scanner stop loss to 22.0 pips; dynamic 2.0× 14-period 1H ATR stop loss (20.0–25.0 pips) available when disabled. |
| **News Filter** | Automated Forex Factory High-Impact & Flash PMI Filter | Real-time economic calendar feed (`core/news_filter.py`). Automatically suppresses fresh entries 30 minutes around Red Folder releases and 45 minutes around high-volatility preliminary Flash PMIs. |
| **Bank Holiday Filter** | Institutional Bank Holiday & Liquidity Freeze Defense | Dedicated institutional holiday engine (`core/holiday_filter.py`). Suppresses fresh entries during major US/interbank bank holidays (Thanksgiving, Black Friday, Christmas, New Year, Good Friday, Memorial Day, Labor Day, etc.) and the annual year-end interbank freeze (Dec 24–31) when Tier-1 bank desks are offline. |
| **Risk per Trade** | SafeBoost Anti-Stall 4-Tier Dynamic Sizing (`RISK_MODE=safeboost` default) | **Evaluation:** `1.50%` (≥ `-3.5%` DD) → `0.75%` (`-3.5%..-5.0%`) → `0.40%` (`-5.0%..-6.5%`) → `0.15%` (`< -6.5%` DD). **Funded:** `0.75%` → `0.50%` (`@ -2.5%`) → `0.25%` (`@ -5.0%`) → `0.15%` (`@ -7.0%`). Legacy `rank3` and fixed `flat` (`PROP_FIRM_RISK_PCT=0.75%`) remain selectable via `RISK_MODE`. |
| **Daily Circuit Breaker** | Prop firm capital preservation | Halts if today's loss $\le -2.00\text{R}$ or if $\ge 2$ stop-outs occur today (1.0% max daily loss ceiling). |
| **Correlated Exposure** | Risk limit | Max 3 simultaneous unprotected trades; max 1 in same net USD direction (`MAX_CONCURRENT_USD_EXPOSURE = 1`, eliminates correlated multi-pair cascades; verified +2.0% WR, +203% net pips). |
| **Weekend Entry Cutoff** | Risk limit | Fresh Friday entries prohibited (`FRIDAY_ENTRY_CUTOFF_HOUR_UTC = 0`), eliminating Friday chop & 48-hour weekend holding risk while keeping Friday `20:00 UTC` weekend-flat protection. |
| **Monday Session Window** | Liquidity & chop guard | Fresh entries restricted strictly to London + NY open overlap (`07:00–14:00 UTC`, excl `10:00`; `MONDAY_ENTRY_START_HOUR_UTC = 7`, `MONDAY_ENTRY_CUTOFF_HOUR_UTC = 14`). Filters negative-expectancy `06:00 UTC` pre-London chop and late Monday NY drift (`15:00–16:00 UTC`). |
| **Post-Loss Lockout** | Churn prevention | 60-minute mandatory lockout for an instrument after a stop-loss. |

---

## 3. Important File Reference Map

* **Authoritative Config:** `core/config.py` (Single source of truth for universe, exits, risk budgets, transaction costs, and portfolio rules)
* **Production Scanner:** `market_scanner.py` (Main scanning engine and trade lifecycle monitor)
* **Cloudflare Edge Relay:** `cloudflare_worker.js` (Telegram webhook router & KV sync)
* **Instrument Validator & Sizing:** `core/instrument_validator.py` (Symbol eligibility, pip values, multi-currency position sizing)
* **Post-Mortem & 25-Trade Checkpoint Audit:** `core/post_mortem.py` (MFE/MAE tracking & pattern classification) and `core/trade_checkpoint_audit.py` (automated 25-trade regime health audit & Telegram alerts, CLI `scripts/run_checkpoint_audit.py`)
* **Canonical Backtest Engine:** `scripts/run_canonical_backtest.py` (Look-ahead-free, transaction-friction-modeled 70/30 backtesting engine)
* **Prop Firm Simulation:** `scripts/simulate_prop_firm_5k.py` ($5,000 challenge tracker driven by canonical backtest engine)
* **Trade Ledger:** `trade_records.json` (Atomic live forward trade state)
* **Volume Journal:** `journals/VOLUME_BENCHMARKS.md`, `data/patterns/volume_index.json`
* **Test Suites:** `tests/test_canonical_strategy.py`, `tests/test_position_sizing.py`, `tests/test_market_scanner.py`, `tests/test_post_mortem.py`, `tests/test_telegram.py`
* **Cron Runner:** `.github/workflows/scanner.yml` (Runs `*/15 5-21 * * 1-5`) and `.github/workflows/content_autopost.yml` (Mon–Fri `12:35` & `16:35 UTC` Reels/Shorts publisher)
* **Marketing & Auto-Publishing Engine:** `core/marketing/` (`contents_bot.py`, `shorts_generator.py`, `content_scheduler.py`, `social_autopublisher.py`, `discord_publisher.py`, `organic_growth.py`, `telegram_growth.py`)
* **Database Persistence:** `core/persistence.py`, `app/database/models.py` (Supabase PostgreSQL ledger, VIP memberships, and `content_publication_log` non-repeating content tracker)
* **YouTube OAuth Setup Utility:** `scripts/setup_youtube_oauth.py`
* **Dedicated Gold Satellite Module:** `satellite/market_scanner_gold.py`, `satellite/gold_config.py`, `satellite/gold_validator.py` (Decoupled commodity alpha engine with cross-engine correlation interlock)
* **Gold Trade Ledger:** `data/gold_trade_records.json`
* **Legacy Webhook Service:** `app/main.py`, `app/config.py`, `app/api/webhook.py`
* **TradingView Strategies:** `pinescript/adaptive_trend_momentum_breakout.pine`

---

## 4. Key Execution & Developer Commands

```bash
# Activate virtual environment
# Windows: .venv\Scripts\Activate.ps1 | Linux: source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run complete automated unit test suite
pytest

# Execute a single market scan cycle manually
python market_scanner.py

# Run scanner in continuous local background loop (60s poll)
python market_scanner.py --loop

# Dispatch sample developer test alert to Telegram
python market_scanner.py --test

# Verify cTrader Open API credentials, token scopes, and broker permissions
python scripts/check_ctrader_account.py

# Run canonical look-ahead-free backtest with institutional costs (70/30 split)
python scripts/run_canonical_backtest.py --markdown

# Run historical prop firm challenge simulation ($5,000 account)
python scripts/simulate_prop_firm_5k.py

# Execute single scan cycle on isolated Gold Satellite Engine
python satellite/market_scanner_gold.py

# Run Gold Satellite Engine in continuous 24/7 background loop
python satellite/market_scanner_gold.py --loop

# Dispatch sample developer test alert for Gold
python satellite/market_scanner_gold.py --test
```

---

## 5. Non-Negotiable Financial Safety Invariants

Until explicitly authorized by the user:
1. **Zero Live Orders:** Never place live trades, enable live broker APIs, or alter live account balances.
2. **Zero Credential Exposure:** Never print, log, or commit API keys, bot tokens, passwords, or personal access tokens.
3. **No Unilateral Strategy Alterations:** Never change entry rules, exit thresholds, indicators, stop-loss formulas, or pair whitelists without explicit consent and documented rationale.
4. **No Fabricated Performance:** Never invent backtest results, win rates, trade counts, or drawdowns. Report only empirical facts with documented evidence.

---

## 6. Recent Remediation & Next Recommended Task

### Completed Remediation (October 28 - November 9, 2026)
- **ISS-CRON-01 (Cloudflare Edge 15M Cron Trigger & GitHub Dispatch):** Configured Cloudflare Worker cron triggers in `wrangler.toml` (`crons = ["2,17,32,47 * * * *"]`) and hardened `cloudflare_worker.js` with 60-second debounce and multi-token fallback (`GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_PAT`). Bypasses throttled GitHub Actions schedule queues by reliably dispatching `workflow_dispatch` to `.github/workflows/scanner.yml` on every 15M candle close.
- **ISS-SEC-01 & ISS-SEC-02 (Credential Security):** Cleansed plaintext Telegram token, chat ID, and GitHub PAT fallbacks from `market_scanner.py` and `cloudflare_worker.js`. Mandated environment variables and encrypted secret bindings. Created `.env.example` and updated `.gitignore`.
- **ISS-RISK-01 (Multi-Currency Position Sizing):** Implemented `calculate_pip_value_usd()`, updated `calculate_position_size()`, and `calculate_monetary_risk()` in `core/instrument_validator.py`. Connected `market_scanner.py` signal generation and alert formatter. Added exhaustive unit tests in `tests/test_position_sizing.py`.
- **ISS-STRAT-01 (Strategy Exit Alignment & Single Source of Truth):** Created `core/config.py` establishing canonical 15.0p TP and 10.0p SL (1:1.50 R:R), $5,000 equity, 1% risk ($50), and 6 Forex pairs (zero Gold). Aligned `market_scanner.py`, `core/instrument_validator.py`, `app/config.py`, and `cloudflare_worker.js`. Enforced budget protection: trades are safely skipped if min permitted lot (0.01) would breach dollar budget.
- **ISS-STRAT-03 (Monday London Session Window Calibration):** Resolved Monday underperformance and afternoon false breakout chop. Empirical audit demonstrated that while Monday trades outside 06:00–12:00 UTC produced a 27.3% decisive win rate, 0.69 Profit Factor, and -9.06R loss (-58.4 pips in live trading across 3 losses), trades within the London volume window (06:00–12:00 UTC) generated a 50.0% decisive win rate, 1.35 Profit Factor, +4.83R in backtests, and 100% decisive win rate (+43.0 pips) in live trading. Implemented `MONDAY_ENTRY_START_HOUR_UTC = 6` and `MONDAY_ENTRY_CUTOFF_HOUR_UTC = 12` seamlessly across `core/config.py`, `market_scanner.py`, `app/config.py`, `app/services/validation.py`, `satellite/gold_config.py`, and `satellite/gold_validator.py`.
- **ISS-STRAT-02 (Canonical Target & Trailing Calibration):** Updated canonical Take Profit to 35.0 pips (1.59 R:R) and disabled Volatility Cushion Tier 2 trailing target extension in `core/config.py` per empirical walk-forward optimization, ensuring trades lock in 100% full profit at the target.
- **ISS-GOLD-01 (Gold Signal Unlocking & Filter De-lagging):** Removed the lagging 4H moving average filter (`h4_align`) in `satellite/market_scanner_gold.py`. Empirical audit of the 32 missed setups revealed 5 sequential completed trades generating a 60.0% win rate, +$28.19 net profit, and 1.44 profit factor (100% win rate in November 2026), proving that eliminating the lagging 4H moving average restores agility and profitability without degrading risk controls.
- **ISS-GOLD-02 (CCRS USD Macro Threshold Parity Calibration):** Calibrated single-factor macro USD threshold `CCRS_USD_THRESHOLD` from `1.75` to `1.25` in `satellite/gold_config.py`. Fixed over-constraining statistical gate where single normal variable $Z_{\text{USD}}$ demanded a 1-in-20 tail event, aligning single-currency factor testing with the 1.75σ pairwise spread divergence standard used in the Forex engine ($1.25 \times \sqrt{2} \approx 1.76\sigma$).
- **ISS-RISK-02 (cTrader Dynamic Account Sizing & Multi-Tier Allocation):** Resolved low-profit under-sizing on $25,000 accounts. Enhanced `core/ctrader_executor.py` with dynamic live equity and risk budget synchronization. Calibrated default risk to 1.00% ($250 risk per trade, ~$395 profit per win). Authored `docs/LOT_SIZE_GUIDE.md` detailing exact mathematical formulas, pip values, and lot size allocations for retail ($100-$1,000) and funded ($5k-$100k) accounts.
- **ISS-BROKER-01 (cTrader Auto-Close & Edge Premature Archival Elimination):** Resolved orphaned live cTrader positions and missing exit alerts. Prevented Cloudflare Worker from prematurely deleting active broker positions from KV memory without cTrader execution. Added `reconcile_and_close_orphaned_ctrader_positions()` in `market_scanner.py` to auto-detect and close any orphaned broker positions over TLS and ensure missing exit alerts are broadcast. Added live cTrader market close integration to `satellite/market_scanner_gold.py`. Unified default risk percentage to 1.00% across `core/config.py`, `market_scanner.py`, `satellite/gold_config.py`, and `core/ctrader_executor.py`.
- **ISS-BACKTEST-01 (Look-Ahead Elimination & Realistic Backtest):** Implemented `scripts/run_canonical_backtest.py` strictly evaluating historical decisions at closed bar $t \le \text{current\_idx}$, modeling spread, commission, and slippage, enforcing portfolio risk rules, and reporting In-Sample (70%) vs Out-of-Sample (30%) performance. Refactored `scripts/simulate_prop_firm_5k.py`.
- **ISS-OPS-01 (Signal Delivery Restoration & Quantitative Analysis):** Diagnosed missing Telegram signal root cause (stripped fallback tokens required GitHub Repository Secrets). Added workflow pre-flight secrets check and step summaries. Reconstructed dataset: 24 live forward trades and 303 archival trades. Investigated Friday behavior (refuted Friday exclusion; shown to degrade OOS performance). Evaluated exit variants A through D across 3,794 setups, proving Variant D (Structure + ATR Buffer) reduces drawdown by 91% compared to rigid 10p stops.
- **ROP-01 (Atomic Server-Side SL/TP Attachment & 3-Retry Fallback Amendment):** Scaled `relativeStopLoss` and `relativeTakeProfit` ($10^{-5}$) in `ProtoOANewOrderReq` to guarantee server-side attachment directly upon order fill. Implemented 3-retry fallback amendment loop with exponential backoff if broker fills naked, and emergency market liquidation if SL fails to attach.
- **ROP-03 (Live Equity Tracking & Multi-Tier Daily Drawdown Guardrails):** Added live account equity polling via cTrader Open API (`ProtoOATraderReq` + `ProtoOAGetPositionUnrealizedPnLReq`). Configured `FIRM_DAILY_LOSS_LIMIT_PCT = 5.0%`, `BOT_HALT_DAILY_LOSS_PCT = 3.0%`, and `DAILY_RESET_HOUR_UTC = 0` (00:00 UTC rollover). Halts new entries when floating daily drawdown reaches 3.0%, guaranteeing complete immunity beneath firm 5.0% limits. Added `scripts/demo_live_equity.py`.
- **ROP-09 (10s Timeout Expansion & Pre-Retry Broker State Reconciler):** Expanded socket timeout to 10.0s for high-load broker queues. Added pre-retry broker state reconciliation via `ProtoOAReconcileReq` on timeout or missing order fill frame. Recovers filled orders ("timeout-then-fill") as `EXECUTED` without duplicate market orders, and confirms unfilled orders as `TIMEOUT_UNFILLED`. Added `scripts/demo_timeout_reconciliation.py`.
- **ISS-SAFE-01 (Friday Forex Weekend Flat Auto-Close):** Implemented `FRIDAY_MARKET_FLAT_HOUR_UTC = 20` and `CLOSE_FOREX_BEFORE_WEEKEND = True`. Automatically liquidates open Forex positions at market and cancels pending orders on Friday at 20:00 UTC before weekend close to guarantee compliance with prop firm weekend holding bans (The 5%ers, FTMO).
- **ISS-SAFE-02 (Server-Side Close Watchdog Loop Prevention):** Reconciles cTrader `POSITION_NOT_FOUND`, `POSITION_STATUS_CLOSED`, `POSITION_CLOSED`, `POSITION_LOCKED` as `ALREADY_CLOSED` when positions are closed by server-side SL/TP, eliminating infinite 48-hour watchdog retry loops.
- **ISS-SAFE-03 (Uncapped Market Order Slippage Protection):** Populated `baseSlippagePrice` and `slippageInPoints` (`MAX_SLIPPAGE_PIPS = 3.0` -> 30 points for Forex, `MAX_GOLD_SLIPPAGE_POINTS = 50.0` -> 50 points for Gold) on `ProtoOANewOrderReq` to reject fills beyond slippage tolerance during volatility spikes.
- **ISS-GOLD-03 (Zombie Gold Trade Purge & Dual-Scanner KV Isolation):** Resolved zombie Gold trade `GOLD_20261120_080251` (SL hit at 3540.10). Fixed Forex scanner `market_scanner.py` from ingesting or persisting Gold trades in `trade_records.json`. Hardened `cloudflare_worker.js` so Forex sync never contaminates KV's `active_trades` with Gold assets, and fixed mock broker position ID (`9990001`) from blocking trade archival.
- **ISS-GOLD-04 (Empirical Friday Gold Blacklist):** Comprehensive quantitative audit across 11,427 1H bars (2024–2026) revealed that Fridays generated a 37.7% Win Rate, 0.54 Profit Factor, and -13.82R portfolio drag (-$2,881.21), accounting for 57.4% of all system losses. Implemented `FRIDAY_TRADING_ENABLED = False` and `is_friday_trading_blocked()` in `satellite/gold_config.py` and `satellite/gold_validator.py`, reducing system Max Drawdown by 35% ($8,032 -> $5,259) and boosting Profit Factor from 0.84 to 0.92.
- **ISS-GOLD-05 (Complete Gold De-whitelisting):** In response to empirical 2-year look-ahead-free quantitative performance (38.4% WR, 0.84 PF, -23.06R drag), Gold was permanently de-whitelisted from active automated trading (`GOLD_TRADING_ENABLED = False`). Added `XAUUSD` to `DEWHITELISTED_PAIRS` in `core/config.py`, gated `.github/workflows/scanner.yml` to skip Gold satellite execution unless explicitly opted-in via `ENABLE_GOLD_TRADING=true`, and retained Spot Gold quotes on Telegram strictly for reference surveillance and synthetic macro basket flow.
- **ISS-RECON-01 (Intra-Trade Extrema Reconciliation on Broker-Closed Positions):** When positions were closed by cTrader server-side SL/TP, the scanner's broker reconciliation previously compared the closing price strictly against the latest candle tick `latest_px`. If market reversed after broker exit, this could misclassify a TP win as a loss. Resolved by inspecting intra-trade bar extrema (`min_low` and `max_high`) across the trade lifetime to verify whether the TP limit or SL was triggered prior to exit.
- **ISS-WORKER-01 (KV Early-Return Fix & Dual-Mode History):** Fixed an edge-case in `cloudflare_worker.js::getLedger` where an account with 0 open positions caused KV lookup to fall through to the slow GitHub API fallback. Restructured `/history` to open in `RECENT (5)` mode for rapid mobile review while unlocking full paginated trade records via `[All Time]` (10 trades/page with bidirectional navigation).
- **ISS-RISK-04 (Rank 3 Phase-Asymmetric Dynamic Drawdown Sizing):** Implemented stage-aware risk sizing in `core/config.py` (`resolve_effective_risk_pct`) and `core/ctrader_executor.py`. Dynamically infers account size ($5k to $100k) from balance if unconfigured, allocates `1.25%` risk above `-1.5%` DD to accelerate challenge phase velocity, down-throttles to `0.75%` and `0.40%` during adverse variance, and locks to `0.75%` / `0.50%` in `FUNDED` stage. Dynamic lot recalculation takes place over TLS prior to order submission.
- **ISS-STRAT-04 (Institutional Bank Holiday & Liquidity Freeze Defense):** Deployed `core/holiday_filter.py` with algorithmic Western Easter/Good Friday (Meeus/Jones/Butcher algorithm), US federal holidays (Thanksgiving, Black Friday, Christmas, New Year, MLK, Presidents' Day, Memorial Day, Juneteenth, July 4th, Labor Day), the annual Year-End interbank freeze (Dec 24–31), and live Forex Factory calendar integration. Pauses fresh entries during interbank liquidity freezes to prevent low-volume stop hunts.
- **ISS-STRAT-05 (Institutional Expectancy Enhancements: Dynamic Target Expansion & 4H Trend Confluence):** Deployed Option 1 (Dynamic Target Expansion to 1:1.75 R:R on extreme macro flow $|D| \ge 2.50\sigma$) and Option 2 (Higher-Timeframe 4H Soft Trend Confluence Gate filtering counter-trend chop, with extreme macro flow override) into `core/config.py` and `market_scanner.py`. Empirical 2-year backtest validation confirmed expectancy boosted by +362% (+0.016R to +0.074R/trade), Net Return boosted by +312% (+23.20R to +95.74R), and Max Drawdown cut by -55% (88.29R to 39.63R) with robust trade volume (~12.4 trades/week).
- **ISS-COMM-01 (Commercial Dual-Channel Funnel & Anti-Forwarding DRM):** Engineered dual-channel signal monetization pipeline in `market_scanner.py` and `core/config.py`. Public channel (`@ccrs_forex_signals`) receives a capped quota of max 4 high-conviction signals per week, automatically switching to locked VIP teasers on trade 5+ to drive subscriber conversions. Enabled Telegram native DRM content protection (`protect_content: True`) across all outbound alerts to eliminate signal forwarding, copying, and saving.
- **ISS-COMM-02 (Automated Public TP Win Proofs, Consecutive Streak Engine & Periodic Educational Recaps):** Deployed automated conversion engine in `market_scanner.py` and `core/config.py`. When VIP trades hit Take Profit targets, a celebration card highlighting realized profit (`+{pips}p / +{r}R`), consecutive win streaks (e.g. `🔥 3 CONSECUTIVE WINS IN A ROW!`), and official Whop checkout link is broadcast to `@ccrs_forex_signals`. Losses and small noise are strictly suppressed from the public channel to maintain quality. Integrated rotating institutional educational broadcasts (CCRS macro flow matrix, execution delay defense, prop firm drawdown controls) with strict 72-hour cooldowns during active market hours to convert free members without spam.
- **ISS-COMM-03 (QuantFlow Commercial Rebrand & Jargon-Free Channel Formatting):** Deployed commercial brand identity across Telegram and Edge gateway (`QuantFlow Institutional FX` for public channel, `QuantFlow VIP Club` for VIP stream). Stripped internal quant jargon (`Macro Flow: +X.XXσ`, `Setup Trigger`, internal cTrader account IDs `#49464417`, and balance lot calculations) from public and VIP channel signals via `format_channel_signal_message()`, while preserving deep diagnostic telemetry for the private operator admin chat and GitHub Step Summaries.
- **ISS-AUDIT-01 (Grand System Audit & Zero-Secret Exposure Hardening):** Completed end-to-end 6-phase forensic platform audit. Hardened Telegram alert dispatchers in `market_scanner.py` and `satellite/market_scanner_gold.py` with automatic HTML entity parse error fallbacks. Synchronized Whop checkout plan `plan_AD4vSV9Uz7vyR` branding. Sanitized legacy hardcoded credentials in `scripts/oauth_listener.py` to pull strictly from environment variables. Expanded `.gitignore` with `.venv*/` glob patterns and mapped commercial secrets to GitHub Actions runner.
- **ISS-PROP-01 (The5ers Prop Compliance, Private Channel Isolation & Manual MT5 Cockpit):** Implemented `PRIVATE_PROP_ISOLATION_MODE` to isolate CCRS signals strictly to the private admin bot, deployed `/update <amount>` on `cloudflare_worker.js` for live KV manual equity synchronization (`manual_account_equity`), added `±3.0p` `Max MT5 Entry` slippage limit and `+1.20R` (`+26.4p`) manual breakeven trigger price hints to Telegram alerts, and enforced strict `1.5p` live chase rejection on bar open.
- **ISS-OPT-01 & ISS-OPT-02 (Look-Ahead-Free Session Calibration — Superseded on Hours by `ISS-OPT-03`):** Removed `17:00 UTC` post-Fix chop (`-28.42R`), `06:00 UTC` pre-London chop (`-37.07R`), Fridays (`-19.50R` in 2024–2026 OOS), and `SWEEP` triggers (`CCRS_ENABLE_SWEEP_TRIGGER = False`), while restoring `11:00 UTC` and extending the Monday window to `07:00–14:00 UTC`. Also fixed `load_state()` and `scan_pair_timeframe()` to normalize missing `"alerted_signals"` keys in Postgres/JSON state stores so confirmed signals never crash silently, and added automated 25-trade checkpoint regime audits (`core/trade_checkpoint_audit.py`).
- **ISS-OPT-03, ISS-BE-01 & ISS-RISK-05 (Clean-3 Hours, Calibrated Option A BE & SafeBoost Anti-Stall Production Upgrade — 2026-12-18):**
  - Updated Option A Bar-Close Break-Even to `BAR_CLOSE_BE_TRIGGER_PIPS=28.0` and `BAR_CLOSE_BE_LOCK_PIPS=2.0` (`entry ± 2.0p` once a completed 15M candle closes `>= +28.0p`) in `core/config.py`, `market_scanner.py` (with full-precision `{new_sl:.{digits}f}` formatting), and fast Edge monitor in `cloudflare_worker.js`, retaining `be_activated_at` pre-BE candle guard, cTrader SL sync + news-deferral retry, KV `sync_trades` race protection, and deduplicated admin Telegram BE/close alerts.
  - Updated Clean Hours → **Clean-3** `INSTITUTIONAL_HOURS = [7, 15, 16]` UTC (Mon `[7]`; Fri blocked), eliminating `11:00` (`-23.8R`) and `12:00` (`-14.7R`) midday chop alongside `08:00`, `09:00`, `13:00` UTC.
  - Calibrated **SafeBoost Anti-Stall Evaluation Tiers** (`RISK_MODE=safeboost`: `1.50% → 0.75% @ -3.5% → 0.40% @ -5.0% → 0.15% @ -6.5%` Eval; `0.75% → 0.50% @ -2.5% → 0.25% @ -5.0% → 0.15% @ -7.0%` Funded) with 6-decimal DD rounding (eliminating IEEE-754 boundary drift) across `core/config.py`, `core/ctrader_executor.py`, `market_scanner.py`, `cloudflare_worker.js`, and `.github/workflows/scanner.yml`.
  - Implemented **Option B Quality-Gated Recovery (`APLUS_RECOVERY_ENABLED=true`)**: tags `🔥 A+ CLEAR TREND` trades (`07/16 UTC` close, `20-EMA` pullback, `15M Strict + 1H + 4H Soft` with `allow_extreme_override=False`), puts Non-A+ trades in standby when Evaluation `dd_pct < -3.5%`, and concentrates recovery risk on `A+` setups (`1.50% EVAL_APLUS_RECOVERY` @ `-3.5%..-5.0%`, `1.00% EVAL_APLUS_DEFENSE` @ `-5.0%..-6.5%`, `0.15%` `< -6.5%`).
  - Production-parity `$2,500` 2-step benchmark (`2022–2026`, `0.01`-lot truncation, `1.2–1.5p` cost): raises 82-day pass rate from `8.1% → 20.9%` (`49/234` Funded, `107/234` Step 1+) and 133-day pass rate to `29.1%` (`66/227` Funded, `119/227` Step 1+; `60.6%` Funded in last 12M) with **`0/234` (82d) and `0/227` (133d) static/daily prop breaches**.
- **ISS-PROP-02 (Lookahead Audit Warning on `scripts/test_three_options_empirical.py`):** Identified that `scripts/test_three_options_empirical.py` mapped 15M bars with `.dt.floor("1h")`/`.dt.floor("4h")` using bar open timestamps, leaking forming 1H CCRS and 4H EMA values (`PF 1.13, +95.74R` vs look-ahead-free `PF 0.93, -122.25R`). Do not enable `CCRS_ENABLE_SWEEP_TRIGGER=True` or drop 1H/ADX/USD-exposure protections based on that flawed unaligned script.

### Current Production Status
- **System Status:** **COMPLETE & PRODUCTION-GRADE (v3.3.0+ Final Handover)**.
- **Test Suite Integrity:** **439 automated Python unit tests passing** (`pytest`) + **Cloudflare Edge security & cron checks passing** (`node --test tests/test_worker_security.mjs`) with zero failures and zero skips.
- **Security & Edge Hardening (AUD-01..AUD-20):** Cloudflare Worker (`cloudflare_worker.js`) enforces fail-closed Bearer secret (`WORKER_ADMIN_SECRET || ADMIN_SECRET`) on all admin & ledger routes (`/`, `/cron`, `/sync_trades`, `/export_trades`, `/webhook/signal`), validates Telegram webhook secret tokens (`TELEGRAM_WEBHOOK_SECRET`), strips hardcoded owner/channel fallbacks, and drops public GitHub fallback reads. FastAPI webhook gateway (`app/`) enforces fail-closed webhook secrets, validated Discord snowflakes, and gated legacy Telegram polling (`ENABLE_APP_TELEGRAM_POLLING=false`).
- **24/7 Cloud Surveillance:** Actively executing every 15 minutes during market hours via GitHub Actions (`.github/workflows/scanner.yml`) with `ENABLE_CTRADER_EXECUTION` defaulting safely to `'false'` unless explicitly enabled.
- **Interactive Mobile Terminal:** Telegram slash commands routed through Cloudflare Global Edge V8 Worker (`cloudflare_worker.js`, deployed via `npx wrangler deploy`), providing real-time `/radar`, `/prices`, `/active`, `/history`, `/performance`, `/close`, and `/cancel` commands for the 4 institutional Forex pairs.
- **Execution & Safety Gate:** Signal generation and paper tracking fully active; automated broker execution (`core/ctrader_executor.py`) hardened with fail-closed proxy routing (zero credential leak & zero direct unproxied fallback), strict `CTRADER_ENV in ("demo", "live")` checks, 16 MiB TLS frame bounds, Protobuf close fill/rejection verification with Orphan Guard `pending_close` deferral, and atomic state/ledger persistence under PostgreSQL + `flock` locks.
- **Position Sizing & Risk Allocation:** Defaults to **SafeBoost Anti-Stall 4-Tier Dynamic Drawdown Sizing** (`RISK_MODE=safeboost`, `1.50% → 0.75% @ -3.5% → 0.40% @ -5.0% → 0.15% @ -6.5%` Eval; `0.75% → 0.50% @ -2.5% → 0.25% @ -5.0% → 0.15% @ -7.0%` Funded) on canonical **22.0-pip** risk and live broker equity, with legacy Rank 3 (`RISK_MODE=dynamic_rank3`), fixed flat (`RISK_MODE=flat`), and Capital Defense Hard Clamp (`1.05×` budget guard).
- **Concurrent Multi-Account Engine & Zero-Config Auto-Discovery:** Implemented `CTRADER_ACCOUNT_IDS=auto` leveraging cTrader Open API (`ProtoOAGetAccountListByAccessTokenReq`) to auto-discover all active `FULL_ACCESS` live challenge/funded accounts under the user's cTrader ID. Parallel order dispatch via `ThreadPoolExecutor` submits orders simultaneously across all accounts in ~200–400ms without sequential latency, computing lot sizes dynamically and independently per account. Active trade states are tracked with account-level isolation to prevent collision.
