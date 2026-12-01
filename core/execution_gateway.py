"""
Institutional Execution Gateway, Order Idempotency & Broker Reconciliation
========================================================================
Provides:
  - Deterministic `clientOrderId` generation & DB-backed idempotency claims
  - Execution latency & slippage telemetry logged to `audit_events`
  - Pure cTrader-vs-DB position reconciler (orphaned broker positions, phantom DB trades, SL/TP drift)
"""

import logging
import threading
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("ExecutionGateway")

_MEM_ORDER_LOCK = threading.Lock()
_MEM_CLAIMED_ORDERS: set[str] = set()


def build_client_order_id(
    pair: str,
    timeframe: str,
    bar_time: str,
    direction: str,
    account_id: Any,
) -> str:
    """Builds a deterministic clientOrderId unique to (pair, tf, bar_time, direction, account)."""
    p = str(pair or "").strip().upper().replace("/", "")
    tf = str(timeframe or "15M").strip().upper()
    ts = str(bar_time or "").strip()
    d = str(direction or "").strip().upper()
    acc = str(account_id or "0").strip()
    return f"QF:{p}:{tf}:{ts}:{d}:{acc}"[:160]


def claim_order_idempotency(
    client_order_id: str,
    metadata: Optional[Dict[str, Any]] = None,
    session=None,
) -> bool:
    """
    Claims `client_order_id` atomically in PostgreSQL (if configured or session supplied)
    plus process-local memory guard. Returns True on first claim, False on duplicate.
    """
    if not client_order_id:
        return True

    with _MEM_ORDER_LOCK:
        if client_order_id in _MEM_CLAIMED_ORDERS:
            return False
        _MEM_CLAIMED_ORDERS.add(client_order_id)

    try:
        from core.persistence import claim_idempotency_key, is_postgres_configured
        if session is not None or is_postgres_configured():
            return claim_idempotency_key(
                client_order_id,
                engine="CTRADER_ORDER",
                metadata=metadata,
                session=session,
            )
    except Exception as e:
        logger.debug(f"DB order idempotency check fallback to memory: {e}")

    return True


def compute_slippage_pips(
    pair: str,
    direction: str,
    expected_entry: float,
    fill_price: float,
) -> float:
    """Computes signed slippage in pips (positive = adverse slippage, negative = price improvement)."""
    if expected_entry <= 0 or fill_price <= 0:
        return 0.0
    p = str(pair or "").upper()
    pip_size = 0.01 if ("JPY" in p or "XAU" in p or "GOLD" in p) else 0.0001
    is_long = str(direction or "").upper() in ("LONG", "BUY")
    raw_diff = (fill_price - expected_entry) if is_long else (expected_entry - fill_price)
    return round(raw_diff / pip_size, 2)


def record_execution_telemetry(
    sig: Dict[str, Any],
    receipt: Dict[str, Any],
    expected_entry: float,
    latency_ms: float,
    session=None,
) -> Dict[str, Any]:
    """Computes execution slippage/latency and persists an immutable ORDER_EXECUTION audit event."""
    pair = str(sig.get("pair") or sig.get("symbol") or receipt.get("pair") or "").upper()
    direction = str(sig.get("direction") or receipt.get("direction") or "LONG").upper()
    fill_price = float(receipt.get("fill_price") or receipt.get("entry") or expected_entry or 0.0)
    slippage_pips = compute_slippage_pips(pair, direction, float(expected_entry or 0.0), fill_price)

    telemetry = {
        "status": receipt.get("status"),
        "account_id": str(receipt.get("account_id") or ""),
        "pair": pair,
        "direction": direction,
        "lots": receipt.get("lots"),
        "expected_entry": expected_entry,
        "fill_price": fill_price,
        "slippage_pips": slippage_pips,
        "latency_ms": round(float(latency_ms), 2),
        "position_id": receipt.get("position_id"),
        "client_order_id": receipt.get("client_order_id"),
    }

    try:
        from core.persistence import append_audit_event, is_postgres_configured
        if session is not None or is_postgres_configured():
            entity_id = str(receipt.get("position_id") or receipt.get("client_order_id") or pair)
            append_audit_event("ORDER_EXECUTION", entity_id, payload=telemetry, actor="ctrader_executor", session=session)
    except Exception as e:
        logger.debug(f"Execution telemetry audit append skipped: {e}")

    return telemetry


def reconcile_positions_with_broker(
    db_active_trades: Dict[str, Dict[str, Any]],
    broker_positions: List[Dict[str, Any]],
    pip_tolerance: float = 0.5,
    session=None,
) -> Dict[str, Any]:
    """
    Compares DB active trades against live cTrader open positions.
    Returns structured drift report:
      - orphaned_broker_positions: open on broker, absent in DB
      - phantom_db_trades: open in DB with real position_id, absent on broker
      - sl_tp_mismatches: open on both, but SL/TP differs beyond `pip_tolerance`
      - in_sync: True if zero drift detected
    """
    broker_by_id: Dict[str, Dict[str, Any]] = {}
    for bp in broker_positions or []:
        pid = str(bp.get("position_id") or bp.get("positionId") or "").strip()
        if pid:
            broker_by_id[pid] = bp

    db_by_pid: Dict[str, tuple[str, Dict[str, Any]]] = {}
    phantom_db_trades: List[Dict[str, Any]] = []
    sl_tp_mismatches: List[Dict[str, Any]] = []

    for slot_key, tr in (db_active_trades or {}).items():
        if not isinstance(tr, dict):
            continue
        pid = str(
            tr.get("ctrader_position_id")
            or (tr.get("ctrader_receipt") or {}).get("position_id")
            or ""
        ).strip()
        if not pid or pid == "9990001":
            continue
        db_by_pid[pid] = (slot_key, tr)

        if pid not in broker_by_id:
            phantom_db_trades.append({
                "slot_key": slot_key,
                "trade_id": tr.get("trade_id"),
                "pair": tr.get("pair") or tr.get("symbol"),
                "position_id": pid,
            })
            continue

        bp = broker_by_id[pid]
        pair = str(tr.get("pair") or tr.get("symbol") or bp.get("pair") or "").upper()
        pip_size = 0.01 if ("JPY" in pair or "XAU" in pair or "GOLD" in pair) else 0.0001
        tol_price = pip_tolerance * pip_size

        db_sl = float(tr.get("current_sl") or tr.get("stop_loss") or tr.get("sl_price") or 0.0)
        db_tp = float(tr.get("current_tp") or tr.get("take_profit") or tr.get("tp_price") or 0.0)
        br_sl = float(bp.get("stop_loss") or bp.get("stopLoss") or 0.0)
        br_tp = float(bp.get("take_profit") or bp.get("takeProfit") or 0.0)

        sl_diff = abs(db_sl - br_sl) if (db_sl > 0 and br_sl > 0) else 0.0
        tp_diff = abs(db_tp - br_tp) if (db_tp > 0 and br_tp > 0) else 0.0
        if sl_diff > tol_price or tp_diff > tol_price:
            sl_tp_mismatches.append({
                "slot_key": slot_key,
                "position_id": pid,
                "pair": pair,
                "db_sl": db_sl,
                "broker_sl": br_sl,
                "db_tp": db_tp,
                "broker_tp": br_tp,
            })

    orphaned_broker_positions = [
        bp for pid, bp in broker_by_id.items() if pid not in db_by_pid
    ]

    in_sync = (
        len(orphaned_broker_positions) == 0
        and len(phantom_db_trades) == 0
        and len(sl_tp_mismatches) == 0
    )

    report = {
        "in_sync": in_sync,
        "orphaned_broker_positions": orphaned_broker_positions,
        "phantom_db_trades": phantom_db_trades,
        "sl_tp_mismatches": sl_tp_mismatches,
        "broker_count": len(broker_by_id),
        "db_tracked_count": len(db_by_pid),
    }

    if not in_sync:
        try:
            from core.persistence import append_audit_event, is_postgres_configured
            if session is not None or is_postgres_configured():
                append_audit_event("RECONCILIATION_DRIFT", "ctrader_reconciler", payload=report, session=session)
        except Exception as e:
            logger.debug(f"Reconciliation audit append skipped: {e}")

    return report
