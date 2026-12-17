"""
Phase 1 ACID Persistence, Distributed Locking & Migration Tests
===============================================================
Verifies:
  1. postgres:// -> postgresql:// URL normalization for Supabase.
  2. Atomic DB idempotency key claiming (first succeeds, duplicate rejected).
  3. Lease-based distributed mutex (mutual exclusion, release, expired lease takeover).
  4. Lossless trade ledger round-trip (FOREX & GOLD) + scanner state persistence.
  5. Idempotent JSON -> DB migration script (`scripts/migrate_json_to_db.py`).
"""

import json
from datetime import datetime, timedelta, timezone

from app.database.database import normalize_database_url
from app.database.models import AuditEventModel, DistributedLockModel
from core.persistence import (
    acquire_distributed_lock,
    append_audit_event,
    claim_idempotency_key,
    load_scanner_state,
    load_trade_ledger,
    release_distributed_lock,
    save_scanner_state,
    save_trade_ledger,
)
from scripts.migrate_json_to_db import migrate_all


def test_normalize_database_url():
    assert normalize_database_url("postgres://u:p@db.supabase.co:5432/postgres") == (
        "postgresql://u:p@db.supabase.co:5432/postgres"
    )
    assert normalize_database_url("postgresql://u:p@host:6543/postgres") == (
        "postgresql://u:p@host:6543/postgres"
    )


def test_atomic_claim_idempotency_key(db_session):
    key = "CCRS:EURUSD:15M:2026-12-01T12:00:00Z:LONG"
    assert claim_idempotency_key(key, engine="CCRS", session=db_session) is True
    assert claim_idempotency_key(key, engine="CCRS", session=db_session) is False


def test_distributed_lock_lifecycle(db_session):
    lock_name = "forex_scan_cycle"
    assert acquire_distributed_lock(lock_name, owner_id="worker-1", ttl_seconds=60, session=db_session) is True
    # Competing worker cannot steal active lock
    assert acquire_distributed_lock(lock_name, owner_id="worker-2", ttl_seconds=60, session=db_session) is False
    # Wrong owner cannot release
    assert release_distributed_lock(lock_name, owner_id="worker-2", session=db_session) is False
    # Owning worker releases cleanly
    assert release_distributed_lock(lock_name, owner_id="worker-1", session=db_session) is True
    assert acquire_distributed_lock(lock_name, owner_id="worker-2", ttl_seconds=60, session=db_session) is True

    # Simulate expired lease takeover
    row = db_session.query(DistributedLockModel).filter(DistributedLockModel.lock_name == lock_name).first()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()
    assert acquire_distributed_lock(lock_name, owner_id="worker-3", ttl_seconds=60, session=db_session) is True
    # Competing worker cannot steal freshly reclaimed lease, while worker-3 can renew
    assert acquire_distributed_lock(lock_name, owner_id="worker-4", ttl_seconds=60, session=db_session) is False
    assert acquire_distributed_lock(lock_name, owner_id="worker-3", ttl_seconds=60, session=db_session) is True


def test_trade_ledger_and_state_roundtrip(db_session):
    fx_records = {
        "active_trades": {
            "EURUSD_15M": {
                "trade_id": "FX-001",
                "pair": "EURUSD",
                "direction": "LONG",
                "entry": 1.08500,
                "stop_loss": 1.08280,
                "take_profit": 1.08830,
                "lots": 0.11,
                "timeframe": "15M",
            }
        },
        "completed_trades": [
            {
                "trade_id": "FX-000",
                "pair": "USDCAD",
                "direction": "SHORT",
                "entry": 1.36500,
                "stop_loss": 1.36720,
                "take_profit": 1.36170,
                "exit_price": 1.36170,
                "realized_r": 1.50,
                "outcome": "WIN",
            }
        ],
    }
    save_trade_ledger(fx_records, engine="FOREX", session=db_session)
    loaded = load_trade_ledger(engine="FOREX", session=db_session)

    assert "EURUSD_15M" in loaded["active_trades"]
    assert loaded["active_trades"]["EURUSD_15M"]["trade_id"] == "FX-001"
    assert len(loaded["completed_trades"]) == 1
    assert loaded["completed_trades"][0]["outcome"] == "WIN"

    # Scanner state round-trip
    save_scanner_state("forex_scanner", {"alerted_signals": ["S1"], "recent_marketing_pairs": ["EURUSD"]}, session=db_session)
    st = load_scanner_state("forex_scanner", session=db_session)
    assert st["alerted_signals"] == ["S1"]
    assert st["recent_marketing_pairs"] == ["EURUSD"]

    # Audit event append
    append_audit_event("ORDER_FILLED", "FX-001", payload={"lots": 0.11}, session=db_session)
    ev = db_session.query(AuditEventModel).filter(AuditEventModel.entity_id == "FX-001").first()
    assert ev is not None
    assert ev.event_type == "ORDER_FILLED"


def test_migrate_json_to_db_idempotent(tmp_path, db_session):
    fx_path = tmp_path / "trade_records.json"
    au_path = tmp_path / "gold_trade_records.json"
    st_path = tmp_path / "market_scanner_state.json"

    fx_path.write_text(json.dumps({
        "active_trades": {"AUDUSD_15M": {"trade_id": "FX-M1", "pair": "AUDUSD", "direction": "LONG", "entry": 0.65, "stop_loss": 0.648, "take_profit": 0.653}},
        "completed_trades": [],
    }))
    au_path.write_text(json.dumps({
        "active_trades": {},
        "completed_trades": [{"id": "AU-M1", "symbol": "XAUUSD", "direction": "SHORT", "entry_price": 2650.0, "sl_price": 2675.0, "tp_price": 2612.5, "r": 1.5}],
    }))
    st_path.write_text(json.dumps({
        "alerted_signals": ["S1"],
        "idempotency_keys": ["CCRS:AUDUSD:15M:T1:LONG"],
    }))

    res1 = migrate_all(forex_path=fx_path, gold_path=au_path, state_path=st_path, session=db_session)
    assert res1["forex_active"] == 1
    assert res1["gold_completed"] == 1
    assert res1["idempotency_keys"] == 1

    # Re-running migration must be idempotent (zero duplicate rows, 0 new idempotency keys)
    res2 = migrate_all(forex_path=fx_path, gold_path=au_path, state_path=st_path, session=db_session)
    assert res2["forex_active"] == 1
    assert res2["gold_completed"] == 1
    assert res2["idempotency_keys"] == 0


def test_save_trade_ledger_timestamps_and_deletes_purged_open_orphans(db_session):
    from app.database.models import TradeRecordModel

    save_trade_ledger(
        {
            "active_trades": {
                "AUDUSD_15M": {
                    "trade_id": "FX-ORPHAN",
                    "pair": "AUDUSD",
                    "direction": "SHORT",
                    "entry": 0.64371,
                    "stop_loss": 0.64591,
                    "take_profit": 0.63986,
                    "opened_at": "2026-12-15T15:15:00Z",
                }
            },
            "completed_trades": [
                {
                    "trade_id": "FX-CLOSED-1",
                    "pair": "USDCAD",
                    "direction": "LONG",
                    "entry": 1.44679,
                    "stop_loss": 1.44459,
                    "take_profit": 1.45064,
                    "exit_price": 1.44459,
                    "opened_at": "2026-12-16T11:15:00Z",
                    "closed_at": "2026-12-16T13:03:32Z",
                    "realized_r": -1.0,
                    "outcome": "LOSS",
                }
            ],
        },
        engine="FOREX",
        session=db_session,
    )

    closed_row = db_session.query(TradeRecordModel).filter_by(trade_id="FX-CLOSED-1").first()
    assert closed_row.opened_at == "2026-12-16T11:15:00Z"
    assert closed_row.closed_at == "2026-12-16T13:03:32Z"

    # Purging FX-ORPHAN from active_trades without adding to completed_trades must delete it, not turn it into a phantom CLOSED row
    save_trade_ledger(
        {
            "active_trades": {},
            "completed_trades": [
                {
                    "trade_id": "FX-CLOSED-1",
                    "pair": "USDCAD",
                    "direction": "LONG",
                    "entry": 1.44679,
                    "stop_loss": 1.44459,
                    "take_profit": 1.45064,
                    "exit_price": 1.44459,
                    "opened_at": "2026-12-16T11:15:00Z",
                    "closed_at": "2026-12-16T13:03:32Z",
                    "realized_r": -1.0,
                    "outcome": "LOSS",
                }
            ],
        },
        engine="FOREX",
        session=db_session,
    )
    loaded = load_trade_ledger(engine="FOREX", session=db_session)
    assert loaded["active_trades"] == {}
    assert [t["trade_id"] for t in loaded["completed_trades"]] == ["FX-CLOSED-1"]
