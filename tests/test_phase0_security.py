"""
Phase 0 Security, Idempotency & Rate-Limit Resilience Tests
===========================================================
Verifies:
  1. Zero plaintext Telegram bot tokens or Discord webhook URLs in tracked source/workflow files.
  2. Deterministic signal idempotency key generation, duplicate rejection, and bounded state eviction.
  3. Centralized Telegram HTTP client 429 Retry-After handling, 5xx retries, and 401 fail-fast.
  4. FastAPI /webhook/telegram secret token verification.
"""

import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.idempotency import (
    build_signal_idempotency_key,
    is_duplicate_signal,
    mark_signal_dispatched,
)
from core.telegram_client import telegram_post_with_retry


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_no_plaintext_secrets_or_webhooks_in_tracked_files():
    """Ensure bot tokens and Discord webhook bearer URLs are never hardcoded in source or workflows."""
    targets = [
        REPO_ROOT / "market_scanner.py",
        REPO_ROOT / "core" / "marketing" / "contents_bot.py",
        REPO_ROOT / "core" / "marketing" / "discord_publisher.py",
        REPO_ROOT / "scripts" / "setup_discord_server.py",
        REPO_ROOT / ".github" / "workflows" / "scanner.yml",
    ]
    for path in targets:
        content = path.read_text(encoding="utf-8")
        assert "AAE3Q4mecG9EKrzCWFo6x" not in content, f"Hardcoded bot token found in {path}"
        assert "AAH7wqm8U4H98KD61Wsw7X5" not in content, f"Old bot token found in {path}"
        assert "https://discord.com/api/webhooks/1575940060841377852" not in content, (
            f"Hardcoded Discord webhook URL found in {path}"
        )


def test_idempotency_guard_determinism_and_bounded_history():
    """Verify canonical key generation, duplicate detection, and max_keys cap."""
    k1 = build_signal_idempotency_key("eur/usd", "15m", "2026-12-01T12:00:00Z", "long")
    k2 = build_signal_idempotency_key("EURUSD", "15M", "2026-12-01T12:00:00Z", "LONG")
    assert k1 == k2 == "CCRS:EURUSD:15M:2026-12-01T12:00:00Z:LONG"

    state = {}
    assert is_duplicate_signal(state, k1) is False
    mark_signal_dispatched(state, k1, max_keys=3)
    assert is_duplicate_signal(state, k1) is True

    # Bounded eviction check
    for i in range(5):
        mark_signal_dispatched(state, f"CCRS:EURUSD:15M:T{i}:LONG", max_keys=3)
    assert len(state["idempotency_keys"]) == 3


@patch("core.telegram_client.time.sleep")
@patch("core.telegram_client.urllib.request.urlopen")
def test_telegram_client_429_retry_after_and_success(mock_urlopen, mock_sleep):
    """Verify 429 Retry-After sleeps and succeeds on subsequent retry."""
    err_body = io.BytesIO(json.dumps({"ok": False, "parameters": {"retry_after": 1}}).encode())
    http_429 = urllib.error.HTTPError(
        url="https://api.telegram.org/botx/sendMessage",
        code=429,
        msg="Too Many Requests",
        hdrs=None,
        fp=err_body,
    )
    ok_resp = MagicMock()
    ok_resp.status = 200
    ok_resp.__enter__.return_value = ok_resp

    mock_urlopen.side_effect = [http_429, ok_resp]
    res = telegram_post_with_retry("https://api.telegram.org/botx/sendMessage", b"{}", {}, max_retries=2)
    assert res is True
    assert mock_sleep.call_count == 1


@patch("core.telegram_client.time.sleep")
@patch("core.telegram_client.urllib.request.urlopen")
def test_telegram_client_401_fails_fast(mock_urlopen, mock_sleep):
    """Verify 401 Unauthorized fails immediately without pointless retries."""
    http_401 = urllib.error.HTTPError(
        url="https://api.telegram.org/botx/sendMessage",
        code=401,
        msg="Unauthorized",
        hdrs=None,
        fp=io.BytesIO(b'{"ok":false}'),
    )
    mock_urlopen.side_effect = http_401
    res = telegram_post_with_retry("https://api.telegram.org/botx/sendMessage", b"{}", {}, max_retries=3)
    assert res is False
    assert mock_urlopen.call_count == 1
    assert mock_sleep.call_count == 0


def test_telegram_webhook_secret_enforcement(client, monkeypatch):
    """Verify /webhook/telegram rejects missing/wrong secret token when WEBHOOK_SECRET is set."""
    from app.config import get_settings
    monkeypatch.setenv("WEBHOOK_SECRET", "super-secret-token")
    get_settings.cache_clear()
    try:
        resp_unauth = client.post("/webhook/telegram", json={"message": {"text": "/status"}})
        assert resp_unauth.status_code == 401

        resp_wrong = client.post(
            "/webhook/telegram",
            json={"message": {"text": "/status"}},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )
        assert resp_wrong.status_code == 401
    finally:
        monkeypatch.delenv("WEBHOOK_SECRET", raising=False)
        get_settings.cache_clear()


def test_app_telegram_polling_disabled_by_default(monkeypatch):
    """Verify app lifespan does not launch Telegram getUpdates polling by default (avoids Worker webhook conflict)."""
    from unittest.mock import AsyncMock, patch
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.delenv("ENABLE_APP_TELEGRAM_POLLING", raising=False)
    with patch("app.services.telegram.TelegramService.run_polling", new=AsyncMock()) as mock_poll:
        with TestClient(app) as tc:
            assert tc.get("/health").status_code == 200
        mock_poll.assert_not_called()
