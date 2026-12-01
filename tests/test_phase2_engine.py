"""
Phase 2 Modular Engine Parity & Freshness Tests
===============================================
Verifies:
  1. Modular `core.engine` subpackages import cleanly and match `market_scanner` re-exports.
  2. Candle freshness validation rejects stale feeds and accepts live bars.
  3. Indicator computation (`compute_indicators`) produces deterministic RSI, ATR, ADX, EMA, Donchian.
  4. Risk manager & lifecycle helpers preserve exact canonical behavior.
"""

from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd

import market_scanner
from core.engine import (
    SYMBOLS,
    calculate_consecutive_wins,
    calculate_liquidity_bounds_tp_sl,
    compute_indicators,
    count_usd_direction_exposure,
    get_session_quality,
    get_usd_directional_bias,
    is_forex_market_open,
    validate_candle_freshness,
)


def test_engine_reexports_match_market_scanner():
    assert market_scanner.SYMBOLS == SYMBOLS
    assert market_scanner.compute_indicators is compute_indicators
    assert market_scanner.get_session_quality is get_session_quality
    assert market_scanner.get_usd_directional_bias is get_usd_directional_bias
    assert market_scanner.calculate_consecutive_wins is calculate_consecutive_wins
    assert market_scanner.is_forex_market_open is is_forex_market_open


def test_validate_candle_freshness():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    fresh_df = pd.DataFrame({"time": [now - timedelta(minutes=15)]})
    stale_df = pd.DataFrame({"time": [now - timedelta(minutes=120)]})

    is_fresh, age = validate_candle_freshness(fresh_df, max_staleness_minutes=45.0, now_utc=now)
    assert is_fresh is True
    assert age == 15.0

    is_fresh_stale, age_stale = validate_candle_freshness(stale_df, max_staleness_minutes=45.0, now_utc=now)
    assert is_fresh_stale is False
    assert age_stale == 120.0

    empty_ok, _ = validate_candle_freshness(pd.DataFrame(), now_utc=now)
    assert empty_ok is False


def test_compute_indicators_deterministic():
    dates = pd.date_range("2026-11-30", periods=60, freq="15min", tz="UTC")
    df = pd.DataFrame({
        "time": dates,
        "open": np.linspace(1.0800, 1.0900, 60),
        "high": np.linspace(1.0810, 1.0910, 60),
        "low": np.linspace(1.0790, 1.0890, 60),
        "close": np.linspace(1.0805, 1.0905, 60),
    })
    out = compute_indicators(df)
    for col in ("ema20", "ema50", "atr", "rsi", "adx", "donch_high", "donch_low"):
        assert col in out.columns
        assert not pd.isna(out[col].iloc[-1])


def test_risk_and_streak_parity():
    assert get_usd_directional_bias("EURUSD", "LONG") == -1
    assert get_usd_directional_bias("USDCAD", "LONG") == 1
    active = {
        "EURUSD_15M": {"pair": "EURUSD", "direction": "LONG", "be_active": False},
        "USDCAD_15M": {"pair": "USDCAD", "direction": "SHORT", "be_active": False},
    }
    assert count_usd_direction_exposure(active, -1) == 2

    from core.config import CANONICAL_RISK_REWARD_RATIO
    tp, sl, tp_p, sl_p, rr, _ = calculate_liquidity_bounds_tp_sl(
        pd.DataFrame(), entry=1.08500, is_long=True, pair_name="EURUSD", pip=0.0001, digits=5
    )
    assert rr == CANONICAL_RISK_REWARD_RATIO
    assert tp > 1.08500 > sl

    streak = calculate_consecutive_wins([
        {"trade_id": "T1", "outcome": "LOSS"},
        {"trade_id": "T2", "outcome": "WIN"},
        {"trade_id": "T3", "outcome": "BREAK_EVEN"},
        {"trade_id": "T4", "outcome": "WIN"},
    ], current_outcome="WIN", current_trade_id="T5")
    assert streak == 3
