import shutil
import subprocess
from pathlib import Path

import pytest


def test_cloudflare_worker_security_suite():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not installed")

    script = Path(__file__).resolve().parent / "test_worker_security.mjs"
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"Worker security test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "WORKER_SECURITY_CHECKS_OK" in proc.stdout


def test_run_telegram_bot_supervisor_requires_operator_auth(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock, patch
    import asyncio
    from scripts import run_telegram_bot

    monkeypatch.setattr(run_telegram_bot, "TELEGRAM_CHAT_ID", "")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert run_telegram_bot.is_authorized_operator("999999", "999999") is False

    monkeypatch.setenv("TELEGRAM_CHAT_ID", "111222,333444")
    assert run_telegram_bot.is_authorized_operator("111222") is True
    assert run_telegram_bot.is_authorized_operator("999999") is False

    fake_client = MagicMock()
    with patch.object(run_telegram_bot, "sync_ledger_from_cloud", new=AsyncMock()) as mock_sync, \
         patch.object(run_telegram_bot, "send_telegram", new=AsyncMock()) as mock_send:
        asyncio.run(run_telegram_bot.dispatch_request(fake_client, "999999", "/clear", sender_id="999999"))
        mock_sync.assert_not_called()
        mock_send.assert_not_called()


def test_scanner_webhook_watchdog_preserves_secret_token(monkeypatch):
    import sys
    from unittest.mock import MagicMock, patch
    import market_scanner

    monkeypatch.setattr(market_scanner, "TELEGRAM_BOT_TOKEN", "bot-tok")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)

    saved_pytest = sys.modules.pop("pytest", None)
    try:
        with patch("httpx.get") as mock_get, patch("httpx.post") as mock_post:
            assert market_scanner.ensure_telegram_webhook_active() is False
            mock_get.assert_not_called()
            mock_post.assert_not_called()

        monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "my-tg-secret")
        get_resp = MagicMock(status_code=200)
        get_resp.json.return_value = {"ok": True, "result": {"url": ""}}
        post_resp = MagicMock(status_code=200)
        post_resp.json.return_value = {"ok": True}

        with patch("httpx.get", return_value=get_resp), patch("httpx.post", return_value=post_resp) as mock_post:
            assert market_scanner.ensure_telegram_webhook_active() is True
            sent_json = mock_post.call_args.kwargs["json"]
            assert sent_json["secret_token"] == "my-tg-secret"
    finally:
        if saved_pytest is not None:
            sys.modules["pytest"] = saved_pytest


def test_load_trade_records_pulls_authenticated_export_endpoint(monkeypatch, tmp_path):
    import sys
    from unittest.mock import MagicMock, patch
    import market_scanner

    ledger_path = tmp_path / "trade_records.json"
    monkeypatch.setattr(market_scanner, "TRADE_RECORDS_FILE", str(ledger_path))
    monkeypatch.setenv("WORKER_ADMIN_SECRET", "exp-sec")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {
        "resolved_ledger": {
            "active": {"EURUSD_15M": {"pair": "EURUSD", "status": "OPEN"}},
            "completed": [],
        }
    }
    fake_client = MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.get.return_value = fake_resp

    saved_pytest = sys.modules.pop("pytest", None)
    try:
        with patch("httpx.Client", return_value=fake_client), \
             patch.object(market_scanner, "save_trade_records"):
            recs = market_scanner.load_trade_records()
        call_args = fake_client.get.call_args
        assert call_args.args[0].endswith("/export_trades")
        assert call_args.kwargs["headers"]["Authorization"] == "Bearer exp-sec"
        assert "EURUSD_15M" in recs["active_trades"]
    finally:
        if saved_pytest is not None:
            sys.modules["pytest"] = saved_pytest
