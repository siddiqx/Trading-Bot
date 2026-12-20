"""Authoritative Centralized Strategy Configuration.

Single Source of Truth across:
- Standalone Live Market Scanner (market_scanner.py)
- Instrument Validator & Position Sizer (core/instrument_validator.py)
- Historical Backtester & Simulation Engines (scripts/run_canonical_backtest.py)
- Secondary Webhook Framework (app/config.py)
- Telegram Signal Alerting and Edge Relay (cloudflare_worker.js)

Enforces:
1. Canonical Institutional Forex Universe (4 active pairs: EURUSD, USDCAD, USDCHF, AUDUSD; zero Gold/crypto).
2. Institutional Cross-Currency Relative Strength (CCRS) Factor Engine (v3.3.0+).
3. 15M Precision Execution anchored to 1H CCRS Macro Flow during Clean-3 Hours ([7, 15, 16] UTC; Mon [7]; Fri blocked).
4. Canonical 22.0-pip SL, 1:1.59 base / 1:1.75 expanded TP (|D| >= 2.50σ), and Option A Bar-Close BE (+2.0p @ +28.0p close).
5. Risk Budget: SafeBoost 4-tier dynamic sizing + Option B Quality-Gated Recovery (A+ CLEAR TREND).
6. Conservative Lot Sizing: Quote-to-USD conversion, lot flooring, zero-budget breaching.
7. Realistic Institutional Transaction Costs (Spread + Commission + Slippage).
"""

import json
import os
from typing import Any, Dict, List, Optional, Tuple


def env_float(key: str, default: float) -> float:
    """Parse float env var, falling back cleanly when unset or blank (e.g. unset CI secrets)."""
    raw = (os.environ.get(key) or "").strip()
    if not raw:
        return float(default)
    try:
        return float(raw)
    except ValueError:
        return float(default)


def env_int(key: str, default: int) -> int:
    """Parse int env var, falling back cleanly when unset or blank (e.g. unset CI secrets)."""
    raw = (os.environ.get(key) or "").strip()
    if not raw:
        return int(default)
    try:
        return int(raw)
    except ValueError:
        return int(default)

# ==============================================================================
# 1. CANONICAL ASSET UNIVERSE (FOREX ONLY - ZERO GOLD / DERIVATIVES)
# ==============================================================================
CANONICAL_SYMBOLS: List[str] = [
    "EURUSD",
    "USDCAD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "AUDUSD",
]

# De-whitelisted / Paused pairs due to empirical negative statistical expectancy:
# 1. USDJPY: 2026 BoJ currency intervention regime (20% live win rate, PF 0.38)
# 2. GBPUSD: Structural sweep traps / negative expectancy (0.0% live win rate, 33.3% 5-year backtest WR, PF 0.72)
# 3. XAUUSD: Negative expectancy in 2-year look-ahead-free backtest (38.4% WR, 0.84 PF, -23.06R drag, 57.4% Friday losses)
DEWHITELISTED_PAIRS: set[str] = {"USDJPY", "GBPUSD", "XAUUSD"}

# Active trading universe (Eligible for fresh signal generation and execution)
ACTIVE_FOREX_SYMBOLS: List[str] = [
    sym for sym in CANONICAL_SYMBOLS if sym not in DEWHITELISTED_PAIRS
]

# Strict set for O(1) membership checks
ELIGIBLE_FOREX_SYMBOLS = set(CANONICAL_SYMBOLS)

# Explicitly excluded commodities, crypto, and derivatives
EXCLUDED_GOLD_SYMBOLS = {
    "XAUUSD", "GOLD", "XAU", "XAU/USD", "XAU_USD", "OANDA:XAUUSD",
    "FX:XAUUSD", "GC=F", "XAUUSD=X", "GOLDUSD", "XAUJPY", "XAUEUR",
    "PAXGUSDT", "PAXG", "XAUUSD.PRO", "XAUUSD.M",
}

EXCLUDED_SYMBOLS = EXCLUDED_GOLD_SYMBOLS.union({
    "BTCUSD", "ETHUSD", "BTCUSDT", "ETHUSDT", "SOLUSD",
})

# ==============================================================================
# 2. CANONICAL STRATEGY GEOMETRY (INSTITUTIONAL DUAL-TIMEFRAME CCRS ENGINE v3.2)
# ==============================================================================
STRATEGY_NAME: str = "Institutional Dual-Timeframe CCRS Engine"
STRATEGY_VERSION: str = "3.3.0"
CANONICAL_TIMEFRAME: str = "15m"
MACRO_TIMEFRAME: str = "1h"

# Cross-Currency Relative Strength (CCRS) Matrix Parameters
CCRS_LOOKBACK_HOURS: int = 120         # 120-hour (5 trading days) momentum lookback
CCRS_Z_WINDOW_HOURS: int = 200         # 200-hour rolling mean/std normalization window
CCRS_Z_THRESHOLD: float = 1.75         # 1.75σ active macro flow divergence threshold
CCRS_STATE_MODE: bool = True           # State-based continuous flow execution (retest/sweep entries)
CCRS_ATR_MULTIPLIER: float = 2.0       # 2.0x 14-period ATR stop distance
CCRS_MIN_SL_PIPS: float = 20.0         # Minimum stop loss ceiling (suppresses noise stopouts)
CCRS_MAX_SL_PIPS: float = 25.0         # Maximum stop loss cap (calibrated to intraday ADR)
CCRS_USE_FIXED_CANONICAL_SL: bool = os.getenv("CCRS_USE_FIXED_CANONICAL_SL", "true").lower() in ("true", "1", "yes")
CCRS_ENABLE_SWEEP_TRIGGER: bool = os.getenv("CCRS_ENABLE_SWEEP_TRIGGER", "false").lower() in ("true", "1", "yes")  # Disabled (-50.99R over 4.7 yrs; EMA20 + PB_2PH only)

# Canonical Target Geometry (Calibrated Swing 1:1.59 R:R)
CANONICAL_STOP_LOSS_PIPS: float = 22.0
CANONICAL_TAKE_PROFIT_PIPS: float = 35.0  # Calibrated for optimal expectancy (49.6% Win Rate, 1.37 PF, 4.42% Max DD)
CANONICAL_RISK_REWARD_RATIO: float = 1.59

# Institutional Expectancy Enhancements (CCRS v3.3.0+)
# Option 1: Dynamic Target Expansion on Extreme Macro Flow (|D| >= 2.50σ)
DYNAMIC_TARGET_EXPANSION_ENABLED: bool = os.environ.get("DYNAMIC_TARGET_EXPANSION_ENABLED", "true").lower() in ("true", "1", "yes")
CCRS_EXTREME_DIVERGENCE_THRESHOLD: float = env_float("CCRS_EXTREME_DIVERGENCE_THRESHOLD", 2.50)
EXPANDED_TAKE_PROFIT_RR: float = env_float("EXPANDED_TAKE_PROFIT_RR", 1.75)

# Option 2: Higher-Timeframe (HTF) 4H Soft Trend Confluence Gate
HTF_CONFLUENCE_ENABLED: bool = os.environ.get("HTF_CONFLUENCE_ENABLED", "true").lower() in ("true", "1", "yes")

# Commercial Telegram Dual-Channel & VIP Monetization Parameters
ENABLE_COMMERCIAL_BROADCASTS: bool = os.environ.get("ENABLE_COMMERCIAL_BROADCASTS", "true").strip().lower() in ("true", "1", "yes")
PRIVATE_PROP_ISOLATION_MODE: bool = os.environ.get("PRIVATE_PROP_ISOLATION_MODE", "false").strip().lower() in ("true", "1", "yes")
TELEGRAM_PUBLIC_CHAT_ID: str = os.environ.get("TELEGRAM_PUBLIC_CHAT_ID", "@ccrs_forex_signals").strip()
TELEGRAM_VIP_CHAT_ID: str = os.environ.get("TELEGRAM_VIP_CHAT_ID", "-1005701371238").strip()
TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK: int = env_int("TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK", 10)
TELEGRAM_PROTECT_CONTENT: bool = os.environ.get("TELEGRAM_PROTECT_CONTENT", "true").lower() in ("true", "1", "yes")
TELEGRAM_VIP_INVITE_LINK: str = os.environ.get("TELEGRAM_VIP_INVITE_LINK", "https://whop.com/checkout/plan_AD4vSV9Uz7vyR").strip()
VIP_BROADCAST_COOLDOWN_HOURS: int = env_int("VIP_BROADCAST_COOLDOWN_HOURS", 72)
DISBOARD_BUMP_COOLDOWN_SECONDS: int = env_int("DISBOARD_BUMP_COOLDOWN_SECONDS", 7200)

# Volatility-Cushioned Trailing Stop Parameters (Disabled to prevent profit erosion from pullbacks)
VOLATILITY_CUSHION_ENABLED: bool = False
VOLATILITY_CUSHION_TIER1_R: float = 1.20       # At +1.2R (+26.4 pips), advance SL to Tier 1
VOLATILITY_CUSHION_TIER1_SL_PIPS: float = 10.0 # Halves risk to 10p, leaves 36p breathing buffer
VOLATILITY_CUSHION_TIER2_R: float = 1.50       # At +1.5R (+33.0 pips), advance SL to Tier 2
VOLATILITY_CUSHION_TIER2_SL_PIPS: float = -11.0 # Lock in +11.0 pips (+0.5R guaranteed profit)
VOLATILITY_CUSHION_RUNNER_TP_PIPS: float = 44.0 # Extended runner TP (+2.0R)

# Option A: Institutional Bar-Close Break-Even Lock
# Advances Stop Loss to entry ± 2.0 pips ONLY after a completed 15M candle closes >= +28.0 pips in profit.
BAR_CLOSE_BE_ENABLED: bool = os.getenv("BAR_CLOSE_BE_ENABLED", "true").lower() in ("true", "1", "yes")
BAR_CLOSE_BE_TRIGGER_PIPS: float = env_float("BAR_CLOSE_BE_TRIGGER_PIPS", 28.0)
BAR_CLOSE_BE_LOCK_PIPS: float = env_float("BAR_CLOSE_BE_LOCK_PIPS", 2.0)

# Economic News Filter Parameters (Forex Factory Real-Time Calendar)
NEWS_FILTER_ENABLED: bool = True
NEWS_FILTER_BUFFER_MINUTES: int = 30
FLASH_PMI_BUFFER_MINUTES: int = 45  # Extended buffer for preliminary Flash PMIs (protects 07:30 UTC London open setups)
NEWS_EXIT_BUFFER_MINUTES: int = 5  # Active close/modify buffer (>= 2m The5ers High Stakes news restriction + drift margin)
NEWS_CACHE_MAX_AGE_HOURS: float = 24.0  # Reject stale calendar caches older than 24h so fail-closed triggers properly
NEWS_CALENDAR_URL: str = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# Institutional Bank Holiday & Liquidity Freeze Defense
HOLIDAY_FILTER_ENABLED: bool = os.environ.get("HOLIDAY_FILTER_ENABLED", "true").lower() in ("true", "1", "yes")
ALLOW_HOLIDAY_TRADING: bool = os.environ.get("ALLOW_HOLIDAY_TRADING", "false").lower() in ("true", "1", "yes")

# Aliases for backwards compatibility with existing imports
FIXED_TAKE_PROFIT_PIPS: float = CANONICAL_TAKE_PROFIT_PIPS
FIXED_STOP_LOSS_PIPS: float = CANONICAL_STOP_LOSS_PIPS
FIXED_RISK_REWARD_RATIO: float = CANONICAL_RISK_REWARD_RATIO

# Deprecated Night Session Scalper Parameters (Retained for backwards compatibility)
NIGHT_SESSION_HOURS: List[int] = []
NIGHT_BOLLINGER_STD: float = 2.0
NIGHT_RSI_OVERSOLD: float = 36.0
NIGHT_RSI_OVERBOUGHT: float = 64.0
NIGHT_MAX_HOLD_BARS: int = 16
NIGHT_MAX_SPREAD_PIPS: float = 2.5
NIGHT_MIN_TP_PIPS: float = 5.0

# ==============================================================================
# 3. ACCOUNT EQUITY, RISK BUDGET & LOT SIZE CONSTRAINTS
# ==============================================================================
REFERENCE_ACCOUNT_EQUITY: float = 5000.0  # Reference Prop Firm Account ($5,000 USD)
REFERENCE_RISK_PCT: float = 1.0           # 1.0% per trade reference ceiling
PROP_FIRM_RISK_PCT: float = 0.75          # 0.75% per trade prop firm calibrated risk
REFERENCE_RISK_BUDGET_USD: float = 50.0   # $5,000.00 * 0.01 = $50.00 max nominal ceiling
PROP_FIRM_RISK_BUDGET_USD: float = 37.5   # $5,000.00 * 0.0075 = $37.50 prop budget
MANUAL_ACCOUNT_EQUITY: float = env_float("MANUAL_ACCOUNT_EQUITY", 0.0)  # Optional manual prop account equity overlay (e.g. 2500.0)
MANUAL_RISK_PCT: float = env_float("MANUAL_RISK_PCT", 0.75)  # Preferred risk % for manual prop account lot sizing

STANDARD_LOT_SIZE: float = 100_000.0      # 1 Standard Lot = 100,000 Base Currency units
DEFAULT_MIN_LOT: float = 0.01             # Broker minimum lot constraint (micro-lot)
DEFAULT_LOT_STEP: float = 0.01            # Broker minimum lot step
DEFAULT_MAX_LOT: float = 100.0            # Institutional max lot ceiling

# ==============================================================================
# 4. PAIR SPECIFICATIONS AND INSTITUTIONAL KILLZONE HOURS (UTC)
# ==============================================================================
# Clean-3 Institutional Volume Hours (UTC): concentrates execution into 07:00 London open & 15:00-16:00 NY session,
# excluding 11:00 (-23.8R) and 12:00 (-14.7R) midday transition chop along with 06, 08, 09, 10, 13, 14, 17 UTC
INSTITUTIONAL_HOURS: List[int] = [7, 15, 16]

PAIR_CONFIGS: Dict[str, Dict[str, Any]] = {
    "EURUSD": {
        "ticker": "EURUSD=X",
        "pip_size": 0.0001,
        "digits": 5,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
    "USDCAD": {
        "ticker": "USDCAD=X",
        "pip_size": 0.0001,
        "digits": 5,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
    "GBPUSD": {
        "ticker": "GBPUSD=X",
        "pip_size": 0.0001,
        "digits": 5,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
    "USDJPY": {
        "ticker": "USDJPY=X",
        "pip_size": 0.01,
        "digits": 3,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
    "USDCHF": {
        "ticker": "USDCHF=X",
        "pip_size": 0.0001,
        "digits": 5,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
    "AUDUSD": {
        "ticker": "AUDUSD=X",
        "pip_size": 0.0001,
        "digits": 5,
        "donchian_len": 20,
        "day_hours": INSTITUTIONAL_HOURS,
        "hours": INSTITUTIONAL_HOURS,
        "sl_pips": CANONICAL_STOP_LOSS_PIPS,
        "tp_pips": CANONICAL_TAKE_PROFIT_PIPS,
        "rr": CANONICAL_RISK_REWARD_RATIO,
    },
}

# ==============================================================================
# 5. INSTITUTIONAL TRANSACTION COSTS & SLIPPAGE ASSUMPTIONS
# ==============================================================================
CANONICAL_TRANSACTION_COSTS: Dict[str, Dict[str, float]] = {
    "EURUSD": {"spread_pips": 0.6, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.2},
    "USDCAD": {"spread_pips": 0.9, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.5},
    "GBPUSD": {"spread_pips": 0.8, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.4},
    "USDJPY": {"spread_pips": 0.6, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.2},
    "USDCHF": {"spread_pips": 0.9, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.5},
    "AUDUSD": {"spread_pips": 0.7, "commission_pips": 0.4, "slippage_pips": 0.2, "total_pips": 1.3},
}

# ==============================================================================
# 6. PORTFOLIO RISK & CIRCUIT BREAKER LIMITS
# ==============================================================================
MAX_CONCURRENT_UNPROTECTED_TRADES: int = 3
MAX_CONCURRENT_USD_EXPOSURE: int = 1  # Strictly max 1 active trade per net USD direction (eliminates correlated multi-pair cascades; +2.0% WR, +203% net pips)
POST_LOSS_COOLDOWN_MINUTES: float = 60.0
DAILY_LOSS_CIRCUIT_BREAKER_R: float = -2.00
DAILY_LOSS_CIRCUIT_BREAKER_COUNT: int = 2
DAILY_LOSS_CIRCUIT_BREAKER_PCT: float = 1.0
FRIDAY_ENTRY_CUTOFF_HOUR_UTC: int = 0   # Prohibits fresh Friday entries (eliminates Friday chop & 48h weekend holding risk)
MONDAY_ENTRY_START_HOUR_UTC: int = 7   # Matches INSTITUTIONAL_HOURS start (07:00 UTC; avoids 06:00 UTC negative expectancy)
MONDAY_ENTRY_CUTOFF_HOUR_UTC: int = 14 # Permits Monday London open overlap (07:00 UTC under Clean-3), blocks late NY drift (15:00–16:00 UTC)

# Prop Firm Multi-Tier Risk Guardrails (ROP-03)
FIRM_DAILY_LOSS_LIMIT_PCT: float = env_float("FIRM_DAILY_LOSS_LIMIT_PCT", 5.0)
BOT_HALT_DAILY_LOSS_PCT: float = env_float("BOT_HALT_DAILY_LOSS_PCT", 2.5)  # Internal half-limit circuit breaker (2.5% < 5.0% High Stakes limit)
FIRM_TOTAL_DD_LIMIT_PCT: float = env_float("FIRM_TOTAL_DD_LIMIT_PCT", 10.0)  # Static overall max drawdown (The5ers High Stakes: 10.0%)
BOT_HALT_TOTAL_DD_PCT: float = env_float("BOT_HALT_TOTAL_DD_PCT", 8.0)  # Stand down at 8.0% total DD (leaves 2.0% buffer above 10% hard breach)
DAILY_RESET_HOUR_UTC: int = env_int("DAILY_RESET_HOUR_UTC", 0)  # Explicit UTC rollover override (only when DAILY_RESET_TIMEZONE is blank/UTC)
DAILY_RESET_TIMEZONE: str = os.getenv("DAILY_RESET_TIMEZONE", "Europe/Athens").strip()  # The5ers server midnight (00:00 EET GMT+2 winter / EEST GMT+3 summer)

# Weekend Holding Safeguards (Prop Firm Anti-Ban)
FRIDAY_MARKET_FLAT_HOUR_UTC: int = env_int("FRIDAY_MARKET_FLAT_HOUR_UTC", 20)  # Auto-close open positions Friday 20:00 UTC
CLOSE_FOREX_BEFORE_WEEKEND: bool = os.getenv("CLOSE_FOREX_BEFORE_WEEKEND", "true").lower() in ("true", "1", "yes")

# Market Order Slippage Protections (Prop Firm Anti-Ban & Execution Defense)
MAX_SLIPPAGE_PIPS: float = env_float("MAX_SLIPPAGE_PIPS", 3.0)  # Max tolerated slippage for Forex in pips (3.0 pips = 30 points)
MAX_GOLD_SLIPPAGE_POINTS: float = env_float("MAX_GOLD_SLIPPAGE_POINTS", 50.0)  # Max tolerated slippage for Gold in points ($0.50/oz)

# cTrader Order Execution Mode:
# "MARKET": Standard unconditional market execution with atomic relative SL/TP (recommended; immune to broker range rejection)
# "MARKET_RANGE": Enforces baseSlippagePrice and slippageInPoints boundary (broker rejects if price drifts beyond tolerance)
CTRADER_ORDER_TYPE: str = os.getenv("CTRADER_ORDER_TYPE", "MARKET").strip().upper()

# ==============================================================================
# 7. SAFEBOOST 4-TIER DEFAULT & LEGACY RANK 3 / FLAT RISK MODES
# ==============================================================================
RISK_MODE_DEFAULT: str = "safeboost"
ACCOUNT_STAGE_DEFAULT: str = "EVALUATION"
PROP_STANDARD_TIER_BALANCES: Tuple[float, ...] = (
    2500.0, 5000.0, 10000.0, 15000.0, 20000.0, 25000.0, 50000.0, 100000.0, 200000.0
)

# SafeBoost 4-Tier Drawdown-Gated Risk Sizing (Active Default):
# Evaluation: 1.50% (>= -3.5% DD) -> 0.75% (-3.5%..-5.0%) -> 0.40% (-5.0%..-6.5%) -> 0.15% (< -6.5% DD)
# Funded:     0.75% (>= -2.5% DD) -> 0.50% (-2.5%..-5.0%) -> 0.25% (-5.0%..-7.0%) -> 0.15% (< -7.0% DD)
# Option B (Quality-Gated Recovery in Evaluation when dd_pct < -3.5%):
# - Non-A+ trades stand by (suppressed until DD recovers >= -3.5% or an A+ Clear-Trend trade triggers).
# - A+ trades (07/16 UTC + EMA20 + 15M strict + 1H + 4H soft): 1.50% (-3.5%..-5.0%) -> 1.00% (-5.0%..-6.5%) -> 0.15% (< -6.5%)
APLUS_RECOVERY_ENABLED: bool = (os.environ.get("APLUS_RECOVERY_ENABLED") or "true").strip().lower() in ("true", "1", "yes")
APLUS_HOURS: Tuple[int, ...] = (7, 16)
APLUS_RECOVERY_GATE_DD_PCT: float = -3.5

SAFEBOOST_EVAL_TIERS: Tuple[Tuple[float, float, str], ...] = (
    (-3.5, 1.50, "EVAL_SAFEBOOST"),
    (-5.0, 0.75, "EVAL_CAUTION"),
    (-6.5, 0.40, "EVAL_DEFENSE"),
    (float("-inf"), 0.15, "EVAL_CRASH_GUARD"),
)
SAFEBOOST_EVAL_APLUS_TIERS: Tuple[Tuple[float, float, str], ...] = (
    (-5.0, 1.50, "EVAL_APLUS_RECOVERY"),
    (-6.5, 1.00, "EVAL_APLUS_DEFENSE"),
    (float("-inf"), 0.15, "EVAL_CRASH_GUARD"),
)
SAFEBOOST_FUNDED_TIERS: Tuple[Tuple[float, float, str], ...] = (
    (-2.5, 0.75, "FUNDED_NORMAL"),
    (-5.0, 0.50, "FUNDED_CAUTION"),
    (-7.0, 0.25, "FUNDED_DEFENSE"),
    (float("-inf"), 0.15, "FUNDED_CRASH_GUARD"),
)

# Legacy Rank 3 (3-Tier Evaluation/Funded): opt-in via RISK_MODE=dynamic_rank3
RANK3_EVAL_BOOST_RISK_PCT: float = 1.25
RANK3_EVAL_CAUTION_RISK_PCT: float = 0.75
RANK3_EVAL_CRASH_GUARD_RISK_PCT: float = 0.40
RANK3_EVAL_CAUTION_DD_PCT: float = -1.5
RANK3_EVAL_CRASH_DD_PCT: float = -4.0

RANK3_FUNDED_NORMAL_RISK_PCT: float = 0.75
RANK3_FUNDED_DD_GUARD_RISK_PCT: float = 0.50
RANK3_FUNDED_GUARD_DD_PCT: float = -3.0


def _lookup_account_env_override(env_var: str, account_id: Optional[Any]) -> Optional[str]:
    """Look up a per-account JSON map override (e.g. ACCOUNT_STAGES, INITIAL_BALANCES)."""
    raw = (os.environ.get(env_var) or "").strip()
    if not raw or account_id is None:
        return None
    try:
        mapping = json.loads(raw)
        if isinstance(mapping, dict):
            key = str(account_id).strip()
            if key in mapping:
                return str(mapping[key]).strip()
    except Exception:
        return None
    return None


def infer_prop_initial_balance(current_equity: float, configured_initial: float = 0.0) -> float:
    """Resolve starting prop balance from explicit setting or nearest standard prop tier."""
    if configured_initial > 0.0:
        return float(configured_initial)
    if current_equity <= 0.0:
        return REFERENCE_ACCOUNT_EQUITY

    best_tier: Optional[float] = None
    best_rel_dist = float("inf")
    for tier in PROP_STANDARD_TIER_BALANCES:
        if 0.88 * tier <= current_equity <= 1.12 * tier:
            rel_dist = abs(current_equity - tier) / tier
            if rel_dist < best_rel_dist:
                best_rel_dist = rel_dist
                best_tier = tier

    return float(best_tier) if best_tier is not None else float(current_equity)


def resolve_safeboost_risk_pct(
    current_equity: float,
    initial_balance: float = 0.0,
    account_stage: str = ACCOUNT_STAGE_DEFAULT,
    is_aplus: bool = False,
) -> Tuple[float, Dict[str, Any]]:
    """Compute SafeBoost 4-tier anti-ruin risk % and Option B Quality-Gated Recovery sizing."""
    base_bal = infer_prop_initial_balance(current_equity, initial_balance)
    dd_pct = round(((current_equity - base_bal) / base_bal) * 100.0, 6) if base_bal > 0.0 else 0.0

    raw_stage = str(account_stage or ACCOUNT_STAGE_DEFAULT).strip().upper()
    if raw_stage in ("FUNDED", "LIVE", "PAYOUT"):
        norm_stage = "FUNDED"
        tiers = SAFEBOOST_FUNDED_TIERS
    else:
        norm_stage = "EVALUATION"
        if APLUS_RECOVERY_ENABLED and is_aplus and dd_pct < APLUS_RECOVERY_GATE_DD_PCT:
            tiers = SAFEBOOST_EVAL_APLUS_TIERS
        else:
            tiers = SAFEBOOST_EVAL_TIERS

    risk_pct = tiers[-1][1]
    tier = tiers[-1][2]
    for min_dd, pct_val, tier_name in tiers:
        if dd_pct >= min_dd:
            risk_pct = pct_val
            tier = tier_name
            break

    return risk_pct, {
        "mode": "safeboost",
        "stage": norm_stage,
        "tier": tier,
        "initial_balance": round(base_bal, 2),
        "dd_pct": round(dd_pct, 2),
        "is_aplus": bool(is_aplus),
    }


def resolve_rank3_risk_pct(
    current_equity: float,
    initial_balance: float = 0.0,
    account_stage: str = ACCOUNT_STAGE_DEFAULT,
) -> Tuple[float, Dict[str, Any]]:
    """Compute Rank 3 Phase-Asymmetric Drawdown-Gated Risk % and diagnostic metadata."""
    base_bal = infer_prop_initial_balance(current_equity, initial_balance)
    dd_pct = round(((current_equity - base_bal) / base_bal) * 100.0, 6) if base_bal > 0.0 else 0.0

    raw_stage = str(account_stage or ACCOUNT_STAGE_DEFAULT).strip().upper()
    if raw_stage in ("FUNDED", "LIVE", "PAYOUT"):
        norm_stage = "FUNDED"
        if dd_pct >= RANK3_FUNDED_GUARD_DD_PCT:
            risk_pct = RANK3_FUNDED_NORMAL_RISK_PCT
            tier = "FUNDED_NORMAL"
        else:
            risk_pct = RANK3_FUNDED_DD_GUARD_RISK_PCT
            tier = "FUNDED_DD_GUARD"
    else:
        norm_stage = "EVALUATION"
        if dd_pct >= RANK3_EVAL_CAUTION_DD_PCT:
            risk_pct = RANK3_EVAL_BOOST_RISK_PCT
            tier = "EVAL_BOOST"
        elif dd_pct >= RANK3_EVAL_CRASH_DD_PCT:
            risk_pct = RANK3_EVAL_CAUTION_RISK_PCT
            tier = "EVAL_CAUTION"
        else:
            risk_pct = RANK3_EVAL_CRASH_GUARD_RISK_PCT
            tier = "EVAL_CRASH_GUARD"

    return risk_pct, {
        "mode": "dynamic_rank3",
        "stage": norm_stage,
        "tier": tier,
        "initial_balance": round(base_bal, 2),
        "dd_pct": round(dd_pct, 2),
    }


def _resolve_prop_risk_context(
    account_id: Optional[Any] = None,
    initial_balance: Optional[float] = None,
    account_stage: Optional[str] = None,
) -> Tuple[bool, str, float, str, float]:
    """Resolve (use_flat, risk_mode, flat_or_default_env, account_stage, configured_init)."""
    enable_dyn = (os.environ.get("ENABLE_DYNAMIC_RISK") or "true").strip().lower() in ("true", "1", "yes")
    risk_mode = (os.environ.get("RISK_MODE") or "").strip().lower()
    env_risk_raw = (os.environ.get("RISK_PCT") or "").strip()

    try:
        env_risk_val = float(env_risk_raw) if env_risk_raw else 0.0
    except ValueError:
        env_risk_val = 0.0

    use_flat = (not enable_dyn) or (risk_mode in ("flat", "fixed")) or (env_risk_val > 0.0 and not risk_mode)

    stage_override = _lookup_account_env_override("ACCOUNT_STAGES", account_id)
    resolved_stage = account_stage or stage_override or os.environ.get("ACCOUNT_STAGE") or ACCOUNT_STAGE_DEFAULT

    if initial_balance is not None and float(initial_balance) > 0.0:
        configured_init = float(initial_balance)
    else:
        init_override = _lookup_account_env_override("INITIAL_BALANCES", account_id)
        raw_init = init_override if init_override is not None else (os.environ.get("INITIAL_BALANCE") or "")
        try:
            configured_init = float(raw_init) if str(raw_init).strip() else 0.0
        except ValueError:
            configured_init = 0.0

    return use_flat, risk_mode, env_risk_val, resolved_stage, configured_init


def is_aplus_recovery_standby(
    current_equity: float,
    is_aplus: bool = False,
    initial_balance: Optional[float] = None,
    account_id: Optional[Any] = None,
    account_stage: Optional[str] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """Return (standby, meta) when Option B Quality-Gated Recovery suppresses Non-A+ trades in DD."""
    if not APLUS_RECOVERY_ENABLED:
        return False, {"reason": "APLUS_RECOVERY_DISABLED", "standby": False}

    use_flat, risk_mode, _, resolved_stage, configured_init = _resolve_prop_risk_context(
        account_id=account_id,
        initial_balance=initial_balance,
        account_stage=account_stage,
    )
    if use_flat or risk_mode in ("dynamic_rank3", "rank3"):
        return False, {"reason": "NON_SAFEBOOST_MODE", "standby": False}

    norm_stage = str(resolved_stage).strip().upper()
    if norm_stage in ("FUNDED", "LIVE", "PAYOUT"):
        return False, {"stage": "FUNDED", "reason": "FUNDED_NO_STANDBY", "standby": False}

    base_bal = infer_prop_initial_balance(float(current_equity), configured_init)
    dd_pct = round(((float(current_equity) - base_bal) / base_bal) * 100.0, 6) if base_bal > 0.0 else 0.0
    standby = (dd_pct < APLUS_RECOVERY_GATE_DD_PCT) and (not bool(is_aplus))
    return standby, {
        "stage": "EVALUATION",
        "initial_balance": round(base_bal, 2),
        "dd_pct": round(dd_pct, 2),
        "gate_dd_pct": APLUS_RECOVERY_GATE_DD_PCT,
        "is_aplus": bool(is_aplus),
        "standby": standby,
    }


def resolve_effective_risk_pct(
    current_equity: float,
    explicit_risk_pct: Optional[float] = None,
    account_id: Optional[Any] = None,
    default_risk_pct: float = PROP_FIRM_RISK_PCT,
    prefer_dynamic_over_signal: bool = False,
    initial_balance: Optional[float] = None,
    is_aplus: bool = False,
) -> Tuple[float, Dict[str, Any]]:
    """Resolve effective risk % dynamically for live equity, defaulting to SafeBoost 4-tier sizing.

    Precedence:
    1. Caller-supplied explicit flat risk (`explicit_risk_pct > 0` when `prefer_dynamic_over_signal=False`).
    2. Explicit flat mode (`RISK_MODE=flat`/`fixed` or `ENABLE_DYNAMIC_RISK=false`).
    3. Legacy Rank 3 mode (`RISK_MODE=dynamic_rank3`/`rank3`).
    4. Active Default (`RISK_MODE` unset or `safeboost`/`dynamic_safeboost`/`dynamic`): SafeBoost 4-tier + Option B sizing.
    """
    if explicit_risk_pct is not None and float(explicit_risk_pct) > 0.0 and not prefer_dynamic_over_signal:
        return float(explicit_risk_pct), {
            "mode": "explicit_signal",
            "stage": "CUSTOM",
            "tier": "EXPLICIT",
            "initial_balance": float(current_equity),
            "dd_pct": 0.0,
            "is_aplus": bool(is_aplus),
        }

    use_flat, risk_mode, env_risk_val, account_stage, configured_init = _resolve_prop_risk_context(
        account_id=account_id,
        initial_balance=initial_balance,
    )
    if use_flat:
        flat_val = env_risk_val if env_risk_val > 0.0 else float(default_risk_pct)
        return flat_val, {
            "mode": "flat",
            "stage": "CUSTOM",
            "tier": "ENV_RISK_PCT" if env_risk_val > 0.0 else "FLAT",
            "initial_balance": float(current_equity),
            "dd_pct": 0.0,
            "is_aplus": bool(is_aplus),
        }

    if risk_mode in ("dynamic_rank3", "rank3"):
        return resolve_rank3_risk_pct(
            current_equity=float(current_equity),
            initial_balance=configured_init,
            account_stage=account_stage,
        )

    return resolve_safeboost_risk_pct(
        current_equity=float(current_equity),
        initial_balance=configured_init,
        account_stage=account_stage,
        is_aplus=bool(is_aplus),
    )


# High-Quality ICT Liquidity Sweep Secondary Sleeve (Additive / Isolated from CCRS)
# 4.7-year backtest (Core 4 + 06:00-16:00 UTC + SL >= 15p): 900 trades (3.7/wk), 47.9% WR, 1.25 PF, +122.1R, 19.0R MaxDD
ENABLE_ICT_QUALITY_SLEEVE: bool = os.getenv("ENABLE_ICT_QUALITY_SLEEVE", "false").lower() in ("true", "1", "yes")
ICT_QUALITY_ALLOWED_PAIRS: List[str] = ["EURUSD", "USDCAD", "USDCHF", "AUDUSD"]
ICT_QUALITY_MIN_SL_PIPS: float = env_float("ICT_QUALITY_MIN_SL_PIPS", 15.0)
ICT_QUALITY_SESSION_START_UTC: int = env_int("ICT_QUALITY_SESSION_START_UTC", 6)
ICT_QUALITY_SESSION_END_UTC: int = env_int("ICT_QUALITY_SESSION_END_UTC", 16)




