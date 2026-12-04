"""Unit Tests for the Additive High-Quality ICT Liquidity Sweep Sleeve."""

from datetime import datetime, timezone
import pandas as pd
import pytest

from core.engine.nonvip_ict_sweeper import filter_high_quality_ict_setup


def _sample_sig(pair="AUDUSD", direction="LONG", sl_pips=18.5):
    return {
        "id": f"NONVIP_ICT_{pair}_{direction}_2026-12-02T09:00:00+00:00",
        "engine": "NONVIP_ICT",
        "is_nonvip_only": True,
        "pair": pair,
        "timeframe": "15M",
        "direction": direction,
        "entry": 0.65200,
        "stop_loss": 0.65015,
        "take_profit": 0.65478,
        "sl_pips": sl_pips,
        "tp_pips": round(sl_pips * 1.5, 1),
        "rr": 1.50,
        "sweep_tag": "PDH/PDL",
        "time": "2026-12-02T09:00:00+00:00",
    }


def test_quality_gate_accepts_elite_setup():
    """Verify Core 4 pair during 06-16 UTC with SL >= 15p passes quality gate."""
    now = datetime(2026, 12, 2, 9, 15, tzinfo=timezone.utc)  # Wednesday 09:15 UTC
    for pair in ("EURUSD", "USDCAD", "USDCHF", "AUDUSD"):
        ok, reason = filter_high_quality_ict_setup(_sample_sig(pair=pair, sl_pips=15.0), now_utc=now)
        assert ok is True, f"Expected {pair} to pass, got: {reason}"


def test_quality_gate_rejects_dewhitelisted_pairs():
    """Verify GBPUSD and USDJPY are rejected from the personal quality sleeve."""
    now = datetime(2026, 12, 2, 9, 15, tzinfo=timezone.utc)
    for pair in ("GBPUSD", "USDJPY"):
        ok, reason = filter_high_quality_ict_setup(_sample_sig(pair=pair, sl_pips=22.0), now_utc=now)
        assert ok is False
        assert "Core 4" in reason


def test_quality_gate_rejects_micro_sl():
    """Verify SL < 15.0 pips is rejected to prevent retail spread-choking."""
    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    ok, reason = filter_high_quality_ict_setup(_sample_sig(pair="EURUSD", sl_pips=11.4), now_utc=now)
    assert ok is False
    assert "15.0p" in reason


def test_quality_gate_rejects_off_hours_and_friday_cutoff():
    """Verify off-hours (03:00 / 18:00 UTC), weekend, and Friday >= 12:00 UTC are blocked."""
    sig = _sample_sig(pair="AUDUSD", sl_pips=18.0)

    # 03:00 UTC (Asian session)
    ok_asia, _ = filter_high_quality_ict_setup(sig, now_utc=datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc))
    assert ok_asia is False

    # 18:00 UTC (Late NY)
    ok_late, _ = filter_high_quality_ict_setup(sig, now_utc=datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc))
    assert ok_late is False

    # Friday 12:00 UTC (Weekend hold cutoff)
    ok_fri, _ = filter_high_quality_ict_setup(sig, now_utc=datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc))
    assert ok_fri is False

    # Saturday
    ok_sat, _ = filter_high_quality_ict_setup(sig, now_utc=datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc))
    assert ok_sat is False


def test_sleeve_cycle_executes_and_records_when_enabled(monkeypatch):
    """Verify run_high_quality_ict_sleeve_cycle executes and records a passing setup."""
    import market_scanner as ms

    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    sig = _sample_sig(pair="AUDUSD", direction="LONG", sl_pips=18.0)
    mock_df = pd.DataFrame({
        "time": [now],
        "open": [0.651], "high": [0.653], "low": [0.650], "close": [0.652],
    })

    state = {"alerted_signals": []}
    records = {"active_trades": {}, "completed_trades": []}
    telemetry = {"signals_generated": 0}

    monkeypatch.setattr(ms, "ENABLE_ICT_QUALITY_SLEEVE", True)
    monkeypatch.setattr(ms, "TELEGRAM_CHAT_ID", "123456789")
    monkeypatch.setattr(ms, "fetch_candles", lambda *a, **kw: mock_df)
    monkeypatch.setattr(ms, "get_live_price", lambda ticker, pip, digits: 0.65210)
    monkeypatch.setattr("core.engine.nonvip_ict_sweeper.scan_nonvip_ict_sweeps", lambda pair, df, now_utc=None: dict(sig) if pair == "AUDUSD" else None)

    executed_sigs = []
    def mock_exec(s, account_ids=None):
        executed_sigs.append(dict(s))
        return [{
            "status": "EXECUTED", "account_id": "49464417", "lots": 0.14, "units": 14000, "position_id": 888001
        }]

    dispatched_photos = []
    monkeypatch.setattr(ms, "execute_multi_account_orders", mock_exec)
    monkeypatch.setattr(ms, "save_trade_records", lambda r: None)
    monkeypatch.setattr(ms, "sync_worker", lambda r, overwrite_active=False: None)
    monkeypatch.setattr(ms, "_safe_send_telegram_photo", lambda chart, msg, specific_chat_id=None, protect_content=False: (dispatched_photos.append((specific_chat_id, msg)) or True))

    count = ms.run_high_quality_ict_sleeve_cycle(state, records, now, 5000.0, telemetry)
    assert count == 1
    assert "AUDUSD_15M" in records["active_trades"]
    tr = records["active_trades"]["AUDUSD_15M"]
    assert tr["strategy_type"] == "ICT_QUALITY_SLEEVE"
    assert tr["ctrader_position_id"] == 888001
    # Entry anchored to live price (0.65210), SL stays 0.65015 (19.5p), TP = 0.65210 + 0.00195*1.5 = 0.65502
    assert executed_sigs[0]["entry"] == 0.65210
    assert executed_sigs[0]["sl_pips"] == 19.5
    assert tr["take_profit"] == 0.65503 or tr["take_profit"] == 0.65502
    assert len(dispatched_photos) == 1
    assert dispatched_photos[0][0] == "123456789"
    assert "Pos#888001" in dispatched_photos[0][1]
    assert telemetry["signals_generated"] == 1


def test_sleeve_cycle_rejects_extended_chase(monkeypatch):
    """Verify sleeve skips setup if live price has already chased > 10 pips past OTE entry."""
    import market_scanner as ms

    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    sig = _sample_sig(pair="AUDUSD", direction="LONG", sl_pips=18.0)  # OTE entry = 0.65200
    mock_df = pd.DataFrame({
        "time": [now],
        "open": [0.651], "high": [0.654], "low": [0.650], "close": [0.6535],
    })

    monkeypatch.setattr(ms, "ENABLE_ICT_QUALITY_SLEEVE", True)
    monkeypatch.setattr(ms, "fetch_candles", lambda *a, **kw: mock_df)
    monkeypatch.setattr(ms, "get_live_price", lambda ticker, pip, digits: 0.65350)  # +15 pips past OTE!
    monkeypatch.setattr("core.engine.nonvip_ict_sweeper.scan_nonvip_ict_sweeps", lambda pair, df, now_utc=None: dict(sig) if pair == "AUDUSD" else None)

    records = {"active_trades": {}, "completed_trades": []}
    count = ms.run_high_quality_ict_sleeve_cycle({"alerted_signals": []}, records, now, 5000.0, {"signals_generated": 0})
    assert count == 0
    assert len(records["active_trades"]) == 0


def test_sleeve_cycle_respects_disabled_flag(monkeypatch):
    """Verify run_high_quality_ict_sleeve_cycle is a no-op when ENABLE_ICT_QUALITY_SLEEVE=False."""
    import market_scanner as ms

    monkeypatch.setattr(ms, "ENABLE_ICT_QUALITY_SLEEVE", False)
    count = ms.run_high_quality_ict_sleeve_cycle({}, {"active_trades": {}}, datetime.now(timezone.utc), 5000.0, {"signals_generated": 0})
    assert count == 0


def test_channel_active_trade_ledgers_isolated_and_resolve():
    """Verify VIP and Public channel signal ledgers are tracked independently and purged on SL/TP hit."""
    from core.engine.nonvip_ict_sweeper import record_channel_signal, update_channel_active_trades

    state = {}
    sig_vip_only = _sample_sig(pair="GBPUSD", direction="LONG", sl_pips=20.0)
    sig_vip_only["id"] = "ICT_GBPUSD_VIP_ONLY"
    sig_shared = _sample_sig(pair="AUDUSD", direction="LONG", sl_pips=18.0)
    sig_shared["id"] = "ICT_AUDUSD_SHARED"
    sig_shared["entry"] = 0.65200
    sig_shared["stop_loss"] = 0.65020
    sig_shared["take_profit"] = 0.65470

    record_channel_signal(state, sig_vip_only, "vip")
    record_channel_signal(state, sig_shared, "vip")
    record_channel_signal(state, sig_shared, "public")

    assert len(state["vip_active_trades"]) == 2
    assert len(state["public_active_trades"]) == 1
    assert "ICT_GBPUSD_VIP_ONLY" not in state["public_active_trades"]

    # Simulate AUDUSD hitting TP (+1 pip spread clearance -> 0.65480+) while GBPUSD stays floating
    def mock_fetch(ticker, tf, range_days="3d"):
        t1 = datetime(2026, 12, 2, 9, 15, tzinfo=timezone.utc)
        if "AUDUSD" in ticker:
            return pd.DataFrame({"time": [t1], "high": [0.65490], "low": [0.65210], "close": [0.65480]})
        return pd.DataFrame({"time": [t1], "high": [1.2700], "low": [1.2650], "close": [1.2680]})

    # Make GBPUSD entry/sl/tp consistent with mock_fetch range
    state["vip_active_trades"]["ICT_GBPUSD_VIP_ONLY"].update({"entry": 1.2670, "stop_loss": 1.2640, "take_profit": 1.2720})

    mod = update_channel_active_trades(state, mock_fetch, now_utc=datetime(2026, 12, 2, 9, 30, tzinfo=timezone.utc))
    assert mod is True
    assert "ICT_AUDUSD_SHARED" not in state["vip_active_trades"]
    assert "ICT_AUDUSD_SHARED" not in state["public_active_trades"]
    assert "ICT_GBPUSD_VIP_ONLY" in state["vip_active_trades"]


def test_channel_active_trades_numeric_time_and_purge():
    from core.engine.nonvip_ict_sweeper import (
        purge_resolved_channel_trade,
        record_channel_signal,
        update_channel_active_trades,
    )

    state = {}
    sig1 = {
        "id": "CCRS_EURUSD_1",
        "pair": "EURUSD",
        "direction": "SHORT",
        "entry": 1.0920,
        "stop_loss": 1.0940,
        "take_profit": 1.0890,
        "time": "2026-12-03T10:00:00Z",
    }
    sig2 = {
        "id": "CCRS_USDCHF_2",
        "pair": "USDCHF",
        "direction": "LONG",
        "entry": 0.8400,
        "stop_loss": 0.8380,
        "take_profit": 0.8430,
        "time": "2026-12-03T10:00:00Z",
    }
    record_channel_signal(state, sig1, "public")
    record_channel_signal(state, sig2, "vip")
    record_channel_signal(state, sig2, "public")

    # Numeric epoch seconds + exact TP touch (no +1 pip clearance needed) closes EURUSD
    t1_epoch = int(datetime(2026, 12, 3, 10, 15, tzinfo=timezone.utc).timestamp())

    def mock_fetch_numeric(ticker, tf, range_days="3d"):
        if "EURUSD" in ticker:
            return pd.DataFrame({"time": [t1_epoch], "high": [1.0922], "low": [1.0890], "close": [1.0892]})
        return pd.DataFrame({"time": [t1_epoch], "high": [0.8410], "low": [0.8395], "close": [0.8405]})

    mod = update_channel_active_trades(state, mock_fetch_numeric, now_utc=datetime(2026, 12, 3, 10, 30, tzinfo=timezone.utc))
    assert mod is True
    assert "CCRS_EURUSD_1" not in state["public_active_trades"]
    assert "CCRS_USDCHF_2" in state["public_active_trades"]

    # Completed CCRS ledger resolution purges matching trade from both channel ledgers
    purged = purge_resolved_channel_trade(
        state,
        {"trade_id": "OTHER_ID", "pair": "USDCHF", "direction": "LONG", "entry": 0.8400},
    )
    assert purged is True
    assert "CCRS_USDCHF_2" not in state["vip_active_trades"]
    assert "CCRS_USDCHF_2" not in state["public_active_trades"]


def test_channel_only_trades_never_trigger_personal_bot_tp_alerts(monkeypatch):
    """Verify NONVIP/channel-only trades are purged from active_trades and blocked from Personal Bot TP alerts."""
    import market_scanner as ms

    channel_trade = {
        "trade_id": "NONVIP_ICT_GBPUSD_LONG_2026-12-03T10:00:00Z",
        "engine": "NONVIP_ICT",
        "is_nonvip_only": True,
        "pair": "GBPUSD",
        "symbol": "GBPUSD",
        "ticker": "GBPUSD=X",
        "direction": "LONG",
        "timeframe": "15M",
        "entry": 1.2650,
        "stop_loss": 1.2630,
        "take_profit": 1.2680,
        "status": "OPEN",
        "opened_at": "2026-12-03T10:00:00Z",
    }
    assert ms.is_channel_only_trade(channel_trade) is True
    assert ms.is_channel_only_trade({
        "trade_id": "ICT_SLEEVE_AUDUSD_LONG_2026-12-03T10:00:00Z",
        "strategy_type": "ICT_QUALITY_SLEEVE",
        "is_nonvip_only": False,
    }) is False

    sent_calls = []
    monkeypatch.setattr(ms, "TELEGRAM_CHAT_ID", "999888777")
    monkeypatch.setattr(ms, "_safe_send_telegram_alert", lambda *a, **kw: sent_calls.append(a) or True)
    monkeypatch.setattr(ms, "_safe_send_telegram_photo", lambda *a, **kw: sent_calls.append(a) or True)

    res = ms.broadcast_trade_exit(channel_trade, "WIN", 1.2680, 30.0, 1.50, records={"active_trades": {}, "completed_trades": []})
    assert res == {"admin_sent": False, "vip_sent": False, "public_sent": False}
    assert sent_calls == []

    recs = {"active_trades": {"NONVIP_GBPUSD_15M": channel_trade}, "completed_trades": []}
    monkeypatch.setattr(ms, "is_forex_market_open", lambda *a, **kw: True)
    monkeypatch.setattr(ms, "save_trade_records", lambda *a, **kw: None)
    monkeypatch.setattr(ms, "sync_worker", lambda *a, **kw: None)
    ms.check_active_trades(recs)
    assert "NONVIP_GBPUSD_15M" not in recs["active_trades"]
    assert recs["completed_trades"] == []
