"""Unit Tests for core.news_filter (Forex Factory High-Impact Economic News Filter)."""

import pytest
from datetime import datetime, timezone, timedelta
from core.news_filter import parse_event_time, is_news_window_active


def test_parse_event_time():
    """Verify ISO 8601 parsing handles offsets and converts to UTC."""
    raw_str = "2026-11-04T14:30:00-05:00"
    dt = parse_event_time(raw_str)
    assert dt is not None
    assert dt.tzinfo is not None
    # 14:30 at UTC-5 is 19:30 UTC
    assert dt.hour == 19
    assert dt.minute == 30


def test_news_window_active_match():
    """Verify active news suppression when a high-impact event is within buffer window."""
    now_utc = datetime(2026, 11, 4, 13, 30, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "Non-Farm Employment Change",
            "country": "USD",
            "date": "2026-11-04T13:45:00Z",  # 15 minutes away
            "impact": "High"
        },
        {
            "title": "Low impact CPI sub-component",
            "country": "EUR",
            "date": "2026-11-04T13:30:00Z",
            "impact": "Low"
        }
    ]

    # EURUSD should be suppressed because USD has High-Impact event in 15 min
    is_active, reason = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is True
    assert "Non-Farm" in reason
    assert "USD" in reason


def test_news_window_inactive_outside_buffer():
    """Verify trades are permitted when news is beyond the 30-minute buffer."""
    now_utc = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "FOMC Rate Decision",
            "country": "USD",
            "date": "2026-11-04T18:00:00Z",  # 6 hours away
            "impact": "High"
        }
    ]

    is_active, reason = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is False
    assert reason == ""


def test_news_window_inactive_unrelated_currency():
    """Verify news on unrelated currency (e.g. JPY) does not block EURUSD."""
    now_utc = datetime(2026, 11, 4, 13, 30, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "BOJ Monetary Policy Statement",
            "country": "JPY",
            "date": "2026-11-04T13:35:00Z",  # 5 minutes away
            "impact": "High"
        }
    ]

    # EURUSD has EUR and USD, not JPY
    is_active_eurusd, _ = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active_eurusd is False

    # USDJPY includes JPY, so it MUST be suppressed
    is_active_usdjpy, reason = is_news_window_active("USDJPY", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active_usdjpy is True
    assert "BOJ" in reason


def test_flash_pmi_medium_impact_blocks_pair():
    """Verify Flash PMI with Medium impact blocks trading within the 45-minute buffer."""
    # French Flash Manufacturing PMI is at 08:15 UTC on Nov 23, 2026.
    # At 07:32 UTC (43 mins before release), EURUSD must be protected.
    now_utc = datetime(2026, 11, 23, 7, 32, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "French Flash Manufacturing PMI",
            "country": "EUR",
            "date": "2026-11-23T08:15:00Z",
            "impact": "Medium"
        }
    ]

    is_active, reason = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is True
    assert "Flash PMI Release" in reason
    assert "French Flash Manufacturing PMI" in reason
    assert "EUR" in reason
    assert "43m" in reason


def test_flash_pmi_high_impact_blocks_pair():
    """Verify Flash PMI with High impact blocks trading and retains High-Impact label."""
    now_utc = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "German Flash Services PMI",
            "country": "EUR",
            "date": "2026-11-23T08:30:00Z",
            "impact": "High"
        }
    ]

    is_active, reason = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is True
    assert "High-Impact News" in reason
    assert "German Flash Services PMI" in reason
    assert "30m" in reason


def test_flash_pmi_outside_buffer_permits_trade():
    """Verify trades are permitted when Flash PMI is beyond the 45-minute buffer."""
    # At 07:00 UTC (75 minutes before 08:15 UTC release), trading is permitted.
    now_utc = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "French Flash Manufacturing PMI",
            "country": "EUR",
            "date": "2026-11-23T08:15:00Z",
            "impact": "Medium"
        }
    ]

    is_active, reason = is_news_window_active("EURUSD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is False
    assert reason == ""


def test_flash_pmi_unrelated_currency_permits_trade():
    """Verify EUR Flash PMI does not suppress USDCAD trading."""
    now_utc = datetime(2026, 11, 23, 7, 45, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "French Flash Services PMI",
            "country": "EUR",
            "date": "2026-11-23T08:15:00Z",
            "impact": "Medium"
        }
    ]

    is_active, reason = is_news_window_active("USDCAD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is False
    assert reason == ""


def test_regular_medium_and_low_impact_events_ignored():
    """Verify standard Medium and Low impact non-Flash-PMI events are never blocked, preserving 100% normal trade frequency."""
    now_utc = datetime(2026, 11, 23, 13, 30, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "Retail Sales m/m",
            "country": "USD",
            "date": "2026-11-23T13:30:00Z",
            "impact": "Medium"
        },
        {
            "title": "Final Manufacturing PMI",
            "country": "EUR",
            "date": "2026-11-23T13:30:00Z",
            "impact": "Medium"
        },
        {
            "title": "Consumer Sentiment Index",
            "country": "USD",
            "date": "2026-11-23T13:35:00Z",
            "impact": "Low"
        },
        {
            "title": "Wholesale Inventories",
            "country": "USD",
            "date": "2026-11-23T13:40:00Z",
            "impact": "Low"
        }
    ]

    for pair in ["EURUSD", "USDCAD", "USDCHF", "AUDUSD"]:
        is_active, reason = is_news_window_active(pair, now_utc=now_utc, buffer_minutes=30, events=mock_events)
        assert is_active is False, f"Expected {pair} to be active, but blocked by {reason}"
        assert reason == ""


@pytest.mark.parametrize("title", [
    "ISM Manufacturing PMI",
    "ISM Services PMI",
    "JOLTS Job Openings",
    "ADP Non-Farm Employment Change",
])
def test_tier1_us_medium_catalysts_block_usd_pairs(title):
    """Verify Tier-1 USD catalysts (ISM PMI, JOLTS, ADP) tagged Medium still block USD pairs within buffer."""
    now_utc = datetime(2026, 12, 1, 14, 45, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": title,
            "country": "USD",
            "date": "2026-12-01T15:00:00Z",  # 15 minutes away
            "impact": "Medium",
        }
    ]

    for pair in ["EURUSD", "USDCAD", "USDCHF", "AUDUSD"]:
        is_active, reason = is_news_window_active(pair, now_utc=now_utc, buffer_minutes=30, events=mock_events)
        assert is_active is True, f"Expected {pair} to be blocked by {title}"
        assert "Tier-1 Macro Catalyst" in reason
        assert title in reason


def test_tier1_us_medium_catalyst_outside_buffer_permits_trade():
    """Verify Tier-1 USD catalysts do not block trades outside the 30-minute buffer."""
    now_utc = datetime(2026, 12, 1, 9, 45, tzinfo=timezone.utc)
    mock_events = [
        {
            "title": "ISM Manufacturing PMI",
            "country": "USD",
            "date": "2026-12-01T15:00:00Z",  # 5h15m away
            "impact": "Medium",
        }
    ]

    is_active, reason = is_news_window_active("USDCAD", now_utc=now_utc, buffer_minutes=30, events=mock_events)
    assert is_active is False
    assert reason == ""


def test_news_filter_fails_closed_when_feed_down_and_cache_empty(monkeypatch, tmp_path):
    """Verify live news check fails closed if ForexFactory is unreachable and local cache is empty."""
    from unittest.mock import patch
    from core import news_filter

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(news_filter, "_CALENDAR_CACHE", [])
    monkeypatch.setattr(news_filter, "_CACHE_TIMESTAMP", None)
    monkeypatch.setattr(news_filter, "_LAST_CALENDAR_UNAVAILABLE", False)

    with patch("urllib.request.urlopen", side_effect=TimeoutError("FF timeout")):
        blocked, reason = is_news_window_active("EURUSD", now_utc=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc))

    assert blocked is True
    assert "fail-closed" in reason.lower()


def test_stale_disk_and_memory_calendar_cache_fails_closed(monkeypatch, tmp_path):
    """Verify calendar cache older than NEWS_CACHE_MAX_AGE_HOURS is ignored and fails closed."""
    import json
    import os
    from datetime import timedelta
    from unittest.mock import patch
    from core import news_filter

    monkeypatch.chdir(tmp_path)
    cache_dir = tmp_path / "data"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "ff_calendar_cache.json"
    cache_file.write_text(
        json.dumps([{"title": "Old Event", "country": "EUR", "date": "2026-11-20T12:00:00Z", "impact": "High"}]),
        encoding="utf-8",
    )
    stale_epoch = (datetime.now(timezone.utc) - timedelta(hours=30)).timestamp()
    os.utime(cache_file, (stale_epoch, stale_epoch))

    monkeypatch.setattr(news_filter, "NEWS_CACHE_MAX_AGE_HOURS", 24.0)
    monkeypatch.setattr(news_filter, "_CALENDAR_CACHE", [{"title": "Expired Mem", "country": "USD", "date": "2026-11-20T12:00:00Z", "impact": "High"}])
    monkeypatch.setattr(news_filter, "_CACHE_TIMESTAMP", datetime.now(timezone.utc) - timedelta(hours=30))
    monkeypatch.setattr(news_filter, "_LAST_CALENDAR_UNAVAILABLE", False)

    with patch("urllib.request.urlopen", side_effect=TimeoutError("FF timeout")):
        blocked, reason = news_filter.is_news_window_active(
            "EURUSD", now_utc=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        )

    assert blocked is True
    assert "fail-closed" in reason.lower()
    assert news_filter._CALENDAR_CACHE == []
    assert news_filter._LAST_CALENDAR_UNAVAILABLE is True

    # Verify a fresh (< 24h) disk cache IS still used when network fails
    fresh_epoch = (datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()
    os.utime(cache_file, (fresh_epoch, fresh_epoch))
    with patch("urllib.request.urlopen", side_effect=TimeoutError("FF timeout")):
        events = news_filter.fetch_economic_calendar(force_refresh=True)
    assert len(events) == 1
    assert news_filter._LAST_CALENDAR_UNAVAILABLE is False


def test_is_news_exit_blocked_high_stakes_window_and_fail_open(monkeypatch, tmp_path):
    """Verify active exit news shield enforces +/-5m around releases without 45m Flash PMI stretch or outage deadlocks."""
    from unittest.mock import patch
    from core import news_filter

    nfp_events = [
        {
            "title": "Non-Farm Employment Change",
            "country": "USD",
            "date": "2026-12-04T13:30:00Z",
            "impact": "High",
        },
        {
            "title": "EUR Flash Manufacturing PMI",
            "country": "EUR",
            "date": "2026-12-04T08:15:00Z",
            "impact": "Medium",
        },
    ]

    # Inside +/-5m around NFP -> active exit MUST defer
    blocked_pre, reason_pre = news_filter.is_news_exit_blocked(
        "EURUSD", now_utc=datetime(2026, 12, 4, 13, 26, tzinfo=timezone.utc), events=nfp_events
    )
    assert blocked_pre is True
    assert "Non-Farm Employment Change" in reason_pre

    blocked_post, _ = news_filter.is_news_exit_blocked(
        "USDCAD", now_utc=datetime(2026, 12, 4, 13, 34, tzinfo=timezone.utc), events=nfp_events
    )
    assert blocked_post is True

    # 7 minutes before NFP -> outside +/-5m exit blackout (entries blocked, active exits allowed)
    blocked_outside, _ = news_filter.is_news_exit_blocked(
        "EURUSD", now_utc=datetime(2026, 12, 4, 13, 23, tzinfo=timezone.utc), events=nfp_events
    )
    assert blocked_outside is False

    # Flash PMI 15m out: entry gate blocks via 45m extension, exit gate does NOT stall
    entry_flash, _ = news_filter.is_news_window_active(
        "EURUSD", now_utc=datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc), events=nfp_events
    )
    exit_flash, _ = news_filter.is_news_exit_blocked(
        "EURUSD", now_utc=datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc), events=nfp_events
    )
    assert entry_flash is True
    assert exit_flash is False

    # Calendar outage fails open for active exits so closes/weekend-flat never deadlock
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(news_filter, "_CALENDAR_CACHE", [])
    monkeypatch.setattr(news_filter, "_CACHE_TIMESTAMP", None)
    monkeypatch.setattr(news_filter, "_LAST_CALENDAR_UNAVAILABLE", False)
    with patch("urllib.request.urlopen", side_effect=TimeoutError("FF outage")):
        exit_outage, reason_outage = news_filter.is_news_exit_blocked(
            "EURUSD", now_utc=datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        )
    assert exit_outage is False
    assert reason_outage == ""


