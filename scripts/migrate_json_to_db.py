#!/usr/bin/env python3
"""
One-Time Idempotent JSON -> Supabase (PostgreSQL) Migration Script
==================================================================
Initializes all Phase 1 tables and backfills:
  - trade_records.json (FOREX ledger)
  - data/gold_trade_records.json (GOLD ledger)
  - market_scanner_state.json (scanner operational state + idempotency keys)

Usage:
  DATABASE_URL="postgresql://..." python scripts/migrate_json_to_db.py
"""

import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database.database import init_db, SessionLocal  # noqa: E402
from core.persistence import (  # noqa: E402
    append_audit_event,
    claim_idempotency_key,
    load_trade_ledger,
    save_scanner_state,
    save_trade_ledger,
)


def migrate_all(
    forex_path: Path = ROOT_DIR / "trade_records.json",
    gold_path: Path = ROOT_DIR / "data" / "gold_trade_records.json",
    state_path: Path = ROOT_DIR / "market_scanner_state.json",
    session=None,
) -> dict:
    """Runs idempotent JSON -> DB migration and returns verification counts."""
    summary = {"forex_active": 0, "forex_completed": 0, "gold_active": 0, "gold_completed": 0, "idempotency_keys": 0}

    own_session = session is None
    if own_session:
        init_db()
        db = SessionLocal()
    else:
        db = session

    try:
        if forex_path.exists():
            forex_data = json.loads(forex_path.read_text(encoding="utf-8"))
            save_trade_ledger(forex_data, engine="FOREX", session=db)
            loaded_fx = load_trade_ledger(engine="FOREX", session=db)
            summary["forex_active"] = len(loaded_fx["active_trades"])
            summary["forex_completed"] = len(loaded_fx["completed_trades"])

        if gold_path.exists():
            gold_data = json.loads(gold_path.read_text(encoding="utf-8"))
            save_trade_ledger(gold_data, engine="GOLD", session=db)
            loaded_au = load_trade_ledger(engine="GOLD", session=db)
            summary["gold_active"] = len(loaded_au["active_trades"])
            summary["gold_completed"] = len(loaded_au["completed_trades"])

        if state_path.exists():
            state_data = json.loads(state_path.read_text(encoding="utf-8"))
            save_scanner_state("forex_scanner", state_data, session=db)
            for k in state_data.get("idempotency_keys", []):
                if claim_idempotency_key(k, engine="CCRS", session=db):
                    summary["idempotency_keys"] += 1

        append_audit_event("DB_MIGRATION", "phase1_backfill", payload=summary, actor="migrate_json_to_db", session=db)
        if own_session:
            db.commit()
    except Exception:
        if own_session:
            db.rollback()
        raise
    finally:
        if own_session:
            db.close()

    return summary


if __name__ == "__main__":
    if not os.environ.get("DATABASE_URL"):
        print("Warning: DATABASE_URL not set; migrating into configured default database.")
    res = migrate_all()
    print("Migration complete & verified:", json.dumps(res, indent=2))
