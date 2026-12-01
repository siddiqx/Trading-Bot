"""
Observability, Structured JSON Telemetry & Dead-Man's Switch
============================================================
Provides:
  - Structured JSON log formatting with correlation/trade context
  - DB-backed scanner heartbeat recording (`scanner_state` namespace `heartbeat:<ENGINE>`)
  - Market-aware Dead-Man's Switch freshness checks (zero weekend false positives)
"""

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger("Observability")


class JsonLogFormatter(logging.Formatter):
    """Formats Python log records as single-line JSON for cloud log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in ("correlation_id", "trade_id", "pair", "engine"):
            val = getattr(record, field, None)
            if val is not None:
                payload[field] = val
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def record_scanner_heartbeat(
    engine: str = "FOREX",
    status: str = "OK",
    metadata: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> Dict[str, Any]:
    """Persists the latest healthy scan cycle heartbeat into `scanner_state`."""
    from core.persistence import save_scanner_state

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    hb = {
        "engine": str(engine or "FOREX").upper(),
        "status": str(status or "OK").upper(),
        "last_heartbeat_utc": ref_now.isoformat(),
        "metadata": metadata or {},
    }
    save_scanner_state(f"heartbeat:{hb['engine']}", hb, session=session)
    return hb


def check_dead_mans_switch(
    engine: str = "FOREX",
    max_age_minutes: float = 20.0,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> Dict[str, Any]:
    """
    Evaluates whether the scanner heartbeat is healthy.
    Suppresses false alarms when global Forex markets are closed for the weekend.
    """
    from core.engine.data_feed import is_forex_market_open
    from core.persistence import load_scanner_state

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    market_open = is_forex_market_open(ref_now)
    eng = str(engine or "FOREX").upper()
    hb = load_scanner_state(f"heartbeat:{eng}", session=session)

    if not market_open:
        return {
            "healthy": True,
            "engine": eng,
            "market_open": False,
            "reason": "MARKET_CLOSED",
            "last_heartbeat_utc": hb.get("last_heartbeat_utc") if hb else None,
        }

    if not hb or not hb.get("last_heartbeat_utc"):
        return {
            "healthy": False,
            "engine": eng,
            "market_open": True,
            "age_minutes": None,
            "reason": "STALE_OR_MISSING_HEARTBEAT",
        }

    try:
        last_dt = datetime.fromisoformat(str(hb["last_heartbeat_utc"]).replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        age_mins = max(0.0, (ref_now - last_dt).total_seconds() / 60.0)
    except Exception:
        return {
            "healthy": False,
            "engine": eng,
            "market_open": True,
            "age_minutes": None,
            "reason": "INVALID_HEARTBEAT_TIMESTAMP",
        }

    healthy = age_mins <= max_age_minutes
    return {
        "healthy": healthy,
        "engine": eng,
        "market_open": True,
        "age_minutes": round(age_mins, 2),
        "max_age_minutes": max_age_minutes,
        "last_heartbeat_utc": hb.get("last_heartbeat_utc"),
        "reason": "OK" if healthy else "STALE_OR_MISSING_HEARTBEAT",
    }
