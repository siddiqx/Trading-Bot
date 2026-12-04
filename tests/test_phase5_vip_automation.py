"""
Phase 5 Whop VIP Automation, Telegram Invite Links & Discord Role Sync Tests
============================================================================
Verifies:
  1. HMAC-SHA256 Whop webhook signature validation.
  2. membership.went_valid creates ACTIVE VIP row, single-use Telegram invite, Discord role grant, and audit log.
  3. membership.went_invalid marks EXPIRED, revokes Telegram + Discord access, and logs audit event.
  4. sweep_expired_vip_memberships automatically revokes expired memberships.
  5. FastAPI /webhook/whop & /webhook/vip/stats endpoints.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from unittest.mock import patch

from app.database.models import AuditEventModel, VipMembershipModel
from core.vip_entitlements import (
    process_whop_webhook_event,
    sweep_expired_vip_memberships,
    verify_whop_signature,
)


def test_verify_whop_signature():
    secret = "whop_sec_test_123"
    body = b'{"action":"membership.went_valid","data":{"id":"mem_1"}}'
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    assert verify_whop_signature(body, digest, secret) is True
    assert verify_whop_signature(body, f"sha256={digest}", secret) is True
    assert verify_whop_signature(body, "bad_sig", secret) is False
    assert verify_whop_signature(body, None, secret) is False


@patch("core.vip_entitlements.sync_discord_vip_role")
@patch("core.vip_entitlements.revoke_telegram_vip_access")
@patch("core.vip_entitlements.create_single_use_telegram_invite")
def test_whop_activation_revocation_and_expiry_sweep(
    mock_invite, mock_revoke_tg, mock_sync_dc, db_session
):
    mock_invite.return_value = "https://t.me/+single_use_vip_1"
    mock_revoke_tg.return_value = True
    mock_sync_dc.return_value = True

    # 1. Activate VIP
    res_act = process_whop_webhook_event({
        "action": "membership.went_valid",
        "data": {
            "id": "mem_vip_001",
            "user_id": "usr_1",
            "email": "trader@example.com",
            "plan_id": "plan_AD4vSV9Uz7vyR",
            "metadata": {"telegram_user_id": "99887766", "discord_user_id": "55443322"},
        },
    }, session=db_session)

    assert res_act["ok"] is True
    assert res_act["status"] == "ACTIVE"
    assert res_act["invite_link"] == "https://t.me/+single_use_vip_1"
    mock_sync_dc.assert_called_with("55443322", grant=True)

    # 2. Revoke VIP
    res_rev = process_whop_webhook_event({
        "action": "membership.went_invalid",
        "data": {"id": "mem_vip_001"},
    }, session=db_session)

    assert res_rev["ok"] is True
    assert res_rev["status"] == "EXPIRED"
    mock_revoke_tg.assert_called_with("99887766")
    mock_sync_dc.assert_called_with("55443322", grant=False)

    # 3. Expiry sweep on an expired active membership
    past_due = VipMembershipModel(
        whop_membership_id="mem_vip_002",
        email="expired@example.com",
        telegram_user_id="11223344",
        discord_user_id="44332211",
        status="ACTIVE",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    db_session.add(past_due)
    db_session.flush()

    revoked = sweep_expired_vip_memberships(session=db_session)
    assert revoked == 1
    assert past_due.status == "EXPIRED"

    ev = db_session.query(AuditEventModel).filter(AuditEventModel.entity_id == "mem_vip_001").all()
    assert len(ev) >= 2


def test_whop_webhook_endpoint_and_vip_stats(client, monkeypatch):
    secret = "whop_endpoint_secret"
    monkeypatch.setenv("WHOP_WEBHOOK_SECRET", secret)
    payload = {
        "action": "membership.went_valid",
        "data": {
            "id": "mem_http_1",
            "email": "vip_http@example.com",
            "plan_id": "plan_AD4vSV9Uz7vyR",
        },
    }
    raw = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()

    unauth = client.post("/webhook/whop", content=raw, headers={"Content-Type": "application/json"})
    assert unauth.status_code == 401

    ok = client.post(
        "/webhook/whop",
        content=raw,
        headers={"Content-Type": "application/json", "X-Whop-Signature": sig},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "ACTIVE"

    assert client.get("/webhook/vip/stats").status_code == 401
    stats = client.get("/webhook/vip/stats", headers={"Authorization": "Bearer test-secret-key-12345"})
    assert stats.status_code == 200
    assert stats.json()["active_vip_members"] >= 1


def test_whop_and_discord_fail_closed_security(client, monkeypatch):
    from core.vip_entitlements import sync_discord_vip_role, verify_whop_signature

    assert verify_whop_signature(b"{}", None, "") is False

    monkeypatch.delenv("WHOP_WEBHOOK_SECRET", raising=False)
    unconfigured = client.post(
        "/webhook/whop",
        json={"action": "membership.went_valid", "data": {"id": "mem_x"}},
    )
    assert unconfigured.status_code == 401

    monkeypatch.setenv("DISCORD_BOT_TOKEN", "bot-tok")
    monkeypatch.setenv("DISCORD_GUILD_ID", "111222333444555666")
    monkeypatch.setenv("DISCORD_VIP_ROLE_ID", "222333444555666777")
    assert sync_discord_vip_role("../../channels/999/messages?", grant=True) is False
