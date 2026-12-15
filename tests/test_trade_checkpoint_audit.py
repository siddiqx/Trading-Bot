"""Unit tests for the automated 25-trade performance checkpoint audit engine & 0.75% risk alignment."""

import json
from datetime import datetime, timedelta, timezone

from core.trade_checkpoint_audit import (
    CHECKPOINT_INTERVAL,
    check_and_run_checkpoint_audit,
    compute_trade_block_metrics,
    evaluate_regime_health,
)


def _make_trade(idx: int, pair: str = "EURUSD", outcome: str = "WIN", r_val: float = 1.59, hour: int = 8) -> dict:
    ts = datetime(2026, 11, 1, hour, 0, tzinfo=timezone.utc) + timedelta(days=idx)
    return {
        "trade_id": f"TR_{idx:03d}",
        "pair": pair,
        "direction": "LONG",
        "outcome": outcome,
        "realized_r": r_val,
        "realized_pips": round(r_val * 22.0, 1),
        "sl_pips": 22.0,
        "opened_at": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "closed_at": (ts + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "strategy_type": "CCRS_DUAL_TF",
    }


def test_risk_defaults_aligned_to_075():
    """Verify both automated prop risk and manual prop alert risk default to 0.75%."""
    import os
    from core.config import MANUAL_RISK_PCT, PROP_FIRM_RISK_PCT

    assert PROP_FIRM_RISK_PCT == 0.75
    if not os.environ.get("MANUAL_RISK_PCT"):
        assert MANUAL_RISK_PCT == 0.75
    assert CHECKPOINT_INTERVAL == 25


def test_checkpoint_audit_skips_below_25_and_ignores_cancelled(tmp_path):
    """Ensure <25 unique executed trades (ignoring CANCELLED & duplicate trade_id rows) does not emit a report."""
    trades = [_make_trade(i) for i in range(24)]
    trades.append(dict(trades[0]))  # duplicate trade_id must not inflate count to 25
    trades.append(_make_trade(99, outcome="CANCELLED", r_val=0.0))

    alerts = []
    state = {"alerted_signals": []}
    reports = check_and_run_checkpoint_audit(
        state=state,
        records={"completed_trades": trades},
        send_alert_fn=alerts.append,
        json_dir=tmp_path / "json",
        md_dir=tmp_path / "md",
    )

    assert reports == []
    assert alerts == []
    assert state.get("last_audit_trade_count", 0) == 0


def test_checkpoint_audit_triggers_at_25_and_is_idempotent(tmp_path):
    """Crossing 25 executed trades writes JSON+MD reports, alerts once, and skips duplicates."""
    trades = []
    for i in range(25):
        # 14 wins, 11 losses across pairs -> healthy positive block
        if i % 2 == 0 or i in (1, 3):
            trades.append(_make_trade(i, pair="USDCAD" if i % 4 == 0 else "EURUSD", outcome="WIN", r_val=1.59, hour=11))
        else:
            trades.append(_make_trade(i, pair="USDCHF", outcome="LOSS", r_val=-1.0, hour=8))

    alerts = []
    saved_states = []
    state = {"alerted_signals": []}
    jdir = tmp_path / "json"
    mdir = tmp_path / "md"

    reports = check_and_run_checkpoint_audit(
        state=state,
        records={"completed_trades": trades},
        send_alert_fn=alerts.append,
        save_state_fn=lambda s: saved_states.append(dict(s)),
        json_dir=jdir,
        md_dir=mdir,
        risk_pct=0.75,
    )

    assert len(reports) == 1
    assert reports[0]["checkpoint"] == 25
    assert reports[0]["regime_status"] == "HEALTHY"
    assert state["last_audit_trade_count"] == 25
    assert len(alerts) == 1
    assert "AUTO 25-TRADE CHECKPOINT #25" in alerts[0]
    assert len(saved_states) == 1

    json_file = jdir / "checkpoint_025.json"
    md_file = mdir / "checkpoint_025_trades.md"
    assert json_file.exists()
    assert md_file.exists()
    loaded = json.loads(json_file.read_text(encoding="utf-8"))
    assert loaded["block"]["count"] == 25

    # Re-running with same 25 trades must be a strict no-op (no duplicate alert)
    reports_repeat = check_and_run_checkpoint_audit(
        state=state,
        records={"completed_trades": trades},
        send_alert_fn=alerts.append,
        json_dir=jdir,
        md_dir=mdir,
    )
    assert reports_repeat == []
    assert len(alerts) == 1


def test_checkpoint_audit_flags_weak_regime_and_pair_drag():
    """Verify weak PF/drawdown blocks classify as ACTION_REQUIRED and flag losing pairs."""
    trades = [_make_trade(i, pair="USDCHF", outcome="LOSS", r_val=-1.0, hour=15) for i in range(18)]
    trades += [_make_trade(18 + i, pair="EURUSD", outcome="WIN", r_val=1.59, hour=8) for i in range(7)]

    metrics = compute_trade_block_metrics(trades, risk_pct=0.75)
    status, notes = evaluate_regime_health(metrics)

    assert status == "ACTION_REQUIRED"
    assert metrics["profit_factor"] < 0.90
    assert any("USDCHF" in n for n in notes)
    assert any("15:00" in n for n in notes)
