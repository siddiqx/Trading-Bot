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
