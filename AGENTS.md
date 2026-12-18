# ANTIGRAVITY WORKSPACE RULES & PROJECT RUNTIME INSTRUCTIONS

> Note: This file mirrors [GEMINI.md](GEMINI.md) to guarantee full discovery across all Antigravity agent configurations.

# ANTIGRAVITY WORKSPACE RULES & PROJECT RUNTIME INSTRUCTIONS

> **Scope:** This rulebook governs all Antigravity AI coding assistant sessions operating within `trading-bot`. It communicates the persistent memory hierarchy, engineering guidelines, financial safety invariants, and development workflows.

---

## 1. Project Identity & High-Level Architecture

This repository contains an institutional-grade, systematic algorithmic trading bot, trade journal, and execution gateway for Forex and Commodity markets.

* **Primary 24/7 Engine:** Dual cloud scanners executed every 15 minutes during market hours via GitHub Actions (`.github/workflows/scanner.yml`):
  1. *Forex Scanner (`market_scanner.py`):* 15M precision execution anchored to 1H 7-currency CCRS macro flow.
  2. *Gold Satellite (`satellite/market_scanner_gold.py`):* 1H commodity execution anchored to CCRS USD factor.
* **Edge Gateway & Telegram Cockpit:** Cloudflare Global Edge V8 Worker (`cloudflare_worker.js`) synchronizing active/completed trade ledgers in KV and serving Telegram slash commands (`/radar`, `/prices`, `/history`, `/performance`, `/strategy`, `/status`, `/active`).
* **Active Universe:** 4 Active Institutional Forex Pairs (`EURUSD`, `USDCAD`, `USDCHF`, `AUDUSD`).
  - *Note:* `USDJPY` (BoJ intervention chop; 20% live WR, PF 0.38), `GBPUSD` (structural liquidity sweep traps; 0% live WR, 33.3% 5-year backtest WR, PF 0.72), and `XAUUSD` (commodity volatility sweeps; 38.4% 2-year backtest WR, PF 0.84, -23.06R net loss) are de-whitelisted from active trading to protect portfolio expectancy. Their quotes are retained strictly for 7-currency synthetic basket calculations and reference radar quotes.
* **Strategy Engine:** Institutional Dual-Timeframe CCRS Engine (v3.3.0). Evaluates 1H rolling 200-hour volatility-normalized Z-scores over 120-hour lookbacks ($|D| \ge 1.75\sigma$ for Forex pairwise spread, $|Z_{\text{USD}}| \ge 1.25\sigma$ for Gold single factor). Clean-3 Hours `[7, 15, 16]` UTC (Mon `[7]`; Fri blocked). Precision entries triggered on confirmed 20-EMA pullback retests and `PB_2PH` rejections (`CCRS_ENABLE_SWEEP_TRIGGER=false`).
* **Exits & Risk:** Canonical 22.0-pip SL (`CCRS_USE_FIXED_CANONICAL_SL=true`), $1:1.59$ base / $1:1.75$ expanded TP (`|D| \ge 2.50\sigma`), **Option A Bar-Close Break-Even** (`+2.0p` SL lock once a completed 15M candle closes $\ge +28.0\text{p}$; `VOLATILITY_CUSHION_ENABLED=false`), **SafeBoost 4-Tier Dynamic Sizing** (`RISK_MODE=safeboost`: `1.50% → 0.75% @ -3.5% → 0.40% @ -5.0% → 0.15% @ -6.5%` Eval; `0.75% → 0.50% → 0.25% → 0.15%` Funded), and **Option B Quality-Gated Recovery** (`APLUS_RECOVERY_ENABLED=true`: below `-3.5%` Eval DD, Non-A+ trades stand by while `🔥 A+ CLEAR TREND` setups — `07/16 UTC`, `20-EMA` pullback, `15M Strict + 1H + 4H Soft (no |D| override)` — execute at `1.50% → 1.00% @ -5.0% → 0.15% @ -6.5%`).
* **Automated Broker Execution:** cTrader Open API Protobuf TLS client (`core/ctrader_executor.py`) with dynamic multi-tier position sizing, automatic SL/TP trailing synchronization, and orphaned position reconciliation.
* **Secondary / Legacy Framework:** FastAPI webhook service (`app/`) with SQLite database (`forex_signals.db`) for TradingView alert ingestion (isolated from active cloud runner).

---

## 2. Memory Hierarchy (Source of Truth)

To prevent context bloat and contradictory instructions across sessions, maintain information in this strict order:

1. **Level 1 — Global User Rules (`~/.gemini/config/`):** General engineering skepticism, correctness over speed, financial safety, verified facts over assumptions.
2. **Level 2 — Repository Instructions (This File — `GEMINI.md` / `AGENTS.md`):** Project identity, non-negotiable financial invariants, development workflow, strategy change controls.
3. **Level 3 — Project Context (`docs/PROJECT_CONTEXT.md`):** Durable architecture map, verified configuration, critical file paths, execution commands, and current development status.
4. **Level 4 — Deep Reference Documentation (`docs/`):**
   - System Audit: [`docs/PROJECT_AUDIT.md`](docs/PROJECT_AUDIT.md)
   - Strategy Rulebook: [`docs/TRADING_STRATEGY_SPEC.md`](docs/TRADING_STRATEGY_SPEC.md)
   - Backtesting Framework: [`docs/BACKTESTING_METHODOLOGY.md`](docs/BACKTESTING_METHODOLOGY.md)
   - Defect & Security Log: [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md)
   - Development Roadmap: [`docs/DEVELOPMENT_ROADMAP.md`](docs/DEVELOPMENT_ROADMAP.md)
   - Position Sizing Guide: [`docs/LOT_SIZE_GUIDE.md`](docs/LOT_SIZE_GUIDE.md)
   - Prop Firm Anti-Ban Guide: [`docs/PROP_FIRM_ANTI_BAN_GUIDE.md`](docs/PROP_FIRM_ANTI_BAN_GUIDE.md)

---

## 3. Non-Negotiable Financial Safety Invariants

Until explicitly authorized in writing by the user:
* **Zero Live Financial Transactions:** Never place live real-money trades, enable live broker order submission, or manipulate real trading balances. Real-money broker routing remains protected behind `ENABLE_CTRADER_EXECUTION=false` by default.
* **Offline Research & Paper Execution:** Rely strictly on historical data, local mocks, live forward paper trading, and dry-run execution.
* **Zero Secret Exposure:** Never commit, print, echo, or log API keys, broker passwords, Telegram bot tokens, or GitHub personal access tokens.
* **No Unilateral Strategy Alterations:** Never modify entry conditions, exit thresholds, stop-loss formulas, indicators, pair schedules, or risk percentages without documented justification, regression testing, and explicit user consent.

---

## 4. Quantitative & Engineering Principles

* **Inspect Before Modifying:** Always inspect affected modules, trace dependencies, check existing test coverage, and inspect the Git working tree before proposing changes.
* **Preserve Working Architecture:** Treat the existing repository as authoritative. Never initiate unnecessary framework migrations, complete rewrites, or replacement bots.
* **No Fabricated Performance:** Never invent win rates, backtest results, drawdowns, profit factors, or execution logs. If empirical data is unavailable, state the limitation explicitly.
* **Look-Ahead Prevention:** Ensure indicators and decision logic strictly use completed candle bars (`close_time <= now`). Never peek forward into future bars.
* **Pessimistic Intra-Candle Assumption:** When a candle touches both Stop Loss and Take Profit thresholds, Stop Loss must take absolute precedence.

---

## 5. Development Workflow for Future Sessions

For every coding task:
1. **Context Initialization:** Read [`docs/PROJECT_CONTEXT.md`](docs/PROJECT_CONTEXT.md) and examine the affected source files.
2. **Minimum Safe Change:** Formulate the smallest, cleanest, self-contained change that resolves the issue without introducing regressions.
3. **Pre-Change Alignment:** Explain the proposed modification, its architectural consequences, affected files, and validation plan.
4. **Validation:** Execute relevant automated unit tests (`pytest` + `node --test tests/test_worker_security.mjs`). All 439 Python tests and Edge checks must pass with zero regressions.
5. **Documentation Synchronization:** If code changes alter the strategy, configuration, architecture, or issue status, immediately update the corresponding document in `docs/`.

---

## 6. Key Commands Quick Reference

```bash
# Run complete test suite (439 unit tests + Edge Worker checks)
pytest && node --test tests/test_worker_security.mjs

# Verify cTrader Open API credentials, token scopes, and broker access permissions
python scripts/check_ctrader_account.py

# Execute manual Forex market scan cycle
python market_scanner.py

# Execute manual Gold Satellite scan cycle
python satellite/market_scanner_gold.py

# Run scanners in local 24/7 background loops
python market_scanner.py --loop
python satellite/market_scanner_gold.py --loop

# Send sample developer test alerts to Telegram
python market_scanner.py --test
python satellite/market_scanner_gold.py --test

# Run canonical look-ahead-free backtest (70/30 split)
python scripts/run_canonical_backtest.py --markdown

# Run out-of-sample forward validation tracker
python scripts/forward_test_tracker.py --markdown

# Run $5,000 prop firm challenge simulation
python scripts/simulate_prop_firm_5k.py
```
