"""Institutional Real-Time Economic News Filter.

Fetches and caches High-Impact macroeconomic events (Forex Factory API).
Enforces trading pauses around major volatility catalysts (NFP, CPI, FOMC, Rate Decisions)
to protect proprietary trading firm accounts from spread blowouts and slippage spikes.
"""

import json
import logging
import os
import urllib.request
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Any

from core.config import (
    NEWS_FILTER_ENABLED,
    NEWS_FILTER_BUFFER_MINUTES,
    FLASH_PMI_BUFFER_MINUTES,
    NEWS_EXIT_BUFFER_MINUTES,
    NEWS_CACHE_MAX_AGE_HOURS,
    NEWS_CALENDAR_URL,
)

logger = logging.getLogger("NewsFilter")

# Cache to avoid excessive API requests (TTL: 15 minutes)
_CALENDAR_CACHE: List[Dict[str, Any]] = []
_CACHE_TIMESTAMP: Optional[datetime] = None
_CACHE_TTL_SECONDS = 900  # 15 minutes
_LAST_CALENDAR_UNAVAILABLE: bool = False
NEWS_FILTER_FAIL_CLOSED: bool = os.getenv("NEWS_FILTER_FAIL_CLOSED", "true").strip().lower() in ("true", "1", "yes")


def fetch_economic_calendar(calendar_url: str = NEWS_CALENDAR_URL, force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Fetch high-impact calendar events with in-memory and disk fallback caching."""
    global _CALENDAR_CACHE, _CACHE_TIMESTAMP, _LAST_CALENDAR_UNAVAILABLE
    now = datetime.now(timezone.utc)

    if not force_refresh and _CACHE_TIMESTAMP and (now - _CACHE_TIMESTAMP).total_seconds() < _CACHE_TTL_SECONDS:
        _LAST_CALENDAR_UNAVAILABLE = False
        return _CALENDAR_CACHE

    try:
        req = urllib.request.Request(
            calendar_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InstitutionalBot/3.3"}
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, list):
                _CALENDAR_CACHE = data
                _CACHE_TIMESTAMP = now
                _LAST_CALENDAR_UNAVAILABLE = False
                logger.info(f"Updated economic calendar cache with {len(data)} events.")
                try:
                    from core.persistence import atomic_write_json
                    atomic_write_json("data/ff_calendar_cache.json", data)
                except Exception:
                    pass
                return _CALENDAR_CACHE
    except Exception as ex:
        logger.warning(f"Could not refresh economic calendar from {calendar_url}: {ex}. Using cached data if available.")
        max_age_seconds = max(0.0, float(NEWS_CACHE_MAX_AGE_HOURS) * 3600.0)
        if _CALENDAR_CACHE:
            cache_age_seconds = (now - _CACHE_TIMESTAMP).total_seconds() if _CACHE_TIMESTAMP else float("inf")
            if cache_age_seconds <= max_age_seconds:
                _LAST_CALENDAR_UNAVAILABLE = False
                return _CALENDAR_CACHE
            logger.warning(
                f"In-memory economic calendar cache expired ({cache_age_seconds / 3600.0:.1f}h > "
                f"{NEWS_CACHE_MAX_AGE_HOURS:.1f}h limit); discarding stale events."
            )
            _CALENDAR_CACHE = []
            _CACHE_TIMESTAMP = None
        # Secondary fallback: restore from persistent disk cache only if fresh enough
        disk_cache_path = "data/ff_calendar_cache.json"
        try:
            if os.path.exists(disk_cache_path):
                disk_mtime = os.path.getmtime(disk_cache_path)
                disk_age_seconds = max(0.0, now.timestamp() - disk_mtime)
                if disk_age_seconds <= max_age_seconds:
                    with open(disk_cache_path, "r", encoding="utf-8") as f:
                        disk_data = json.load(f)
                        if isinstance(disk_data, list) and disk_data:
                            _CALENDAR_CACHE = disk_data
                            _CACHE_TIMESTAMP = datetime.fromtimestamp(disk_mtime, tz=timezone.utc)
                            _LAST_CALENDAR_UNAVAILABLE = False
                            logger.info(
                                f"Loaded {len(disk_data)} calendar events from disk fallback cache "
                                f"(age {disk_age_seconds / 3600.0:.1f}h)."
                            )
                            return _CALENDAR_CACHE
                else:
                    logger.warning(
                        f"Disk economic calendar cache {disk_cache_path} is stale "
                        f"({disk_age_seconds / 3600.0:.1f}h > {NEWS_CACHE_MAX_AGE_HOURS:.1f}h limit); ignoring stale cache."
                    )
        except Exception:
            pass

    _LAST_CALENDAR_UNAVAILABLE = True
    return []


def parse_event_time(date_str: str) -> Optional[datetime]:
    """Parse ISO 8601 date string to timezone-aware UTC datetime."""
    try:
        dt = datetime.fromisoformat(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def is_news_window_active(
    pair: str,
    now_utc: Optional[datetime] = None,
    buffer_minutes: int = NEWS_FILTER_BUFFER_MINUTES,
    events: Optional[List[Dict[str, Any]]] = None,
    apply_flash_pmi_extension: bool = True,
    fail_closed: Optional[bool] = None,
) -> Tuple[bool, str]:
    """Check whether a High-Impact news event or Flash PMI release is within the buffer window.

    Args:
        pair: 6-character Forex pair symbol (e.g. 'EURUSD', 'USDJPY').
        now_utc: Reference UTC datetime (defaults to current UTC time).
        buffer_minutes: Minutes before and after the event to suppress trading.
        events: Optional pre-loaded calendar event list (used in backtests and mocks).
        apply_flash_pmi_extension: When True (entry gating), extend Flash PMI windows to
            FLASH_PMI_BUFFER_MINUTES. Set False for tight exit-side prop-firm news blackouts.
        fail_closed: Override NEWS_FILTER_FAIL_CLOSED when calendar data is unavailable.

    Returns:
        Tuple of (is_active: bool, reason: str).
    """
    if not NEWS_FILTER_ENABLED:
        return False, ""

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    clean_pair = pair.replace("=X", "").upper()
    if len(clean_pair) < 6:
        return False, ""

    base_curr = clean_pair[:3]
    quote_curr = clean_pair[3:6]
    target_currencies = {base_curr, quote_curr}

    effective_fail_closed = NEWS_FILTER_FAIL_CLOSED if fail_closed is None else bool(fail_closed)
    if events is not None:
        calendar_events = events
    else:
        calendar_events = fetch_economic_calendar()
        if _LAST_CALENDAR_UNAVAILABLE and not calendar_events and effective_fail_closed:
            return True, "Economic calendar unavailable with empty cache (fail-closed risk blackout)"

    for ev in calendar_events:
        impact = str(ev.get("impact") or "")
        title = str(ev.get("title") or "")
        title_lower = title.lower()
        country = str(ev.get("country") or "").upper()

        is_high = (impact == "High")
        is_flash_pmi = ("flash" in title_lower and "pmi" in title_lower)
        is_tier1_us_catalyst = (
            country == "USD"
            and impact == "Medium"
            and (
                ("ism " in title_lower and "pmi" in title_lower)
                or "jolts" in title_lower
                or ("adp" in title_lower and ("non-farm" in title_lower or "employment" in title_lower))
            )
        )

        # Suppress trading for High-Impact macro events, preliminary Flash PMIs, and
        # Tier-1 USD catalysts (ISM PMI, JOLTS, ADP) that are occasionally tagged Medium.
        # Regular Medium/Low events (Retail Sales, Final PMI, Consumer Sentiment, etc.)
        # remain ignored to preserve normal trade frequency.
        if not (is_high or is_flash_pmi or is_tier1_us_catalyst):
            continue

        if country not in target_currencies:
            continue

        date_raw = ev.get("date")
        if not date_raw:
            continue

        ev_time = parse_event_time(date_raw)
        if not ev_time:
            continue

        # Flash PMIs often spark institutional positioning up to 45 minutes prior to release
        # (e.g., French Flash PMI at 08:15 UTC affecting the 07:30 UTC London open candle).
        effective_buffer = (
            max(buffer_minutes, FLASH_PMI_BUFFER_MINUTES)
            if (is_flash_pmi and apply_flash_pmi_extension)
            else buffer_minutes
        )
        buffer_delta = timedelta(minutes=effective_buffer)

        # Check window: [ev_time - buffer, ev_time + buffer]
        start_win = ev_time - buffer_delta
        end_win = ev_time + buffer_delta

        if start_win <= now_utc <= end_win:
            diff_min = int((ev_time - now_utc).total_seconds() / 60)
            if is_high:
                event_type = "High-Impact News"
            elif is_flash_pmi:
                event_type = "Flash PMI Release"
            else:
                event_type = "Tier-1 Macro Catalyst"
            if diff_min > 0:
                reason = f"{event_type} '{title}' ({country}) in {diff_min}m"
            elif diff_min < 0:
                reason = f"{event_type} '{title}' ({country}) occurred {abs(diff_min)}m ago"
            else:
                reason = f"{event_type} '{title}' ({country}) releasing right now"
            return True, reason

    return False, ""


def is_news_exit_blocked(
    pair: str,
    now_utc: Optional[datetime] = None,
    events: Optional[List[Dict[str, Any]]] = None,
    buffer_minutes: Optional[int] = None,
) -> Tuple[bool, str]:
    """Check whether active trade closes or SL/TP modifications should pause for news compliance.

    Protects against prop-firm +/-2m high-impact news restrictions (e.g., The5ers High Stakes)
    using NEWS_EXIT_BUFFER_MINUTES without extending Flash PMIs to 45m or failing closed on
    calendar API outages so exits recover cleanly once news clears.
    """
    effective_buffer = NEWS_EXIT_BUFFER_MINUTES if buffer_minutes is None else buffer_minutes
    return is_news_window_active(
        pair=pair,
        now_utc=now_utc,
        buffer_minutes=effective_buffer,
        events=events,
        apply_flash_pmi_extension=False,
        fail_closed=False,
    )
