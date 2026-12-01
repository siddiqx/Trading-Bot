"""Health check & deep readiness endpoint router."""

from datetime import datetime, timezone
import shutil
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.database import get_db

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """Fast liveness check for uptime and container orchestration monitoring."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": "forex-signal-bot",
        "version": settings.VERSION,
    }


@router.get("/health/deep")
async def deep_readiness_check(db: Session = Depends(get_db)):
    """Deep readiness probe checking database connectivity, scanner heartbeat, and ffmpeg."""
    settings = get_settings()

    db_ok = False
    db_latency_ms = 0.0
    db_error = None
    t0 = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
        db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    except Exception as exc:
        db_error = str(exc)

    heartbeat_status = {"healthy": False, "reason": "DB_UNAVAILABLE"}
    if db_ok:
        try:
            from core.observability import check_dead_mans_switch
            heartbeat_status = check_dead_mans_switch(engine="FOREX", session=db)
        except Exception as exc:
            heartbeat_status = {"healthy": False, "reason": str(exc)}

    ffmpeg_available = bool(shutil.which("ffmpeg"))
    overall_ok = db_ok

    return {
        "status": "ok" if overall_ok else "degraded",
        "service": "forex-signal-bot",
        "version": settings.VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checks": {
            "database": {"ok": db_ok, "latency_ms": db_latency_ms, "error": db_error},
            "scanner_heartbeat": heartbeat_status,
            "ffmpeg": {"ok": ffmpeg_available},
        },
    }
