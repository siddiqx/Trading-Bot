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

from datetime import datetime, timedelta, timezone
import hashlib
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger("ContentScheduler")

DAILY_MAX_ANALYSIS_REELS = 3
WEEKLY_MAX_EDUCATION_REELS = 3
YOUTUBE_MIN_SPACING_HOURS = 8.0
INSTAGRAM_MIN_SPACING_HOURS = 20.0

EDUCATIONAL_CURRICULUM: List[Dict[str, Any]] = [
    {
        "topic_key": "ict_draw_on_liquidity",
        "methodology": "ict",
        "pair": "XAUUSD",
        "headline": "Why 90% of Traders Get Trapped Before Gold Reverses",
        "bullets": [
            "Price seeks resting buy-side or sell-side stops above equal highs/lows.",
            "Wait for displacement and Market Structure Shift (MSS) after the sweep.",
            "Enter on Fair Value Gap (FVG) retracement toward opposing liquidity.",
        ],
    },
    {
        "topic_key": "smc_order_block_mitigation",
        "methodology": "smc",
        "pair": "USDJPY",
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
        "pair": "XAUUSD",
        "headline": "Support-Turned-Resistance: Clean Gold Retest Rules",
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
        "headline": "Fair Value Gaps Explained: Spotting True Gold Displacement",
        "bullets": [
            "A 3-candle imbalance proves one-sided institutional delivery.",
            "Look for FVG alignment with 1H macro directional bias.",
            "Combine with session timing (London / NY overlap) for cleaner follow-through.",
        ],
    },
    {
        "topic_key": "smc_inducement_sweep",
        "methodology": "smc",
        "pair": "USDJPY",
        "headline": "Why Retail Breakouts Fail on USD/JPY (Liquidity Sweep)",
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
        "headline": "Why 1:1.50R Asymmetric Risk-Reward Beats High-Lot Gambling",
        "bullets": [
            "Fixed 0.50% risk per trade protects prop-firm daily drawdown limits.",
            "Consistent 1:1.50 R:R stays profitable even below a 50% win rate.",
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


def can_publish_to_platform(
    platform: str,
    min_hours: float = YOUTUBE_MIN_SPACING_HOURS,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
) -> bool:
    """
    Enforces minimum cooldown hours between uploads per social platform so
    sequential bursts never cause YouTube/Instagram algorithms to suppress earlier posts.
    """
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    key = "youtube" if "youtube" in (platform or "").lower() else (
        "instagram" if "instagram" in (platform or "").lower() else (platform or "").lower()
    )
    if not key:
        return True

    with _session_scope(session) as db:
        rows = (
            db.query(ContentPublicationLogModel)
            .filter(ContentPublicationLogModel.platform.contains(key))
            .order_by(ContentPublicationLogModel.published_at.desc())
            .limit(15)
            .all()
        )
        for row in rows:
            ext_id = str(getattr(row, "external_post_id", "") or "").strip()
            if not ext_id or ext_id.startswith(("yt_test", "ig_test")) or getattr(row, "platform", "") == "local_render":
                continue
            pub_at = getattr(row, "published_at", None)
            if not pub_at:
                continue
            if pub_at.tzinfo is None:
                pub_at = pub_at.replace(tzinfo=timezone.utc)
            elapsed_h = (ref - pub_at).total_seconds() / 3600.0
            if 0.0 <= elapsed_h < float(min_hours):
                return False
    return True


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


def _get_posted_topic_keys(session: Optional[Session] = None) -> List[str]:
    """Returns all previously logged topic_keys from content_publication_log."""
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    with _session_scope(session) as db:
        rows = (
            db.query(ContentPublicationLogModel.topic_key)
            .filter(ContentPublicationLogModel.topic_key.isnot(None))
            .order_by(ContentPublicationLogModel.id.desc())
            .limit(500)
            .all()
        )
        return [r[0] for r in rows if r and r[0]]


def _get_recent_youtube_pairs(
    limit: int = 1,
    session: Optional[Session] = None,
) -> List[str]:
    """Returns pairs from the most recent YouTube Shorts uploads to avoid back-to-back pair fatigue."""
    from app.database.models import ContentPublicationLogModel
    from core.persistence import _session_scope

    with _session_scope(session) as db:
        rows = (
            db.query(ContentPublicationLogModel.pair)
            .filter(ContentPublicationLogModel.platform.contains("youtube"))
            .order_by(ContentPublicationLogModel.id.desc())
            .limit(max(1, limit))
            .all()
        )
        return [str(r[0]).upper() for r in rows if r and r[0]]


def pick_structured_slot_topic(
    playlist_title: str,
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
    avoid_pairs: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Selects the next unposted topic for `playlist_title` from the 212-topic curriculum."""
    from core.marketing.content_curriculum import get_next_unposted_topic_for_playlist

    ref = now_utc or datetime.now(timezone.utc)
    posted = _get_posted_topic_keys(session=session)
    return get_next_unposted_topic_for_playlist(
        playlist_title=playlist_title,
        posted_topic_keys=posted,
        day_seed=ref.timetuple().tm_yday,
        avoid_pairs=avoid_pairs,
    )


def _publish_instagram_5k_journal_reel(
    fallback_pair: str,
    ref: datetime,
    session: Optional[Session],
) -> Dict[str, Any]:
    """Renders and publishes a single $5,000 Prop Account Journal Reel to Instagram."""
    from core.marketing.content_curriculum import PLAYLIST_BOT_JOURNAL
    from core.marketing.shorts_generator import generate_trading_short_video
    from core.marketing.social_autopublisher import (
        format_instagram_journal_caption,
        publish_reel_to_instagram_bytes,
    )

    ig_topic = pick_structured_slot_topic(PLAYLIST_BOT_JOURNAL, now_utc=ref, session=session)
    ig_pair = (ig_topic or {}).get("pair") or (fallback_pair if fallback_pair != "XAUUSD" else "EURUSD")
    ig_meth = (ig_topic or {}).get("methodology") or "smc"
    ig_bytes, ig_meta = generate_trading_short_video(
        pair=ig_pair,
        timeframe="15M",
        voice_enabled=True,
        style=ig_meth,
        format_mode="instagram_5k_journal",
        strategy_topic=ig_topic,
    )
    if not ig_bytes:
        return {"ok": False, "skipped": True, "reason": "no_clean_5k_setup"}

    ig_stats = (ig_meta or {}).get("journal_stats")
    ig_headline = (ig_meta or {}).get("title") or f"$5,000 Trading Journal: {ig_pair} Setup"
    ig_caption = format_instagram_journal_caption(
        pair=ig_pair,
        headline=ig_headline,
        bullets=[
            "Waited patiently for stops to clear first, then took the confirmation entry with $25 fixed risk",
        ],
        direction=(ig_meta or {}).get("direction"),
        journal_stats=ig_stats,
    )
    res = publish_reel_to_instagram_bytes(
        ig_bytes,
        caption=ig_caption,
        filename_hint=f"{ref.strftime('%Y%m%d')}_{ig_pair}_5k_journal",
        thumbnail_bytes=(ig_meta or {}).get("thumbnail_bytes"),
        thumb_offset_ms=(ig_meta or {}).get("thumb_offset_ms"),
    )
    res["pair"] = ig_pair
    res["methodology"] = ig_meth
    res["topic_key"] = (ig_topic or {}).get("topic_key")
    res["caption_preview"] = ig_caption
    return res


def run_automated_content_schedule(
    now_utc: Optional[datetime] = None,
    session: Optional[Session] = None,
    include_education: bool = True,
    pairs_pool: Optional[List[str]] = None,
    dry_run: bool = False,
    slot: str = "all",
) -> Dict[str, Any]:
    """
    Executes the structured Reels/Shorts pipeline without duplicating content.
    Supports spaced optimal-window publishing via `slot`:
      - 'morning': 1 actionable Strategy / Quiz / $5K Bot reel (12:15 UTC Mon-Fri)
      - 'evening': 1 ICT Course / How-To / Trap Breakdown reel (22:15 UTC Mon-Fri)
      - 'weekend': 1 sequential ICT Course / How-To reel (14:15 UTC Sat-Sun)
      - 'all':     Full daily + education cycle (default for manual & test runs)
    """
    from core.marketing.content_curriculum import (
        PLAYLIST_BOT_JOURNAL,
        PLAYLIST_HOW_TO,
        PLAYLIST_ICT_COURSE,
        PLAYLIST_QUIZ,
        PLAYLIST_STRATEGIES,
        PLAYLIST_TRAPS,
    )
    from core.marketing.shorts_generator import (
        VIRAL_FORMAT_MODES,
        generate_trading_short_video,
    )
    from core.marketing.social_autopublisher import (
        build_unique_youtube_first_comment,
        format_instagram_journal_caption,
        format_premium_reel_caption,
        publish_reel_to_instagram_bytes,
        publish_to_youtube_shorts,
    )

    ref = now_utc or datetime.now(timezone.utc)
    slot_norm = (slot or "all").lower().strip()
    if slot_norm == "auto":
        if ref.weekday() >= 5:
            slot_norm = "weekend"
        elif ref.hour < 17:
            slot_norm = "morning"
        else:
            slot_norm = "evening"

    pool = pairs_pool or ["EURUSD", "USDCAD", "USDCHF", "AUDUSD", "XAUUSD"]
    summary: Dict[str, Any] = {
        "day_key": ref.strftime("%Y-%m-%d"),
        "week_key": ref.strftime("%Y-W%W"),
        "slot": slot_norm,
        "daily_published": [],
        "education_published": None,
    }

    meth_a, meth_b = get_daily_methodology_pair(ref)
    day_offset = ref.timetuple().tm_yday % len(pool)
    rotated_pool = pool[day_offset:] + pool[:day_offset]
    pair_a, pair_b = rotated_pool[0], rotated_pool[1] if len(rotated_pool) > 1 else rotated_pool[0]

    # Balanced daily YouTube playlist rotation focused on proven high-retention formats
    # ($5K journal reserved exclusively for Instagram; low-engagement Quiz excluded, Trap breakdowns active)
    action_playlists = [PLAYLIST_STRATEGIES, PLAYLIST_TRAPS, PLAYLIST_HOW_TO]
    edu_playlists = [PLAYLIST_ICT_COURSE, PLAYLIST_HOW_TO, PLAYLIST_STRATEGIES]
    yt_format_choices = [m for m in VIRAL_FORMAT_MODES if m not in ("challenge_diary", "chart_quiz")] or ["strategy_blueprint"]

    run_daily = slot_norm in ("all", "morning")
    run_edu = include_education and slot_norm in ("all", "evening", "weekend")

    daily_targets = [(pair_a, meth_a)] if slot_norm == "morning" else [(pair_a, meth_a), (pair_b, meth_b)]
    if run_daily:
        for slot_idx, (pair, methodology) in enumerate(daily_targets):
            if not can_publish_daily_analysis(pair, methodology, now_utc=ref, session=session):
                continue
            enforce_spacing = slot_norm in ("morning", "evening", "weekend")
            yt_allowed = can_publish_to_platform(
                "youtube_shorts", min_hours=YOUTUBE_MIN_SPACING_HOURS, now_utc=ref, session=session
            )
            ig_allowed = can_publish_to_platform(
                "instagram_reels", min_hours=INSTAGRAM_MIN_SPACING_HOURS, now_utc=ref, session=session
            )
            if enforce_spacing and not yt_allowed and not ig_allowed:
                logger.info("Skipping %s slot for %s: both YouTube (8h) and Instagram (20h) cooldowns active.", slot_norm, pair)
                continue
            target_playlist = action_playlists[(ref.timetuple().tm_yday + slot_idx) % len(action_playlists)]
            recent_yt_pairs = _get_recent_youtube_pairs(limit=1, session=session)
            topic = pick_structured_slot_topic(
                target_playlist, now_utc=ref, session=session, avoid_pairs=recent_yt_pairs
            )
            topic_pair = pair if slot_norm == "all" else (topic or {}).get("pair", pair)
            topic_meth = methodology if slot_norm == "all" else (topic or {}).get("methodology", methodology)
            fmt_mode = yt_format_choices[(ref.timetuple().tm_yday + slot_idx) % len(yt_format_choices)]
            v_bytes, short_meta = generate_trading_short_video(
                pair=topic_pair,
                timeframe="15M",
                voice_enabled=True,
                style=topic_meth,
                format_mode=fmt_mode,
                strategy_topic=topic,
            )
            if not v_bytes:
                continue
            hook_title = (short_meta or {}).get("title") or (topic or {}).get("title") or f"{topic_meth.upper()} Setup on {topic_pair}"
            core_note = (topic or {}).get("core") or "Clean 15M sweep and confirmation setup targeting +1.50R."
            caption = format_premium_reel_caption(
                pair=topic_pair,
                methodology=topic_meth,
                headline=hook_title,
                bullets=[core_note],
                is_educational=False,
                include_link=False,
            )
            if dry_run:
                yt_res = {"ok": False, "skipped": True, "reason": "dry_run"}
            elif not yt_allowed:
                yt_res = {"ok": False, "skipped": True, "reason": "cooldown_8h_spacing"}
            else:
                yt_title = hook_title if "#shorts" in hook_title.lower() else f"{hook_title} #Shorts"
                yt_res = publish_to_youtube_shorts(
                    v_bytes,
                    title=yt_title,
                    description=caption,
                    playlist_title=target_playlist,
                    first_comment=None,
                    thumbnail_bytes=(short_meta or {}).get("thumbnail_bytes"),
                )
            if dry_run:
                ig_res = {"ok": False, "skipped": True, "reason": "dry_run"}
            elif not ig_allowed:
                ig_res = {"ok": False, "skipped": True, "reason": "cooldown_20h_spacing"}
            elif slot_idx == 0:
                # Instagram is strictly dedicated to $5,000 Account & Trade Journal (1x/day, pure human journal)
                ig_res = _publish_instagram_5k_journal_reel(pair, ref, session)
            else:
                ig_res = {"ok": False, "skipped": True, "reason": "instagram_1_per_day_cap"}

            yt_ok = bool(yt_res.get("ok") and not yt_res.get("simulated"))
            ig_ok = bool(ig_res.get("ok") and not ig_res.get("simulated"))
            logged_pair = topic_pair
            logged_meth = topic_meth
            if yt_ok and ig_ok and not dry_run:
                # Both platforms published distinct content: log YouTube topic on DAILY_ANALYSIS and IG topic separately
                record_content_publication(
                    post_kind="MORNING_JOURNAL",
                    pair=ig_res.get("pair") or pair,
                    methodology=ig_res.get("methodology") or "smc",
                    topic_key=ig_res.get("topic_key") or f"morning_5k_journal_{ref.strftime('%Y%m%d')}",
                    platform="instagram_reels",
                    caption_preview=ig_res.get("caption_preview") or "",
                    external_post_id=ig_res.get("media_id"),
                    now_utc=ref,
                    session=session,
                )
                logged_platform = "youtube_shorts"
                logged_topic_key = (topic or {}).get("topic_key")
                logged_ext = yt_res.get("video_id")
            elif ig_ok and not yt_ok:
                logged_platform = "instagram_reels"
                logged_pair = ig_res.get("pair") or topic_pair
                logged_meth = ig_res.get("methodology") or topic_meth
                logged_topic_key = ig_res.get("topic_key") or (topic or {}).get("topic_key")
                logged_ext = ig_res.get("media_id")
            elif yt_ok:
                logged_platform = "youtube_shorts"
                logged_topic_key = (topic or {}).get("topic_key")
                logged_ext = yt_res.get("video_id")
            else:
                logged_platform = "local_render"
                logged_topic_key = (topic or {}).get("topic_key")
                logged_ext = None

            c_hash = (
                "dry_run"
                if dry_run
                else record_content_publication(
                    post_kind="DAILY_ANALYSIS",
                    pair=logged_pair,
                    methodology=logged_meth,
                    topic_key=logged_topic_key,
                    platform=logged_platform,
                    caption_preview=caption,
                    external_post_id=logged_ext,
                    now_utc=ref,
                    session=session,
                )
            )
            summary["daily_published"].append(
                {
                    "pair": logged_pair,
                    "methodology": logged_meth,
                    "playlist": target_playlist,
                    "topic_key": (topic or {}).get("topic_key"),
                    "content_hash": c_hash,
                    "youtube": yt_res,
                    "instagram": ig_res,
                }
            )

    if run_edu:
        edu_playlist = (
            PLAYLIST_ICT_COURSE
            if slot_norm == "weekend" and ref.weekday() == 5
            else (
                PLAYLIST_HOW_TO
                if slot_norm == "weekend"
                else edu_playlists[ref.timetuple().tm_yday % len(edu_playlists)]
            )
        )
        topic = (
            pick_structured_slot_topic(edu_playlist, now_utc=ref, session=session)
            if slot_norm in ("evening", "weekend")
            else pick_next_education_topic(now_utc=ref, session=session)
        )
        yt_allowed = can_publish_to_platform(
            "youtube_shorts", min_hours=YOUTUBE_MIN_SPACING_HOURS, now_utc=ref, session=session
        )
        if slot_norm in ("evening", "weekend") and not yt_allowed:
            logger.info("Skipping %s educational slot: YouTube 8h spacing cooldown active.", slot_norm)
            topic = None
        if topic is not None:
            pair = topic.get("pair", "EURUSD")
            methodology = topic.get("methodology", "ict")
            headline = topic.get("title") or topic.get("headline") or "Forex Chart Lesson"
            bullets = topic.get("bullets") or [
                topic.get("core") or "Waiting for liquidity to sweep before entering keeps your downside small.",
            ]
            v_bytes, edu_meta = generate_trading_short_video(
                pair=pair,
                timeframe="15M",
                voice_enabled=True,
                style=methodology,
                strategy_topic=topic if "steps" in topic else None,
            )
            if v_bytes:
                target_edu_playlist = topic.get("playlist", edu_playlist)
                caption = format_premium_reel_caption(
                    pair=pair,
                    methodology=methodology,
                    headline=headline,
                    bullets=bullets,
                    is_educational=True,
                    include_link=False,
                )
                yt_allowed = can_publish_to_platform(
                    "youtube_shorts", min_hours=YOUTUBE_MIN_SPACING_HOURS, now_utc=ref, session=session
                )
                if dry_run:
                    yt_res = {"ok": False, "skipped": True, "reason": "dry_run"}
                elif not yt_allowed:
                    yt_res = {"ok": False, "skipped": True, "reason": "cooldown_8h_spacing"}
                else:
                    yt_title = headline if "#shorts" in headline.lower() else f"{headline} #Shorts"
                    yt_res = publish_to_youtube_shorts(
                        v_bytes,
                        title=yt_title,
                        description=caption,
                        playlist_title=target_edu_playlist,
                        first_comment=None,
                        thumbnail_bytes=(edu_meta or {}).get("thumbnail_bytes"),
                    )
                # Never post generic educational/course videos to Instagram (IG stays pure $5K Account Journal)
                ig_res = (
                    {"ok": False, "skipped": True, "reason": "dry_run"}
                    if dry_run
                    else {"ok": False, "skipped": True, "reason": "instagram_5k_journal_only"}
                )
                platforms = []
                if yt_res.get("ok"):
                    platforms.append("youtube_shorts")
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
                        platform=",".join(platforms) if platforms else "local_render",
                        caption_preview=caption,
                        external_post_id="|".join(ext_ids) if ext_ids else None,
                        now_utc=ref,
                        session=session,
                    )
                )
                summary["education_published"] = {
                    "topic_key": topic["topic_key"],
                    "playlist": target_edu_playlist,
                    "pair": pair,
                    "methodology": methodology,
                    "content_hash": c_hash,
                    "youtube": yt_res,
                    "instagram": ig_res,
                }

    if slot_norm == "weekend":
        ig_allowed = can_publish_to_platform(
            "instagram_reels", min_hours=INSTAGRAM_MIN_SPACING_HOURS, now_utc=ref, session=session
        )
        if dry_run:
            summary["weekend_instagram_journal"] = {"ok": False, "skipped": True, "reason": "dry_run"}
        elif not ig_allowed:
            summary["weekend_instagram_journal"] = {"ok": False, "skipped": True, "reason": "cooldown_20h_spacing"}
        else:
            wk_ig = _publish_instagram_5k_journal_reel(pair_a, ref, session)
            if wk_ig.get("ok"):
                record_content_publication(
                    post_kind="WEEKEND_JOURNAL",
                    pair=wk_ig.get("pair") or pair_a,
                    methodology=wk_ig.get("methodology") or "smc",
                    topic_key=wk_ig.get("topic_key") or f"weekend_5k_journal_{ref.strftime('%Y%m%d')}",
                    platform="instagram_reels",
                    caption_preview=wk_ig.get("caption_preview") or "",
                    external_post_id=wk_ig.get("media_id"),
                    now_utc=ref,
                    session=session,
                )
            summary["weekend_instagram_journal"] = wk_ig

    return summary


if __name__ == "__main__":
    import argparse
    import json
    from app.database.database import init_db

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="CCRS Automated Content & Reels Scheduler")
    parser.add_argument("--no-education", action="store_true", help="Skip educational reel")
    parser.add_argument("--dry-run", action="store_true", help="Render & validate without publishing or logging to DB")
    parser.add_argument(
        "--slot",
        default="auto",
        choices=("auto", "all", "morning", "evening", "weekend"),
        help="Time-window slot: auto selects morning/evening/weekend from UTC clock",
    )
    args = parser.parse_args()

    init_db()
    result = run_automated_content_schedule(
        include_education=not args.no_education,
        dry_run=args.dry_run,
        slot=args.slot,
    )
    print(json.dumps(result, indent=2, default=str))


