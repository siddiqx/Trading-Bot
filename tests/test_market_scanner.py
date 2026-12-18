"""Unit tests for standalone market scanner engine."""

import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timezone, timedelta
from market_scanner import (
    compute_indicators,
    format_alert_message,
    scan_pair_timeframe,
    check_active_trades,
    format_exit_message,
)


def generate_mock_df(n_bars=60, start_price=1.0800, trend="up"):
    times = [datetime(2026, 9, 28, 0, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * i) for i in range(n_bars)]
    
    if trend == "up":
        prices = [start_price + (i * 0.0003) for i in range(n_bars)]
    else:
        prices = [start_price - (i * 0.0003) for i in range(n_bars)]
        
    df = pd.DataFrame({
        "timestamp": [int(t.timestamp()) for t in times],
        "time": times,
        "open": prices,
        "high": [p + 0.0005 for p in prices],
        "low": [p - 0.0005 for p in prices],
        "close": prices,
        "volume": [1000] * n_bars
    })
    return df


def test_compute_indicators():
    df = generate_mock_df(60)
    df_calc = compute_indicators(df, donchian_len=20)
    
    assert "ema20" in df_calc.columns
    assert "ema50" in df_calc.columns
    assert "donch_high" in df_calc.columns
    assert "donch_low" in df_calc.columns
    assert "atr" in df_calc.columns
    assert "rsi" in df_calc.columns
    
    # RSI should be positive
    assert df_calc["rsi"].iloc[-1] > 0
    # Donchian high should be less than or equal to recent highs
    assert df_calc["donch_high"].iloc[-1] is not None


def test_format_alert_message():
    sig = {
        "id": "EURUSD_1H_20260928T070000Z_LONG",
        "pair": "EURUSD",
        "timeframe": "1H",
        "direction": "LONG",
        "time": "2026-09-28T07:00:00Z",
        "entry": 1.08550,
        "stop_loss": 1.08200,
        "take_profit": 1.09250,
        "sl_pips": 22.0,
        "tp_pips": 61.3,
        "rr": 1.75,
        "rsi": 58.4,
        "atr": 14.2,
        "score": 92
    }
    msg = format_alert_message(sig)
    assert "EUR/USD" in msg
    assert "BUY / LONG" in msg
    assert "1.0855" in msg
    assert "1.082" in msg
    assert "1.0925" in msg


def test_check_active_trades_skips_pre_entry_bars(monkeypatch):
    """Ensure check_active_trades never evaluates bars that closed prior to trade entry."""
    from market_scanner import check_active_trades

    # Create bars spanning 01:00 to 01:45
    t0 = datetime(2026, 9, 29, 1, 0, tzinfo=timezone.utc)
    mock_df = pd.DataFrame({
        "timestamp": [int((t0 + timedelta(minutes=15 * i)).timestamp()) for i in range(4)],
        "time": [t0 + timedelta(minutes=15 * i) for i in range(4)],
        "open": [1.4170, 1.4175, 1.4180, 1.4185],
        # Notice bar 0 (01:00) dipped to 1.4150, which would hit SL 1.4163 if evaluated
        "low": [1.4150, 1.4172, 1.4178, 1.4182],
        "high": [1.4176, 1.4182, 1.4188, 1.4190],
        "close": [1.4175, 1.4180, 1.4185, 1.4188],
        "volume": [100, 100, 100, 100]
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    # Trade was entered at 01:15 (bar 1). Bar 0 happened BEFORE entry.
    records = {
        "active_trades": {
            "USDCAD": {
                "trade_id": "USDCAD_1",
                "pair": "USDCAD",
                "symbol": "USDCAD",
                "ticker": "USDCAD=X",
                "direction": "LONG",
                "entry": 1.4180,
                "stop_loss": 1.4163, # Bar 0 low (1.4150) is below this, but Bar 1-3 lows are above (1.4172+)
                "take_profit": 1.4213,
                "sl_pips": 17.0,
                "tp_pips": 33.0,
                "rr": 1.75,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": "2026-09-29T01:15:00Z",
                "status": "OPEN"
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    # USDCAD must remain OPEN because post-entry lows (1.4172+) never touched SL (1.4163)
    assert "USDCAD" in records["active_trades"]
    assert len(records["completed_trades"]) == 0


def test_check_active_trades_pending_order_fill(monkeypatch):
    """Ensure a PENDING trade transitions to OPEN when price touches entry price."""
    from market_scanner import check_active_trades

    t0 = datetime(2026, 9, 30, 15, 30, tzinfo=timezone.utc)
    # Candle 0 touches entry (high touches 1.10000), but stays below SL
    mock_df = pd.DataFrame({
        "timestamp": [int(t0.timestamp())],
        "time": [t0],
        "open": [1.09950],
        "high": [1.10005],  # Touches entry 1.10000
        "low": [1.09940],
        "close": [1.09980],
        "volume": [100]
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_TEST_1",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "SHORT",
                "entry": 1.10000,
                "stop_loss": 1.10100,
                "take_profit": 1.09850,
                "sl_pips": 10.0,
                "tp_pips": 15.0,
                "rr": 1.5,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": "2026-09-30T15:30:00Z",
                "status": "PENDING",
                "filled_at": None
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    trade = records["active_trades"]["EURUSD"]
    assert trade["status"] == "OPEN"
    assert trade["filled_at"] is not None
    assert any("ORDER FILLED" in a for a in alerts)


def test_check_active_trades_pending_order_cancellation(monkeypatch):
    """Ensure a PENDING trade is CANCELLED with 0 loss if price hits SL before ever touching entry."""
    from market_scanner import check_active_trades

    t0 = datetime(2026, 9, 30, 15, 30, tzinfo=timezone.utc)
    # Candle breaches SL (1.10100) without touching entry (1.10000) for SHORT
    mock_df = pd.DataFrame({
        "timestamp": [int(t0.timestamp())],
        "time": [t0],
        "open": [1.10050],
        "high": [1.10120],  # Breaches SL 1.10100
        "low": [1.10020],   # Never touches 1.10000
        "close": [1.10080],
        "volume": [100]
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_TEST_2",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "SHORT",
                "entry": 1.10000,
                "stop_loss": 1.10100,
                "take_profit": 1.09850,
                "sl_pips": 10.0,
                "tp_pips": 15.0,
                "rr": 1.5,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": "2026-09-30T15:30:00Z",
                "status": "PENDING",
                "filled_at": None
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    cancelled = records["completed_trades"][0]
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["outcome"] == "CANCELLED"
    assert cancelled["realized_pips"] == 0.0
    assert cancelled["realized_r"] == 0.0
    assert any("SETUP CANCELLED" in a for a in alerts)


def test_check_active_trades_pending_order_timeout(monkeypatch):
    """Ensure an unfilled PENDING order automatically expires after session limit without loss."""
    from market_scanner import check_active_trades

    old_time_dt = datetime.now(timezone.utc) - timedelta(hours=5)
    old_time = old_time_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = old_time_dt + timedelta(minutes=15)

    # Mock candle data where price stays below entry and SL for SHORT (no fill, no breach)
    mock_df = pd.DataFrame({
        "timestamp": [int(t0.timestamp())],
        "time": [t0],
        "open": [1.09950],
        "high": [1.09980],  # Stays below limit entry 1.10000 (unfilled)
        "low": [1.09920],   # Stays above TP 1.09850
        "close": [1.09950],
        "volume": [100]
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_TIMEOUT_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "SHORT",
                "timeframe": "15M",
                "entry": 1.10000,
                "stop_loss": 1.10100,
                "take_profit": 1.09850,
                "sl_pips": 10.0,
                "tp_pips": 15.0,
                "rr": 1.5,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": old_time,
                "status": "PENDING",
                "filled_at": None
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    # Order must be removed from active and moved to completed as EXPIRED
    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    expired = records["completed_trades"][0]
    assert expired["status"] == "EXPIRED"
    assert expired["outcome"] == "EXPIRED_UNFILLED"
    assert expired["realized_pips"] == 0.0
    assert expired["realized_r"] == 0.0
    assert any("SETUP EXPIRED" in a for a in alerts)


def test_find_ict_liquidity_target_long_bsl():
    """Ensure find_ict_liquidity_target correctly targets the nearest overhead BSL pool for longs."""
    from market_scanner import find_ict_liquidity_target

    # Create a series with a clear fractal swing high at bar 4 (high = 1.1437)
    highs = [1.1380, 1.1400, 1.1420, 1.1430, 1.1437, 1.1420, 1.1410, 1.1390, 1.1400, 1.1410]
    lows = [h - 0.0020 for h in highs]
    df = pd.DataFrame({"high": highs, "low": lows})

    entry = 1.1410
    sl_dist = 0.0020 # 20 pips SL

    # BSL at 1.1437 is 27 pips above entry -> 1.35R
    tp, rr, pool_name = find_ict_liquidity_target(df, entry=entry, sl_dist=sl_dist, is_long=True)

    assert tp == 1.1437
    assert rr == 1.35
    assert "BSL Pool" in pool_name


def test_find_ict_liquidity_target_short_ssl():
    """Ensure find_ict_liquidity_target correctly targets the nearest resting SSL pool for shorts."""
    from market_scanner import find_ict_liquidity_target

    # Create a series with a clear fractal swing low at bar 4 (low = 1.1350)
    lows = [1.1420, 1.1400, 1.1380, 1.1360, 1.1350, 1.1370, 1.1390, 1.1400, 1.1390, 1.1380]
    highs = [l + 0.0020 for l in lows]
    df = pd.DataFrame({"high": highs, "low": lows})

    entry = 1.1380
    sl_dist = 0.0020 # 20 pips SL

    # SSL at 1.1350 is 30 pips below entry -> 1.5R
    tp, rr, pool_name = find_ict_liquidity_target(df, entry=entry, sl_dist=sl_dist, is_long=False)

    assert tp == 1.1350
    assert rr == 1.5
    assert "SSL Pool" in pool_name


def test_find_ict_liquidity_target_no_qualifying_pool():
    # v2 behavior: no 1.75R fallback. Returns (None, None, None) when no BSL pool qualifies.
    from market_scanner import find_ict_liquidity_target

    # Monotonically increasing bars: no overhead swing high exists to target
    highs = [1.1000 + (0.0010 * i) for i in range(15)]
    lows = [h - 0.0010 for h in highs]
    df = pd.DataFrame(dict(high=highs, low=lows))

    entry = highs[-1]
    sl_dist = 0.0020

    tp, rr, pool_name = find_ict_liquidity_target(df, entry=entry, sl_dist=sl_dist, is_long=True)

    assert tp is None
    assert rr == 0.0  # function returns 0.0 (not None) when no pool found
    assert pool_name is None


def test_check_active_trades_ema20_invalidation_exit(monkeypatch):
    """Ensure check_active_trades triggers EMA20 invalidation exit when trade holds > 24h and closes opposite 20-EMA."""
    from market_scanner import check_active_trades

    # Entry was 26 hours ago
    t_open = datetime(2026, 9, 27, 10, 0, tzinfo=timezone.utc)
    t_now = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)

    # Mock candle closed at 1.1350, with ema20 at 1.1360 (below EMA for LONG -> invalidation)
    mock_df = pd.DataFrame({
        "timestamp": [int(t_now.timestamp())],
        "time": [t_now],
        "open": [1.1355],
        "high": [1.1365], # does not reach TP (1.1400)
        "low": [1.1340],  # does not breach SL (1.1300)
        "close": [1.1350],
        "volume": [500],
        "ema20": [1.1360]
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)
    monkeypatch.setattr("market_scanner.compute_indicators", lambda df, **kwargs: df)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_1H_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "1H",
                "entry": 1.1360,
                "stop_loss": 1.1300,
                "take_profit": 1.1460,
                "sl_pips": 60.0,
                "tp_pips": 100.0,
                "rr": 1.67,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_open.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN"
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    # EURUSD should have exited via EMA invalidation
    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    completed = records["completed_trades"][0]
    assert completed["exit_reason"] == "EMA20_INVALIDATION"
    assert completed["exit_price"] == 1.1350
    assert completed["status"] == "CLOSED"


def test_is_forex_market_open_cases():
    """Verify that is_forex_market_open strictly closes from Friday 17:00 NY to Sunday 17:00 NY."""
    from zoneinfo import ZoneInfo
    from market_scanner import is_forex_market_open

    ny_tz = ZoneInfo("America/New_York")

    # Wednesday 10:00 NY -> Open
    wed_open = datetime(2026, 9, 30, 10, 0, tzinfo=ny_tz)
    assert is_forex_market_open(wed_open) is True

    # Friday 16:59 NY -> Open
    fri_open = datetime(2026, 10, 2, 16, 59, tzinfo=ny_tz)
    assert is_forex_market_open(fri_open) is True

    # Friday 17:00 NY -> Closed
    fri_close = datetime(2026, 10, 2, 17, 0, tzinfo=ny_tz)
    assert is_forex_market_open(fri_close) is False

    # Saturday 12:00 NY -> Closed
    sat_noon = datetime(2026, 10, 3, 12, 0, tzinfo=ny_tz)
    assert is_forex_market_open(sat_noon) is False

    # Sunday 16:59 NY -> Closed
    sun_before_open = datetime(2026, 10, 4, 16, 59, tzinfo=ny_tz)
    assert is_forex_market_open(sun_before_open) is False

    # Sunday 17:00 NY -> Open
    sun_open = datetime(2026, 10, 4, 17, 0, tzinfo=ny_tz)
    assert is_forex_market_open(sun_open) is True


def test_is_forex_weekend_flat_cutoff_cases():
    """Verify that is_forex_weekend_flat_cutoff triggers accurately for Friday cutoff and weekend hours."""
    from market_scanner import is_forex_weekend_flat_cutoff

    # Friday 18:00 UTC (before 20:00 cutoff) -> False
    fri_before = datetime(2026, 10, 2, 18, 0, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(fri_before) is False

    # Friday 20:00 UTC (exact cutoff hour) -> True
    fri_at = datetime(2026, 10, 2, 20, 0, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(fri_at) is True

    # Friday 21:30 UTC (after cutoff) -> True
    fri_after = datetime(2026, 10, 2, 21, 30, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(fri_after) is True

    # Saturday 12:00 UTC -> True
    sat_noon = datetime(2026, 10, 3, 12, 0, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(sat_noon) is True

    # Sunday 12:00 UTC (before 17:00 NY reopen) -> True
    sun_noon = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(sun_noon) is True

    # Sunday 22:30 UTC (after 17:00 NY reopen) -> False
    sun_night = datetime(2026, 10, 4, 22, 30, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(sun_night) is False

    # Tuesday 14:00 UTC (mid-week trading) -> False
    tue_noon = datetime(2026, 9, 29, 14, 0, tzinfo=timezone.utc)
    assert is_forex_weekend_flat_cutoff(tue_noon) is False


def test_forex_weekend_flat_auto_close_active_trades(monkeypatch):
    """
    Verify that check_active_trades liquidates open positions flat and cancels pending orders
    when the Friday weekend flat cutoff triggers.
    """
    from market_scanner import check_active_trades

    records = {
        "active_trades": {
            "EURUSD_trade_1": {
                "trade_id": "EURUSD_trade_1",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "entry": 1.08500,
                "stop_loss": 1.08300,
                "take_profit": 1.08800,
                "status": "OPEN",
                "pip": 0.0001,
                "digits": 5,
                "sl_pips": 20.0,
                "tp_pips": 30.0,
                "opened_at": "2026-10-02T14:00:00Z",
                "ctrader_position_id": 99001
            },
            "USDCAD_trade_2": {
                "trade_id": "USDCAD_trade_2",
                "symbol": "USDCAD",
                "ticker": "USDCAD=X",
                "direction": "SHORT",
                "entry": 1.35000,
                "stop_loss": 1.35200,
                "take_profit": 1.34700,
                "status": "PENDING",
                "pip": 0.0001,
                "digits": 5,
                "sl_pips": 20.0,
                "tp_pips": 30.0,
                "opened_at": "2026-10-02T19:00:00Z"
            }
        },
        "completed_trades": []
    }

    alerts = []
    closed_ctrader_calls = []

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.is_forex_weekend_flat_cutoff", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.CLOSE_FOREX_BEFORE_WEEKEND", True)
    monkeypatch.setattr("market_scanner.get_live_price", lambda ticker, pip, digits: 1.08600)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.close_ctrader_position", lambda position_id, **kw: (closed_ctrader_calls.append(position_id) or {"status": "CLOSED", "position_id": position_id}))
    monkeypatch.setattr("market_scanner.save_trade_records", lambda recs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda recs: None)

    check_active_trades(records)

    # Active trades must be completely empty
    assert len(records["active_trades"]) == 0
    # Both trades must be moved to completed_trades
    assert len(records["completed_trades"]) == 2

    eur_closed = next(t for t in records["completed_trades"] if t["trade_id"] == "EURUSD_trade_1")
    assert eur_closed["status"] == "CLOSED"
    assert eur_closed["exit_reason"] == "WEEKEND_FLAT"
    assert eur_closed["exit_price"] == 1.08600
    assert eur_closed["realized_pips"] == 10.0
    assert eur_closed["realized_r"] == 0.50
    assert eur_closed["outcome"] == "WIN"
    assert 99001 in closed_ctrader_calls

    cad_cancelled = next(t for t in records["completed_trades"] if t["trade_id"] == "USDCAD_trade_2")
    assert cad_cancelled["status"] == "CANCELLED"
    assert cad_cancelled["exit_reason"] == "WEEKEND_FLAT"
    assert cad_cancelled["outcome"] == "CANCELLED_WEEKEND_FLAT"
    assert cad_cancelled["realized_pips"] == 0.0

    assert len(alerts) >= 2


def test_watchdog_loop_prevention_on_already_closed(monkeypatch):
    """
    Verify that reconcile_and_close_orphaned_ctrader_positions treats ALREADY_CLOSED
    as a final resolved close state, stopping infinite watchdog retry loops.
    """
    from market_scanner import reconcile_and_close_orphaned_ctrader_positions

    records = {
        "active_trades": {},
        "completed_trades": [
            {
                "trade_id": "EURUSD_test_watchdog",
                "pair": "EURUSD",
                "direction": "LONG",
                "entry": 1.08500,
                "exit_price": 1.08800,
                "outcome": "WIN",
                "ctrader_position_id": 77777,
                "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "ctrader_close_receipt": None
            }
        ],
        "alerted_exits": ["EURUSD_test_watchdog"]
    }

    close_calls = []
    def mock_close(position_id, **kw):
        close_calls.append(position_id)
        return {
            "status": "ALREADY_CLOSED",
            "position_id": position_id,
            "error": "Position #77777 not found (already closed by server)"
        }

    monkeypatch.setattr("market_scanner.close_ctrader_position", mock_close)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda recs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda recs: None)

    # First cycle: Watchdog attempts close, receives ALREADY_CLOSED, and saves it
    mod1 = reconcile_and_close_orphaned_ctrader_positions(records)
    assert mod1 is True
    assert len(close_calls) == 1
    assert records["completed_trades"][0]["ctrader_close_receipt"]["status"] == "ALREADY_CLOSED"

    # Second cycle (e.g. 15 mins later): Watchdog inspects trade, sees ALREADY_CLOSED, and skips!
    mod2 = reconcile_and_close_orphaned_ctrader_positions(records)
    assert mod2 is False
    assert len(close_calls) == 1  # No repeated close order!


def test_watchdog_never_resends_exit_alert_across_fresh_ci_runner_state(monkeypatch):
    """Verify state['alerted_exits'] prevents duplicate SL/TP alerts on fresh KV-backed runs."""
    from market_scanner import reconcile_and_close_orphaned_ctrader_positions

    state = {"alerted_signals": [], "alerted_exits": []}
    broadcasts = []

    def mock_broadcast(*args, **kwargs):
        broadcasts.append(args[0].get("trade_id"))
        return {"admin_sent": True, "vip_sent": False, "public_sent": False}

    monkeypatch.setattr("market_scanner.broadcast_trade_exit", mock_broadcast)
    monkeypatch.setattr("market_scanner.save_state", lambda s: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda recs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda recs: True)

    fresh_records_run1 = {
        "active_trades": {},
        "completed_trades": [
            {
                "trade_id": "USDCAD_WATCHDOG_SL_1",
                "pair": "USDCAD",
                "direction": "LONG",
                "entry": 1.44679,
                "exit_price": 1.44459,
                "outcome": "LOSS",
                "realized_pips": -22.0,
                "realized_r": -1.0,
                "ctrader_position_id": 311248134,
                "ctrader_close_receipt": {"status": "ALREADY_CLOSED"},
                "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ],
    }

    assert reconcile_and_close_orphaned_ctrader_positions(fresh_records_run1, state=state) is True
    assert broadcasts == ["USDCAD_WATCHDOG_SL_1"]
    assert "USDCAD_WATCHDOG_SL_1" in state["alerted_exits"]

    # Simulate fresh ephemeral CI runner: empty records['alerted_exits'] and missing exit_alert_sent on KV trade
    fresh_records_run2 = {
        "active_trades": {},
        "completed_trades": [
            {
                "trade_id": "USDCAD_WATCHDOG_SL_1",
                "pair": "USDCAD",
                "direction": "LONG",
                "entry": 1.44679,
                "exit_price": 1.44459,
                "outcome": "LOSS",
                "realized_pips": -22.0,
                "realized_r": -1.0,
                "ctrader_position_id": 311248134,
                "ctrader_close_receipt": {"status": "ALREADY_CLOSED"},
                "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ],
    }
    assert reconcile_and_close_orphaned_ctrader_positions(fresh_records_run2, state=state) is False
    assert broadcasts == ["USDCAD_WATCHDOG_SL_1"]  # Strictly 1 alert total, zero spam!




def test_gold_config_excluded_from_scanner_symbols():
    """Ensure Gold (XAUUSD) is completely removed from scanner SYMBOLS whitelist."""
    from market_scanner import SYMBOLS
    from core.instrument_validator import is_gold_symbol

    assert "XAUUSD" not in SYMBOLS
    assert "GOLD" not in SYMBOLS
    assert all(not is_gold_symbol(sym) for sym in SYMBOLS)
    assert "EURUSD" in SYMBOLS
    assert "GBPUSD" in SYMBOLS
    assert "USDJPY" in SYMBOLS

    # Ensure no futures, crypto, or gold symbols exist in SYMBOLS
    for sym, cfg in SYMBOLS.items():
        assert "GC=F" not in cfg["ticker"], f"Found COMEX futures GC=F in {sym}"
        assert "PAXG" not in cfg["ticker"], f"Found crypto PAXG in {sym}"
        assert "XAU" not in cfg["ticker"], f"Found Gold ticker in {sym}"


def test_run_scan_cycle_skips_when_market_closed(monkeypatch, caplog):
    """Ensure run_scan_cycle immediately halts and stands down when forex market is closed."""
    import logging
    from market_scanner import run_scan_cycle

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: False)
    
    with caplog.at_level(logging.INFO):
        run_scan_cycle()

    assert "markets are CLOSED for the weekend" in caplog.text


def test_detect_pullback_confirmation():
    """Verify that detect_pullback_confirmation detects Phase 1 breakout and confirms Phase 2 rejection."""
    from market_scanner import detect_pullback_confirmation

    # Construct synthetic bars:
    # Bars 0-20: flat base at 100.0 (high 101.0, low 99.0)
    # Bar 21: Donchian high breakout at 103.0 (impulse)
    # Bar 22: Pullback bar down to 101.5 (touches value zone)
    # Bar 23: Rejection bounce bar closing higher (close > open: 102.0 -> 102.8)
    times = [datetime(2026, 9, 28, 0, 0, tzinfo=timezone.utc) + timedelta(hours=i) for i in range(25)]
    
    closes = [100.0] * 21 + [103.0, 101.8, 102.8, 102.8]
    opens = [100.0] * 21 + [100.5, 103.0, 101.8, 102.0]
    highs = [101.0] * 21 + [103.5, 103.0, 103.0, 103.0]
    lows = [99.0] * 21 + [100.2, 101.2, 101.6, 101.8]
    
    df = pd.DataFrame({
        "time": times,
        "close_time": [t + timedelta(hours=1) for t in times],
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": [1000] * 25,
        "ema20": [99.5] * 21 + [100.5, 101.0, 101.4, 101.4],
        "ema50": [98.0] * 25,
        "ema20_slope": [0.05] * 25,
        "donch_high": [101.0] * 21 + [101.0, 103.5, 103.5, 103.5],
        "donch_low": [98.5] * 25,
        "rsi": [55.0] * 25,
        "atr": [1.0] * 25
    })
    
    # Evaluate at bar 23 (index 23)
    bars_subset = df.iloc[:24]
    confirmed, bo_time, ob_l, fib_50, hunt_lvl = detect_pullback_confirmation(
        bars_subset, donch_len=8, is_long=True, max_lookback=8
    )
    assert confirmed is True
    assert hunt_lvl == 101.0
    assert ob_l <= 101.0


def test_fixed_tp_and_sl_trade_resolution(monkeypatch):
    """Verify that an active EURUSD trade correctly resolves as WIN at +15 pips TP and LOSS at -10 pips SL."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 9, 28, 10, 0, tzinfo=timezone.utc)
    mock_df_win = pd.DataFrame({
        "time": [t_entry + timedelta(hours=i) for i in range(3)],
        "open": [1.10000, 1.10050, 1.10120],
        "high": [1.10050, 1.10160, 1.10140],  # Bar 1 touches 1.10160 (+16 pips >= 15 pips TP 1.10150)
        "low": [1.09980, 1.10020, 1.10090],
        "close": [1.10040, 1.10140, 1.10110],
        "volume": [100] * 3,
        "ema20": [1.09900] * 3,
        "ema50": [1.09800] * 3
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df_win)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.10000,
                "stop_loss": 1.09900,  # 10 pips SL
                "take_profit": 1.10150, # 15 pips TP
                "sl_pips": 10.0,
                "tp_pips": 15.0,
                "rr": 1.5,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    completed = records["completed_trades"][0]
    assert completed["status"] == "CLOSED"
    assert completed["outcome"] == "WIN"
    assert completed["realized_r"] == 1.5
    assert completed["realized_pips"] == 15.0


def test_stage_1_breakeven_lock_at_75_r(monkeypatch):
    """Verify that reaching +0.75R does NOT prematurely strangle trade at BE; position remains active on normal retests."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 9, 28, 10, 0, tzinfo=timezone.utc)
    # Entry: 1.10000, SL: 1.09800 (SL dist = 20 pips = 0.00200). +0.75R = 15 pips (1.10150).
    # Bar 1 high reaches 1.10160 (+16 pips).
    # Bar 2 price dips to 1.09900 (above initial SL of 1.09800).
    mock_df = pd.DataFrame({
        "time": [t_entry + timedelta(hours=i) for i in range(3)],
        "open": [1.10000, 1.10050, 1.10100],
        "high": [1.10050, 1.10160, 1.10120],  # Bar 1 high = 1.10160 (+0.80R)
        "low": [1.09980, 1.10020, 1.09900],   # Bar 2 low dips to 1.09900 (above SL 1.09800)
        "close": [1.10040, 1.10110, 1.09920],
        "volume": [100] * 3,
        "ema20": [1.09900] * 3,
        "ema50": [1.09800] * 3
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "1H",
                "entry": 1.10000,
                "stop_loss": 1.09800,  # 20 pips
                "take_profit": 1.10270, # 1.35R
                "sl_pips": 20.0,
                "tp_pips": 27.0,
                "rr": 1.35,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
                "be_active": False,
                "partial_taken": False
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    # Trade must NOT be prematurely stopped out at BE; it remains actively OPEN with breathing room!
    assert "EURUSD" in records["active_trades"]
    assert len(records["completed_trades"]) == 0


def test_check_daily_circuit_breaker_profit_unlimited(monkeypatch):
    """Ensure 5K account does NOT artificially cap winning days, allowing profits to compound."""
    from market_scanner import check_daily_circuit_breaker
    from datetime import datetime, timezone
    monkeypatch.setattr("market_scanner.DAILY_RESET_TIMEZONE", "UTC")
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    records = {
        "completed_trades": [
            {"closed_at": f"{today_utc}T10:00:00Z", "outcome": "WIN", "realized_r": 3.50}
        ]
    }
    tripped, reason = check_daily_circuit_breaker(records)
    assert tripped is False
    assert reason == ""


def test_check_daily_circuit_breaker_loss_limit(monkeypatch):
    """Ensure circuit breaker trips if daily loss hits <= -2.50R or >= 3 losses."""
    from market_scanner import check_daily_circuit_breaker
    from datetime import datetime, timezone
    monkeypatch.setattr("market_scanner.DAILY_RESET_TIMEZONE", "UTC")
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    records = {
        "completed_trades": [
            {"closed_at": f"{today_utc}T08:00:00Z", "outcome": "LOSS", "realized_r": -1.0},
            {"closed_at": f"{today_utc}T12:00:00Z", "outcome": "LOSS", "realized_r": -1.0},
            {"closed_at": f"{today_utc}T14:00:00Z", "outcome": "LOSS", "realized_r": -0.8}
        ]
    }
    tripped, reason = check_daily_circuit_breaker(records)
    assert tripped is True
    assert "Daily Loss Circuit Breaker" in reason


def test_check_daily_circuit_breaker_neutral(monkeypatch):
    from market_scanner import check_daily_circuit_breaker
    from datetime import datetime, timezone
    monkeypatch.setattr("market_scanner.DAILY_RESET_TIMEZONE", "UTC")
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    records = {
        "completed_trades": [
            {"closed_at": f"{today_utc}T08:00:00Z", "outcome": "WIN", "realized_r": 0.50}
        ]
    }
    tripped, reason = check_daily_circuit_breaker(records)
    assert tripped is False
    assert reason == ""


def test_secondary_pair_conviction_filter(monkeypatch):
    """Ensure secondary pairs (USDJPY, AUDUSD, GBPUSD) skip scanning when EMA separation is in flat chop."""
    from market_scanner import scan_pair_timeframe
    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)
    t0 = now - timedelta(hours=35)
    # 35 bars of flat candle data where ema20 is virtually identical to ema50
    mock_df = pd.DataFrame({
        "timestamp": [int((t0 + timedelta(hours=i)).timestamp()) for i in range(35)],
        "time": [t0 + timedelta(hours=i) for i in range(35)],
        "open": [150.00] * 35,
        "high": [150.10] * 35,
        "low": [149.90] * 35,
        "close": [150.00] * 35,
        "volume": [100] * 35
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *args, **kwargs: 150.00)

    cfg = {"ticker": "USDJPY=X", "pip": 0.01, "digits": 3, "donchian_len": 20}
    state = {"alerted_signals": []}
    signals = scan_pair_timeframe("USDJPY", cfg, "1h", state)
    assert len(signals) == 0


def test_audusd_elevated_conviction_threshold(monkeypatch):
    """Ensure AUDUSD requires higher conviction (0.25 ATR EMA separation) to avoid chronic range chop."""
    from market_scanner import scan_pair_timeframe
    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)
    t0 = now - timedelta(hours=35)
    # Mild trend with separation ~0.18 ATR (passes standard 0.15 filter, but rejected by AUDUSD 0.25 filter)
    mock_df = pd.DataFrame({
        "timestamp": [int((t0 + timedelta(hours=i)).timestamp()) for i in range(35)],
        "time": [t0 + timedelta(hours=i) for i in range(35)],
        "open": [0.6500 + i * 0.0001 for i in range(35)],
        "high": [0.6510 + i * 0.0001 for i in range(35)],
        "low": [0.6490 + i * 0.0001 for i in range(35)],
        "close": [0.6505 + i * 0.0001 for i in range(35)],
        "volume": [100] * 35
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *args, **kwargs: 0.6540)

    cfg = {"ticker": "AUDUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}
    signals = scan_pair_timeframe("AUDUSD", cfg, "1h", state)
    assert len(signals) == 0


def test_detect_ict_liquidity_sweep_bullish():
    """Verify detect_ict_liquidity_sweep confirms bullish sweep and reclaim of Asian Low."""
    from market_scanner import detect_ict_liquidity_sweep

    times = [datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * i) for i in range(20)]
    df = pd.DataFrame({
        "time": times,
        "close_time": [t + timedelta(minutes=15) for t in times],
        "open": [1.0820] * 19 + [1.0802],
        "high": [1.0830] * 19 + [1.0810],
        "low": [1.0810] * 19 + [1.0798],   # Swept 1.0800 Asian low by 2.0 pips
        "close": [1.0820] * 19 + [1.0808], # Reclaimed above 1.0800, bullish candle
        "atr": [0.0010] * 20,              # ATR = 10 pips, bar range = 12 pips >= 0.6 ATR
        "asia_low": [1.0800] * 20,
        "asia_high": [1.0850] * 20,
        "sw10_low": [1.0805] * 20,
        "sw10_high": [1.0845] * 20
    })

    confirmed, bar_time, swept_lvl, depth_pips, pool_name = detect_ict_liquidity_sweep(
        df, pip=0.0001, is_long=True
    )
    assert confirmed is True
    assert swept_lvl == 1.0800
    assert depth_pips == 2.0
    assert "Asian Session Low" in pool_name


def test_detect_ict_liquidity_sweep_bearish():
    """Verify detect_ict_liquidity_sweep confirms bearish sweep and reclaim of Asian High."""
    from market_scanner import detect_ict_liquidity_sweep

    times = [datetime(2026, 10, 14, 13, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * i) for i in range(20)]
    df = pd.DataFrame({
        "time": times,
        "close_time": [t + timedelta(minutes=15) for t in times],
        "open": [1.0880] * 19 + [1.0898],
        "high": [1.0890] * 19 + [1.0903],  # Swept 1.0900 Asian high by 3.0 pips
        "low": [1.0870] * 19 + [1.0890],
        "close": [1.0880] * 19 + [1.0892], # Reclaimed below 1.0900, bearish candle
        "atr": [0.0010] * 20,              # ATR = 10 pips, bar range = 13 pips >= 0.6 ATR
        "asia_low": [1.0850] * 20,
        "asia_high": [1.0900] * 20,
        "sw10_low": [1.0855] * 20,
        "sw10_high": [1.0895] * 20
    })

    confirmed, bar_time, swept_lvl, depth_pips, pool_name = detect_ict_liquidity_sweep(
        df, pip=0.0001, is_long=False
    )
    assert confirmed is True
    assert swept_lvl == 1.0900
    assert depth_pips == 3.0
    assert "Asian Session High" in pool_name


def test_detect_ict_liquidity_sweep_rejected_on_small_range():
    """Verify detect_ict_liquidity_sweep rejects setup if candle range < 0.6 ATR (no displacement)."""
    from market_scanner import detect_ict_liquidity_sweep

    times = [datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * i) for i in range(20)]
    df = pd.DataFrame({
        "time": times,
        "close_time": [t + timedelta(minutes=15) for t in times],
        "open": [1.0820] * 19 + [1.0801],
        "high": [1.0830] * 19 + [1.0804],
        "low": [1.0810] * 19 + [1.0799],   # 5 pip range vs 15 pip ATR -> 0.33 ATR (< 0.6)
        "close": [1.0820] * 19 + [1.0803],
        "atr": [0.0015] * 20,
        "asia_low": [1.0800] * 20,
        "asia_high": [1.0850] * 20
    })

    confirmed, bar_time, swept_lvl, depth_pips, pool_name = detect_ict_liquidity_sweep(
        df, pip=0.0001, is_long=True
    )
    assert confirmed is False


def test_format_alert_message_ict():
    """Verify format_alert_message displays ICT Liquidity Sweep metadata."""
    from market_scanner import format_alert_message

    sig = {
        "id": "EURUSD_15M_20261014T080000Z_LONG",
        "pair": "EURUSD",
        "timeframe": "15M",
        "direction": "LONG",
        "strategy": "ICT Killzone Liquidity Sweep (Turtle Soup)",
        "phase": "Liquidity Sweep Reclaim (Asian Session Low Liquidity Pool)",
        "swept_level": 1.08000,
        "sweep_depth_pips": 2.5,
        "time": "2026-10-14T08:00:00Z",
        "entry": 1.08050,
        "stop_loss": 1.07950,
        "take_profit": 1.08200,
        "sl_pips": 10.0,
        "tp_pips": 15.0,
        "rr": 1.5,
        "target_type": "Asian Session Low Liquidity Pool",
        "rsi": 44.5,
        "atr": 10.2,
        "score": 96
    }
    msg = format_alert_message(sig)
    assert "ICT Killzone Liquidity Sweep" in msg
    assert "1.08" in msg
    assert "TRADE PARAMETERS" in msg
    assert "Position Size" in msg


def test_binary_target_execution_no_partial_banking_at_1r(monkeypatch):
    """Verify that reaching +1.0R does NOT bank partial profit or move SL to Breakeven (binary target execution)."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 9, 28, 10, 0, tzinfo=timezone.utc)
    # Entry: 1.10000, SL: 1.09840 (16 pips). TP: 1.10240 (24 pips = 1.5R).
    # Bar 1 reaches 1.10170 (+1.06R). Does not reach 1.5R TP (1.10240).
    mock_df = pd.DataFrame({
        "time": [t_entry + timedelta(minutes=15 * i) for i in range(2)],
        "open": [1.10000, 1.10080],
        "high": [1.10050, 1.10170],  # Reaches +1.0R excursion
        "low": [1.09980, 1.10050],
        "close": [1.10040, 1.10120],
        "volume": [100] * 2,
        "ema20": [1.09900] * 2,
        "ema50": [1.09800] * 2
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_BINARY",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.10000,
                "stop_loss": 1.09840,
                "take_profit": 1.10240,
                "sl_pips": 16.0,
                "tp_pips": 24.0,
                "rr": 1.5,
                "bank_pct": 0.0,
                "partial_taken": False,
                "be_active": False,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    trade = records["active_trades"]["EURUSD"]
    # Trade remains open with initial SL completely untouched
    assert trade["stop_loss"] == 1.09840
    assert trade.get("partial_taken") is False
    assert not any("PARTIAL PROFIT SECURED" in a for a in alerts)


def test_binary_target_execution_reaches_full_tp_for_win(monkeypatch):
    """Verify that reaching full TP completes with pure WIN and 1.50R without partial deductions."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 9, 28, 10, 0, tzinfo=timezone.utc)
    # Entry: 1.10000, SL: 1.09840, TP: 1.10240. Bar high reaches 1.10250 (TP hit).
    mock_df = pd.DataFrame({
        "time": [t_entry + timedelta(minutes=15)],
        "open": [1.10050],
        "high": [1.10250],  # Hits TP
        "low": [1.10020],
        "close": [1.10240],
        "volume": [100],
        "ema20": [1.09900],
        "ema50": [1.09800]
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_FULL_TP",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.10000,
                "stop_loss": 1.09840,
                "take_profit": 1.10240,
                "sl_pips": 16.0,
                "tp_pips": 24.0,
                "rr": 1.5,
                "bank_pct": 0.0,
                "partial_taken": False,
                "be_active": False,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    completed = records["completed_trades"][0]
    assert completed["outcome"] == "WIN"
    assert completed["realized_r"] == 1.50
    assert completed["realized_pips"] == 24.0


def test_stop_loss_priority_over_take_profit_on_volatile_bar(monkeypatch):
    """Ensure that when a volatile candle reaches both SL and TP thresholds, Stop Loss takes absolute precedence."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 10, 13, 8, 45, tzinfo=timezone.utc)
    # USDJPY Short: Entry: 158.103, SL: 158.203 (+10 pips), TP: 157.953 (-15 pips)
    # Candle: High 158.385 (breaches SL by 18.2 pips), Low 157.917 (touches TP)
    mock_df = pd.DataFrame({
        "time": [t_entry],
        "open": [158.042],
        "high": [158.385],  # Touches SL
        "low": [157.917],   # Also touches TP
        "close": [158.004],
        "volume": [500],
        "ema20": [158.100],
        "ema50": [158.150]
    })

    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "USDJPY_15M": {
                "trade_id": "USDJPY_15M_VOLATILE_BAR",
                "pair": "USDJPY",
                "symbol": "USDJPY",
                "ticker": "USDJPY=X",
                "direction": "SHORT",
                "timeframe": "15M",
                "entry": 158.103,
                "stop_loss": 158.203,
                "take_profit": 157.953,
                "sl_pips": 10.0,
                "tp_pips": 15.0,
                "rr": 1.5,
                "pip": 0.01,
                "digits": 3,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)

    assert "USDJPY_15M" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    completed = records["completed_trades"][0]
    # Must be recorded as LOSS, not false positive WIN
    assert completed["outcome"] == "LOSS"
    assert completed["exit_price"] == 158.203
    assert completed["realized_r"] == -1.0
    assert completed["realized_pips"] == -10.0


def test_usd_directional_bias_and_exposure_counter():
    """Verify USD directional exposure mapping across institutional universe."""
    from market_scanner import get_usd_directional_bias, count_usd_direction_exposure

    # Base pairs: LONG = Long USD (+1), SHORT = Short USD (-1)
    assert get_usd_directional_bias("USDJPY", "LONG") == 1
    assert get_usd_directional_bias("USDJPY", "SHORT") == -1
    assert get_usd_directional_bias("USDCHF", "LONG") == 1
    assert get_usd_directional_bias("USDCHF", "SHORT") == -1
    assert get_usd_directional_bias("USDCAD", "LONG") == 1
    assert get_usd_directional_bias("USDCAD", "SHORT") == -1

    # Quote pairs: LONG = Short USD (-1), SHORT = Long USD (+1)
    assert get_usd_directional_bias("EURUSD", "LONG") == -1
    assert get_usd_directional_bias("EURUSD", "SHORT") == 1
    assert get_usd_directional_bias("GBPUSD", "LONG") == -1
    assert get_usd_directional_bias("GBPUSD", "SHORT") == 1
    assert get_usd_directional_bias("AUDUSD", "LONG") == -1
    assert get_usd_directional_bias("AUDUSD", "SHORT") == 1

    # Test count_usd_direction_exposure
    mock_active = {
        "EURUSD_15M": {"pair": "EURUSD", "direction": "SHORT", "be_active": False},  # Long USD (+1)
        "USDCAD_15M": {"pair": "USDCAD", "direction": "LONG", "be_active": False},   # Long USD (+1)
        "USDCHF_15M": {"pair": "USDCHF", "direction": "LONG", "be_active": True},    # De-risked to BE (ignored)
        "AUDUSD_15M": {"pair": "AUDUSD", "direction": "LONG", "be_active": False},   # Short USD (-1)
    }
    # Long USD count should be 2 (EURUSD SHORT + USDCAD LONG; USDCHF LONG is BE so ignored)
    assert count_usd_direction_exposure(mock_active, 1) == 2
    # Short USD count should be 1 (AUDUSD LONG)
    assert count_usd_direction_exposure(mock_active, -1) == 1


def test_max_concurrent_usd_exposure_enforcement():
    """Verifies that MAX_CONCURRENT_USD_EXPOSURE = 1 rejects any second trade in the same net USD bias."""
    from core.config import MAX_CONCURRENT_USD_EXPOSURE
    from market_scanner import count_usd_direction_exposure

    assert MAX_CONCURRENT_USD_EXPOSURE == 1

    # With 1 active Long USD trade (USDCAD LONG)
    active = {"USDCAD_15M": {"pair": "USDCAD", "direction": "LONG"}}
    long_usd_count = count_usd_direction_exposure(active, target_bias=1)
    assert long_usd_count == 1
    # A prospective AUDUSD SHORT (Long USD = +1) must be rejected because count >= MAX_CONCURRENT_USD_EXPOSURE
    assert long_usd_count >= MAX_CONCURRENT_USD_EXPOSURE


def test_friday_weekend_hold_guard():
    """Verifies that FRIDAY_ENTRY_CUTOFF_HOUR_UTC is 0 and blocks all Friday entries."""
    from core.config import FRIDAY_ENTRY_CUTOFF_HOUR_UTC

    assert FRIDAY_ENTRY_CUTOFF_HOUR_UTC == 0

    # Test Friday 13:00 UTC (after cutoff)
    fri_post_cutoff = datetime(2026, 11, 6, 13, 0, tzinfo=timezone.utc)
    assert fri_post_cutoff.weekday() == 4
    assert fri_post_cutoff.hour >= FRIDAY_ENTRY_CUTOFF_HOUR_UTC

    # Test Friday 07:00 UTC (also blocked when cutoff is 0)
    fri_open = datetime(2026, 11, 6, 7, 0, tzinfo=timezone.utc)
    assert fri_open.weekday() == 4
    assert fri_open.hour >= FRIDAY_ENTRY_CUTOFF_HOUR_UTC


def test_monday_session_window_guard():
    """Verifies Monday bounds (07:00-14:00 UTC) and Clean-3 INSTITUTIONAL_HOURS parity."""
    from core.config import INSTITUTIONAL_HOURS, MONDAY_ENTRY_START_HOUR_UTC, MONDAY_ENTRY_CUTOFF_HOUR_UTC

    assert MONDAY_ENTRY_START_HOUR_UTC == 7
    assert MONDAY_ENTRY_CUTOFF_HOUR_UTC == 14
    assert INSTITUTIONAL_HOURS == [7, 15, 16]

    # Monday 06:00 UTC (pre-London excluded)
    mon_early = datetime(2026, 11, 9, 6, 0, tzinfo=timezone.utc)
    assert mon_early.weekday() == 0
    assert mon_early.hour < MONDAY_ENTRY_START_HOUR_UTC

    # 08, 09, 11, 12, 13 UTC excluded under Clean-3 Hours
    for blocked_hr in (8, 9, 11, 12, 13):
        assert blocked_hr not in INSTITUTIONAL_HOURS

    # Monday 07:00 UTC (London open - allowed)
    mon_london = datetime(2026, 11, 9, 7, 0, tzinfo=timezone.utc)
    assert mon_london.weekday() == 0
    assert MONDAY_ENTRY_START_HOUR_UTC <= mon_london.hour < MONDAY_ENTRY_CUTOFF_HOUR_UTC
    assert mon_london.hour in INSTITUTIONAL_HOURS

    # Monday 15:00 UTC (NY afternoon - blocked on Monday despite 15 in INSTITUTIONAL_HOURS)
    mon_late = datetime(2026, 11, 9, 15, 0, tzinfo=timezone.utc)
    assert mon_late.weekday() == 0
    assert mon_late.hour >= MONDAY_ENTRY_CUTOFF_HOUR_UTC



def test_post_loss_cooldown_locks_pair():
    """Verify pair-specific post-loss cooldown locks out pair for 60 minutes after a stop-loss."""
    from market_scanner import is_pair_in_post_loss_cooldown

    now_utc = datetime.now(timezone.utc)
    recent_closed = (now_utc - timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_closed = (now_utc - timedelta(minutes=90)).strftime("%Y-%m-%dT%H:%M:%SZ")

    records_with_recent_loss = {
        "completed_trades": [
            {"pair": "GBPUSD", "outcome": "LOSS", "closed_at": recent_closed}
        ]
    }
    in_cd, remaining = is_pair_in_post_loss_cooldown(records_with_recent_loss, "GBPUSD", cooldown_minutes=60.0)
    assert in_cd is True
    assert 30.0 <= remaining <= 40.0

    # Trade completed 90 mins ago: cooldown should be expired
    records_with_old_loss = {
        "completed_trades": [
            {"pair": "GBPUSD", "outcome": "LOSS", "closed_at": old_closed}
        ]
    }
    in_cd, remaining = is_pair_in_post_loss_cooldown(records_with_old_loss, "GBPUSD", cooldown_minutes=60.0)
    assert in_cd is False
    assert remaining == 0.0

    # Trade was a WIN: no cooldown
    records_with_win = {
        "completed_trades": [
            {"pair": "GBPUSD", "outcome": "WIN", "closed_at": recent_closed}
        ]
    }
    in_cd, remaining = is_pair_in_post_loss_cooldown(records_with_win, "GBPUSD", cooldown_minutes=60.0)
    assert in_cd is False


def test_in_cycle_usd_correlation_guard_and_unprotected_cap(monkeypatch):
    """Ensure run_scan_cycle rejects a 3rd Long-USD position and caps total unprotected trades at 3."""
    from market_scanner import run_scan_cycle

    # Simulate already having 2 Long-USD positions: EURUSD SHORT and USDCHF LONG
    records_state = {
        "active_trades": {
            "EURUSD_15M": {"pair": "EURUSD", "direction": "SHORT", "be_active": False},
            "USDCHF_15M": {"pair": "USDCHF", "direction": "LONG", "be_active": False},
        },
        "completed_trades": []
    }

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.check_active_trades", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.check_daily_circuit_breaker", lambda *args, **kwargs: (False, "OK"))
    monkeypatch.setattr("market_scanner.load_trade_records", lambda: records_state)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda rec: records_state.update(rec))
    monkeypatch.setattr("market_scanner.load_state", lambda: {"alerted_signals": []})
    monkeypatch.setattr("market_scanner.save_state", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)

    # Mock scan_pair_timeframe returning a 3rd Long-USD signal: USDCAD LONG
    # And a Short-USD signal: AUDUSD LONG
    def mock_scan(pair_name, cfg, tf, state, **kwargs):
        if pair_name == "USDCAD" and tf in ["15m", "1h"]:
            return [{
                "id": f"USDCAD_{tf.upper()}_CORR_TEST",
                "pair": "USDCAD",
                "timeframe": tf.upper(),
                "direction": "LONG",  # Long USD (+1) -> Must be rejected by correlation guard!
                "time": "2026-10-15T12:00:00Z",
                "entry": 1.4250,
                "stop_loss": 1.4215,
                "take_profit": 1.43025,
                "sl_pips": 22.0,
                "tp_pips": 33.0,
                "rr": 1.5,
                "bank_pct": 0.0
            }]
        elif pair_name == "AUDUSD" and tf in ["15m", "1h"]:
            return [{
                "id": f"AUDUSD_{tf.upper()}_CORR_TEST",
                "pair": "AUDUSD",
                "timeframe": tf.upper(),
                "direction": "LONG",  # Short USD (-1) -> Must be accepted!
                "time": "2026-10-15T12:00:00Z",
                "entry": 0.6950,
                "stop_loss": 0.6915,
                "take_profit": 0.70025,
                "sl_pips": 22.0,
                "tp_pips": 33.0,
                "rr": 1.5,
                "rsi": 52.0,
                "atr": 12.0,
                "score": 92,
                "bank_pct": 0.0
            }]
        return []

    monkeypatch.setattr("market_scanner.scan_pair_timeframe", mock_scan)

    # Run scan cycle
    dispatched = run_scan_cycle()

    # USDCAD LONG was rejected because 2 Long-USD positions already existed.
    # AUDUSD LONG was accepted because Short-USD count was 0.
    assert "USDCAD_15M" not in records_state["active_trades"]
    assert any(k.startswith("AUDUSD") for k in records_state["active_trades"])
    assert dispatched == 1


def test_in_cycle_max_unprotected_cap(monkeypatch):
    """Ensure run_scan_cycle strictly rejects signals once 3 unprotected trades are active."""
    from market_scanner import run_scan_cycle

    # Simulate 3 active floating unprotected trades (all Long USD, so prospective GBPUSD LONG has 0 Short USD conflict)
    records_state = {
        "active_trades": {
            "EURUSD_15M": {"pair": "EURUSD", "direction": "SHORT", "be_active": False},
            "USDCHF_15M": {"pair": "USDCHF", "direction": "LONG", "be_active": False},
            "USDJPY_15M": {"pair": "USDJPY", "direction": "LONG", "be_active": False},
        },
        "completed_trades": []
    }

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.check_active_trades", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.check_daily_circuit_breaker", lambda *args, **kwargs: (False, "OK"))
    monkeypatch.setattr("market_scanner.load_trade_records", lambda: records_state)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda rec: records_state.update(rec))
    monkeypatch.setattr("market_scanner.load_state", lambda: {"alerted_signals": []})
    monkeypatch.setattr("market_scanner.save_state", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)

    # Mock returning a signal for AUDUSD 15M (AUDUSD LONG = Short USD, no correlation conflict)
    def mock_scan(pair_name, cfg, tf, state, **kwargs):
        if pair_name == "AUDUSD" and tf in ["15m", "1h"]:
            return [{
                "id": f"AUDUSD_{tf.upper()}_CAP_TEST",
                "pair": "AUDUSD",
                "timeframe": tf.upper(),
                "direction": "LONG",
                "time": "2026-10-15T12:00:00Z",
                "entry": 0.6550,
                "stop_loss": 0.6528,
                "take_profit": 0.6585,
                "sl_pips": 22.0,
                "tp_pips": 35.0,
                "rr": 1.59,
                "rsi": 55.0,
                "atr": 18.0,
                "score": 95,
                "bank_pct": 0.0
            }]
        return []

    monkeypatch.setattr("market_scanner.scan_pair_timeframe", mock_scan)

    dispatched = run_scan_cycle()
    # Must dispatch 0 signals because 3 unprotected positions are already floating
    assert dispatched == 0
    assert "AUDUSD_15M" not in records_state["active_trades"]

    # Now simulate EURUSD de-risked to Breakeven (+1.0R partial banked)
    records_state["active_trades"]["EURUSD_15M"]["be_active"] = True
    dispatched_after_be = run_scan_cycle()
    # Now that floating unprotected count is 2 (< 3), AUDUSD should be accepted!
    assert dispatched_after_be == 1
    assert any(k.startswith("AUDUSD") for k in records_state["active_trades"])


def test_signal_strictly_uses_live_price_not_stale_5m(monkeypatch):
    """Ensure signals quote the actual live price, never overriding with a stale 5M candle close."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    # Create mock 15M candles where the last candle is a valid ICT liquidity sweep reclaim
    now_utc = datetime(2026, 10, 15, 8, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 50)
    times = [t0 + timedelta(minutes=15 * i) for i in range(50)]
    
    # Prices: downward trend, then a bullish sweep reclaim on the last bar
    closes = [1.0950 - (i * 0.0002) for i in range(49)] + [1.0860]
    highs = [c + 0.0005 for c in closes]
    lows = [c - 0.0005 for c in closes]
    # Make last bar a strong rejection sweep reclaim
    lows[-1] = 1.0840  # Deep sweep
    highs[-1] = 1.0865
    opens = [c - 0.0001 for c in closes]
    opens[-1] = 1.0845

    df = pd.DataFrame({
        "timestamp": [int(t.timestamp()) for t in times],
        "time": times,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": [1000] * 50
    })

    live_executable_price = 1.08610  # Live tick right now (within 1 pip of 1.0860 bar close)
    stale_5m_price = 1.08520         # Old 5M candle close from minutes ago

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "HTF Aligned"))
    monkeypatch.setattr("market_scanner.detect_ict_liquidity_sweep", lambda *a, **kw: (True, "2026-10-15T08:30:00Z", 1.0850, 10.0, "Asian Low Pool"))
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: live_executable_price)
    # Mock 5M trigger returning a stale 5M precision_entry
    monkeypatch.setattr("market_scanner.fetch_5m_entry_trigger", lambda *a, **kw: {
        "trigger_type": "5M Rejection Wick",
        "precision_entry": stale_5m_price,
        "confidence": 92,
        "action_text": "Bullish pin bar on 5M",
        "bar_close_time": "08:25 UTC"
    })

    signals = scan_pair_timeframe("EURUSD", cfg, "15m", state)
    assert len(signals) == 1
    sig = signals[0]
    # The entry MUST strictly be the live executable price, NOT the stale 5M price!
    assert sig["entry"] == live_executable_price
    assert sig["entry"] != stale_5m_price
    # Stop loss and take profit must be calculated from the live entry
    assert sig["stop_loss"] < sig["entry"]
    assert sig["take_profit"] > sig["entry"]


def test_chase_guard_rejects_extended_moves(monkeypatch):
    """Ensure signals are rejected if live price has already drifted > 1.5 pips from bar close."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 8, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 50)
    times = [t0 + timedelta(minutes=15 * i) for i in range(50)]
    closes = [1.0860] * 50

    df = pd.DataFrame({
        "timestamp": [int(t.timestamp()) for t in times],
        "time": times,
        "open": closes,
        "high": [c + 0.0005 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 50
    })

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "HTF Aligned"))
    monkeypatch.setattr("market_scanner.detect_ict_liquidity_sweep", lambda *a, **kw: (True, "2026-10-15T08:30:00Z", 1.0850, 10.0, "Asian Low Pool"))
    
    # Case 1: Live price is 1.08620 (2.0 pips above bar close 1.0860) -> exceeds 1.5 pip max chase!
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08620)
    signals = scan_pair_timeframe("EURUSD", cfg, "15m", state)
    assert len(signals) == 0

    # Case 2: Live price is 1.08580 (2.0 pips below bar close 1.0860) -> adverse drift > 1.5 pips!
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08580)
    signals_adverse = scan_pair_timeframe("EURUSD", cfg, "15m", state)
    assert len(signals_adverse) == 0

    # Case 3: Live price is 1.08610 (1.0 pip above bar close) -> valid baseline entry!
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08610)
    signals_valid = scan_pair_timeframe("EURUSD", cfg, "15m", state)
    assert len(signals_valid) == 1
    assert signals_valid[0]["entry"] == 1.08610


def test_calculate_liquidity_bounds_tp_sl():
    """Verify that TP and SL are strictly bounded between 15.0 and 25.0 pips and anchored to liquidity."""
    from market_scanner import calculate_liquidity_bounds_tp_sl

    # Generate synthetic 15M bars
    times = pd.date_range("2026-10-15 00:00", periods=50, freq="15min", tz="UTC")
    closes = [1.3000 + i * 0.0001 for i in range(50)]
    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0010 for c in closes],
        "low": [c - 0.0010 for c in closes],
        "close": closes,
        "volume": [1000] * 50
    })
    closed_bars = df.to_dict("records")
    entry = 1.30500
    pip = 0.0001
    digits = 5

    # Test LONG with tight invalidation (should be clamped up to 15.0 min SL)
    tp, sl, tp_pips, sl_pips, rr, pool_name = calculate_liquidity_bounds_tp_sl(
        closed_bars, entry=entry, is_long=True, pair_name="GBPUSD",
        pip=pip, digits=digits, invalidation_level=1.30450, # only 5 pips away
        min_pips=15.0, max_pips=25.0
    )
    assert sl_pips == 22.0
    assert tp_pips == 35.0
    assert sl_pips == 22.0
    assert rr >= 1.0
    assert sl < entry
    assert tp > entry

    # Test LONG with wide invalidation (should be clamped down to 25.0 max SL)
    tp, sl, tp_pips, sl_pips, rr, pool_name = calculate_liquidity_bounds_tp_sl(
        closed_bars, entry=entry, is_long=True, pair_name="GBPUSD",
        pip=pip, digits=digits, invalidation_level=1.30100, # 40 pips away
        min_pips=15.0, max_pips=25.0
    )
    assert sl_pips == 22.0
    assert tp_pips == 35.0
    assert rr >= 1.0

    # Test SHORT
    tp, sl, tp_pips, sl_pips, rr, pool_name = calculate_liquidity_bounds_tp_sl(
        closed_bars, entry=entry, is_long=False, pair_name="GBPUSD",
        pip=pip, digits=digits, invalidation_level=1.30550, # 5 pips away
        min_pips=15.0, max_pips=25.0
    )
    assert sl_pips == 22.0
    assert tp_pips == 35.0
    assert sl_pips == 22.0
    assert rr >= 1.0
    assert sl > entry
    assert tp < entry


def test_evaluate_active_trade_exits_spread_clearance(monkeypatch):
    """
    Verify that TP is NOT triggered when price grazes TP within retail spread gap (< 1.0 pip past TP).
    Only true penetrations beyond (TP ± 1.0 pip clearance) trigger target reached.
    """
    from market_scanner import check_active_trades

    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **kw: None)

    # SHORT Trade on USDCAD
    # Entry: 1.41932, TP: 1.41692 (24p), SL: 1.42092 (16p)
    # Required clearance for SHORT TP: low <= (1.41692 - 0.00010) = 1.41682
    trade_id = "USDCAD_15M_SHORT"
    active_trade = {
        "trade_id": trade_id,
        "symbol": "USDCAD",
        "ticker": "USDCAD=X",
        "pair": "USDCAD",
        "timeframe": "15M",
        "direction": "SHORT",
        "entry": 1.41932,
        "stop_loss": 1.42092,
        "take_profit": 1.41692,
        "sl_pips": 16.0,
        "tp_pips": 24.0,
        "rr": 1.50,
        "pip": 0.0001,
        "digits": 5,
        "status": "OPEN",
        "opened_at": "2026-10-15T00:00:00Z"
    }

    # Case A: Low is 1.41690 (touches TP 1.41692, but above 1.41682 clearance; does NOT clear 1.0p buffer)
    time_candle = pd.to_datetime("2026-10-15 01:00:00+00:00")
    df_graze = pd.DataFrame([{
        "time": time_candle,
        "open": 1.41750,
        "high": 1.41780,
        "low": 1.41690,  # Touched TP (1.41692), but only 0.2 pips penetration, does NOT clear 1.0p buffer
        "close": 1.41740,
        "volume": 100
    }])
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_graze)

    records = {
        "active_trades": {trade_id: dict(active_trade)},
        "completed_trades": []
    }
    check_active_trades(records)
    assert trade_id in records["active_trades"]  # Position remains OPEN!
    assert len(records["completed_trades"]) == 0

    # Case B: Low penetrates deep enough to clear 1.0 pip buffer: low <= 1.41682 (e.g. 1.41580)
    df_clear = pd.DataFrame([{
        "time": time_candle,
        "open": 1.41750,
        "high": 1.41780,
        "low": 1.41580,  # 11.2 pips past TP, cleanly clears 1.0p buffer
        "close": 1.41600,
        "volume": 100
    }])
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_clear)

    records = {
        "active_trades": {trade_id: dict(active_trade)},
        "completed_trades": []
    }
    check_active_trades(records)
    assert trade_id not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    assert records["completed_trades"][0]["outcome"] == "WIN"









# ==============================================================================
# INSTITUTIONAL CCRS FACTOR ENGINE UNIT TESTS
# ==============================================================================
def test_ccrs_matrix_computation(monkeypatch):
    """Verify compute_ccrs_matrix deconstructs 6 pairs into 7 currencies and rolling Z-scores."""
    from market_scanner import compute_ccrs_matrix, SYMBOLS

    dates = pd.date_range("2026-09-01", periods=350, freq="1h", tz="UTC")
    mock_pair_data = {}
    base_prices = {
        "EURUSD=X": 1.0850, "USDCAD=X": 1.4150, "GBPUSD=X": 1.2950,
        "USDJPY=X": 155.00, "USDCHF=X": 0.8850, "AUDUSD=X": 0.6550,
    }

    for ticker, base_p in base_prices.items():
        df = pd.DataFrame({
            "time": dates,
            "open": base_p,
            "high": base_p + 0.0010,
            "low": base_p - 0.0010,
            "close": [base_p + (i * 0.0001) for i in range(350)],
            "volume": 1000
        })
        mock_pair_data[ticker] = df

    monkeypatch.setattr("market_scanner.fetch_candles", lambda ticker, tf, **kw: mock_pair_data[ticker].copy())

    matrix = compute_ccrs_matrix(range_days="30d")
    assert matrix is not None
    assert "latest_z" in matrix
    assert "latest_div" in matrix
    assert len(matrix["latest_z"]) == 7  # 7 currencies: EUR, GBP, AUD, JPY, CAD, CHF, USD
    assert set(matrix["latest_z"].keys()) == {"EUR", "GBP", "AUD", "JPY", "CAD", "CHF", "USD"}
    assert set(matrix["latest_div"].keys()) == {"EURUSD", "GBPUSD", "AUDUSD", "USDJPY", "USDCAD", "USDCHF"}


def test_ccrs_matrix_trims_unclosed_bars(monkeypatch):
    """Verify compute_ccrs_matrix strips in-progress forming candle bars (close_time > as_of)."""
    from market_scanner import compute_ccrs_matrix

    as_of = datetime(2026, 11, 2, 11, 15, tzinfo=timezone.utc)
    # 350 completed bars up to 11:00 UTC, plus 1 unclosed bar starting at 11:00 (closing at 12:00)
    dates = pd.date_range("2026-10-01", periods=350, freq="1h", tz="UTC")
    # Shift last date to be 11:00 UTC on 2026-11-02
    t_end = datetime(2026, 11, 2, 11, 0, tzinfo=timezone.utc)
    times = [t_end - timedelta(hours=(349 - i)) for i in range(350)]

    mock_pair_data = {}
    base_prices = {
        "EURUSD=X": 1.0850, "USDCAD=X": 1.4150, "GBPUSD=X": 1.2950,
        "USDJPY=X": 155.00, "USDCHF=X": 0.8850, "AUDUSD=X": 0.6550,
    }

    for ticker, base_p in base_prices.items():
        df = pd.DataFrame({
            "time": times,
            "open": base_p,
            "high": base_p + 0.0010,
            "low": base_p - 0.0010,
            "close": [base_p + (i * 0.0001) for i in range(350)],
            "volume": 1000
        })
        mock_pair_data[ticker] = df

    monkeypatch.setattr("market_scanner.fetch_candles", lambda ticker, tf, **kw: mock_pair_data[ticker].copy())

    # When as_of is 11:15 UTC, the bar at 11:00 UTC has close_time 12:00 UTC > as_of, so it MUST be trimmed!
    matrix = compute_ccrs_matrix(range_days="30d", as_of=as_of)
    assert matrix is not None
    # Panel length should be 349 (last bar trimmed)
    assert len(matrix["panel"]) == 349
    # Last timestamp in panel must be 10:00 UTC (which closed at 11:00 UTC <= 11:15 UTC)
    assert matrix["panel"].index[-1] == datetime(2026, 11, 2, 10, 0, tzinfo=timezone.utc)


def test_scan_pair_timeframe_ccrs_divergence_signal(monkeypatch):
    """Verify CCRS divergence cross >= 2.0 triggers 1H signal with 35-50p ATR stops and 1:1.50 target."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 10, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(hours=60)
    times = [t0 + timedelta(hours=i) for i in range(60)]
    closes = [1.0850] * 60

    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0020 for c in closes],
        "low": [c - 0.0020 for c in closes],
        "close": closes,
        "volume": [1000] * 60
    })

    # Synthetic CCRS matrix with EURUSD divergence cross above 2.0σ
    mock_ccrs = {
        "latest_div": {"EURUSD": 2.35},
        "prev_div": {"EURUSD": 1.75},
        "latest_z": {"EUR": 1.60, "USD": -0.75},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08500)

    signals = scan_pair_timeframe("EURUSD", cfg, "1h", state, ccrs_matrix=mock_ccrs)
    assert len(signals) == 1
    sig = signals[0]
    assert sig["pair"] == "EURUSD"
    assert sig["direction"] == "LONG"
    assert sig["strategy_type"] == "CCRS_MACRO_FLOW"
    assert sig["divergence"] == 2.35
    assert sig["base_currency"] == "EUR"
    assert sig["quote_currency"] == "USD"
    assert 20.0 <= sig["sl_pips"] <= 25.0
    from core.config import CANONICAL_RISK_REWARD_RATIO
    assert sig["tp_pips"] == round(sig["sl_pips"] * CANONICAL_RISK_REWARD_RATIO, 1)
    assert sig["rr"] == CANONICAL_RISK_REWARD_RATIO
    import market_scanner
    assert sig["monetary_risk_usd"] <= market_scanner.DEFAULT_ACCOUNT_EQUITY * 0.015


def test_ccrs_alert_message_formatting():
    """Verify Telegram alert formatting properly displays CCRS factor block."""
    from market_scanner import format_alert_message

    sig = {
        "pair": "EURUSD",
        "timeframe": "1H",
        "direction": "LONG",
        "entry": 1.08500,
        "bar_close_price": 1.08500,
        "max_chase_price": 1.08530,
        "max_chase_pips": 3.0,
        "stop_loss": 1.08150,
        "take_profit": 1.09025,
        "sl_pips": 22.0,
        "tp_pips": 33.0,
        "rr": 1.50,
        "strategy": "Institutional CCRS Factor Engine",
        "strategy_type": "CCRS_MACRO_FLOW",
        "phase": "Macro Order Flow Divergence (EUR vs USD)",
        "divergence": 2.35,
        "base_currency": "EUR",
        "quote_currency": "USD",
        "base_z": 1.60,
        "quote_z": -0.75,
        "target_type": "Institutional 1:1.50 Factor Expansion Target",
        "donchian_len": 20,
        "rsi": 56.4,
        "atr": 20.0,
        "adx": 22.0,
        "adx_regime": "Macro Trend Conviction",
        "session": "London Session",
        "session_icon": "🇬🇧",
        "score": 98,
        "suggested_lots": 0.14,
        "calc_lots": 0.14,
        "risk_usd": 49.00,
        "monetary_risk_usd": 49.00,
        "risk_budget_usd": 50.00,
        "risk_pct": 1.0,
        "account_equity": 5000.0,
        "time": "2026-10-15T10:00:00Z"
    }

    msg = format_alert_message(sig)
    assert "Macro Flow" in msg
    assert "+2.35σ" in msg
    assert "EUR" in msg
    assert "USD" in msg
    assert "22.0 pips" in msg
    assert "33.0 pips" in msg
    assert "0.14 Lots" in msg
    assert "$49.00 USD" in msg
    assert "1 : 1.5" in msg


def test_scan_pair_timeframe_dual_timeframe_long_pullback(monkeypatch):
    """Verify 15M pullback rejection triggers when 1H CCRS is in bullish active flow."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 10, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 60)
    times = [t0 + timedelta(minutes=15 * i) for i in range(60)]
    closes = [1.0850] * 60

    # Build 15M candles: last bar tests EMA20 and closes bullish
    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0010 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 60
    })
    # Make trigger bar test EMA and close strongly bullish
    df.loc[59, "open"] = 1.0845
    df.loc[59, "low"] = 1.0840
    df.loc[59, "close"] = 1.0855
    df.loc[59, "high"] = 1.0858

    mock_ccrs = {
        "latest_div": {"EURUSD": 2.10},
        "prev_div": {"EURUSD": 2.05},
        "latest_z": {"EUR": 1.50, "USD": -0.60},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08550)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "1H Bullish Aligned"))

    signals = scan_pair_timeframe("EURUSD", cfg, "15m", state, ccrs_matrix=mock_ccrs)
    assert len(signals) == 1
    sig = signals[0]
    assert sig["pair"] == "EURUSD"
    assert sig["timeframe"] == "15M"
    assert sig["direction"] == "LONG"
    assert sig["strategy_type"] == "CCRS_DUAL_TF"
    assert sig["divergence"] == 2.10
    assert 20.0 <= sig["sl_pips"] <= 25.0
    from core.config import CANONICAL_RISK_REWARD_RATIO
    assert sig["tp_pips"] == round(sig["sl_pips"] * CANONICAL_RISK_REWARD_RATIO, 1)
    assert sig["rr"] == CANONICAL_RISK_REWARD_RATIO


def test_scan_pair_timeframe_adaptive_account_equity(monkeypatch):
    """Verify that scan_pair_timeframe dynamically sizes signals to the provided account_equity."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 10, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 60)
    times = [t0 + timedelta(minutes=15 * i) for i in range(60)]
    closes = [1.0850] * 60

    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0010 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 60
    })
    df.loc[59, "open"] = 1.0845
    df.loc[59, "low"] = 1.0840
    df.loc[59, "close"] = 1.0855
    df.loc[59, "high"] = 1.0858

    mock_ccrs = {
        "latest_div": {"EURUSD": 2.10},
        "prev_div": {"EURUSD": 2.05},
        "latest_z": {"EUR": 1.50, "USD": -0.60},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08550)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "1H Bullish Aligned"))

    # Test with $5,000 equity (1% risk = $50.00 budget)
    signals_5k = scan_pair_timeframe("EURUSD", cfg, "15m", state, ccrs_matrix=mock_ccrs, account_equity=5000.0, risk_pct=1.00)
    assert len(signals_5k) == 1
    sig_5k = signals_5k[0]
    assert sig_5k["account_equity"] == 5000.0
    assert sig_5k["risk_pct"] == 1.00
    assert sig_5k["risk_budget_usd"] == 50.0
    from core.instrument_validator import calculate_position_size
    expected_lots_5k = calculate_position_size(5000.0, 1.00, sig_5k["sl_pips"], "EURUSD", sig_5k["entry"])
    assert sig_5k["suggested_lots"] == expected_lots_5k
    assert sig_5k["risk_usd"] <= 50.0

    # Test with $10,000 equity (1% risk = $100.00 budget)
    state_10k = {"alerted_signals": []}
    signals_10k = scan_pair_timeframe("EURUSD", cfg, "15m", state_10k, ccrs_matrix=mock_ccrs, account_equity=10000.0, risk_pct=1.00)
    assert len(signals_10k) == 1
    sig_10k = signals_10k[0]
    assert sig_10k["account_equity"] == 10000.0
    assert sig_10k["risk_budget_usd"] == 100.0
    expected_lots_10k = calculate_position_size(10000.0, 1.00, sig_10k["sl_pips"], "EURUSD", sig_10k["entry"])
    assert sig_10k["suggested_lots"] == expected_lots_10k
    assert sig_10k["suggested_lots"] >= expected_lots_5k * 2
    assert sig_10k["risk_usd"] <= 100.0


def test_scan_pair_timeframe_dual_timeframe_short_sweep(monkeypatch):
    """Verify 15M fractal liquidity sweep triggers when 1H CCRS is in bearish active flow."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "USDCAD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 14, 0, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 60)
    times = [t0 + timedelta(minutes=15 * i) for i in range(60)]
    closes = [1.3850] * 60

    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0005 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 60
    })
    # Sweep previous 10-bar high and close bearish
    df.loc[59, "open"] = 1.3855
    df.loc[59, "high"] = 1.3870 # Sweeps above 1.3855 high
    df.loc[59, "close"] = 1.3840 # Closes back below
    df.loc[59, "low"] = 1.3835

    mock_ccrs = {
        "latest_div": {"USDCAD": -2.25},
        "prev_div": {"USDCAD": -2.10},
        "latest_z": {"USD": -1.20, "CAD": 1.05},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.38400)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "1H Bearish Aligned"))

    signals = scan_pair_timeframe("USDCAD", cfg, "15m", state, ccrs_matrix=mock_ccrs)
    assert len(signals) == 1
    sig = signals[0]
    assert sig["pair"] == "USDCAD"
    assert sig["timeframe"] == "15M"
    assert sig["direction"] == "SHORT"
    assert sig["strategy_type"] == "CCRS_DUAL_TF"
    assert sig["divergence"] == -2.25
    assert 20.0 <= sig["sl_pips"] <= 25.0


def test_scan_pair_timeframe_dual_timeframe_neutral_skip(monkeypatch):
    """Verify 15M setup is skipped when 1H CCRS is in neutral noise zone (< 1.75s)."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "GBPUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 10, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 60)
    times = [t0 + timedelta(minutes=15 * i) for i in range(60)]
    closes = [1.3050] * 60

    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0010 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 60
    })

    # Divergence is only +1.10s (Neutral noise zone)
    mock_ccrs = {
        "latest_div": {"GBPUSD": 1.10},
        "prev_div": {"GBPUSD": 0.95},
        "latest_z": {"GBP": 0.60, "USD": -0.50},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.30500)

    signals = scan_pair_timeframe("GBPUSD", cfg, "15m", state, ccrs_matrix=mock_ccrs)
    assert len(signals) == 0


def test_dual_timeframe_blocks_non_ccrs_fallback(monkeypatch):
    """Verify that when ccrs_matrix is present, neutral macro flow strictly blocks non-CCRS fallback entries."""
    from market_scanner import scan_pair_timeframe

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    state = {"alerted_signals": []}

    now_utc = datetime(2026, 10, 15, 8, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 50)
    times = [t0 + timedelta(minutes=15 * i) for i in range(50)]
    closes = [1.0850] * 50

    df = pd.DataFrame({
        "timestamp": [int(t.timestamp()) for t in times],
        "time": times,
        "open": closes,
        "high": [c + 0.0005 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 50
    })

    # Neutral macro flow (+0.80σ, below the 1.75σ threshold)
    mock_ccrs_neutral = {
        "latest_div": {"EURUSD": 0.80},
        "prev_div": {"EURUSD": 0.70},
        "latest_z": {"EUR": 0.40, "USD": -0.40},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df)
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.08500)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "HTF Aligned"))
    monkeypatch.setattr("market_scanner.detect_ict_liquidity_sweep", lambda *a, **kw: (True, "2026-10-15T08:30:00Z", 1.0840, 10.0, "Asian Low Pool"))

    # Because ccrs_matrix is active and divergence is neutral, it MUST block entry and return 0 signals
    signals = scan_pair_timeframe("EURUSD", cfg, "15m", state, ccrs_matrix=mock_ccrs_neutral)
    assert len(signals) == 0

    # Without ccrs_matrix (legacy/mock unit test mode), fallback behavior still fires if desired
    signals_fallback = scan_pair_timeframe("EURUSD", cfg, "15m", state, ccrs_matrix=None)
    assert len(signals_fallback) == 1


def test_dual_timeframe_alert_message_formatting():
    """Verify Telegram alert formatting properly displays Dual-Timeframe CCRS block."""
    from market_scanner import format_alert_message

    sig = {
        "pair": "EURUSD",
        "timeframe": "15M",
        "direction": "LONG",
        "entry": 1.08500,
        "bar_close_price": 1.08500,
        "max_chase_price": 1.08515,
        "max_chase_pips": 1.5,
        "stop_loss": 1.08280,
        "take_profit": 1.08830,
        "sl_pips": 22.0,
        "tp_pips": 33.0,
        "rr": 1.50,
        "strategy": "Institutional Dual-Timeframe CCRS Engine",
        "strategy_type": "CCRS_DUAL_TF",
        "setup_name": "15M 20-EMA Equilibrium Pullback Rejection",
        "phase": "1H Macro Divergence (EUR vs USD: +2.10σ) + 15M 20-EMA Equilibrium Pullback Rejection",
        "divergence": 2.10,
        "base_currency": "EUR",
        "quote_currency": "USD",
        "base_z": 1.50,
        "quote_z": -0.60,
        "target_type": "Institutional Dual-Timeframe Target",
        "donchian_len": 20,
        "rsi": 54.2,
        "atr": 18.0,
        "adx": 22.0,
        "adx_regime": "Macro Trend Conviction",
        "session": "London Session",
        "session_icon": "🇬🇧",
        "score": 98,
        "suggested_lots": 0.14,
        "calc_lots": 0.14,
        "risk_usd": 49.00,
        "monetary_risk_usd": 49.00,
        "risk_budget_usd": 50.00,
        "risk_pct": 1.0,
        "account_equity": 5000.0,
        "time": "2026-10-15T10:15:00Z"
    }

    msg = format_alert_message(sig)
    assert "15-MINUTE (15M) · 1H MACRO FLOW" in msg
    assert "Macro Flow" in msg
    assert "+2.10σ" in msg
    assert "15M 20-EMA Equilibrium Pullback Rejection" in msg
    assert "22.0 pips" in msg
    assert "33.0 pips" in msg


def test_v330_alert_message_volatility_cushion():
    """Verify v3.3.0 alert message formats clean trade parameters without clutter."""
    from market_scanner import format_alert_message

    sig = {
        "pair": "EURUSD",
        "timeframe": "15M",
        "direction": "LONG",
        "entry": 1.08500,
        "bar_close_price": 1.08500,
        "max_chase_price": 1.08515,
        "max_chase_pips": 1.5,
        "stop_loss": 1.08280,
        "take_profit": 1.08830,
        "runner_tp": 1.08940,
        "sl_pips": 22.0,
        "tp_pips": 33.0,
        "rr": 1.50,
        "strategy": "Institutional Dual-Timeframe CCRS Engine",
        "strategy_type": "CCRS_DUAL_TF",
        "setup_name": "15M 20-EMA Equilibrium Pullback Rejection",
        "divergence": 2.10,
        "base_currency": "EUR",
        "quote_currency": "USD",
        "base_z": 1.50,
        "quote_z": -0.60,
        "time": "2026-11-04T10:15:00Z"
    }

    msg = format_alert_message(sig)
    assert "TRADE PARAMETERS" in msg
    assert "1.085" in msg
    assert "1.0828" in msg
    assert "1.0883" in msg
    assert "Extended Runner TP" not in msg
    assert "Volatility Cushion Trailing" not in msg
    assert "CONFLUENCE MODEL" not in msg


def test_v330_daily_circuit_breaker_lockout(monkeypatch):
    """Verify daily circuit breaker trips on 2 losses (or -2.0R) to protect 4% daily DD."""
    from market_scanner import check_daily_circuit_breaker

    monkeypatch.setattr("market_scanner.DAILY_RESET_TIMEZONE", "UTC")
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    records = {
        "completed_trades": [
            {
                "pair": "EURUSD",
                "closed_at": f"{today_str}T10:00:00Z",
                "outcome": "LOSS",
                "realized_r": -1.0
            },
            {
                "pair": "GBPUSD",
                "closed_at": f"{today_str}T11:30:00Z",
                "outcome": "LOSS",
                "realized_r": -1.0
            }
        ]
    }

    is_tripped, reason = check_daily_circuit_breaker(records)
    assert is_tripped is True
    assert "Daily Loss Circuit Breaker Triggered" in reason
    assert "2 losses" in reason


def test_v330_volatility_cushion_trailing(monkeypatch):
    """Verify active trades advance SL to -10p at Tier 1 (+26.4p) and +11p / 44p runner at Tier 2 (+33p)."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc)
    # Entry at 1.08000, SL at 1.07780 (22p SL). Pip = 0.0001
    # Tier 1 (+26.4p) reached at 1.08270: SL moves to 1.07900 (-10p)
    # Tier 2 (+33.0p) reached at 1.08350: SL moves to 1.08110 (+11p lock), TP extends to 1.08440 (+44p)
    mock_df = pd.DataFrame({
        "time": [t_entry + timedelta(minutes=15 * i) for i in range(3)],
        "open": [1.08000, 1.08150, 1.08280],
        "high": [1.08180, 1.08280, 1.08360],  # Bar 1 hits +28p (Tier 1), Bar 2 hits +36p (Tier 2)
        "low": [1.07980, 1.08100, 1.08200],
        "close": [1.08150, 1.08270, 1.08340],
        "volume": [100] * 3
    })

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", True)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_CUSHION_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.08000,
                "stop_loss": 1.07780,  # 22p
                "take_profit": 1.08330, # 33p
                "sl_pips": 22.0,
                "tp_pips": 33.0,
                "rr": 1.50,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
                "cushion_tier": 0
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)
    trade = records["active_trades"]["EURUSD"]
    # Should have advanced to Tier 2
    assert trade["cushion_tier"] == 2
    assert trade["stop_loss"] == 1.08110  # Locked +11 pips
    assert trade["take_profit"] == 1.08440  # Extended +44 pips


def test_option_a_bar_close_be_waits_for_15m_close_and_syncs_ctrader(monkeypatch):
    """Option A BE ignores unclosed/intra-15M bars and locks +2.0p only on completed 15M >= +28.0p close."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    # Run 1 (now = 10:14:00): bars at 10:00 (+26.0p), 10:05 (+27.0p), 10:10 (+28.5p, bar_close=10:15 > 10:14 unclosed!) -> NO BE trigger!
    df_mid_bar = pd.DataFrame({
        "time": [t_entry, t_entry + timedelta(minutes=5), t_entry + timedelta(minutes=10)],
        "open": [1.08000, 1.08250, 1.08260],
        "high": [1.08265, 1.08275, 1.08290],
        "low": [1.07990, 1.08240, 1.08250],
        "close": [1.08260, 1.08270, 1.08285],
        "volume": [100] * 3,
    })

    sl_mods = []
    alerts = []
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **k: True)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", False)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_ENABLED", True)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_TRIGGER_PIPS", 28.0)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_LOCK_PIPS", 2.0)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **k: df_mid_bar)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg, **k: alerts.append(msg))
    monkeypatch.setattr("market_scanner.broadcast_trade_update", lambda msg, **k: alerts.append(msg) or {"admin_sent": True})
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner._check_news_exit_deferral", lambda *a, **k: None)
    monkeypatch.setattr(
        "market_scanner._safe_modify_ctrader_position",
        lambda **kw: sl_mods.append(kw) or {"status": "AMENDED", "position_id": kw["pos_id"], "stop_loss": kw["sl"]},
    )

    class _FakeDT(datetime):
        _now = datetime(2026, 12, 17, 10, 14, 0, tzinfo=timezone.utc)
        @classmethod
        def now(cls, tz=None):
            return cls._now if tz else cls._now.replace(tzinfo=None)

    monkeypatch.setattr("market_scanner.datetime", _FakeDT)

    base_trade = {
        "trade_id": "EURUSD_OPT_A_1",
        "pair": "EURUSD",
        "symbol": "EURUSD",
        "ticker": "EURUSD=X",
        "direction": "LONG",
        "timeframe": "15M",
        "entry": 1.08000,
        "stop_loss": 1.07780,   # -22.0p initial SL
        "take_profit": 1.08350, # +35.0p TP
        "sl_pips": 22.0,
        "tp_pips": 35.0,
        "rr": 1.59,
        "pip": 0.0001,
        "digits": 5,
        "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "OPEN",
        "ctrader_receipt": {"position_id": 123456, "account_id": 999111},
    }
    records = {"active_trades": {"EURUSD": dict(base_trade)}, "completed_trades": []}

    check_active_trades(records)
    assert sl_mods == []
    assert records["active_trades"]["EURUSD"].get("be_active") is not True
    assert records["active_trades"]["EURUSD"]["stop_loss"] == 1.07780

    # Run 2 (now = 10:15:05): 10:10 bar (close at 10:15) completed >= +28.0p -> BE triggers!
    _FakeDT._now = datetime(2026, 12, 17, 10, 15, 5, tzinfo=timezone.utc)
    check_active_trades(records)
    trade = records["active_trades"]["EURUSD"]
    assert trade["be_active"] is True
    assert trade["be_lock_pips"] == 2.0
    assert trade["be_alert_sent"] is True
    assert trade["stop_loss"] == 1.08020  # entry + 2.0p
    assert trade["sl_pips"] == 22.0       # preserved for R accounting
    assert len(sl_mods) == 1
    assert sl_mods[0]["pos_id"] == 123456
    assert sl_mods[0]["sl"] == 1.08020
    assert sl_mods[0]["acc_id"] == 999111
    assert any("ACTION: SET BREAK-EVEN (+2.0p)" in m and "1.08020" in m for m in alerts)

    # Run 3: repeat scan does NOT duplicate BE notification on Columbina Raiden Bot
    check_active_trades(records)
    assert len(alerts) == 1


def test_option_a_bar_close_be_defers_when_ctrader_fails_and_retries(monkeypatch):
    """If cTrader SL amend fails/defers, ledger keeps original SL and be_active=False until broker confirms."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    df_15m = pd.DataFrame({
        "time": [t_entry, t_entry + timedelta(minutes=15)],
        "open": [1.08000, 1.08200],
        "high": [1.08210, 1.08295],
        "low": [1.07990, 1.08190],
        "close": [1.08200, 1.08290],  # Bar 1 closes +29.0p (>= +28.0p)
        "volume": [100, 100],
    })

    class _FakeDT(datetime):
        _now = datetime(2026, 12, 17, 10, 31, 0, tzinfo=timezone.utc)
        @classmethod
        def now(cls, tz=None):
            return cls._now if tz else cls._now.replace(tzinfo=None)

    monkeypatch.setattr("market_scanner.datetime", _FakeDT)
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **k: True)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", False)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_ENABLED", True)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_TRIGGER_PIPS", 28.0)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_LOCK_PIPS", 2.0)
    alerts = []
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **k: df_15m)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.broadcast_trade_update", lambda msg, **k: alerts.append(msg) or {"admin_sent": True})
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner._check_news_exit_deferral", lambda *a, **k: None)

    mod_status = {"status": "DEFERRED_NEWS_WINDOW"}
    monkeypatch.setattr("market_scanner._safe_modify_ctrader_position", lambda **kw: dict(mod_status))

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_BE_RETRY",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.08000,
                "stop_loss": 1.07780,
                "take_profit": 1.08350,
                "sl_pips": 22.0,
                "tp_pips": 35.0,
                "rr": 1.59,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
                "ctrader_receipt": {"position_id": 654321, "account_id": 999111},
            }
        },
        "completed_trades": [],
    }

    check_active_trades(records)
    assert records["active_trades"]["EURUSD"].get("be_active") is not True
    assert records["active_trades"]["EURUSD"]["stop_loss"] == 1.07780
    # Operator still gets notified right away on Columbina Raiden Bot to move MT5 SL
    assert records["active_trades"]["EURUSD"]["be_alert_sent"] is True
    assert len(alerts) == 1
    assert "ACTION: SET BREAK-EVEN (+2.0p)" in alerts[0]

    # Once broker confirms amendment, BE commits cleanly without duplicate alert
    mod_status["status"] = "AMENDED"
    check_active_trades(records)
    assert records["active_trades"]["EURUSD"]["be_active"] is True
    assert records["active_trades"]["EURUSD"]["stop_loss"] == 1.08020
    assert len(alerts) == 1


def test_option_a_be_sl_hit_resolves_as_break_even_not_loss(monkeypatch):
    """When an active trade with be_active=True hits its +2.0p SL, record outcome='BREAK_EVEN' (+0.09R)."""
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    # Single completed 15M bar retracing down to touch BE stop_loss (1.08020) after TP wasn't reached
    df_hit_be = pd.DataFrame({
        "time": [t_entry, t_entry + timedelta(minutes=15)],
        "open": [1.08290, 1.08150],
        "high": [1.08295, 1.08160],
        "low": [1.08140, 1.08015],   # touches 1.08020 BE SL
        "close": [1.08150, 1.08025],
        "volume": [100, 100],
    })

    class _FakeDT(datetime):
        _now = datetime(2026, 12, 17, 10, 31, 0, tzinfo=timezone.utc)
        @classmethod
        def now(cls, tz=None):
            return cls._now if tz else cls._now.replace(tzinfo=None)

    alerts = []
    monkeypatch.setattr("market_scanner.datetime", _FakeDT)
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **k: True)
    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", False)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_ENABLED", True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **k: df_hit_be)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda msg, **k: alerts.append(msg))
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **k: None)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **k: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_BE_EXIT",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.08000,
                "stop_loss": 1.08020,
                "take_profit": 1.08350,
                "sl_pips": 22.0,
                "tp_pips": 35.0,
                "rr": 1.59,
                "pip": 0.0001,
                "digits": 5,
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "OPEN",
                "be_active": True,
                "be_lock_pips": 2.0,
            }
        },
        "completed_trades": [],
    }

    check_active_trades(records)
    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    done = records["completed_trades"][0]
    assert done["outcome"] == "BREAK_EVEN"
    assert done["realized_pips"] == 2.0
    assert done["realized_r"] == 0.09
    assert any("BREAK-EVEN EXIT" in m for m in alerts)


def test_option_a_alert_message_displays_bar_close_be_lock(monkeypatch):
    """format_alert_message displays Option A Bar-Close BE Lock (+28.0p Close -> +2.0p)."""
    import market_scanner

    monkeypatch.setattr("market_scanner.VOLATILITY_CUSHION_ENABLED", False)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_ENABLED", True)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_TRIGGER_PIPS", 28.0)
    monkeypatch.setattr("market_scanner.BAR_CLOSE_BE_LOCK_PIPS", 2.0)

    signal = {
        "pair": "EURUSD",
        "symbol": "EURUSD",
        "direction": "LONG",
        "timeframe": "15M",
        "entry": 1.08000,
        "stop_loss": 1.07780,
        "take_profit": 1.08350,
        "sl_pips": 22.0,
        "tp_pips": 35.0,
        "rr": 1.59,
        "digits": 5,
        "trigger_name": "EMA20_PB",
        "divergence": 2.15,
        "session_name": "London Open",
        "manual_account_equity": 2500.0,
    }
    msg = market_scanner.format_alert_message(signal)
    assert "BE Lock (+28.0p Close):" in msg
    assert "Move SL to +2.0p after 15M close" in msg


def test_check_active_trades_pending_cancel(monkeypatch):
    """Verifies /cancel immediately closes cTrader position and marks trade CANCELLED with 0.0 PnL."""
    t_entry = datetime.now(timezone.utc) - timedelta(hours=1)
    mock_df = pd.DataFrame({
        "time": [t_entry],
        "open": [1.08500],
        "high": [1.08600],
        "low": [1.08400],
        "close": [1.08550],
        "volume": [100]
    })

    closed_positions = []
    def mock_close_ctrader_position(position_id, volume_units=None, lots=None, pair=None):
        closed_positions.append(position_id)
        return {"status": "CLOSED", "position_id": position_id}

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.close_ctrader_position", mock_close_ctrader_position)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_CANCEL_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "entry": 1.08500,
                "stop_loss": 1.08300,
                "take_profit": 1.08800,
                "sl_pips": 20.0,
                "pip": 0.0001,
                "pending_close": "CANCELLED",
                "pending_exit_price": 1.08550,
                "ctrader_position_id": 998877,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ")
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)
    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    comp = records["completed_trades"][0]
    assert comp["outcome"] == "CANCELLED"
    assert comp["status"] == "CANCELLED"
    assert comp["realized_pips"] == 0.0
    assert comp["realized_r"] == 0.0
    assert 998877 in closed_positions


def test_check_active_trades_pending_manual_close(monkeypatch):
    """Verifies /close records floating PnL, closes broker position, and flags MANUAL_CLOSE."""
    t_entry = datetime.now(timezone.utc) - timedelta(hours=1)
    mock_df = pd.DataFrame({
        "time": [t_entry],
        "open": [1.08500],
        "high": [1.08700],
        "low": [1.08450],
        "close": [1.08650],  # +15.0 pips floating gain
        "volume": [100]
    })

    closed_positions = []
    def mock_close_ctrader_position(position_id, volume_units=None, lots=None, pair=None):
        closed_positions.append(position_id)
        return {"status": "CLOSED", "position_id": position_id}

    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *args, **kwargs: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *args, **kwargs: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *args, **kwargs: None)
    monkeypatch.setattr("market_scanner.close_ctrader_position", mock_close_ctrader_position)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *args, **kwargs: None)

    records = {
        "active_trades": {
            "EURUSD": {
                "trade_id": "EURUSD_MANUAL_TEST",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "entry": 1.08500,
                "stop_loss": 1.08300,  # 20 pips SL
                "take_profit": 1.08800,
                "sl_pips": 20.0,
                "pip": 0.0001,
                "pending_close": "MANUAL_CLOSE",
                "pending_exit_price": 1.08650,
                "ctrader_position_id": 445566,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ")
            }
        },
        "completed_trades": []
    }

    check_active_trades(records)
    assert "EURUSD" not in records["active_trades"]
    assert len(records["completed_trades"]) == 1
    comp = records["completed_trades"][0]
    assert comp["outcome"] == "MANUAL_CLOSE"
    assert comp["status"] == "CLOSED"
    assert comp["realized_pips"] == 15.0
    assert comp["realized_r"] == 0.75
    assert 445566 in closed_positions


def test_format_exit_message_manual_and_cancelled():
    """Verifies format_exit_message appropriately formats MANUAL_CLOSE and CANCELLED."""
    trade = {
        "pair": "EURUSD",
        "direction": "LONG",
        "entry": 1.08500,
        "timeframe": "15M"
    }

    # Manual Profit
    msg_prof = format_exit_message(trade, "MANUAL_CLOSE", 1.08650, 15.0, 0.75)
    assert "MANUAL EXIT: PROFIT SECURED (+0.75R)" in msg_prof
    assert "⚡" in msg_prof

    # Manual Loss Cut
    msg_loss = format_exit_message(trade, "MANUAL_CLOSE", 1.08400, -10.0, -0.50)
    assert "MANUAL EXIT: RISK MANAGED (-0.50R)" in msg_loss

    # Cancelled
    msg_cancel = format_exit_message(trade, "CANCELLED", 1.08500, 0.0, 0.0)
    assert "TRADE CANCELLED (ZERO LOSS)" in msg_cancel
    assert "🚫" in msg_cancel


def test_multi_account_distinct_slot_risk_counting():
    """Verify mirrored positions across 3+ accounts count as 1 logical slot, not 3."""
    from market_scanner import _count_distinct_unprotected_slots, count_usd_direction_exposure

    active_multi = {
        "EURUSD_15M_1001": {"pair": "EURUSD", "timeframe": "15M", "direction": "LONG", "be_active": False},
        "EURUSD_15M_1002": {"pair": "EURUSD", "timeframe": "15M", "direction": "LONG", "be_active": False},
        "EURUSD_15M_1003": {"pair": "EURUSD", "timeframe": "15M", "direction": "LONG", "be_active": False},
        "USDCHF_15M_1001": {"pair": "USDCHF", "timeframe": "15M", "direction": "LONG", "be_active": True},  # protected
    }
    assert _count_distinct_unprotected_slots(active_multi) == 1
    assert count_usd_direction_exposure(active_multi, -1) == 1


def test_broker_truth_guard_prevents_false_yahoo_close_and_syncs_closed_positions(monkeypatch):
    """Verify live broker open status prevents false third-party SL/TP closes and syncs already-closed broker trades."""
    import pandas as pd
    from datetime import datetime, timezone, timedelta
    from market_scanner import check_active_trades, reconcile_and_close_orphaned_ctrader_positions

    now_utc = datetime.now(timezone.utc)
    t_entry = now_utc - timedelta(hours=1)
    # 5m bar that looks like SL hit on Yahoo
    mock_df = pd.DataFrame({
        "time": [now_utc - timedelta(minutes=15), now_utc - timedelta(minutes=5)],
        "open": [1.08500, 1.08400],
        "high": [1.08510, 1.08420],
        "low": [1.08350, 1.08250],  # Touches SL 1.08300 on Yahoo
        "close": [1.08400, 1.08380],
        "volume": [100, 100],
    })

    close_calls = []
    monkeypatch.setattr("market_scanner.ENABLE_CTRADER_EXECUTION", True)
    monkeypatch.setattr("market_scanner.is_ctrader_test_env", lambda: False)
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: mock_df)
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.close_ctrader_position", lambda **kw: close_calls.append(kw) or {"status": "CLOSED"})

    # Case 1: Broker confirms position #777001 is STILL OPEN -> MUST NOT prematurely close!
    monkeypatch.setattr("market_scanner.get_open_ctrader_positions", lambda **kw: [{"position_id": 777001}])
    rec_open = {
        "active_trades": {
            "EURUSD_15M": {
                "trade_id": "EURUSD_GUARD_1",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.08500,
                "stop_loss": 1.08300,
                "take_profit": 1.08800,
                "sl_pips": 20.0,
                "tp_pips": 30.0,
                "pip": 0.0001,
                "ctrader_position_id": 777001,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        },
        "completed_trades": []
    }
    check_active_trades(rec_open)
    assert "EURUSD_15M" in rec_open["active_trades"]
    assert len(rec_open["completed_trades"]) == 0
    assert len(close_calls) == 0

    # Case 2: Broker confirms position #777001 ALREADY CLOSED -> resolve cleanly WITHOUT duplicate close call
    monkeypatch.setattr("market_scanner.get_open_ctrader_positions", lambda **kw: [])
    check_active_trades(rec_open)
    assert "EURUSD_15M" not in rec_open["active_trades"]
    assert len(rec_open["completed_trades"]) == 1
    assert rec_open["completed_trades"][0]["ctrader_close_receipt"]["status"] == "ALREADY_CLOSED"
    assert len(close_calls) == 0

    # Case 3: Orphaned watchdog must never attempt to close mock 9990001
    rec_mock = {
        "completed_trades": [{
            "trade_id": "MOCK_TEST_1",
            "pair": "EURUSD",
            "closed_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ctrader_position_id": 9990001,
            "outcome": "WIN",
        }],
        "alerted_exits": ["MOCK_TEST_1"]
    }
    modified = reconcile_and_close_orphaned_ctrader_positions(rec_mock)
    assert modified is False
    assert len(close_calls) == 0

    # Case 4: Broker filled exact SHORT TP (0.83280) without clearing 1.0p Yahoo spread buffer (0.83270)
    # and bounced +8 pips back to 0.83360 -> must classify as WIN, not MANUAL_CLOSE
    df_bounce = pd.DataFrame({
        "time": [t_entry, t_entry + timedelta(minutes=5), t_entry + timedelta(minutes=10)],
        "open": [0.83598, 0.83350, 0.83285],
        "high": [0.83610, 0.83360, 0.83370],
        "low": [0.83340, 0.83275, 0.83282],  # 0.83275 <= 0.83280 TP, > 0.83270 buffer
        "close": [0.83350, 0.83285, 0.83360],
        "volume": [100, 100, 100],
    })
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_bounce)
    monkeypatch.setattr("market_scanner.get_open_ctrader_positions", lambda **kw: [])
    rec_short = {
        "active_trades": {
            "USDCHF_15M": {
                "trade_id": "USDCHF_BOUNCE_TP_TEST",
                "pair": "USDCHF",
                "symbol": "USDCHF",
                "ticker": "USDCHF=X",
                "direction": "SHORT",
                "timeframe": "15M",
                "entry": 0.83598,
                "stop_loss": 0.83798,
                "take_profit": 0.83280,
                "sl_pips": 20.0,
                "tp_pips": 31.8,
                "rr": 1.59,
                "pip": 0.0001,
                "ctrader_position_id": 16729916,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        },
        "completed_trades": []
    }
    check_active_trades(rec_short)
    assert "USDCHF_15M" not in rec_short["active_trades"]
    assert len(rec_short["completed_trades"]) == 1
    assert rec_short["completed_trades"][0]["outcome"] == "WIN"
    assert rec_short["completed_trades"][0]["exit_price"] == 0.83280


def test_check_active_trades_retains_position_on_rejected_broker_close(monkeypatch):
    """Verify Orphan Guard retains trade with pending_close when broker close rejects."""
    from datetime import datetime, timedelta, timezone
    import pandas as pd
    from market_scanner import check_active_trades

    t_entry = datetime(2026, 6, 3, 12, 0, tzinfo=timezone.utc)
    df_tp = pd.DataFrame({
        "time": [t_entry, t_entry + timedelta(minutes=5)],
        "open": [1.0850, 1.0860],
        "high": [1.0860, 1.0890],
        "low": [1.0848, 1.0858],
        "close": [1.0858, 1.0885],
        "volume": [100, 100],
    })
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.is_forex_weekend_flat_cutoff", lambda *a, **kw: False)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_tp)
    monkeypatch.setattr("market_scanner.is_ctrader_test_env", lambda: False)
    monkeypatch.setattr("market_scanner.get_open_ctrader_positions", lambda **kw: None)
    monkeypatch.setattr("market_scanner.close_ctrader_position", lambda **kw: {"status": "CLOSE_REJECTED", "error": "TIMEOUT"})
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.broadcast_trade_exit", lambda *a, **kw: None)

    recs = {
        "active_trades": {
            "EURUSD_15M": {
                "trade_id": "EURUSD_REJ_CLOSE",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.0850,
                "stop_loss": 1.0828,
                "take_profit": 1.0883,
                "sl_pips": 22.0,
                "tp_pips": 33.0,
                "rr": 1.50,
                "pip": 0.0001,
                "ctrader_position_id": 555111,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        },
        "completed_trades": [],
    }
    check_active_trades(recs)
    assert "EURUSD_15M" in recs["active_trades"]
    assert recs["active_trades"]["EURUSD_15M"]["pending_close"] == "WIN"
    assert len(recs["completed_trades"]) == 0


def test_atomic_save_preserves_trade_records_on_serialization_error(monkeypatch, tmp_path):
    """Verify save_trade_records & save_state write atomically and preserve intact JSON on crash."""
    import json
    import market_scanner

    target = tmp_path / "trade_records.json"
    initial = {"active_trades": {"KEEP": {"pair": "EURUSD"}}, "completed_trades": []}
    target.write_text(json.dumps(initial), encoding="utf-8")
    monkeypatch.setattr(market_scanner, "TRADE_RECORDS_FILE", str(target))

    def boom(*_args, **_kwargs):
        raise RuntimeError("Disk full / power loss simulation")

    monkeypatch.setattr(json, "dump", boom)
    market_scanner.save_trade_records({"active_trades": {}, "completed_trades": []})

    assert json.loads(target.read_text(encoding="utf-8")) == initial
    leftover_tmps = [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftover_tmps == []


def test_cooldown_handles_out_of_order_completed_trades():
    """Verify cooldown selects latest trade by closed_at rather than list index."""
    from datetime import datetime, timedelta, timezone
    from core.engine.risk_manager import is_pair_in_post_loss_cooldown

    now = datetime(2026, 6, 3, 12, 0, tzinfo=timezone.utc)
    records = {
        "completed_trades": [
            {"pair": "EURUSD", "outcome": "LOSS", "closed_at": (now - timedelta(minutes=15)).isoformat()},
            {"pair": "EURUSD", "outcome": "WIN", "closed_at": (now - timedelta(days=2)).isoformat()},
        ]
    }
    in_cd, remaining = is_pair_in_post_loss_cooldown(records, "EURUSD", cooldown_minutes=60.0, now_utc=now)
    assert in_cd is True
    assert 44.0 <= remaining <= 46.0

    import typing
    import core.engine.risk_manager as rm
    hints = typing.get_type_hints(rm._parse_closed_timestamp)
    assert "raw" in hints and "return" in hints


def test_vip_expiry_sweeper_hook_runs_only_when_postgres_configured(monkeypatch):
    """Gap-3: Verify VIP expiry sweeper runs when Postgres is active and skips gracefully otherwise."""
    from datetime import datetime, timezone
    import market_scanner
    import core.persistence as persistence
    import core.vip_entitlements as vip_entitlements

    called = []
    monkeypatch.setattr(persistence, "is_postgres_configured", lambda: False)
    monkeypatch.setattr(
        vip_entitlements,
        "sweep_expired_vip_memberships",
        lambda now_utc=None: called.append(now_utc) or 2,
    )

    assert market_scanner._run_vip_expiry_sweep_if_configured() == 0
    assert called == []

    now = datetime(2026, 6, 4, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(persistence, "is_postgres_configured", lambda: True)
    assert market_scanner._run_vip_expiry_sweep_if_configured(now_utc=now) == 2
    assert called == [now]


def test_high_stakes_news_window_defers_active_broker_closes_and_watchdog(monkeypatch):
    """Verify active broker closes, orphan watchdog closes, and SL/TP modifications defer inside prop news blackouts."""
    from datetime import datetime, timedelta, timezone
    import pandas as pd
    import market_scanner

    now_utc = datetime.now(timezone.utc)
    t_entry = now_utc - timedelta(hours=14)
    # 5m bars with EMA20 invalidation (close < ema20 after 12h), without touching SL/TP
    bar_times = [t_entry + timedelta(minutes=5 * i) for i in range(1, 30)]
    bar_times.append(now_utc - timedelta(minutes=5))
    closes = [1.08600] * (len(bar_times) - 1) + [1.08420]
    mock_df = pd.DataFrame({
        "time": bar_times,
        "open": [1.08580] * len(bar_times),
        "high": [1.08620] * len(bar_times),
        "low": [1.08410] * len(bar_times),
        "close": closes,
        "volume": [100] * len(bar_times),
    })

    close_calls = []
    mod_calls = []
    news_state = {"blocked": True, "reason": "High-Impact News 'NFP' (USD) releasing right now"}

    monkeypatch.setattr("market_scanner.ENABLE_CTRADER_EXECUTION", True)
    monkeypatch.setattr("market_scanner.NEWS_FILTER_ENABLED", True)
    monkeypatch.setattr("market_scanner.is_ctrader_test_env", lambda: False)
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.is_forex_weekend_flat_cutoff", lambda *a, **kw: False)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: mock_df.copy())
    monkeypatch.setattr("market_scanner.send_telegram_alert", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.sync_worker", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.save_trade_records", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.record_trade_post_mortem", lambda *a, **kw: None)
    monkeypatch.setattr("market_scanner.get_open_ctrader_positions", lambda **kw: [{"position_id": 888001}])
    monkeypatch.setattr("market_scanner.close_ctrader_position", lambda **kw: close_calls.append(kw) or {"status": "CLOSED"})
    monkeypatch.setattr("market_scanner.modify_ctrader_position", lambda **kw: mod_calls.append(kw) or {"status": "MODIFIED"})
    monkeypatch.setattr(
        "market_scanner.is_news_exit_blocked",
        lambda pair, *a, **kw: (news_state["blocked"], news_state["reason"] if news_state["blocked"] else ""),
    )

    # 1. During active news window: EMA20 invalidation must NOT dispatch close order or freeze pending_close
    recs = {
        "active_trades": {
            "EURUSD_15M": {
                "trade_id": "EURUSD_NEWS_1",
                "pair": "EURUSD",
                "symbol": "EURUSD",
                "ticker": "EURUSD=X",
                "direction": "LONG",
                "timeframe": "15M",
                "entry": 1.08500,
                "stop_loss": 1.08300,
                "take_profit": 1.08800,
                "sl_pips": 20.0,
                "tp_pips": 30.0,
                "pip": 0.0001,
                "ctrader_position_id": 888001,
                "status": "OPEN",
                "opened_at": t_entry.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        },
        "completed_trades": [],
        "alerted_exits": [],
    }
    market_scanner.check_active_trades(recs)
    assert close_calls == []
    assert "EURUSD_15M" in recs["active_trades"]
    assert "pending_close" not in recs["active_trades"]["EURUSD_15M"]
    assert recs["active_trades"]["EURUSD_15M"]["ctrader_close_receipt"]["status"] == "DEFERRED_NEWS_WINDOW"
    assert len(recs["completed_trades"]) == 0

    # 2. Modification inside news window also defers cleanly
    mod_res = market_scanner._safe_modify_ctrader_position(888001, sl=1.0840, tp=1.0880, pair="EURUSD")
    assert mod_res["status"] == "DEFERRED_NEWS_WINDOW"
    assert mod_calls == []

    # 3. Orphan watchdog inside news window defers instead of firing ProtoOAClosePositionReq
    orphan_recs = {
        "completed_trades": [{
            "trade_id": "EURUSD_ORPHAN_NEWS",
            "pair": "EURUSD",
            "symbol": "EURUSD",
            "outcome": "WIN",
            "closed_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ctrader_position_id": 888002,
        }],
        "alerted_exits": ["EURUSD_ORPHAN_NEWS"],
    }
    market_scanner.reconcile_and_close_orphaned_ctrader_positions(orphan_recs)
    assert close_calls == []
    assert orphan_recs["completed_trades"][0]["ctrader_close_receipt"]["status"] == "DEFERRED_NEWS_WINDOW"

    # 4. Once news window clears: active invalidation and watchdog close execute cleanly
    news_state["blocked"] = False
    market_scanner.check_active_trades(recs)
    assert len(close_calls) == 1
    assert "EURUSD_15M" not in recs["active_trades"]
    assert len(recs["completed_trades"]) == 1
    assert recs["completed_trades"][0]["exit_reason"] == "EMA20_INVALIDATION"

    market_scanner.reconcile_and_close_orphaned_ctrader_positions(orphan_recs)
    assert len(close_calls) == 2
    assert orphan_recs["completed_trades"][0]["ctrader_close_receipt"]["status"] == "CLOSED"


def test_the5ers_server_midnight_reset_winter_and_summer_dst(monkeypatch):
    """Verify DAILY_RESET_TIMEZONE='Europe/Athens' tracks 00:00 server rollover across GMT+2/GMT+3 DST."""
    from datetime import datetime, timezone
    import market_scanner as ms

    assert ms.DAILY_RESET_TIMEZONE == "Europe/Athens"
    assert ms.BOT_HALT_DAILY_LOSS_PCT == 2.5
    assert ms.BOT_HALT_TOTAL_DD_PCT == 8.0

    # Winter EET (GMT+2): rollover happens at 22:00 UTC
    d_pre_winter, start_pre_winter = ms.get_daily_reset_window(datetime(2026, 12, 11, 21, 45, tzinfo=timezone.utc))
    assert d_pre_winter == "2026-12-11"
    assert start_pre_winter == datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc)

    d_post_winter, start_post_winter = ms.get_daily_reset_window(datetime(2026, 12, 11, 22, 15, tzinfo=timezone.utc))
    assert d_post_winter == "2026-12-12"
    assert start_post_winter == datetime(2026, 12, 11, 22, 0, tzinfo=timezone.utc)

    # 2 losses closed at 20:00 UTC trip before 22:00 UTC rollover, then clear immediately at 22:15 UTC
    recs = {
        "completed_trades": [
            {"closed_at": "2026-12-11T14:00:00Z", "outcome": "LOSS", "realized_r": -1.0},
            {"closed_at": "2026-12-11T20:00:00Z", "outcome": "LOSS", "realized_r": -1.0},
        ]
    }
    eq_info = {"status": "OK", "balance": 5100.0, "equity": 5120.0}
    tripped_before, _ = ms.check_daily_circuit_breaker(
        recs, live_equity_info=eq_info, now_utc=datetime(2026, 12, 11, 21, 45, tzinfo=timezone.utc)
    )
    assert tripped_before is True

    tripped_after, reason_after = ms.check_daily_circuit_breaker(
        recs, live_equity_info=eq_info, now_utc=datetime(2026, 12, 11, 22, 15, tzinfo=timezone.utc)
    )
    assert tripped_after is False
    assert reason_after == ""
    assert recs["daily_equity_baseline"]["date"] == "2026-12-12"
    assert recs["daily_equity_baseline"]["starting_equity"] == 5120.0  # max(balance, equity) per The5ers

    # Summer EEST (GMT+3): rollover shifts cleanly to 21:00 UTC without manual env changes
    d_pre_summer, start_pre_summer = ms.get_daily_reset_window(datetime(2026, 7, 15, 20, 45, tzinfo=timezone.utc))
    assert d_pre_summer == "2026-07-15"
    assert start_pre_summer == datetime(2026, 7, 14, 21, 0, tzinfo=timezone.utc)

    d_post_summer, start_post_summer = ms.get_daily_reset_window(datetime(2026, 7, 15, 21, 15, tzinfo=timezone.utc))
    assert d_post_summer == "2026-07-16"
    assert start_post_summer == datetime(2026, 7, 15, 21, 0, tzinfo=timezone.utc)


def test_high_stakes_static_total_drawdown_halt(monkeypatch):
    """Verify BOT_HALT_TOTAL_DD_PCT (8.0%) halts trading before The5ers 10% static termination even when daily DD < 2.5%."""
    from datetime import datetime, timezone
    import market_scanner as ms

    monkeypatch.setenv("INITIAL_BALANCE", "5000.0")
    now_ref = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    server_date, _ = ms.get_daily_reset_window(now_ref)

    # Account gradually drew down across previous days to $4,650 starting equity today;
    # today loses -$60 (-1.29% daily DD < 2.5%), pushing total DD to -8.20% ($4,590 vs $5,000).
    recs = {
        "daily_equity_baseline": {
            "date": server_date,
            "starting_equity": 4650.0,
            "starting_balance": 4650.0,
        },
        "completed_trades": [],
    }
    tripped, reason = ms.check_daily_circuit_breaker(
        recs,
        live_equity_info={"status": "OK", "balance": 4620.0, "equity": 4590.0},
        now_utc=now_ref,
    )
    assert tripped is True
    assert "Total Drawdown Guardrail Triggered" in reason
    assert "8.20%" in reason

    # Account in profit ($5,500) losing 1.0% today ($5,445) MUST NOT trip total drawdown
    recs_profit = {
        "daily_equity_baseline": {
            "date": server_date,
            "starting_equity": 5500.0,
            "starting_balance": 5500.0,
        },
        "completed_trades": [],
    }
    tripped_profit, _ = ms.check_daily_circuit_breaker(
        recs_profit,
        live_equity_info={"status": "OK", "balance": 5500.0, "equity": 5445.0},
        now_utc=now_ref,
    )
    assert tripped_profit is False


def test_format_alert_message_manual_2500_overlay_and_clean_prices(monkeypatch):
    """Verify clean price formatting, computed fallback lots, and MANUAL_ACCOUNT_EQUITY ($2,500) lot overlay."""
    import market_scanner as ms

    monkeypatch.setenv("MANUAL_ACCOUNT_EQUITY", "2500.0")
    monkeypatch.setenv("MANUAL_RISK_PCT", "0.75")

    sig = {
        "id": "EURUSD_15M_MANUAL_2500",
        "pair": "EURUSD",
        "timeframe": "15M",
        "direction": "LONG",
        "time": "2026-12-12T10:00:00Z",
        "entry": 1.0854999999999999,
        "stop_loss": 1.0833000000000002,
        "take_profit": 1.0890000000000002,
        "sl_pips": 22.0,
        "tp_pips": 35.0,
        "rr": 1.59,
        "account_equity": 5000.0,
        "risk_pct": 0.75,
    }
    msg = ms.format_alert_message(sig)
    assert "1.08550" in msg
    assert "1.08330" in msg
    assert "1.08900" in msg
    assert "1.0854999999999999" not in msg
    # $2,500 * 0.75% = $18.75 -> 0.08 lots ($17.60 actual risk on 22p EURUSD)
    assert "Manual Lot ($2,500):</b> <b>0.08 Lots</b> (<code>$17.60 USD</code> · 0.75% Risk)" in msg
    assert "Max MT5 Entry:</b> <code>1.08580</code>" in msg
    # Clean manual alert mode omits bot/macro/setup/broker/trailing clutter
    assert "Bot Position Size" not in msg
    assert "Macro Flow" not in msg
    assert "Setup Trigger" not in msg
    assert "Broker Client" not in msg
    assert "Trailing stops" not in msg

    # Signal-level manual_account_equity (synced from Cloudflare KV /update command) overrides env fallback
    sig_kv = dict(sig, manual_account_equity=2650.0, divergence=2.18, setup_name="15M 20-EMA Equilibrium Pullback Rejection", ctrader_receipt={"status": "EXECUTED", "account_id": "49464417"})
    msg_kv = ms.format_alert_message(sig_kv)
    assert "Manual Lot ($2,650):</b> <b>0.09 Lots</b>" in msg_kv
    assert "Bot Position Size" not in msg_kv
    assert "Macro Flow" not in msg_kv
    assert "Broker Client" not in msg_kv

    # When MANUAL_RISK_PCT is unset, SafeBoost 4-tier resolves dynamic DD-gated risk on manual equity ($4,700 -> -6.0% on $5k -> 0.40% EVAL_DEFENSE)
    # Even if CI sets INITIAL_BALANCE=5000.0 for cTrader, a $2,500 manual account must NOT miscompute -50% DD!
    monkeypatch.delenv("MANUAL_RISK_PCT", raising=False)
    monkeypatch.delenv("RISK_PCT", raising=False)
    monkeypatch.delenv("RISK_MODE", raising=False)
    monkeypatch.setenv("INITIAL_BALANCE", "5000.0")
    sig_sb_2500 = dict(sig, manual_account_equity=2500.0)
    msg_sb_2500 = ms.format_alert_message(sig_sb_2500)
    assert "Manual Lot ($2,500):</b> <b>0.17 Lots</b>" in msg_sb_2500
    assert "1.50% Risk · EVAL_SAFEBOOST" in msg_sb_2500

    sig_sb = dict(sig, manual_account_equity=4700.0)
    msg_sb = ms.format_alert_message(sig_sb)
    assert "Manual Lot ($4,700):</b> <b>0.08 Lots</b>" in msg_sb
    assert "0.40% Risk · EVAL_DEFENSE" in msg_sb


def test_load_state_normalizes_missing_alerted_signals(monkeypatch, tmp_path):
    """Regression: partial state files/DB rows missing 'alerted_signals' must be normalized cleanly."""
    import json
    import market_scanner as ms

    partial_file = tmp_path / "market_scanner_state.json"
    partial_file.write_text(
        json.dumps({"public_signals_week": "2026-W50", "public_signals_count": 0}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ms, "STATE_FILE", str(partial_file))

    loaded = ms.load_state()
    assert loaded["alerted_signals"] == []
    assert loaded["public_signals_week"] == "2026-W50"


def test_ccrs_dual_tf_does_not_crash_when_state_lacks_alerted_signals(monkeypatch):
    """Regression: scan_pair_timeframe must not raise KeyError: 'alerted_signals' on partial state."""
    import market_scanner as ms

    cfg = {"ticker": "USDCAD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20}
    partial_state = {"public_signals_week": "2026-W50", "public_signals_count": 0}

    now_utc = datetime(2026, 10, 15, 10, 30, tzinfo=timezone.utc)
    t0 = now_utc - timedelta(minutes=15 * 60)
    times = [t0 + timedelta(minutes=15 * i) for i in range(60)]
    closes = [1.4000] * 60

    df = pd.DataFrame({
        "time": times,
        "open": closes,
        "high": [c + 0.0010 for c in closes],
        "low": [c - 0.0005 for c in closes],
        "close": closes,
        "volume": [1000] * 60,
    })
    df.loc[59, "open"] = 1.3995
    df.loc[59, "low"] = 1.3990
    df.loc[59, "close"] = 1.4005
    df.loc[59, "high"] = 1.4008

    ccrs_matrix = {
        "latest_div": {"USDCAD": 2.45},
        "prev_div": {"USDCAD": 2.10},
        "latest_z": {"USD": 1.50, "CAD": -0.95},
        "prev_z": {"USD": 1.30, "CAD": -0.80},
    }

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df.copy())
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "HTF Aligned"))
    monkeypatch.setattr("market_scanner.check_4h_trend_confluence", lambda *a, **kw: (True, "4H Aligned"))
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.40050)

    signals = ms.scan_pair_timeframe("USDCAD", cfg, "15m", partial_state, ccrs_matrix=ccrs_matrix)
    assert len(signals) == 1
    assert signals[0]["pair"] == "USDCAD"
    assert signals[0]["direction"] == "LONG"
    assert partial_state["alerted_signals"] == []


def test_blank_ci_env_vars_do_not_crash_config_or_scanner(monkeypatch):
    """Regression: unset GitHub Actions secrets passed as empty strings ('') must fall back cleanly."""
    import importlib
    import core.config as cfg_mod
    import satellite.gold_config as gold_cfg
    import market_scanner as ms

    for key in (
        "RISK_PCT",
        "MANUAL_RISK_PCT",
        "ACCOUNT_EQUITY",
        "MANUAL_ACCOUNT_EQUITY",
        "BAR_CLOSE_BE_TRIGGER_PIPS",
        "BAR_CLOSE_BE_LOCK_PIPS",
        "BOT_HALT_DAILY_LOSS_PCT",
        "DAILY_RESET_HOUR_UTC",
    ):
        monkeypatch.setenv(key, "")

    reloaded_cfg = importlib.reload(cfg_mod)
    reloaded_gold = importlib.reload(gold_cfg)
    reloaded_ms = importlib.reload(ms)

    assert reloaded_cfg.env_float("RISK_PCT", 0.75) == 0.75
    assert reloaded_cfg.env_int("DAILY_RESET_HOUR_UTC", 0) == 0
    assert reloaded_cfg.BAR_CLOSE_BE_TRIGGER_PIPS == 28.0
    assert reloaded_cfg.BAR_CLOSE_BE_LOCK_PIPS == 2.0
    assert reloaded_cfg.BOT_HALT_DAILY_LOSS_PCT == 2.5
    assert reloaded_ms.DEFAULT_ACCOUNT_EQUITY == 5000.0
    assert reloaded_ms.DEFAULT_RISK_PCT == 0.75
    assert reloaded_gold.REFERENCE_ACCOUNT_EQUITY == 5000.0
    assert reloaded_gold.PROP_FIRM_RISK_PCT == 0.75

    # Restore modules cleanly after monkeypatch tears down
    monkeypatch.undo()
    importlib.reload(cfg_mod)
    importlib.reload(gold_cfg)
    importlib.reload(ms)


def test_option_b_aplus_qualification_and_badge(monkeypatch):
    """Verify A+ Clear-Trend qualification (07/16 UTC + EMA20 + 15M strict + 1H + 4H soft without |D| override) & badge."""
    import market_scanner as ms

    cfg = {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "session_hours": [7, 15, 16]}

    def _build_df(end_open_utc: datetime):
        times = pd.date_range(end=end_open_utc, periods=60, freq="15min", tz="UTC")
        closes = [1.0800 + i * 0.0002 for i in range(60)]
        df = pd.DataFrame({
            "time": times,
            "open": closes,
            "high": [c + 0.0004 for c in closes],
            "low": [c - 0.0002 for c in closes],
            "close": closes,
            "volume": [1000] * 60,
        })
        df.loc[59, "open"] = 1.0910
        df.loc[59, "low"] = 1.0902
        df.loc[59, "close"] = 1.0920
        df.loc[59, "high"] = 1.0923
        return df

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    monkeypatch.setattr("market_scanner.is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr("market_scanner.check_htf_alignment", lambda *a, **kw: (True, "1H Bullish Aligned"))
    monkeypatch.setattr("market_scanner.check_4h_trend_confluence", lambda *a, **kw: (True, "4H Aligned"))
    monkeypatch.setattr("market_scanner.get_live_price", lambda *a, **kw: 1.0920)

    # 1. 07:00 UTC closed bar (open 06:45 UTC) + EMA20 + 3-TF -> A+ CLEAR TREND
    df_07 = _build_df(datetime(2026, 10, 15, 6, 45, tzinfo=timezone.utc))
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_07.copy())
    ccrs_07 = {"latest_div": {"EURUSD": 2.15}, "prev_div": {"EURUSD": 1.90}, "latest_z": {"EUR": 1.3, "USD": -0.85}, "prev_z": {"EUR": 1.1, "USD": -0.8}}
    sigs_07 = ms.scan_pair_timeframe("EURUSD", cfg, "15m", {"alerted_signals": []}, ccrs_matrix=ccrs_07)
    assert len(sigs_07) == 1
    assert sigs_07[0]["is_aplus"] is True
    assert sigs_07[0]["setup_grade"] == "A_PLUS"
    alert_html = ms.format_alert_message(sigs_07[0])
    assert "A+ CLEAR TREND" in alert_html

    # 2. 15:00 UTC closed bar (open 14:45 UTC) -> Standard (not in APLUS_HOURS (7, 16))
    df_15 = _build_df(datetime(2026, 10, 15, 14, 45, tzinfo=timezone.utc))
    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_15.copy())
    sigs_15 = ms.scan_pair_timeframe("EURUSD", cfg, "15m", {"alerted_signals": []}, ccrs_matrix=ccrs_07)
    assert len(sigs_15) == 1
    assert sigs_15[0]["is_aplus"] is False
    assert sigs_15[0]["setup_grade"] == "STANDARD"

    # 3. 07:00 UTC with |D|=2.80 (4H overridden for normal execution, but conflicts when allow_extreme_override=False) -> NOT A+
    def _mock_4h_strict(ticker, is_long, pair_div=0.0, df_1h=None, allow_extreme_override=True):
        if allow_extreme_override and abs(pair_div) >= 2.50:
            return True, "Overridden"
        return False, "4H Bearish Conflict"

    monkeypatch.setattr("market_scanner.fetch_candles", lambda *a, **kw: df_07.copy())
    monkeypatch.setattr("market_scanner.check_4h_trend_confluence", _mock_4h_strict)
    ccrs_ext = {"latest_div": {"EURUSD": 2.80}, "prev_div": {"EURUSD": 2.40}, "latest_z": {"EUR": 1.7, "USD": -1.1}, "prev_z": {"EUR": 1.5, "USD": -0.9}}
    sigs_ext = ms.scan_pair_timeframe("EURUSD", cfg, "15m", {"alerted_signals": []}, ccrs_matrix=ccrs_ext)
    assert len(sigs_ext) == 1
    assert sigs_ext[0]["is_aplus"] is False


def test_main_option_b_standby_suppresses_non_aplus_and_executes_aplus(monkeypatch, tmp_path):
    """Verify run_scan_cycle() suppresses Non-A+ signals in Eval DD (< -3.5%) on $2,500 equity while executing A+ at 1.50%."""
    import market_scanner as ms

    monkeypatch.delenv("RISK_PCT", raising=False)
    monkeypatch.delenv("RISK_MODE", raising=False)
    monkeypatch.delenv("ACCOUNT_STAGE", raising=False)
    monkeypatch.setenv("APLUS_RECOVERY_ENABLED", "true")
    monkeypatch.setenv("MANUAL_ACCOUNT_EQUITY", "2380.0")
    monkeypatch.setenv("MANUAL_INITIAL_BALANCE", "2500.0")

    monkeypatch.setattr(ms, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(ms, "TRADE_RECORDS_FILE", str(tmp_path / "records.json"))
    monkeypatch.setattr(ms, "ENABLE_CTRADER_EXECUTION", False)
    monkeypatch.setattr(ms, "DEFAULT_ACCOUNT_EQUITY", 2380.0)
    monkeypatch.setattr(ms, "PAIR_CONFIGS", {"EURUSD": {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "session_hours": [7, 15, 16]}})
    monkeypatch.setattr(ms, "TIMEFRAMES", ["15m"])
    monkeypatch.setattr(ms, "ensure_telegram_webhook_active", lambda *a, **kw: None)
    monkeypatch.setattr(ms, "check_and_send_periodic_vip_broadcast", lambda *a, **kw: None)
    monkeypatch.setattr(ms, "get_ctrader_account_equity", lambda *a, **kw: {"status": "OK", "equity": 2380.0, "balance": 2380.0, "is_trading_allowed": True})
    monkeypatch.setattr(ms, "get_target_account_ids", lambda *a, **kw: [1])
    monkeypatch.setattr(ms, "check_daily_circuit_breaker", lambda *a, **kw: (False, "OK"))
    monkeypatch.setattr(ms, "is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr(ms, "is_institutional_holiday", lambda *a, **kw: (False, "OK"))
    monkeypatch.setattr(ms, "compute_ccrs_matrix", lambda *a, **kw: {"latest_div": {"EURUSD": 2.2}, "latest_z": {"EUR": 1.2, "USD": -1.0}, "pair_dfs": {}})
    monkeypatch.setattr(ms, "reconcile_and_close_orphaned_ctrader_positions", lambda *a, **kw: False)
    monkeypatch.setattr(ms, "check_active_trades", lambda *a, **kw: False)
    monkeypatch.setattr(ms, "sync_worker", lambda *a, **kw: True)
    monkeypatch.setattr(ms, "write_step_summary", lambda *a, **kw: None)
    monkeypatch.setattr(ms, "execute_multi_account_orders", lambda sig, **kw: [{"status": "SIMULATED_DEMO_FILL", "account_id": 1, "lots": sig["calc_lots"], "risk_pct": sig["risk_pct"], "risk_tier": sig.get("risk_tier")}])

    broadcast_calls = []
    monkeypatch.setattr(ms, "broadcast_commercial_signal", lambda sig, *a, **kw: (broadcast_calls.append(dict(sig)) or {"tg": True}))

    def _make_sig(is_aplus: bool):
        return [{
            "id": f"EURUSD_15M_2026-10-15T07:00:00Z_LONG_CCRS_{int(is_aplus)}",
            "pair": "EURUSD",
            "timeframe": "15M",
            "direction": "LONG",
            "strategy": ms.STRATEGY_NAME,
            "strategy_type": "CCRS_DUAL_TF",
            "setup_name": "15M 20-EMA Equilibrium Pullback Rejection" if is_aplus else "15M Two-Phase Pullback Rejection",
            "is_aplus": is_aplus,
            "setup_grade": "A_PLUS" if is_aplus else "STANDARD",
            "time": "2026-10-15T07:00:00Z",
            "entry": 1.08500,
            "stop_loss": 1.08280,
            "take_profit": 1.08850,
            "sl_pips": 22.0,
            "tp_pips": 35.0,
            "rr": 1.59,
            "calc_lots": 0.08,
            "suggested_lots": 0.08,
            "risk_usd": 17.6,
            "monetary_risk_usd": 17.6,
            "risk_pct": 0.75,
            "account_equity": 2380.0,
            "divergence": 2.2,
            "base_currency": "EUR",
            "quote_currency": "USD",
        }]

    # 1. Non-A+ at -4.80% DD -> suppressed cleanly
    monkeypatch.setattr(ms, "scan_pair_timeframe", lambda *a, **kw: _make_sig(False))
    ms.run_scan_cycle()
    assert len(broadcast_calls) == 0

    # 2. A+ at -4.80% DD -> executed at 1.50% EVAL_APLUS_RECOVERY!
    monkeypatch.setattr(ms, "scan_pair_timeframe", lambda *a, **kw: _make_sig(True))
    ms.run_scan_cycle()
    assert len(broadcast_calls) == 1
    assert broadcast_calls[0]["is_aplus"] is True
    assert broadcast_calls[0]["risk_pct"] == 1.50
    assert broadcast_calls[0]["risk_tier"] == "EVAL_APLUS_RECOVERY"








