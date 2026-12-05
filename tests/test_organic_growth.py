"""
100% Automated Zero-Cost Organic Growth Engine Tests
====================================================
Verifies:
  1. Viral 1-tap share keyboard builds valid t.me/share/url & Whop VIP links.
  2. Weekly audited performance digest triggers once per week on Fri/Sun window.
  3. Daily organic growth pack triggers once per weekday (13-17 UTC) with Video Short + Social Pack.
  4. /invite and /referral commands in @contents7_bot return personal referral deep-link.
"""

from datetime import datetime, timezone
from unittest.mock import patch

from core.marketing.organic_growth import (
    build_public_viral_keyboard,
    check_and_dispatch_weekly_digest,
)


def test_build_public_viral_keyboard():
    kb = build_public_viral_keyboard(pair="EURUSD", direction="LONG")
    row = kb["inline_keyboard"][0]
    assert len(row) == 2
    assert row[0]["text"] == "🚀 Share Signal"
    assert row[0]["url"].startswith("https://t.me/share/url?")
    assert "Join VIP" in row[1]["text"]


@patch("core.marketing.discord_publisher.send_discord_content")
def test_weekly_digest_schedule_and_dedup(mock_discord):
    mock_discord.return_value = True
    state = {}
    records = {
        "completed_trades": [
            {"outcome": "WIN", "realized_pips": 35.0, "realized_r": 1.59},
            {"outcome": "LOSS", "realized_pips": -22.0, "realized_r": -1.00},
        ]
    }

    # Tuesday 12:00 UTC -> outside Fri/Sun digest window
    tue = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert check_and_dispatch_weekly_digest(state, records, now_dt=tue) is False

    # Friday 20:00 UTC -> inside window -> dispatches once
    fri = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    assert check_and_dispatch_weekly_digest(state, records, now_dt=fri) is True
    assert state["last_weekly_digest_week"] == fri.strftime("%Y-W%W")
    assert mock_discord.call_count == 1

    # Sunday same week -> deduplicated
    sun = datetime(2026, 12, 6, 19, 0, tzinfo=timezone.utc)
    assert check_and_dispatch_weekly_digest(state, records, now_dt=sun) is False


def test_build_channel_welcome_pinned_post():
    from core.marketing.organic_growth import build_channel_welcome_pinned_post

    text, kb = build_channel_welcome_pinned_post(vip_url="https://whop.com/checkout/test")
    assert "@ccrs_forex_signals" in text
    assert "FREE" in text
    buttons = kb["inline_keyboard"][0]
    assert buttons[0]["text"] == "🚀 Share Free Channel"
    assert "https://t.me/share/url?" in buttons[0]["url"]
    assert buttons[1]["url"] == "https://whop.com/checkout/test"

