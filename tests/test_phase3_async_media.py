"""
Phase 3 Async Media Queue, Webhook Ingress & Containerization Tests
==================================================================
Verifies:
  1. Async media queue deduplicates concurrent renders for the same (chat_id, style, pair).
  2. FastAPI `/webhook/contents` enforces secret token and dispatches @contents7_bot commands.
  3. Production Dockerfile, .dockerignore, docker-compose.yml, and fly.toml contain required safety & ffmpeg directives.
"""

from pathlib import Path
from unittest.mock import patch

from core.marketing import media_queue

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_media_queue_deduplicates_inflight_renders():
    key = media_queue._make_job_key("8142877259", "smc", "EURUSD")
    with media_queue._INFLIGHT_LOCK:
        media_queue._INFLIGHT_KEYS.add(key)

    try:
        accepted, fut = media_queue.enqueue_video_render(
            chat_id="8142877259",
            pair="EURUSD",
            style="smc",
            force_sync=True,
        )
        assert accepted is False
        assert fut is None
    finally:
        with media_queue._INFLIGHT_LOCK:
            media_queue._INFLIGHT_KEYS.discard(key)


@patch("core.marketing.contents_bot.send_contents_message")
def test_webhook_contents_endpoint_auth_and_dispatch(mock_send, client, monkeypatch):
    from app.config import get_settings
    mock_send.return_value = True
    monkeypatch.setenv("WEBHOOK_SECRET", "phase3-secret")
    get_settings.cache_clear()

    try:
        unauth = client.post("/webhook/contents", json={"message": {"chat": {"id": "8142877259"}, "text": "/help"}})
        assert unauth.status_code == 401

        ok = client.post(
            "/webhook/contents",
            json={"message": {"chat": {"id": "8142877259"}, "text": "/help"}},
            headers={"X-Telegram-Bot-Api-Secret-Token": "phase3-secret"},
        )
        assert ok.status_code == 200
        assert ok.json()["ok"] is True
        assert ok.json()["handled"] is True
        assert mock_send.call_count == 1
    finally:
        monkeypatch.delenv("WEBHOOK_SECRET", raising=False)
        get_settings.cache_clear()


def test_containerization_artifacts_valid():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "ffmpeg" in dockerfile
    assert "USER appuser" in dockerfile
    assert "HEALTHCHECK" in dockerfile

    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in dockerignore

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "api:" in compose
    assert "scanner:" in compose
    assert "contents_bot:" in compose

    fly = (REPO_ROOT / "fly.toml").read_text(encoding="utf-8")
    assert "contents_bot" in fly
    assert 'path = "/health"' in fly
