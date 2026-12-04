"""TradingView and Telegram Webhook API endpoints."""

import hmac
import json
import os
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.config import get_settings, Settings
from app.database.database import get_db
from app.schemas.signal import SignalPayload, SignalResponse
from app.services.telegram import TelegramService
from app.services.signal_processor import SignalProcessor
from app.database.repository import SignalRepository

router = APIRouter(prefix="/webhook", tags=["Webhooks"])


def _extract_request_secret(
    authorization: str | None = Header(default=None),
    x_webhook_secret: str | None = Header(default=None),
    x_admin_secret: str | None = Header(default=None),
) -> str:
    raw = (authorization or "").strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    if raw:
        return raw
    return (x_webhook_secret or x_admin_secret or "").strip()


def require_webhook_auth(
    settings: Settings = Depends(get_settings),
    authorization: str | None = Header(default=None),
    x_webhook_secret: str | None = Header(default=None),
    x_admin_secret: str | None = Header(default=None),
) -> None:
    """Fail-closed Bearer/Header secret authentication for sensitive webhook read routes."""
    candidates = [
        (settings.WEBHOOK_SECRET or "").strip(),
        (os.environ.get("WORKER_ADMIN_SECRET") or "").strip(),
    ]
    candidates = [c for c in candidates if c]
    if not candidates:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication secret not configured")
    provided = _extract_request_secret(authorization, x_webhook_secret, x_admin_secret)
    if not provided or not any(hmac.compare_digest(provided, c) for c in candidates):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")


def get_signal_processor(settings: Settings = Depends(get_settings)) -> SignalProcessor:
    telegram_service = TelegramService(
        bot_token=settings.TELEGRAM_BOT_TOKEN,
        chat_id=settings.TELEGRAM_CHAT_ID,
    )
    return SignalProcessor(settings=settings, telegram_service=telegram_service)


@router.post(
    "/tradingview",
    response_model=SignalResponse,
    status_code=status.HTTP_200_OK,
    summary="Receive TradingView alert webhook",
)
async def receive_tradingview_signal(
    payload: SignalPayload,
    processor: SignalProcessor = Depends(get_signal_processor),
    db: Session = Depends(get_db),
):
    """Receive, authenticate, deduplicate, store, and broadcast real-time TradingView signals."""
    result = await processor.process_signal(payload, db)

    if result.status == "UNAUTHORIZED":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=result.message,
        )

    return result


@router.get(
    "/stats",
    summary="Get current forward-testing signal statistics",
    dependencies=[Depends(require_webhook_auth)],
)
def get_signal_statistics(db: Session = Depends(get_db)):
    """Retrieve forward-testing database statistics."""
    return SignalRepository.get_stats(db)


@router.get(
    "/last",
    summary="Get the most recent signal",
    dependencies=[Depends(require_webhook_auth)],
)
def get_last_signal(db: Session = Depends(get_db)):
    """Retrieve the most recent signal."""
    signal = SignalRepository.get_latest_signal(db)
    if not signal:
        return {"status": "empty", "message": "No signals recorded yet."}
    return signal


@router.post(
    "/telegram",
    summary="Receive Telegram Bot Webhook Updates for slash commands",
)
async def receive_telegram_update(
    update: dict,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    """Handle incoming Telegram commands (/status, /last, /stats, /help, /strategy)."""
    expected_secret = (settings.WEBHOOK_SECRET or os.environ.get("TELEGRAM_WEBHOOK_SECRET") or "").strip()
    provided = (x_telegram_bot_api_secret_token or "").strip()
    if not expected_secret or not provided or not hmac.compare_digest(provided, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Telegram webhook secret token",
        )

    message = update.get("message", {})
    text = message.get("text", "").strip()
    chat_id = str(message.get("chat", {}).get("id", ""))

    if text.startswith("/"):
        telegram_service = TelegramService(
            bot_token=settings.TELEGRAM_BOT_TOKEN,
            chat_id=chat_id or settings.TELEGRAM_CHAT_ID,
        )
        stats = SignalRepository.get_stats(db)
        last_sig = SignalRepository.get_latest_signal(db)
        reply_text = telegram_service.generate_command_response(text, stats, last_sig)
        await telegram_service.send_message(reply_text, chat_id=chat_id)
        return {"ok": True}

    return {"ok": True}


@router.post(
    "/contents",
    summary="Receive Telegram Bot Webhook Updates for @contents7_bot",
)
async def receive_contents_bot_update(
    update: dict,
    settings: Settings = Depends(get_settings),
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    """Sub-200ms webhook ingress for @contents7_bot with async video queue offloading."""
    expected_secret = (settings.WEBHOOK_SECRET or os.environ.get("TELEGRAM_WEBHOOK_SECRET") or "").strip()
    provided = (x_telegram_bot_api_secret_token or "").strip()
    if not expected_secret or not provided or not hmac.compare_digest(provided, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Telegram webhook secret token",
        )

    from core.marketing.contents_bot import handle_contents_bot_update
    handled = handle_contents_bot_update(update)
    return {"ok": True, "handled": bool(handled)}


@router.post(
    "/whop",
    summary="Receive Whop membership lifecycle webhooks (VIP activation & revocation)",
)
async def receive_whop_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_whop_signature: str | None = Header(default=None),
    whop_signature: str | None = Header(default=None),
):
    """Verifies Whop HMAC-SHA256 signature and updates VIP Telegram/Discord entitlements."""
    from core.vip_entitlements import process_whop_webhook_event, verify_whop_signature

    raw_body = await request.body()
    whop_secret = (os.environ.get("WHOP_WEBHOOK_SECRET") or "").strip()
    sig_header = x_whop_signature or whop_signature
    if not whop_secret or not verify_whop_signature(raw_body, sig_header, whop_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or unconfigured Whop webhook signature",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload")

    return process_whop_webhook_event(payload, session=db)


@router.get(
    "/vip/stats",
    summary="Get active and expired VIP membership counts",
    dependencies=[Depends(require_webhook_auth)],
)
def get_vip_membership_stats(db: Session = Depends(get_db)):
    from app.database.models import VipMembershipModel
    active_count = db.query(VipMembershipModel).filter(VipMembershipModel.status == "ACTIVE").count()
    expired_count = db.query(VipMembershipModel).filter(VipMembershipModel.status != "ACTIVE").count()
    return {"active_vip_members": active_count, "inactive_vip_members": expired_count}
