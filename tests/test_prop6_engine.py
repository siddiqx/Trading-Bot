"""Comprehensive unit tests for PROP6 ('The Prop-Firm All-Rounder' v4.0) engine."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import json
import numpy as np
import pandas as pd
import pytest

from core.prop6.config import PROP6_INSTRUMENTS, Prop6Config, env_bool, env_float, env_int
from core.prop6.executor import (
    compute_safe_broker_lots,
    resolve_ctrader_prop6_symbol,
    run_paper_auto_execution,
)
from core.prop6.journal import (
    compute_prop6_stats,
    format_event_alert,
    format_telegram_brief,
    load_prop6_state,
    save_prop6_state_and_journals,
)
from core.prop6.strategy import (
    evaluate_prop6_signals,
    evaluate_rsi2_state,
)


def _synthetic_df(prices: np.ndarray, start: str = "2025-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(prices), freq="B")
    return pd.DataFrame({
        "date": dates,
        "open": prices,
        "high": prices * 1.01,
        "low": prices * 0.99,
        "close": prices,
        "adj_close": prices,
    })


def _make_data_map(trigger_indices: tuple[str, ...] = ("US500", "NAS100"), btc_up: bool = True, gld_up: bool = True) -> dict:
    n = 280
    dm = {}
    for key in ("US500", "NAS100", "GER40", "JPN225"):
        px = np.linspace(100.0, 145.0, n)
        if key in trigger_indices:
            px = np.concatenate([px[:-2], [141.0, 137.0]])
        dm[key] = _synthetic_df(px)
    dm["XAUUSD"] = _synthetic_df(np.linspace(200.0, 260.0 if gld_up else 150.0, n))
    b_curve = np.linspace(60000.0, 90000.0 if btc_up else 40000.0, n)
    b_curve = b_curve * (1.0 + 0.005 * np.sin(np.arange(n) * 0.4))
    dm["BTCUSD"] = _synthetic_df(b_curve)
    e_curve = np.linspace(2500.0, 4000.0 if btc_up else 1500.0, n)
    dm["ETHUSD"] = _synthetic_df(e_curve * (1.0 + 0.005 * np.cos(np.arange(n) * 0.3)))
    s_curve = np.linspace(120.0, 220.0 if btc_up else 70.0, n)
    dm["SOLUSD"] = _synthetic_df(s_curve * (1.0 + 0.006 * np.sin(np.arange(n) * 0.5)))
    dm["IRX"] = _synthetic_df(np.full(n, 4.25))
    return dm


def test_env_helpers_handle_blank_ci_secrets(monkeypatch):
    monkeypatch.setenv("TEST_EMPTY_FLOAT", "")
    monkeypatch.setenv("TEST_EMPTY_INT", "   ")
    monkeypatch.setenv("TEST_EMPTY_BOOL", "")
    assert env_float("TEST_EMPTY_FLOAT", 1.5) == 1.5
    assert env_int("TEST_EMPTY_INT", 7) == 7
    assert env_bool("TEST_EMPTY_BOOL", False) is False
    monkeypatch.setenv("TEST_BAD_FLOAT", "abc")
    assert env_float("TEST_BAD_FLOAT", 2.5) == 2.5


def test_default_config_is_safe_paper_auto(monkeypatch):
    monkeypatch.delenv("ENABLE_CTRADER_EXECUTION", raising=False)
    monkeypatch.setenv("PROP6_CHALLENGE", "")
    monkeypatch.setenv("PROP6_PACE", "")
    cfg = Prop6Config.from_env()
    assert cfg.enable_ctrader_execution is False
    assert cfg.challenge == "1step"
    assert cfg.pace == "standard"
    assert cfg.max_risk_per_pos_pct == 1.50


def test_rsi2_state_machine_enters_on_dip_and_exits_above_sma5():
    base = np.linspace(100.0, 140.0, 230)
    # 2-day pullback triggers RSI(2) < 10 while above SMA200
    dip = np.concatenate([base, [137.0, 134.0]])
    st_in = evaluate_rsi2_state(pd.Series(dip), entry_threshold=10.0, exit_sma_len=5, trend_sma_len=200)
    assert st_in["rsi2"] < 10.0
    assert st_in["state"] == "LONG"

    # Strong bounce closes above SMA5 -> exits back to FLAT
    bounce = np.concatenate([dip, [142.0]])
    st_out = evaluate_rsi2_state(pd.Series(bounce), entry_threshold=10.0, exit_sma_len=5, trend_sma_len=200)
    assert st_out["state"] == "FLAT"


def test_evaluate_prop6_signals_caps_risk_and_handles_exclusions():
    dm = _make_data_map(trigger_indices=("US500", "NAS100", "GER40", "JPN225"), btc_up=True, gld_up=True)
    cfg = Prop6Config(account_equity=2500.0, initial_balance=2500.0, challenge="1step", pace="standard")
    snap = evaluate_prop6_signals(dm, cfg)
    assert snap["execution_mode"] == "PAPER_AUTO"
    plan = snap["plans"]["PROP_2500"]
    assert plan["total_open_risk_pct"] <= cfg.daily_soft_cap_pct + 0.05
    for p in plan["positions"]:
        if p["active"]:
            assert p["hard_sl"] < p["price"]
            assert p["risk_pct"] <= cfg.max_risk_per_pos_pct + 0.02

    cfg_excl = replace(cfg, excluded_symbols=frozenset({"BTCUSD", "JPN225"}))
    snap_excl = evaluate_prop6_signals(dm, cfg_excl)
    names = {p["symbol"] for p in snap_excl["plans"]["PROP_2500"]["positions"]}
    assert "BTCUSD" not in names and "JPN225" not in names
    assert {"US500", "NAS100", "GER40", "XAUUSD"}.issubset(names)


def test_broker_symbol_alias_resolution_and_safe_lot_flooring():
    broker_map = {"SPX500": 101, "USTEC": 102, "DE40": 103, "JP225": 104, "XAUUSD": 105, "BTCUSDm": 106}
    assert resolve_ctrader_prop6_symbol("US500", broker_map) == ("SPX500", 101)
    assert resolve_ctrader_prop6_symbol("NAS100", broker_map) == ("USTEC", 102)
    assert resolve_ctrader_prop6_symbol("GER40", broker_map) == ("DE40", 103)
    assert resolve_ctrader_prop6_symbol("JPN225", broker_map) == ("JP225", 104)
    assert resolve_ctrader_prop6_symbol("XAUUSD", broker_map) == ("XAUUSD", 105)
    assert resolve_ctrader_prop6_symbol("BTCUSD", broker_map) == ("BTCUSDm", 106)

    # Normal safe floor truncation
    lots, note = compute_safe_broker_lots(
        notional_usd=625.0, price=50000.0, sl_pct=5.0, account_usd=2500.0,
        max_risk_per_pos_pct=1.5, contract_size=1.0, min_lot=0.01, lot_step=0.01,
    )
    assert lots == 0.01 and note == "OK"

    # Min lot too big -> refuse rather than breach risk cap!
    lots_ref, note_ref = compute_safe_broker_lots(
        notional_usd=200.0, price=100000.0, sl_pct=10.0, account_usd=2500.0,
        max_risk_per_pos_pct=1.5, contract_size=1.0, min_lot=0.01, lot_step=0.01,
    )
    assert lots_ref == 0.0
    assert "SKIPPED_LOT_TOO_LARGE" in note_ref


def test_paper_auto_execution_entry_hard_sl_exit_and_journals(tmp_path: Path):
    dm = _make_data_map(trigger_indices=("US500",), btc_up=False, gld_up=False)
    cfg = Prop6Config(account_equity=2500.0, initial_balance=2500.0, challenge="1step", pace="standard")
    state: dict = {"active_trades": {}, "closed_trades": [], "alerted_dates": []}

    # Day 1: US500 enters LONG
    snap1 = evaluate_prop6_signals(dm, cfg)
    evs1 = run_paper_auto_execution(snap1, dm, state, cfg)
    assert any(e["type"] == "ENTRY" and e["trade"]["symbol"] == "US500" for e in evs1)
    assert "US500" in state["active_trades"]

    # Day 2: Advance date & simulate sharp intraday drop below hard_sl -> HARD_SL_EXIT!
    sl_px = state["active_trades"]["US500"]["hard_sl"]
    dm2 = {k: v.copy() for k, v in dm.items()}
    next_dt = pd.Timestamp(dm2["US500"]["date"].iloc[-1]) + pd.Timedelta(days=1)
    new_row = pd.DataFrame({
        "date": [next_dt], "open": [sl_px * 1.01], "high": [sl_px * 1.02],
        "low": [sl_px * 0.99], "close": [sl_px * 1.005], "adj_close": [sl_px * 1.005],
    })
    dm2["US500"] = pd.concat([dm2["US500"], new_row], ignore_index=True)
    for ck in ("BTCUSD", "ETHUSD", "SOLUSD"):
        dm2[ck] = pd.concat([
            dm2[ck],
            pd.DataFrame({
                "date": [next_dt], "open": [dm2[ck]["close"].iloc[-1]],
                "high": [dm2[ck]["close"].iloc[-1]], "low": [dm2[ck]["close"].iloc[-1]],
                "close": [dm2[ck]["close"].iloc[-1]], "adj_close": [dm2[ck]["close"].iloc[-1]],
            }),
        ], ignore_index=True)
    snap2 = evaluate_prop6_signals(dm2, cfg)
    evs2 = run_paper_auto_execution(snap2, dm2, state, cfg)
    assert any(e["type"] == "HARD_SL_EXIT" and e["trade"]["symbol"] == "US500" for e in evs2)
    assert "US500" not in state["active_trades"]
    assert len(state["closed_trades"]) == 1
    assert state["closed_trades"][0]["exit_reason"] == "HARD_SL"

    # Persistence + stats + Telegram format checks
    st_fp = tmp_path / "prop6_state.json"
    j_dir = tmp_path / "journals"
    save_prop6_state_and_journals(state, snap2, evs2, state_path=st_fp, journal_dir=j_dir)
    loaded = load_prop6_state(st_fp)
    assert len(loaded["closed_trades"]) == 1
    assert (j_dir / "equity_curve.csv").exists()
    assert (j_dir / "decision_log.jsonl").exists()

    stats = compute_prop6_stats(loaded["closed_trades"])
    assert stats["n_closed"] == 1
    brief = format_telegram_brief(snap2, loaded)
    assert "Daily Signals Brief" in brief and "BTCUSD" in brief
    alert = format_event_alert(evs2[0], snap2)
    assert "EXIT SIGNAL (STOP-LOSS HIT)" in alert and "Close your" in alert


def test_all_prop6_instruments_have_valid_metadata():
    assert set(PROP6_INSTRUMENTS.keys()) == {"US500", "NAS100", "GER40", "JPN225", "XAUUSD", "BTCUSD", "ETHUSD", "SOLUSD"}
    for key, meta in PROP6_INSTRUMENTS.items():
        assert meta["yf_symbol"] and meta["cfd_name"] and meta["aliases"]
        assert meta["rt_cost_bps"] > 0 and meta["swap_ann_pct"] >= 0
