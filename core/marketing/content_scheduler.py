"""
Structured Content Scheduler & Anti-Repetition Database Engine
==============================================================
Enforces strict, non-random content cadence backed by Supabase (`content_publication_log`):
  1. Daily Live Market Analysis Reels/Shorts:
     - Up to 3 reels/day across 2 distinct pairs (max 2–3/day, never repeating same pair back-to-back)
     - Rotates 2 distinct methodologies per day:
       Mon/Wed/Fri -> ICT + SMC
       Tue/Thu     -> SMC + PA
  2. Weekly Educational Teaching Reels/Shorts:
     - Up to 3 reels/week covering ICT, Smart Money Concepts, and Technicals/PA
     - Never repeats a topic already posted until the entire curriculum completes
"""

from datetime import datetime, timezone
import hashlib
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger("ContentScheduler")

DAILY_MAX_ANALYSIS_REELS = 3
WEEKLY_MAX_EDUCATION_REELS = 3

EDUCATIONAL_CURRICULUM: List[Dict[str, Any]] = [
    {
        "topic_key": "ict_draw_on_liquidity",
        "methodology": "ict",
        "pair": "EURUSD",
        "headline": "How Institutions Target Liquidity Pools Before Reversing",
        "bullets": [
            "Price seeks resting buy-side or sell-side stops above equal highs/lows.",
            "Wait for displacement and Market Structure Shift (MSS) after the sweep.",
            "Enter on Fair Value Gap (FVG) retracement toward opposing liquidity.",
        ],
    },
    {
        "topic_key": "smc_order_block_mitigation",
        "methodology": "smc",
        "pair": "USDCAD",
        "headline": "Order Block Mitigation: Why Smart Money Returns to Origin",
        "bullets": [
            "Strong impulsive Break of Structure (BOS) leaves unmitigated institutional orders.",
            "Price retraces to the last opposing candle before expansion.",
            "Invalidation sits cleanly beyond the Order Block extreme.",
        ],
    },
    {
        "topic_key": "pa_sr_flip_retest",
        "methodology": "pa",
        "pair": "AUDUSD",
        "headline": "Support-Turned-Resistance: Clean Structure Retest Rules",
        "bullets": [
            "Wait for a decisive candle body close beyond horizontal key levels.",
            "Avoid chasing the initial breakout candle where spreads widen.",
            "Execute only on confirmed rejection wick or engulfing retest.",
        ],
    },
    {
        "topic_key": "ict_fvg_imbalance",
        "methodology": "ict",
        "pair": "XAUUSD",
        "headline": "Fair Value Gaps Explained: Spotting True Displacement",
        "bullets": [
            "A 3-candle imbalance proves one-sided institutional delivery.",
            "Look for FVG alignment with 1H macro directional bias.",
            "Combine with session timing (London / NY overlap) for cleaner follow-through.",
        ],
    },
    {
        "topic_key": "smc_inducement_sweep",
        "methodology": "smc",
        "pair": "USDCHF",
        "headline": "Why Retail Breakouts Get Trapped (Liquidity Sweep Mechanics)",
        "bullets": [
            "Obvious double tops/bottoms attract early retail stop orders.",
            "Smart Money sweeps that liquidity before shifting structure.",
            "Confirmation requires a close back inside the range + BOS.",
        ],
    },
    {
        "topic_key": "pa_risk_reward_discipline",
        "methodology": "pa",
        "pair": "EURUSD",
        "headline": "Why 1:1.59 Asymmetric Risk-Reward Beats High-Lot Gambling",
        "bullets": [
            "Fixed 0.50% risk per trade protects prop-firm daily drawdown limits.",
            "Consistent 1:1.59 R:R stays profitable even below a 50% win rate.",
            "Never widen stops after entry; let invalidation do its job.",
        ],
    },
]


def get_daily_methodology_pair(now_utc: Optional[datetime] = None) -> Tuple[str, str]:
    """Returns the 2 complementary methodologies scheduled for today (zero mixing)."""
    ref = now_utc or datetime.now(timezone.utc)
    if ref.weekday() in (0, 2, 4):  # Mon, Wed, Fri
        return ("ict", "smc")
    return ("smc", "pa")  # Tue, Thu, Sat, Sun


def _make_content_hash(post_kind: str, pair: str, methodology: str, topic_key: str, day_or_week: str) -> str:
    raw = f"{post_kind}:{pair}:{methodology}:{topic_key}:{day_or_week}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def can_publish_daily_analysis(
    pair: str,
    methodology: str,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> bool:
    """Checks DB log to enforce max 3 daily analysis reels/day and max 1 per (pair, methodology, day)."""
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    ref = now_utc or datetime.now(timezone.utc)
    day_key = ref.strftime("%Y-%m-%d")

    with _session_scope(session) as db:
        day_rows = (
            db.query(ContentPublicationLogModel)
            .filter(
                ContentPublicationLogModel.post_kind == "DAILY_ANALYSIS",
                ContentPublicationLogModel.day_key == day_key,
            )
            .all()
        )
        if len(day_rows) >= DAILY_MAX_ANALYSIS_REELS:
            return False
        for r in day_rows:
            if r.pair == pair.upper() and r.methodology == methodology.lower():
                return False
    return True


def pick_next_education_topic(
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """
    Selects the next unposted educational topic if weekly cap (< 3/week) allows.
    Never repeats a recently posted topic until the full curriculum has cycled.
    """
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    ref = now_utc or datetime.now(timezone.utc)
    week_key = ref.strftime("%Y-W%W")

    with _session_scope(session) as db:
        week_count = (
            db.query(ContentPublicationLogModel)
            .filter(
                ContentPublicationLogModel.post_kind == "WEEKLY_EDUCATION",
                ContentPublicationLogModel.week_key == week_key,
            )
            .count()
        )
        if week_count >= WEEKLY_MAX_EDUCATION_REELS:
            return None

        recent_topics = [
            r.topic_key
            for r in db.query(ContentPublicationLogModel)
            .filter(ContentPublicationLogModel.post_kind == "WEEKLY_EDUCATION")
            .order_by(ContentPublicationLogModel.id.desc())
            .limit(len(EDUCATIONAL_CURRICULUM))
            .all()
            if r.topic_key
        ]

        # Cycle through curriculum without repeating recent topics
        recent_cycle = set(recent_topics[: len(EDUCATIONAL_CURRICULUM) - 1]) if len(recent_topics) >= len(EDUCATIONAL_CURRICULUM) else set(recent_topics)
        for item in EDUCATIONAL_CURRICULUM:
            if item["topic_key"] not in recent_cycle:
                return dict(item)
        return dict(EDUCATIONAL_CURRICULUM[0])


def record_content_publication(
    post_kind: str,
    pair: str,
    methodology: str,
    topic_key: Optional[str],
    platform: str,
    caption_preview: str,
    external_post_id: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> str:
    """Persists a published Reel/Short record in `content_publication_log`."""
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    ref = now_utc or datetime.now(timezone.utc)
    day_key = ref.strftime("%Y-%m-%d")
    week_key = ref.strftime("%Y-W%W")
    c_hash = _make_content_hash(
        post_kind, pair.upper(), methodology.lower(), topic_key or "", f"{day_key}:{platform}"
    )

    with _session_scope(session) as db:
        existing = (
            db.query(ContentPublicationLogModel)
            .filter(ContentPublicationLogModel.content_hash == c_hash)
            .first()
        )
        if existing is None:
            db.add(
                ContentPublicationLogModel(
                    content_hash=c_hash,
                    post_kind=post_kind,
                    pair=pair.upper(),
                    methodology=methodology.lower(),
                    topic_key=topic_key,
                    platform=platform,
                    external_post_id=external_post_id,
                    caption_preview=caption_preview[:500],
                    week_key=week_key,
                    day_key=day_key,
                    published_at=ref,
                )
            )
            db.flush()
    return c_hash


def run_automated_content_schedule(
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
    include_education: bool = True,
    pairs_pool: Optional[List[str]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Executes the daily (2 pairs x 2 methodologies, max 3/day) and weekly educational
    (max 3/week, non-repeating) Reels/Shorts pipeline without duplicating content.
    """
    from core.marketing.shorts_generator import (
        STRATEGY_TOPIC_POOL,
        VIRAL_FORMAT_MODES,
        generate_trading_short_video,
    )
    from core.marketing.social_autopublisher import (
        build_unique_youtube_first_comment,
        format_premium_reel_caption,
        publish_reel_to_instagram_bytes,
        publish_to_youtube_shorts,
    )

    ref = now_utc or datetime.now(timezone.utc)
    pool = pairs_pool or ["EURUSD", "USDCAD", "USDCHF", "AUDUSD", "XAUUSD"]
    summary: Dict[str, Any] = {
        "day_key": ref.strftime("%Y-%m-%d"),
        "week_key": ref.strftime("%Y-W%W"),
        "daily_published": [],
        "education_published": None,
    }

    meth_a, meth_b = get_daily_methodology_pair(ref)
    playlist_map = {
        "ict": "ICT Liquidity Sweeps & FVG",
        "smc": "SMC Order Block Setups",
        "pa": "Price Action Live Structure",
    }
    day_offset = ref.timetuple().tm_yday % len(pool)
    rotated_pool = pool[day_offset:] + pool[:day_offset]
    pair_a, pair_b = rotated_pool[0], rotated_pool[1] if len(rotated_pool) > 1 else rotated_pool[0]

    daily_targets = [(pair_a, meth_a), (pair_b, meth_b)]
    for slot_idx, (pair, methodology) in enumerate(daily_targets):
        if not can_publish_daily_analysis(pair, methodology, now_utc=ref, session=session):
            continue
        fmt_mode = VIRAL_FORMAT_MODES[(ref.timetuple().tm_yday + slot_idx) % len(VIRAL_FORMAT_MODES)]
        topic = STRATEGY_TOPIC_POOL[(ref.timetuple().tm_yday * 2 + slot_idx) % len(STRATEGY_TOPIC_POOL)]
        v_bytes, short_meta = generate_trading_short_video(
            pair=pair,
            timeframe="15M",
            voice_enabled=True,
            style=methodology,
            format_mode=fmt_mode,
            strategy_topic=topic,
        )
        if not v_bytes:
            continue
        hook_title = (short_meta or {}).get("title") or f"{topic['name']} on {pair}"
        bullets = [
            f"Strategy: {topic['name']} ({topic['category']})",
            f"Setup: {topic['core']}",
            "Strict 1:1.50R risk-to-reward with protected invalidation",
        ]
        caption = format_premium_reel_caption(
            pair=pair,
            methodology=methodology,
            headline=hook_title,
            bullets=bullets,
            is_educational=False,
        )
        yt_res = (
            {"ok": False, "skipped": True, "reason": "dry_run"}
            if dry_run
            else publish_to_youtube_shorts(
                v_bytes,
                title=f"{hook_title} #Shorts",
                description=caption,
                playlist_title=playlist_map.get(methodology.lower(), "QuantFlow FX Live Breakdowns"),
                first_comment=build_unique_youtube_first_comment(pair, methodology, is_educational=False),
            )
        )
        ig_res = (
            {"ok": False, "skipped": True, "reason": "dry_run"}
            if dry_run
            else publish_reel_to_instagram_bytes(
                v_bytes,
                caption=caption,
                filename_hint=f"{ref.strftime('%Y%m%d')}_{pair}_{methodology}",
            )
        )
        platforms = ["youtube_shorts"]
        if ig_res.get("ok"):
            platforms.append("instagram_reels")
        ext_ids = [x for x in (yt_res.get("video_id"), ig_res.get("media_id")) if x]
        c_hash = (
            "dry_run"
            if dry_run
            else record_content_publication(
                post_kind="DAILY_ANALYSIS",
                pair=pair,
                methodology=methodology,
                topic_key=None,
                platform=",".join(platforms),
                caption_preview=caption,
                external_post_id="|".join(ext_ids) if ext_ids else None,
                now_utc=ref,
                session=session,
            )
        )
        summary["daily_published"].append(
            {
                "pair": pair,
                "methodology": methodology,
                "content_hash": c_hash,
                "youtube": yt_res,
                "instagram": ig_res,
            }
        )

    if include_education:
        topic = pick_next_education_topic(now_utc=ref, session=session)
        if topic is not None:
            pair = topic.get("pair", "EURUSD")
            methodology = topic.get("methodology", "ict")
            v_bytes, _ = generate_trading_short_video(
                pair=pair,
                timeframe="15M",
                voice_enabled=True,
                style=methodology,
            )
            if v_bytes:
                caption = format_premium_reel_caption(
                    pair=pair,
                    methodology=methodology,
                    headline=topic["headline"],
                    bullets=topic["bullets"],
                    is_educational=True,
                )
                yt_res = (
                    {"ok": False, "skipped": True, "reason": "dry_run"}
                    if dry_run
                    else publish_to_youtube_shorts(
                        v_bytes,
                        title=f"{topic['headline']} ({methodology.upper()})",
                        description=caption,
                        playlist_title=playlist_map.get(methodology.lower(), "QuantFlow FX Trading Education"),
                        first_comment=build_unique_youtube_first_comment(pair, methodology, is_educational=True),
                    )
                )
                ig_res = (
                    {"ok": False, "skipped": True, "reason": "dry_run"}
                    if dry_run
                    else publish_reel_to_instagram_bytes(
                        v_bytes,
                        caption=caption,
                        filename_hint=f"{ref.strftime('%Y%m%d')}_{topic['topic_key']}",
                    )
                )
                platforms = ["youtube_shorts"]
                if ig_res.get("ok"):
                    platforms.append("instagram_reels")
                ext_ids = [x for x in (yt_res.get("video_id"), ig_res.get("media_id")) if x]
                c_hash = (
                    "dry_run"
                    if dry_run
                    else record_content_publication(
                        post_kind="WEEKLY_EDUCATION",
                        pair=pair,
                        methodology=methodology,
                        topic_key=topic["topic_key"],
                        platform=",".join(platforms),
                        caption_preview=caption,
                        external_post_id="|".join(ext_ids) if ext_ids else None,
                        now_utc=ref,
                        session=session,
                    )
                )
                summary["education_published"] = {
                    "topic_key": topic["topic_key"],
                    "pair": pair,
                    "methodology": methodology,
                    "content_hash": c_hash,
                    "youtube": yt_res,
                    "instagram": ig_res,
                }

    return summary


if __name__ == "__main__":
    import argparse
    import json
    from app.database.database import init_db

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="CCRS Automated Content & Reels Scheduler")
    parser.add_argument("--no-education", action="store_true", help="Skip weekly educational reel")
    parser.add_argument("--dry-run", action="store_true", help="Render & validate without publishing or logging to DB")
    args = parser.parse_args()

    init_db()
    result = run_automated_content_schedule(
        include_education=not args.no_education,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2, default=str))


