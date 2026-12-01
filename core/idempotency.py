"""
Deterministic Idempotency & Deduplication Guards
================================================
Prevents duplicate signal alerts, duplicate broker orders, and duplicate
marketing dispatches across overlapping cron schedules and retries.
"""

from typing import Dict, Any, List


def build_signal_idempotency_key(
    pair: str,
    timeframe: str,
    bar_time_iso: str,
    direction: str,
    engine: str = "CCRS",
) -> str:
    """
    Constructs a canonical deterministic idempotency key for a trading signal.
    Example: 'CCRS:EURUSD:15M:2026-12-01T12:00:00+00:00:LONG'
    """
    clean_engine = str(engine or "CCRS").strip().upper()
    clean_pair = str(pair or "").strip().upper().replace("/", "")
    clean_tf = str(timeframe or "15M").strip().upper()
    clean_ts = str(bar_time_iso or "").strip()
    clean_dir = str(direction or "").strip().upper()
    return f"{clean_engine}:{clean_pair}:{clean_tf}:{clean_ts}:{clean_dir}"


def is_duplicate_signal(state: Dict[str, Any], key: str) -> bool:
    """Returns True if the idempotency key has already been recorded in state."""
    if not key:
        return False
    seen: List[str] = state.get("idempotency_keys", [])
    if key in seen:
        return True
    alerted: List[str] = state.get("alerted_signals", [])
    return key in alerted


def mark_signal_dispatched(
    state: Dict[str, Any],
    key: str,
    max_keys: int = 500,
) -> None:
    """Records an idempotency key in state with bounded history."""
    if not key:
        return
    seen: List[str] = state.get("idempotency_keys", [])
    if not isinstance(seen, list):
        seen = []
    if key not in seen:
        seen.append(key)
    state["idempotency_keys"] = seen[-max_keys:]
