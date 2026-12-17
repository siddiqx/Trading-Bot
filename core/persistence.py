"""
ACID Persistence, Distributed Locking & Audit Facade
===================================================
Provides transactional Supabase (PostgreSQL) / SQLAlchemy persistence for:
  - Trade ledgers (FOREX & GOLD)
  - Scanner operational state
  - Atomic signal/order idempotency keys
  - Lease-based distributed locks across concurrent cron/worker instances
  - Immutable audit events
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, Generator, Optional

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

logger = logging.getLogger("Persistence")


def atomic_write_text(target_path: str | Path, content: str, encoding: str = "utf-8") -> None:
    """Atomically write text content to disk via temp file + fsync + os.replace."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as tmp_f:
            tmp_f.write(content)
            tmp_f.flush()
            os.fsync(tmp_f.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(target_path: str | Path, payload: Any, indent: int = 2) -> None:
    """Atomically serialize payload as JSON and replace target_path safely."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_f:
            json.dump(payload, tmp_f, indent=indent)
            tmp_f.flush()
            os.fsync(tmp_f.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise


def is_postgres_configured() -> bool:
    """Returns True when DATABASE_URL points to a PostgreSQL (e.g. Supabase) instance."""
    db_url = (os.environ.get("DATABASE_URL") or "").strip().lower()
    return db_url.startswith("postgresql://") or db_url.startswith("postgres://")


@contextmanager
def _session_scope(session: Optional[Session] = None) -> Generator[Session, None, None]:
    """Yields caller-supplied session without closing it, or creates/commits/closes a fresh one."""
    if session is not None:
        yield session
        return

    from app.database.database import SessionLocal
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def claim_idempotency_key(
    key: str,
    engine: str = "CCRS",
    metadata: Optional[Dict[str, Any]] = None,
    session: Optional[Session] = None,
) -> bool:
    """
    Atomically claims an idempotency key in the database.
    Returns True if this caller is the FIRST to claim the key, False if already claimed.
    """
    if not key:
        return True
    from app.database.models import IdempotencyKeyModel

    with _session_scope(session) as db:
        row = IdempotencyKeyModel(
            key=key[:160],
            engine=str(engine or "CCRS")[:24],
            metadata_json=json.dumps(metadata or {}, default=str),
        )
        try:
            nested = db.begin_nested()
            db.add(row)
            nested.commit()
            if session is None:
                db.commit()
            return True
        except IntegrityError:
            nested.rollback()
            return False


def acquire_distributed_lock(
    lock_name: str,
    owner_id: str,
    ttl_seconds: int = 120,
    session: Optional[Session] = None,
) -> bool:
    """
    Acquires a lease-based distributed mutex in the database.
    Reclaims expired leases automatically; returns False if held by another active owner.
    """
    from app.database.models import DistributedLockModel

    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(1, int(ttl_seconds)))

    with _session_scope(session) as db:
        # Atomic conditional compare-and-set update for expired leases or same-owner renewal
        updated = (
            db.query(DistributedLockModel)
            .filter(
                DistributedLockModel.lock_name == lock_name,
                or_(
                    DistributedLockModel.owner_id == owner_id,
                    DistributedLockModel.expires_at <= now,
                ),
            )
            .update(
                {
                    DistributedLockModel.owner_id: owner_id,
                    DistributedLockModel.acquired_at: now,
                    DistributedLockModel.expires_at: expires,
                },
                synchronize_session="fetch",
            )
        )
        if updated > 0:
            db.flush()
            return True

        existing = (
            db.query(DistributedLockModel.lock_name)
            .filter(DistributedLockModel.lock_name == lock_name)
            .first()
        )
        if existing is not None:
            return False

        try:
            nested = db.begin_nested()
            db.add(
                DistributedLockModel(
                    lock_name=lock_name,
                    owner_id=owner_id,
                    acquired_at=now,
                    expires_at=expires,
                )
            )
            nested.commit()
            return True
        except IntegrityError:
            nested.rollback()
            return False


def release_distributed_lock(
    lock_name: str,
    owner_id: str,
    session: Optional[Session] = None,
) -> bool:
    """Releases a distributed lock if held by `owner_id`."""
    from app.database.models import DistributedLockModel

    with _session_scope(session) as db:
        deleted = (
            db.query(DistributedLockModel)
            .filter(
                DistributedLockModel.lock_name == lock_name,
                DistributedLockModel.owner_id == owner_id,
            )
            .delete()
        )
        db.flush()
        return deleted > 0


def save_scanner_state(
    namespace: str,
    state_dict: Dict[str, Any],
    session: Optional[Session] = None,
) -> None:
    """Persists scanner operational state JSON into `scanner_state` table."""
    from app.database.models import ScannerStateModel

    payload = json.dumps(state_dict, default=str)
    with _session_scope(session) as db:
        row = db.query(ScannerStateModel).filter(ScannerStateModel.namespace == namespace).first()
        if row is None:
            db.add(ScannerStateModel(namespace=namespace, state_json=payload))
        else:
            row.state_json = payload
            row.updated_at = datetime.now(timezone.utc)
        db.flush()


def load_scanner_state(
    namespace: str,
    session: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """Loads scanner operational state JSON from `scanner_state` table, or None if absent."""
    from app.database.models import ScannerStateModel

    with _session_scope(session) as db:
        row = db.query(ScannerStateModel).filter(ScannerStateModel.namespace == namespace).first()
        if row is None:
            return None
        try:
            return json.loads(row.state_json)
        except Exception:
            return None


def _upsert_trade_row(
    db: Session,
    trade_dict: Dict[str, Any],
    engine: str,
    status: str,
    slot_key: Optional[str] = None,
) -> None:
    from app.database.models import TradeRecordModel

    t_id = str(
        trade_dict.get("trade_id")
        or trade_dict.get("id")
        or f"{engine}:{slot_key or trade_dict.get('pair') or trade_dict.get('symbol')}:{trade_dict.get('entry_time') or trade_dict.get('time') or ''}"
    )[:128]
    pair = str(trade_dict.get("pair") or trade_dict.get("symbol") or "UNKNOWN").upper()[:20]
    direction = str(trade_dict.get("direction") or "LONG").upper()[:10]
    entry_val = float(trade_dict.get("entry") or trade_dict.get("entry_price") or 0.0)
    sl_val = float(trade_dict.get("stop_loss") or trade_dict.get("sl_price") or 0.0)
    tp_val = float(trade_dict.get("take_profit") or trade_dict.get("tp_price") or 0.0)
    cur_sl = trade_dict.get("current_sl") or trade_dict.get("current_sl_price")
    cur_tp = trade_dict.get("current_tp") or trade_dict.get("current_tp_price")
    exit_val = trade_dict.get("exit_price")
    lots_val = trade_dict.get("lots") or trade_dict.get("suggested_lots")
    r_val = trade_dict.get("realized_r") if trade_dict.get("realized_r") is not None else trade_dict.get("r")
    pnl_val = trade_dict.get("realized_pnl_usd") if trade_dict.get("realized_pnl_usd") is not None else trade_dict.get("net_pnl")

    row = db.query(TradeRecordModel).filter(TradeRecordModel.trade_id == t_id).first()
    payload_str = json.dumps(trade_dict, default=str)
    if row is None:
        row = TradeRecordModel(trade_id=t_id)
        db.add(row)

    row.slot_key = slot_key
    row.engine = engine.upper()
    row.account_id = str(trade_dict.get("account_id")) if trade_dict.get("account_id") else None
    row.pair = pair
    row.timeframe = str(trade_dict.get("timeframe") or ("1H" if engine.upper() == "GOLD" else "15M")).upper()[:16]
    row.direction = direction
    row.status = status
    row.entry_price = entry_val
    row.stop_loss = sl_val
    row.take_profit = tp_val
    row.current_sl = float(cur_sl) if cur_sl is not None else None
    row.current_tp = float(cur_tp) if cur_tp is not None else None
    row.exit_price = float(exit_val) if exit_val is not None else None
    row.lots = float(lots_val) if lots_val is not None else None
    row.units = int(trade_dict["units"]) if trade_dict.get("units") is not None else None
    row.risk_usd = float(trade_dict["risk_usd"]) if trade_dict.get("risk_usd") is not None else (
        float(trade_dict["monetary_risk_usd"]) if trade_dict.get("monetary_risk_usd") is not None else None
    )
    row.realized_pnl_usd = float(pnl_val) if pnl_val is not None else None
    row.realized_pips = float(trade_dict["realized_pips"]) if trade_dict.get("realized_pips") is not None else None
    row.realized_r = float(r_val) if r_val is not None else None
    row.outcome = str(trade_dict.get("outcome"))[:24] if trade_dict.get("outcome") else None
    row.exit_reason = str(trade_dict.get("reason") or trade_dict.get("exit_reason"))[:64] if (trade_dict.get("reason") or trade_dict.get("exit_reason")) else None
    row.ctrader_position_id = str(trade_dict.get("ctrader_position_id"))[:64] if trade_dict.get("ctrader_position_id") else None
    row.be_active = bool(trade_dict.get("be_active", False))
    row.cushion_stage = int(trade_dict.get("cushion_stage", 0) or 0)
    row.opened_at = str(trade_dict.get("opened_at") or trade_dict.get("entry_time") or trade_dict.get("time") or "")[:64] or None
    row.closed_at = str(trade_dict.get("closed_at") or trade_dict.get("exit_time") or "")[:64] or None
    row.payload_json = payload_str


def save_trade_ledger(
    records: Dict[str, Any],
    engine: str = "FOREX",
    session: Optional[Session] = None,
) -> None:
    """Synchronizes active_trades and completed_trades into `trade_records` table."""
    from app.database.models import TradeRecordModel

    eng = engine.upper()
    active_map: Dict[str, Any] = records.get("active_trades", {}) or {}
    completed_list = records.get("completed_trades", []) or []

    with _session_scope(session) as db:
        active_ids = set()
        for slot_key, tr in active_map.items():
            if not isinstance(tr, dict):
                continue
            t_id = str(
                tr.get("trade_id")
                or tr.get("id")
                or f"{eng}:{slot_key}:{tr.get('entry_time') or tr.get('time') or ''}"
            )[:128]
            active_ids.add(t_id)
            _upsert_trade_row(db, tr, engine=eng, status="OPEN", slot_key=str(slot_key))

        completed_ids = set()
        for tr in completed_list:
            if not isinstance(tr, dict):
                continue
            c_id = str(
                tr.get("trade_id")
                or tr.get("id")
                or f"{eng}:{tr.get('slot_key') or tr.get('pair') or tr.get('symbol')}:{tr.get('entry_time') or tr.get('time') or ''}"
            )[:128]
            completed_ids.add(c_id)
            _upsert_trade_row(db, tr, engine=eng, status="CLOSED", slot_key=tr.get("slot_key"))

        # Reconcile any DB OPEN rows no longer in active_map: close if in completed_ids, else delete orphan
        existing_open = (
            db.query(TradeRecordModel)
            .filter(TradeRecordModel.engine == eng, TradeRecordModel.status == "OPEN")
            .all()
        )
        for row in existing_open:
            if row.trade_id not in active_ids:
                if row.trade_id in completed_ids or row.outcome is not None:
                    row.status = "CLOSED"
                else:
                    db.delete(row)
        db.flush()


def load_trade_ledger(
    engine: str = "FOREX",
    session: Optional[Session] = None,
) -> Dict[str, Any]:
    """Reconstructs `{active_trades: {...}, completed_trades: [...]}` from `trade_records`."""
    from app.database.models import TradeRecordModel

    eng = engine.upper()
    active_trades: Dict[str, Any] = {}
    completed_trades = []

    with _session_scope(session) as db:
        rows = (
            db.query(TradeRecordModel)
            .filter(TradeRecordModel.engine == eng)
            .order_by(TradeRecordModel.id.asc())
            .all()
        )
        for row in rows:
            try:
                data = json.loads(row.payload_json)
            except Exception:
                data = {"trade_id": row.trade_id, "pair": row.pair, "direction": row.direction}

            if row.status == "OPEN":
                key = row.slot_key or row.trade_id
                active_trades[key] = data
            else:
                completed_trades.append(data)

    return {"active_trades": active_trades, "completed_trades": completed_trades}


def append_audit_event(
    event_type: str,
    entity_id: str,
    payload: Optional[Dict[str, Any]] = None,
    actor: str = "system",
    session: Optional[Session] = None,
) -> None:
    """Appends an immutable audit record to `audit_events`."""
    from app.database.models import AuditEventModel

    with _session_scope(session) as db:
        db.add(
            AuditEventModel(
                event_type=str(event_type)[:64],
                entity_id=str(entity_id)[:128],
                actor=str(actor)[:64],
                payload_json=json.dumps(payload or {}, default=str),
            )
        )
        db.flush()
