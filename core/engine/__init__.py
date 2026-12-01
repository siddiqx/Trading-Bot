"""
QuantFlow Modular Trading Engine Package
========================================
Single-responsibility decomposition of the core CCRS Forex engine:
  - data_feed: Market hours, Yahoo Finance ingestion, candle freshness validation
  - ccrs_model: Technical indicators & session quality scoring (zero I/O)
  - risk_manager: USD correlation exposure, post-loss cooldown, canonical TP/SL bounds
  - trade_lifecycle: Win streak tracking & trade exit helpers
"""

from core.engine.data_feed import (
    SYMBOLS,
    TIMEFRAMES,
    fetch_candles,
    get_live_price,
    is_forex_market_open,
    is_forex_weekend_flat_cutoff,
    validate_candle_freshness,
)
from core.engine.ccrs_model import (
    compute_indicators,
    get_session_quality,
)
from core.engine.risk_manager import (
    _count_distinct_unprotected_slots,
    calculate_liquidity_bounds_tp_sl,
    count_usd_direction_exposure,
    get_usd_directional_bias,
    is_pair_in_post_loss_cooldown,
)
from core.engine.trade_lifecycle import (
    calculate_consecutive_wins,
)

__all__ = [
    "SYMBOLS",
    "TIMEFRAMES",
    "fetch_candles",
    "get_live_price",
    "is_forex_market_open",
    "is_forex_weekend_flat_cutoff",
    "validate_candle_freshness",
    "compute_indicators",
    "get_session_quality",
    "_count_distinct_unprotected_slots",
    "calculate_liquidity_bounds_tp_sl",
    "count_usd_direction_exposure",
    "get_usd_directional_bias",
    "is_pair_in_post_loss_cooldown",
    "calculate_consecutive_wins",
]
