"""
Cross-Promotional & Referral Attribution Tests
==============================================
Verifies:
  1. Partner CRUD & cooldown-gated cross-promo publishing + auto-delete after N hours.
  2. Deep-link `/start promo_<code>` increments `attributed_joins` & logs REFERRAL_JOIN audit event.
  3. `/promo` and `/start promo_<code>` commands in `handle_contents_bot_update`.
  4. External 3rd-party promo kit contains zero fabricated win-rate claims.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.database.models import AuditEventModel, CrossPromoPartnerModel
from core.marketing.cross_promo import (
    generate_external_promo_kit,
    list_cross_promo_partners,
    record_referral_start,
    run_cross_promo_cycle,
    upsert_cross_promo_partner,
)


def test_cross_promo_cycle_post_cooldown_and_autodelete(db_session):
    upsert_cross_promo_partner(
        partner_code="fx_alpha",
        channel_name="FX Alpha Hub",
        channel_url="https://t.me/fx_alpha_hub",
        promo_text="Daily institutional macro notes.",
        cooldown_hours=24,
        auto_delete_hours=12,
        session=db_session,
    )

    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    res1 = run_cross_promo_cycle(now_utc=t0, session=db_session)
    assert res1["posted_partner"] == "fx_alpha"
    assert res1["deleted"] == 0

    partners = list_cross_promo_partners(session=db_session)
    assert partners[0]["impressions"] == 1

    # Immediate second cycle within 12h: neither deletes nor double-posts
    res2 = run_cross_promo_cycle(now_utc=t0 + timedelta(hours=2), session=db_session)
    assert res2["posted_partner"] is None
    assert res2["deleted"] == 0

    # Default cycle (auto_delete_enabled=False) MUST NOT delete partner posts
    res_no_del = run_cross_promo_cycle(now_utc=t0 + timedelta(hours=13), session=db_session)
    assert res_no_del["deleted"] == 0
    assert res_no_del["posted_partner"] is None

    # Explicit opt-in auto_delete_enabled=True deletes expired post
    res3 = run_cross_promo_cycle(now_utc=t0 + timedelta(hours=13), auto_delete_enabled=True, session=db_session)
    assert res3["deleted"] == 1
    assert res3["posted_partner"] is None


def test_referral_attribution_and_promo_kit(db_session):
    upsert_cross_promo_partner(
        partner_code="tgstat",
        channel_name="TGStat",
        channel_url="https://t.me/tgstat",
        promo_text="Analytics",
        session=db_session,
    )
    res = record_referral_start("promo_tgstat", telegram_user_id="123456", session=db_session)
    assert res["attributed"] is True
    assert res["kind"] == "CROSS_PROMO"

    row = db_session.query(CrossPromoPartnerModel).filter(CrossPromoPartnerModel.partner_code == "tgstat").first()
    assert row.attributed_joins == 1

    ev = db_session.query(AuditEventModel).filter(AuditEventModel.event_type == "REFERRAL_JOIN").first()
    assert ev is not None

    kit = generate_external_promo_kit("tgstat")
    assert "t.me/ccrs_forex_signals" in kit
    assert "start=promo_tgstat" in kit
    assert "68%" not in kit


@patch("core.marketing.contents_bot.send_contents_message")
def test_contents_bot_promo_and_start_referral_commands(mock_send):
    from core.marketing.contents_bot import handle_contents_bot_update
    mock_send.return_value = True

    ok_promo = handle_contents_bot_update({
        "message": {"chat": {"id": "8142877259"}, "from": {"id": 8142877259}, "text": "/promo"}
    })
    assert ok_promo is True
    assert "CROSS-PROMO" in mock_send.call_args[0][1]

    ok_start = handle_contents_bot_update({
        "message": {"chat": {"id": "8142877259"}, "from": {"id": 8142877259}, "text": "/start promo_tgstat"}
    })
    assert ok_start is True
