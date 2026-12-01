"""
Phase 6 Observability, Deep Readiness & Dead-Man's Switch Tests
===============================================================
Verifies:
  1. JsonLogFormatter emits valid JSON with correlation/trade metadata.
  2. record_scanner_heartbeat & check_dead_mans_switch handle fresh, stale, and weekend states.
  3. GET /health/deep returns DB latency, scanner heartbeat status, and ffmpeg availability.
"""

from datetime import datetime, timedelta, timezone
import json
import logging

from core.observability import (
    JsonLogFormatter,
    check_dead_mans_switch,
    record_scanner_heartbeat,
)


def test_json_log_formatter():
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="TestLogger",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Order executed",
        args=(),
        exc_info=None,
    )
    record.pair = "EURUSD"
    record.trade_id = "FX-100"
    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["message"] == "Order executed"
    assert parsed["pair"] == "EURUSD"
    assert parsed["trade_id"] == "FX-100"


def test_dead_mans_switch_market_open_and_closed(db_session):
    # Tuesday 12:00 UTC -> market open
    tue_open = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    # Missing heartbeat when market open -> unhealthy
    res_missing = check_dead_mans_switch("FOREX", max_age_minutes=20.0, now_utc=tue_open, session=db_session)
    assert res_missing["healthy"] is False
    assert res_missing["market_open"] is True

    # Fresh heartbeat (5 mins ago) -> healthy
    record_scanner_heartbeat("FOREX", status="OK", now_utc=tue_open - timedelta(minutes=5), session=db_session)
    res_fresh = check_dead_mans_switch("FOREX", max_age_minutes=20.0, now_utc=tue_open, session=db_session)
    assert res_fresh["healthy"] is True
    assert res_fresh["age_minutes"] == 5.0

    # Stale heartbeat (40 mins ago) -> unhealthy
    record_scanner_heartbeat("FOREX", status="OK", now_utc=tue_open - timedelta(minutes=40), session=db_session)
    res_stale = check_dead_mans_switch("FOREX", max_age_minutes=20.0, now_utc=tue_open, session=db_session)
    assert res_stale["healthy"] is False
    assert res_stale["reason"] == "STALE_OR_MISSING_HEARTBEAT"

    # Saturday 12:00 UTC -> market closed -> healthy (no false weekend alerts)
    sat_closed = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    res_weekend = check_dead_mans_switch("FOREX", max_age_minutes=20.0, now_utc=sat_closed, session=db_session)
    assert res_weekend["healthy"] is True
    assert res_weekend["reason"] == "MARKET_CLOSED"


def test_deep_health_endpoint(client):
    resp = client.get("/health/deep")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["checks"]["database"]["ok"] is True
    assert "scanner_heartbeat" in data["checks"]
    assert "ffmpeg" in data["checks"]
