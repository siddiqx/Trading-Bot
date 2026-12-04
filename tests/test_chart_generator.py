"""
Unit tests for Quantitative Trade Chart Generator (core/chart_generator.py)
and multi-channel photo dispatching in market_scanner.py.
"""

import numpy as np
import pandas as pd
import pytest

from core.chart_generator import generate_trade_chart
from market_scanner import _safe_send_telegram_photo, send_telegram_photo


@pytest.fixture
def sample_ohlcv_df():
    """Generates a synthetic 50-bar 15M OHLCV dataset."""
    dates = pd.date_range("2026-11-27 10:00", periods=50, freq="15min")
    prices = 1.0850 + np.cumsum(np.random.normal(0, 0.0002, 50))
    return pd.DataFrame({
        "open": prices,
        "high": prices + 0.0004,
        "low": prices - 0.0004,
        "close": prices + 0.0001,
        "volume": [1000] * 50
    }, index=dates)


def test_generate_trade_chart_long(sample_ohlcv_df):
    """Verify that a LONG trade chart renders valid PNG bytes with TradingView styling."""
    sig = {
        "pair": "EURUSD",
        "direction": "LONG",
        "entry": 1.08500,
        "stop_loss": 1.08280,
        "take_profit": 1.08830,
        "sl_pips": 22.0,
        "tp_pips": 33.0,
        "rr": 1.50,
        "timeframe": "15M"
    }
    png_bytes = generate_trade_chart(sample_ohlcv_df, sig, trade_status="OPEN")
    assert png_bytes is not None
    assert isinstance(png_bytes, bytes)
    # Check PNG magic signature: \x89PNG\r\n\x1a\n
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_bytes) > 20000


def test_generate_trade_chart_short(sample_ohlcv_df):
    """Verify that a SHORT trade chart renders valid PNG bytes."""
    sig = {
        "pair": "USDCAD",
        "direction": "SHORT",
        "entry": 1.38500,
        "stop_loss": 1.38720,
        "take_profit": 1.38170,
        "sl_pips": 22.0,
        "tp_pips": 33.0,
        "rr": 1.50,
        "timeframe": "15M"
    }
    png_bytes = generate_trade_chart(sample_ohlcv_df, sig, trade_status="OPEN")
    assert png_bytes is not None
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_bytes) > 20000


def test_generate_trade_chart_tp_hit(sample_ohlcv_df):
    """Verify that a TAKE PROFIT resolution chart renders properly."""
    sig = {
        "pair": "USDCHF",
        "direction": "LONG",
        "entry": 0.88500,
        "stop_loss": 0.88300,
        "take_profit": 0.88850,
        "sl_pips": 20.0,
        "tp_pips": 35.0,
        "rr": 1.75,
        "timeframe": "15M"
    }
    png_bytes = generate_trade_chart(sample_ohlcv_df, sig, trade_status="TP_HIT")
    assert png_bytes is not None
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_generate_trade_chart_market_outlook(sample_ohlcv_df):
    """Verify that a higher-timeframe MARKET OUTLOOK chart renders properly."""
    sig = {
        "pair": "EURUSD",
        "timeframe": "4H",
        "direction": "NEUTRAL"
    }
    png_bytes = generate_trade_chart(sample_ohlcv_df, sig, trade_status="OUTLOOK")
    assert png_bytes is not None
    assert isinstance(png_bytes, bytes)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_bytes) > 20000


def test_generate_trade_chart_empty_df():
    """Verify graceful handling when dataframe is empty or None."""
    sig = {"pair": "EURUSD", "direction": "LONG"}
    assert generate_trade_chart(pd.DataFrame(), sig) is None
    assert generate_trade_chart(None, sig) is None


def test_send_telegram_photo_test_mode():
    """Verify send_telegram_photo safely returns True in pytest test mode without network call."""
    res = send_telegram_photo(b"dummy_png", "Test Caption")
    assert res is True


def test_safe_send_telegram_photo_fallback(monkeypatch):
    """Verify _safe_send_telegram_photo gracefully falls back to text when photo_bytes is None."""
    calls = []

    def mock_safe_send_alert(text, **kwargs):
        calls.append(text)
        return True

    monkeypatch.setattr("market_scanner._safe_send_telegram_alert", mock_safe_send_alert)

    res = _safe_send_telegram_photo(None, "Fallback text message")
    assert res is True
    assert len(calls) == 1
    assert calls[0] == "Fallback text message"


def test_requirements_include_mplfinance_and_proxy_dependencies():
    """Verify runtime dependency pins cover mplfinance (six), Pillow, and PySocks."""
    from pathlib import Path
    import mplfinance  # noqa: F401
    import PIL  # noqa: F401
    import six  # noqa: F401
    import socks  # noqa: F401

    req_text = Path(__file__).resolve().parent.parent.joinpath("requirements.txt").read_text(encoding="utf-8")
    for pkg in ("six", "PySocks", "Pillow", "mplfinance", "cryptography"):
        assert pkg in req_text


def test_chart_generator_no_dead_block_and_templates_clean():
    """AUD-19: Verify unreachable dead block is removed and templates exclude hardcoded test secrets."""
    import ast
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    cg_src = (repo / "core" / "chart_generator.py").read_text(encoding="utf-8")
    tree = ast.parse(cg_src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for idx, stmt in enumerate(node.body[:-1]):
                assert not isinstance(stmt, ast.Return), f"Unreachable code after return in {node.name}"

    for rel in (
        "pinescript/adaptive_trend_momentum_indicator.pine",
        "pinescript/alert_payload_template.json",
        "scripts/test_local_webhook.ps1",
        "scripts/trace_pinescript_exact.py",
    ):
        text = (repo / rel).read_text(encoding="utf-8")
        assert "test-secret-key-12345" not in text

    for rel in ("scripts/connect_account.py", "scripts/sync_ctrader_fleet.py"):
        assert "17257909" not in (repo / rel).read_text(encoding="utf-8")


def test_chart_projection_anchored_to_entry_and_exit_timestamps():
    """Verify _locate_trade_bars anchors boxes to real opened_at and TP-hit bars instead of hardcoded offsets."""
    from datetime import datetime, timedelta, timezone
    from core.chart_generator import _locate_trade_bars

    n = 80
    t0 = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)
    times = [t0 + timedelta(minutes=15 * i) for i in range(n)]
    base = np.full(n, 0.8500)
    highs = base + 0.0005
    lows = base - 0.0005
    # Bar 55 touches TP (0.8533) cleanly
    highs[55] = 0.8538
    df = pd.DataFrame(
        {"time": times, "open": base, "high": highs, "low": lows, "close": base},
        index=pd.DatetimeIndex(times),
    )

    sig = {
        "pair": "USDCHF",
        "direction": "LONG",
        "entry": 0.8500,
        "stop_loss": 0.8478,
        "take_profit": 0.8533,
        "opened_at": times[45].isoformat(),
        "closed_at": times[57].isoformat(),
    }

    # OPEN on signal candle (slice capped at entry bar) -> entry_x is rightmost candle
    ws_o, we_o, ex_o, _ = _locate_trade_bars(df.iloc[:46], sig, is_tp_hit=False, is_running=False, bars_to_display=60)
    assert ex_o == (we_o - ws_o) - 1

    # TP_HIT -> entry_x reflects bar 45 and exit_x pins exact TP touch at bar 55 (not arbitrary end of df=79)
    ws_t, we_t, ex_t, exit_t = _locate_trade_bars(df, sig, is_tp_hit=True, is_running=False, bars_to_display=60)
    assert ws_t + ex_t == 45
    assert ws_t + exit_t == 55
    assert we_t < n  # Does not stretch box across 24 irrelevant post-TP bars


def test_chart_right_axis_badges_never_overlap_on_close_prices():
    """Verify right-axis price badges separate cleanly even when current price matches entry."""
    import matplotlib.pyplot as plt
    from core.chart_generator import _render_right_axis_badges

    fig, ax = plt.subplots()
    ax.set_ylim(1.0800, 1.0900)
    _render_right_axis_badges(
        ax,
        [
            (1.08500, "#131722", "#D1D4DC", "ENTRY"),
            (1.08505, "#FFFFFF", "#2962FF", "CUR"),
            (1.08830, "#FFFFFF", "#2962FF", "TP"),
            (1.08280, "#FFFFFF", "#6B7280", "SL"),
        ],
        digits=5,
        y_min=1.0800,
        y_max=1.0900,
    )
    badge_ys = sorted(txt.get_position()[1] for txt in ax.texts)
    plt.close(fig)
    assert len(badge_ys) == 4
    min_dist = min(badge_ys[i + 1] - badge_ys[i] for i in range(len(badge_ys) - 1))
    assert min_dist >= (0.0100 * 0.055) - 1e-6


def test_chart_generator_all_styles_and_jpy_scale():
    """Verify PA, SMC, ICT styles and JPY pip scaling render without error or missing Doji bodies."""
    from datetime import datetime, timedelta, timezone

    times = [datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * i) for i in range(60)]
    closes = np.linspace(150.0, 151.2, 60)
    df_jpy = pd.DataFrame({
        "time": times,
        "open": closes,  # Doji-friendly identical open/close
        "high": closes + 0.08,
        "low": closes - 0.08,
        "close": closes,
    }, index=pd.DatetimeIndex(times))

    for style in ("pa", "smc", "ict"):
        sig = {
            "pair": "USDJPY",
            "direction": "SHORT",
            "timeframe": "15M",
            "entry": 151.10,
            "stop_loss": 151.32,
            "take_profit": 150.77,
            "opened_at": times[45].isoformat(),
        }
        png = generate_trade_chart(df_jpy.iloc[:46], sig, trade_status="OPEN", style=style)
        assert png is not None and png.startswith(b"\x89PNG") and len(png) > 20000
