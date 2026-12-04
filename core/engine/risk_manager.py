"""
Portfolio Risk Manager & Exposure Controls
==========================================
Handles USD directional correlation bias, unprotected slot counting,
post-loss cooldown lockouts, and canonical TP/SL calculation.
"""

from datetime import datetime, timezone
from typing import Any, Optional
import pandas as pd

from core.config import (
    CANONICAL_RISK_REWARD_RATIO,
    CANONICAL_STOP_LOSS_PIPS,
    CANONICAL_TAKE_PROFIT_PIPS,
)
from core.instrument_validator import calculate_tp_sl


def get_usd_directional_bias(symbol: str, direction: str) -> int:
    """
    Evaluates net USD directional bias (+1 for Long USD, -1 for Short USD).
    EURUSD, GBPUSD, AUDUSD: Quote is USD (LONG -> -1, SHORT -> +1).
    USDJPY, USDCHF, USDCAD: Base is USD (LONG -> +1, SHORT -> -1).
    """
    clean = (symbol or "").strip().upper().replace("=X", "").replace("/", "").replace("_", "").replace(".", "")
    is_long = direction.strip().upper() in ["LONG", "BUY"]

    if clean in ["EURUSD", "GBPUSD", "AUDUSD"]:
        return -1 if is_long else 1
    if clean in ["USDJPY", "USDCHF", "USDCAD"]:
        return 1 if is_long else -1
    return 0


def _count_distinct_unprotected_slots(active_trades: dict) -> int:
    """Count unique logical trade slots (PAIR_TIMEFRAME) that are currently unprotected."""
    distinct_slots = set()
    for k, t in active_trades.items():
        if not isinstance(t, dict) or t.get("be_active", False):
            continue
        sym = (t.get("pair") or t.get("symbol") or k.split("_")[0]).strip().upper()
        tf = (t.get("timeframe") or "15M").strip().upper()
        distinct_slots.add(f"{sym}_{tf}")
    return len(distinct_slots)


def count_usd_direction_exposure(active_trades: dict, target_bias: int) -> int:
    """Counts distinct unprotected trading slots sharing the target USD bias."""
    distinct_slots = set()
    for k, t in active_trades.items():
        if not isinstance(t, dict) or t.get("be_active", False):
            continue
        sym = t.get("symbol") or t.get("pair") or k.split("_")[0]
        dir_str = t.get("direction", "")
        if get_usd_directional_bias(sym, dir_str) == target_bias:
            tf = (t.get("timeframe") or "15M").strip().upper()
            distinct_slots.add(f"{sym.strip().upper()}_{tf}")
    return len(distinct_slots)


def _parse_closed_timestamp(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def is_pair_in_post_loss_cooldown(
    records: dict,
    pair_name: str,
    cooldown_minutes: float = 60.0,
    now_utc: datetime | None = None,
) -> tuple[bool, float]:
    """Checks if a currency pair is in a mandatory post-loss lockout period based on latest closed_at."""
    completed = records.get("completed_trades", [])
    if not completed:
        return False, 0.0

    clean_pair = pair_name.strip().upper()
    pair_trades = [
        t for t in completed
        if (t.get("pair") or t.get("symbol") or "").strip().upper() == clean_pair
    ]
    if not pair_trades:
        return False, 0.0

    # Pick the chronologically latest closed trade rather than trusting list append order
    indexed_trades = [
        (idx, t, _parse_closed_timestamp(t.get("closed_at")))
        for idx, t in enumerate(pair_trades)
    ]
    _, last_trade, closed_dt = max(
        indexed_trades,
        key=lambda item: (item[2] is not None, item[2] or datetime.min.replace(tzinfo=timezone.utc), item[0]),
    )
    if last_trade.get("outcome") != "LOSS" or closed_dt is None:
        return False, 0.0

    now_dt = now_utc or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    elapsed_mins = (now_dt - closed_dt).total_seconds() / 60.0
    if elapsed_mins < cooldown_minutes:
        remaining = cooldown_minutes - elapsed_mins
        return True, remaining

    return False, 0.0


def calculate_liquidity_bounds_tp_sl(
    df: pd.DataFrame,
    entry: float,
    is_long: bool,
    pair_name: str,
    pip: float,
    digits: int,
    invalidation_level: float | None = None,
    min_pips: float = 15.0,
    max_pips: float = 25.0
) -> tuple[float, float, float, float, float, str]:
    """Computes canonical 1:1.50 R:R Take Profit and Stop Loss."""
    dir_str = "LONG" if is_long else "SHORT"
    tp, sl = calculate_tp_sl(entry, dir_str, pair_name, CANONICAL_TAKE_PROFIT_PIPS, CANONICAL_STOP_LOSS_PIPS)
    return (
        float(tp),
        float(sl),
        CANONICAL_TAKE_PROFIT_PIPS,
        CANONICAL_STOP_LOSS_PIPS,
        CANONICAL_RISK_REWARD_RATIO,
        f"Canonical 1:1.50 Target ({CANONICAL_TAKE_PROFIT_PIPS}p TP / {CANONICAL_STOP_LOSS_PIPS}p SL)",
    )
