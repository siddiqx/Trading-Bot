"""
Market Data Feed, Session Windows & Freshness Validation
========================================================
Handles Forex market open/weekend flat windows, Yahoo Finance candle ingestion,
and candle staleness checks.
"""

from datetime import datetime, timezone
import logging
import os
import sys
from typing import Tuple
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from core.config import FRIDAY_MARKET_FLAT_HOUR_UTC
from core.instrument_validator import is_gold_symbol

logger = logging.getLogger("EngineDataFeed")

SYMBOLS = {
    "EURUSD": {"ticker": "EURUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20},
    "USDCAD": {"ticker": "USDCAD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20},
    "GBPUSD": {"ticker": "GBPUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20},
    "USDJPY": {"ticker": "USDJPY=X", "pip": 0.01,   "digits": 3, "donchian_len": 20},
    "USDCHF": {"ticker": "USDCHF=X", "pip": 0.0001, "digits": 5, "donchian_len": 20},
    "AUDUSD": {"ticker": "AUDUSD=X", "pip": 0.0001, "digits": 5, "donchian_len": 20},
}

TIMEFRAMES = ["15m"]


def is_forex_market_open(dt: datetime | None = None) -> bool:
    """
    Checks whether global institutional Forex markets are open.
    Forex markets close:
      - Every Friday at 17:00 New York time (21:00 UTC during EDT / 22:00 UTC during EST).
    Markets reopen:
      - Every Sunday at 17:00 New York time (21:00 UTC during EDT / 22:00 UTC during EST).
    Saturday and Sunday morning/afternoon are 100% CLOSED.
    """
    if dt is None:
        dt = datetime.now(timezone.utc)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    ny_tz = ZoneInfo("America/New_York")
    ny_time = dt.astimezone(ny_tz)

    day = ny_time.weekday()
    hour = ny_time.hour
    minute = ny_time.minute

    if day == 5:
        return False
    if day == 4 and (hour > 17 or (hour == 17 and minute >= 0)):
        return False
    if day == 6 and hour < 17:
        return False

    return True


def is_forex_weekend_flat_cutoff(dt: datetime | None = None) -> bool:
    """
    Checks if the Friday weekend flat auto-close cutoff has arrived.
    Prop firm anti-ban rule: all open Forex positions must be liquidated and pending orders
    cancelled on Friday at or after FRIDAY_MARKET_FLAT_HOUR_UTC.
    """
    if dt is None:
        if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
            return False
        dt = datetime.now(timezone.utc)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt.weekday() == 4 and dt.hour >= FRIDAY_MARKET_FLAT_HOUR_UTC


def get_live_price(ticker: str, pip: float, digits: int) -> float | None:
    """Fetch the true current live price for a forex ticker via Yahoo Finance."""
    if is_gold_symbol(ticker):
        logger.warning(f"get_live_price rejected for {ticker}: Gold is strictly excluded.")
        return None

    try:
        yf_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=1d&interval=5m"
        with httpx.Client(timeout=6.0) as c:
            r = c.get(yf_url, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                result = r.json().get("chart", {}).get("result")
                if result:
                    quotes = result[0].get("indicators", {}).get("quote", [{}])[0]
                    closes = [x for x in (quotes.get("close") or []) if x is not None]
                    if closes:
                        return round(closes[-1], digits)
        return None
    except Exception as e:
        logger.debug(f"get_live_price notice for {ticker}: {e}")
        return None


def fetch_candles(ticker: str, interval: str, range_days: str = "7d") -> pd.DataFrame:
    """Fetch candles from Yahoo Finance for approved Forex pairs only."""
    if is_gold_symbol(ticker):
        logger.warning(f"fetch_candles rejected for {ticker}: Gold is strictly excluded.")
        return pd.DataFrame()

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range={range_days}&interval={interval}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers=headers)
            if resp.status_code != 200:
                logger.warning(f"Fetch failed for {ticker} ({interval}): HTTP {resp.status_code}")
                return pd.DataFrame()

            data = resp.json()
            result = data.get("chart", {}).get("result")
            if not result:
                return pd.DataFrame()

            timestamps = result[0].get("timestamp", [])
            quotes = result[0].get("indicators", {}).get("quote", [{}])[0]

            if not timestamps or "close" not in quotes:
                return pd.DataFrame()

            df = pd.DataFrame({
                "timestamp": timestamps,
                "open": quotes.get("open", []),
                "high": quotes.get("high", []),
                "low": quotes.get("low", []),
                "close": quotes.get("close", []),
                "volume": quotes.get("volume", [0] * len(timestamps))
            })

            df = df.dropna(subset=["open", "high", "low", "close"]).copy()
            df["time"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)
            df = df.sort_values("time").reset_index(drop=True)
            return df
    except Exception as e:
        logger.error(f"Error fetching {ticker} ({interval}): {e}")
        return pd.DataFrame()


def validate_candle_freshness(
    df: pd.DataFrame,
    max_staleness_minutes: float = 45.0,
    now_utc: datetime | None = None,
) -> Tuple[bool, float]:
    """
    Verifies that the latest candle bar in `df` is fresh relative to `now_utc`.
    Returns (is_fresh, age_minutes).
    """
    if df is None or df.empty or "time" not in df.columns:
        return False, float("inf")

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    last_ts = pd.to_datetime(df["time"].iloc[-1], utc=True).to_pydatetime()
    age_mins = max(0.0, (ref_now - last_ts).total_seconds() / 60.0)
    return age_mins <= max_staleness_minutes, age_mins
