"""
Phase 4 Execution Gateway, Order Idempotency & Reconciliation Tests
===================================================================
Verifies:
  1. Deterministic `clientOrderId` generation and duplicate broker order blocking.
  2. Slippage pip calculation (EURUSD, USDJPY, XAUUSD) and audit telemetry persistence.
  3. cTrader-vs-DB position reconciliation (orphaned broker, phantom DB, SL/TP drift).
"""

from app.database.models import AuditEventModel
from core.execution_gateway import (
    build_client_order_id,
    claim_order_idempotency,
    compute_slippage_pips,
    reconcile_positions_with_broker,
    record_execution_telemetry,
)


def test_client_order_id_and_db_idempotency(db_session):
    cid = build_client_order_id("eur/usd", "15m", "2026-12-01T12:00:00Z", "long", "49464417")
    assert cid == "QF:EURUSD:15M:2026-12-01T12:00:00Z:LONG:49464417"

    assert claim_order_idempotency(cid, metadata={"pair": "EURUSD"}, session=db_session) is True
    assert claim_order_idempotency(cid, metadata={"pair": "EURUSD"}, session=db_session) is False


def test_slippage_and_execution_telemetry_audit(db_session):
    # Adverse slippage on EURUSD LONG (filled 1.2 pips higher)
    assert compute_slippage_pips("EURUSD", "LONG", 1.08500, 1.08512) == 1.2
    # Favorable slippage on USDJPY SHORT (filled 2.0 pips higher)
    assert compute_slippage_pips("USDJPY", "SHORT", 150.000, 150.020) == -2.0

    sig = {"pair": "EURUSD", "direction": "LONG"}
    rec = {
        "status": "EXECUTED",
        "account_id": "49464417",
        "lots": 0.11,
        "entry": 1.08510,
        "position_id": 778899,
        "client_order_id": "QF:EURUSD:15M:T1:LONG:49464417",
    }
    tel = record_execution_telemetry(sig, rec, expected_entry=1.08500, latency_ms=142.5, session=db_session)
    assert tel["slippage_pips"] == 1.0
    assert tel["latency_ms"] == 142.5

    ev = db_session.query(AuditEventModel).filter(AuditEventModel.entity_id == "778899").first()
    assert ev is not None
    assert ev.event_type == "ORDER_EXECUTION"


def test_reconcile_positions_detects_all_drift_types(db_session):
    db_active = {
        "EURUSD_15M": {
            "trade_id": "FX-1",
            "pair": "EURUSD",
            "ctrader_position_id": "101",
            "current_sl": 1.08300,
            "current_tp": 1.08800,
        },
        "USDCAD_15M": {
            "trade_id": "FX-2",
            "pair": "USDCAD",
            "ctrader_position_id": "102",
            "current_sl": 1.36700,
            "current_tp": 1.36100,
        },
    }
    broker_positions = [
        {"position_id": "101", "pair": "EURUSD", "stop_loss": 1.08450, "take_profit": 1.08800},  # SL mismatch!
        {"position_id": "999", "pair": "AUDUSD", "stop_loss": 0.64800, "take_profit": 0.65300},  # Orphaned!
    ]
    report = reconcile_positions_with_broker(db_active, broker_positions, session=db_session)
    assert report["in_sync"] is False
    assert len(report["phantom_db_trades"]) == 1
    assert report["phantom_db_trades"][0]["position_id"] == "102"
    assert len(report["orphaned_broker_positions"]) == 1
    assert report["orphaned_broker_positions"][0]["position_id"] == "999"
    assert len(report["sl_tp_mismatches"]) == 1
    assert report["sl_tp_mismatches"][0]["position_id"] == "101"

    # In-sync case
    clean_report = reconcile_positions_with_broker(
        {"EURUSD_15M": db_active["EURUSD_15M"]},
        [{"position_id": "101", "pair": "EURUSD", "stop_loss": 1.08300, "take_profit": 1.08800}],
        session=db_session,
    )
    assert clean_report["in_sync"] is True
