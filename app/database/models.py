"""Database models for forex live signal records."""

from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    Text,
    Index,
)
from app.database.database import Base


class SignalModel(Base):
    """Stores every verified forex signal and its forward-testing lifecycle state."""

    __tablename__ = "signals"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    signal_id = Column(String(64), unique=True, index=True, nullable=False)
    received_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    signal_time = Column(String(64), nullable=False)
    symbol = Column(String(20), index=True, nullable=False)
    exchange = Column(String(32), nullable=True, default="FX")
    timeframe = Column(String(10), nullable=False, default="60")
    direction = Column(String(10), nullable=False)  # LONG or SHORT
    entry = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    risk_reward = Column(Float, nullable=False, default=2.0)
    signal_score = Column(Float, nullable=False)
    adx = Column(Float, nullable=False)
    atr = Column(Float, nullable=False)
    roc = Column(Float, nullable=False)
    htf_regime = Column(String(20), nullable=False)  # BULLISH or BEARISH
    breakout_length = Column(Integer, nullable=False, default=20)
    atr_multiplier = Column(Float, nullable=False, default=1.75)
    strategy_version = Column(String(20), nullable=False, default="1.0.0")
    environment = Column(String(20), nullable=False, default="LIVE")
    status = Column(String(32), nullable=False, default="ACCEPTED")

    # Telegram notification audit
    telegram_sent = Column(Boolean, default=False, nullable=False)
    telegram_message_id = Column(Integer, nullable=True)

    # Forward performance & outcome tracking fields (for live testing)
    outcome = Column(String(20), nullable=True, default="PENDING")  # WIN, LOSS, BREAKEVEN, EXPIRED
    exit_price = Column(Float, nullable=True)
    exit_time = Column(String(64), nullable=True)
    r_multiple = Column(Float, nullable=True)
    maximum_favorable_excursion = Column(Float, nullable=True)  # MFE
    maximum_adverse_excursion = Column(Float, nullable=True)  # MAE

    __table_args__ = (
        Index("idx_symbol_direction", "symbol", "direction"),
        Index("idx_received_at", "received_at"),
    )


class TradeRecordModel(Base):
    """ACID-transactional ledger of active and completed trades across Forex & Gold engines."""

    __tablename__ = "trade_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(String(128), unique=True, index=True, nullable=False)
    slot_key = Column(String(64), index=True, nullable=True)
    engine = Column(String(16), index=True, nullable=False, default="FOREX")  # FOREX | GOLD
    account_id = Column(String(64), index=True, nullable=True)
    pair = Column(String(20), index=True, nullable=False)
    timeframe = Column(String(16), nullable=False, default="15M")
    direction = Column(String(10), nullable=False)
    status = Column(String(20), index=True, nullable=False, default="OPEN")  # OPEN | CLOSED

    entry_price = Column(Float, nullable=False, default=0.0)
    stop_loss = Column(Float, nullable=False, default=0.0)
    take_profit = Column(Float, nullable=False, default=0.0)
    current_sl = Column(Float, nullable=True)
    current_tp = Column(Float, nullable=True)
    exit_price = Column(Float, nullable=True)

    lots = Column(Float, nullable=True)
    units = Column(Integer, nullable=True)
    risk_usd = Column(Float, nullable=True)
    realized_pnl_usd = Column(Float, nullable=True)
    realized_pips = Column(Float, nullable=True)
    realized_r = Column(Float, nullable=True)
    outcome = Column(String(24), nullable=True)
    exit_reason = Column(String(64), nullable=True)
    ctrader_position_id = Column(String(64), nullable=True)
    be_active = Column(Boolean, nullable=False, default=False)
    cushion_stage = Column(Integer, nullable=False, default=0)

    opened_at = Column(String(64), nullable=True)
    closed_at = Column(String(64), nullable=True)
    payload_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        Index("idx_trade_engine_status", "engine", "status"),
    )


class IdempotencyKeyModel(Base):
    """Atomic DB-level deduplication keys for signals, orders, and marketing dispatches."""

    __tablename__ = "idempotency_keys"

    key = Column(String(160), primary_key=True)
    engine = Column(String(24), nullable=False, default="CCRS")
    metadata_json = Column(Text, nullable=False, default="{}")
    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ScannerStateModel(Base):
    """Key-value transactional state replacing ephemeral JSON/cache state files."""

    __tablename__ = "scanner_state"

    namespace = Column(String(64), primary_key=True)
    state_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class DistributedLockModel(Base):
    """Lease-based distributed mutex preventing concurrent cron race conditions."""

    __tablename__ = "distributed_locks"

    lock_name = Column(String(128), primary_key=True)
    owner_id = Column(String(128), nullable=False)
    acquired_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)


class AuditEventModel(Base):
    """Append-only immutable audit trail for broker orders, fills, and entitlements."""

    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_type = Column(String(64), index=True, nullable=False)
    entity_id = Column(String(128), index=True, nullable=False)
    actor = Column(String(64), nullable=False, default="system")
    payload_json = Column(Text, nullable=False, default="{}")
    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class VipMembershipModel(Base):
    """Commercial VIP subscription entitlements synchronized from Whop webhooks."""

    __tablename__ = "vip_memberships"

    id = Column(Integer, primary_key=True, autoincrement=True)
    whop_membership_id = Column(String(128), unique=True, index=True, nullable=False)
    whop_user_id = Column(String(128), index=True, nullable=True)
    email = Column(String(255), index=True, nullable=True)
    telegram_user_id = Column(String(64), index=True, nullable=True)
    discord_user_id = Column(String(64), index=True, nullable=True)
    plan_id = Column(String(128), nullable=True)
    status = Column(String(24), index=True, nullable=False, default="ACTIVE")  # ACTIVE | EXPIRED | CANCELLED
    invite_link = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=True)
    metadata_json = Column(Text, nullable=False, default="{}")
    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class CrossPromoPartnerModel(Base):
    """Telegram cross-promotional partner channels & referral attribution metrics."""

    __tablename__ = "cross_promo_partners"

    id = Column(Integer, primary_key=True, autoincrement=True)
    partner_code = Column(String(64), unique=True, index=True, nullable=False)
    channel_name = Column(String(128), nullable=False)
    channel_url = Column(String(255), nullable=False)
    promo_text = Column(Text, nullable=False)
    button_label = Column(String(64), nullable=False, default="Join Channel")
    cooldown_hours = Column(Integer, nullable=False, default=24)
    auto_delete_hours = Column(Integer, nullable=False, default=12)
    active = Column(Boolean, nullable=False, default=True)
    last_posted_at = Column(DateTime, nullable=True)
    last_message_id = Column(Integer, nullable=True)
    last_chat_id = Column(String(64), nullable=True)
    impressions = Column(Integer, nullable=False, default=0)
    attributed_joins = Column(Integer, nullable=False, default=0)
    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ContentPublicationLogModel(Base):
    """Tracks every automated Reel/Short/Post to enforce daily/weekly quotas and zero repetition."""

    __tablename__ = "content_publication_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    content_hash = Column(String(128), unique=True, index=True, nullable=False)
    post_kind = Column(String(32), index=True, nullable=False)  # DAILY_ANALYSIS | WEEKLY_EDUCATION | TRADE_SIGNAL
    pair = Column(String(20), index=True, nullable=False)
    methodology = Column(String(16), index=True, nullable=False)  # ict | smc | pa
    topic_key = Column(String(64), index=True, nullable=True)
    platform = Column(String(32), index=True, nullable=False, default="youtube")
    external_post_id = Column(String(128), nullable=True)
    caption_preview = Column(Text, nullable=False, default="")
    week_key = Column(String(16), index=True, nullable=False)
    day_key = Column(String(16), index=True, nullable=False)
    published_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
