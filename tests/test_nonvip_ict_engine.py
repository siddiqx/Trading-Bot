"""
Non-VIP High-Frequency ICT Liquidity Sweep Engine Tests
=======================================================
Verifies:
  1. Synthetic PDH bearish sweep -> 1H displacement -> 15M MSS produces a valid 1:1.50 signal.
  2. Dispatch routes EXCLUSIVELY to Public Telegram & Discord #free-signals (never VIP or cTrader).
  3. Idempotency guard prevents duplicate Non-VIP dispatches for the same setup.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
import pandas as pd

from core.engine.nonvip_ict_sweeper import (
    dispatch_nonvip_ict_signals,
    format_nonvip_telegram_message,
    scan_nonvip_ict_sweeps,
)


def _build_synthetic_pdh_sweep_15m() -> tuple[pd.DataFrame, datetime]:
    # 5 days of 15m bars ending 2026-12-01 11:00 UTC
    start = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
    times = [start + timedelta(minutes=15 * i) for i in range(430)]
    n = len(times)
    opens = np.full(n, 1.08500)
    highs = np.full(n, 1.08600)
    lows = np.full(n, 1.08400)
    closes = np.full(n, 1.08500)

    # Yesterday (2026-11-30) PDH = 1.09000
    for idx, t in enumerate(times):
        if t.date() == datetime(2026, 11, 30, tzinfo=timezone.utc).date():
            highs[idx] = 1.09000
            lows[idx] = 1.08300

    # Today 08:00 UTC 1H bar sweeps PDH (1.09000 -> 1.09200) and closes below 1.09000
    for idx, t in enumerate(times):
        if t.date() == datetime(2026, 12, 1, tzinfo=timezone.utc).date():
            if t.hour == 8:
                opens[idx] = 1.08950
                highs[idx] = 1.09200 if t.minute == 15 else 1.09020
                lows[idx] = 1.08850
                closes[idx] = 1.08880
            # Today 09:00 UTC 1H displacement bearish candle (big range + body > 60%)
            elif t.hour == 9:
                opens[idx] = 1.08880 if t.minute == 0 else 1.08750
                highs[idx] = 1.08900 if t.minute == 0 else 1.08760
                lows[idx] = 1.08300 if t.minute == 45 else 1.08650
                closes[idx] = 1.08320 if t.minute == 45 else 1.08680
            # Today 10:00-10:45 UTC 15M swing low & bearish MSS break
            elif t.hour == 10:
                if t.minute == 0:
                    lows[idx] = 1.08400
                elif t.minute == 15:
                    lows[idx] = 1.08250  # 15M swing low
                elif t.minute == 30:
                    lows[idx] = 1.08350
                elif t.minute == 45:
                    opens[idx] = 1.08350
                    highs[idx] = 1.08380
                    lows[idx] = 1.08150
                    closes[idx] = 1.08180  # Breaks below 1.08250 -> MSS!

    df = pd.DataFrame({
        "time": pd.to_datetime(times, utc=True),
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
    })
    now_utc = datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc)
    return df, now_utc


def test_scan_nonvip_ict_sweeps_detects_pdh_sweep_and_mss():
    df, now_utc = _build_synthetic_pdh_sweep_15m()
    sig = scan_nonvip_ict_sweeps("EURUSD", df, now_utc=now_utc)
    assert sig is not None
    assert sig["engine"] == "NONVIP_ICT"
    assert sig["is_nonvip_only"] is True
    assert sig["direction"] == "SHORT"
    assert sig["rr"] == 1.50
    assert sig["stop_loss"] > sig["entry"] > sig["take_profit"]

    msg = format_nonvip_telegram_message(sig)
    assert "EUR/USD" in msg
    assert "QuantFlow VIP Club" in msg


@patch("core.marketing.send_discord_signal")
def test_dispatch_nonvip_ict_signals_isolated_and_idempotent(mock_discord):
    mock_discord.return_value = True
    df, now_utc = _build_synthetic_pdh_sweep_15m()
    state = {}

    cnt1 = dispatch_nonvip_ict_signals(state, now_utc=now_utc, candles_override={"EURUSD": df})
    assert cnt1 == 1
    assert mock_discord.call_count == 1
    assert mock_discord.call_args.kwargs.get("target_channel") == "free-signals"

    # Second call on same bar must be deduplicated
    cnt2 = dispatch_nonvip_ict_signals(state, now_utc=now_utc, candles_override={"EURUSD": df})
    assert cnt2 == 0
    assert mock_discord.call_count == 1


@patch("core.marketing.send_discord_signal")
def test_nonvip_respects_10_per_week_public_quota(mock_discord):
    mock_discord.return_value = True
    df, now_utc = _build_synthetic_pdh_sweep_15m()
    state = {
        "public_signals_week": now_utc.strftime("%Y-W%W"),
        "public_signals_count": 10,
    }
    cnt = dispatch_nonvip_ict_signals(state, now_utc=now_utc, candles_override={"EURUSD": df})
    assert cnt == 1
    assert state["public_signals_count"] == 10
    assert mock_discord.call_count == 0


def test_scan_nonvip_ict_sweeps_rejects_sl_below_10_pips():
    """Verify setups with SL <= 10.0 pips are suppressed to prevent spread/noise stop-outs."""
    df, now_utc = _build_synthetic_pdh_sweep_15m()
    # Confirm baseline synthetic setup passes with >10p SL, then verify high min_sl_pips blocks it
    sig_ok = scan_nonvip_ict_sweeps("EURUSD", df, now_utc=now_utc, min_sl_pips=10.0)
    assert sig_ok is not None
    assert sig_ok["sl_pips"] > 10.0

    sig_rejected = scan_nonvip_ict_sweeps("EURUSD", df, now_utc=now_utc, min_sl_pips=sig_ok["sl_pips"])
    assert sig_rejected is None


@patch("core.marketing.send_discord_signal", return_value=False)
def test_nonvip_failed_dispatch_does_not_burn_quota_and_resolved_ids_capped(_mock_dc):
    from core.engine.nonvip_ict_sweeper import purge_resolved_channel_trade

    df, now_utc = _build_synthetic_pdh_sweep_15m()
    state = {}
    dispatch_nonvip_ict_signals(state, now_utc=now_utc, candles_override={"EURUSD": df})
    assert state.get("public_signals_count", 0) == 0

    for i in range(700):
        sig = {"id": f"CAP_{i}", "pair": "EURUSD", "direction": "LONG", "entry": 1.1}
        state.setdefault("vip_active_trades", {})[f"CAP_{i}"] = sig
        purge_resolved_channel_trade(state, sig)
    assert len(state["resolved_channel_trade_ids"]) <= 500
