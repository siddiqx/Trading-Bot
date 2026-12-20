"""
Social Auto-Publisher & Structured Content Scheduler Tests
==========================================================
Verifies:
  1. Premium caption formatter enforces <= 4 hashtags and clean institutional structure.
  2. Daily analysis scheduler enforces max 3/day, distinct (pair, methodology), and 2-methodology rotation.
  3. Weekly education scheduler enforces max 3/week and cycles full curriculum with zero repetition.
  4. YouTube Shorts & Instagram Reels publishers gate safely when disabled.
"""

from datetime import datetime, timezone

from core.marketing.content_scheduler import (
    EDUCATIONAL_CURRICULUM,
    can_publish_daily_analysis,
    get_daily_methodology_pair,
    pick_next_education_topic,
    record_content_publication,
)
from core.marketing.social_autopublisher import (
    format_premium_reel_caption,
    publish_to_instagram_reels,
    publish_to_youtube_shorts,
)


def test_premium_caption_no_tag_spam():
    cap = format_premium_reel_caption(
        pair="EURUSD",
        methodology="ict",
        headline="London Buy-Side Liquidity Sweep into 15M MSS",
        bullets=[
            "1H CCRS flow aligned bearish.",
            "Buy-side stops swept above Asian High.",
            "15M MSS confirmed with Fair Value Gap entry.",
        ],
    )
    hashtag_count = cap.count("#")
    assert 2 <= hashtag_count <= 4
    assert "t.me/ccrs_forex_signals" in cap
    assert "EUR/USD" in cap


def test_daily_analysis_quota_and_methodology_rotation(db_session):
    mon = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    tue = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
    assert get_daily_methodology_pair(mon) == ("ict", "smc")
    assert get_daily_methodology_pair(tue) == ("smc", "pa")

    assert can_publish_daily_analysis("EURUSD", "ict", now_utc=mon, session=db_session) is True
    record_content_publication("DAILY_ANALYSIS", "EURUSD", "ict", "daily_1", "youtube", "cap1", now_utc=mon, session=db_session)

    # Same (pair, methodology) same day is blocked
    assert can_publish_daily_analysis("EURUSD", "ict", now_utc=mon, session=db_session) is False
    # Second pair / second methodology allowed
    assert can_publish_daily_analysis("USDCAD", "smc", now_utc=mon, session=db_session) is True
    record_content_publication("DAILY_ANALYSIS", "USDCAD", "smc", "daily_2", "youtube", "cap2", now_utc=mon, session=db_session)
    record_content_publication("DAILY_ANALYSIS", "EURUSD", "smc", "daily_3", "youtube", "cap3", now_utc=mon, session=db_session)

    # 4th reel on same day is blocked (cap = 3)
    assert can_publish_daily_analysis("AUDUSD", "ict", now_utc=mon, session=db_session) is False


def test_weekly_education_quota_and_non_repetition(db_session):
    mon = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    picked_keys = []
    for _ in range(3):
        topic = pick_next_education_topic(now_utc=mon, session=db_session)
        assert topic is not None
        assert topic["topic_key"] not in picked_keys
        picked_keys.append(topic["topic_key"])
        record_content_publication(
            "WEEKLY_EDUCATION", topic["pair"], topic["methodology"], topic["topic_key"],
            "youtube", topic["headline"], now_utc=mon, session=db_session
        )

    # 4th educational reel in same week must be blocked (cap = 3/week)
    assert pick_next_education_topic(now_utc=mon, session=db_session) is None

    # Next week resumes with remaining unseen curriculum topics
    next_mon = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    topic_w2 = pick_next_education_topic(now_utc=next_mon, session=db_session)
    assert topic_w2 is not None
    assert topic_w2["topic_key"] not in picked_keys
    assert len(EDUCATIONAL_CURRICULUM) >= 6


def test_autopublishers_safely_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.delenv("ENABLE_INSTAGRAM_AUTOPOST", raising=False)

    yt = publish_to_youtube_shorts(b"mp4bytes", "Title", "Desc")
    assert yt["ok"] is False and yt["skipped"] is True

    ig = publish_to_instagram_reels("https://example.com/v.mp4", "Caption")
    assert ig["ok"] is False and ig["skipped"] is True


def test_run_automated_content_schedule_no_repetition(db_session, monkeypatch):
    from core.marketing.content_scheduler import run_automated_content_schedule
    from app.database.models import ContentPublicationLogModel

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (b"fake_mp4_bytes", {"ig_caption": "cap"}),
    )

    mon = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    res1 = run_automated_content_schedule(now_utc=mon, session=db_session)

    assert len(res1["daily_published"]) == 2
    pairs = {item["pair"] for item in res1["daily_published"]}
    methods = {item["methodology"] for item in res1["daily_published"]}
    assert len(pairs) == 2
    assert methods == {"ict", "smc"}
    assert res1["education_published"] is not None

    # Running again on the same day must not repeat the same daily pairs/methodologies
    # and must advance to a different educational topic
    res2 = run_automated_content_schedule(now_utc=mon, session=db_session)
    assert len(res2["daily_published"]) == 0
    assert res2["education_published"] is not None
    assert (
        res2["education_published"]["topic_key"]
        != res1["education_published"]["topic_key"]
    )

    total_rows = db_session.query(ContentPublicationLogModel).count()
    assert total_rows == 4


def test_run_automated_content_schedule_dry_run_writes_nothing(db_session, monkeypatch):
    from core.marketing.content_scheduler import run_automated_content_schedule
    from app.database.models import ContentPublicationLogModel

    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (b"fake_mp4_bytes", {"ig_caption": "cap"}),
    )

    mon = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    res = run_automated_content_schedule(now_utc=mon, session=db_session, dry_run=True)

    assert len(res["daily_published"]) == 2
    assert res["daily_published"][0]["youtube"]["reason"] == "dry_run"
    assert res["education_published"]["youtube"]["reason"] == "dry_run"
    assert db_session.query(ContentPublicationLogModel).count() == 0


def test_youtube_oauth_auth_url_builder():
    from scripts.setup_youtube_oauth import build_youtube_auth_url, YOUTUBE_UPLOAD_SCOPE

    url = build_youtube_auth_url("cid_123")
    assert "https://accounts.google.com/o/oauth2/v2/auth?" in url
    assert "client_id=cid_123" in url
    assert "access_type=offline" in url
    assert "prompt=consent" in url
    assert "youtube.upload" in url
    assert "auth%2Fyoutube" in url
    assert "https://www.googleapis.com/auth/youtube.upload" in YOUTUBE_UPLOAD_SCOPE


def test_youtube_playlist_sorting_helpers(monkeypatch):
    from core.marketing.social_autopublisher import (
        add_video_to_youtube_playlist,
        ensure_youtube_playlist,
    )

    class _FakeResp:
        status = 200
        def __init__(self, data):
            self._data = data
        def read(self):
            return self._data
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=15):
        if "playlists?part=snippet&mine=true" in req.full_url:
            return _FakeResp(b'{"items": [{"id": "PL_ICT_1", "snippet": {"title": "ICT Liquidity Sweeps & FVG"}}]}')
        if "playlistItems" in req.full_url:
            return _FakeResp(b'{"id": "PLI_1"}')
        return _FakeResp(b'{}')

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    pl_id = ensure_youtube_playlist("tok", "ICT Liquidity Sweeps & FVG")
    assert pl_id == "PL_ICT_1"
    assert add_video_to_youtube_playlist("tok", pl_id, "VID_123") is True


def test_youtube_first_comment_unique_and_subtle(monkeypatch):
    from core.marketing.social_autopublisher import (
        build_unique_youtube_first_comment,
        post_youtube_first_comment,
    )

    c1 = build_unique_youtube_first_comment("EURUSD", "smc", salt="2026-12-01-12")
    c2 = build_unique_youtube_first_comment("USDCAD", "ict", salt="2026-12-01-16")
    # External URLs must stay out of first comment so YouTube does not hold it as spam
    assert "http" not in c1.lower()
    assert "http" not in c2.lower()
    assert c1 != c2

    class _FakeResp:
        def read(self):
            return b'{"id": "CMT_1"}'
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=15: _FakeResp())
    assert post_youtube_first_comment("tok", "VID_123", c1) == "CMT_1"


def test_youtube_analytics_report_formatting():
    from scripts.youtube_analytics_report import format_report_text
    from scripts.setup_youtube_oauth import YOUTUBE_UPLOAD_SCOPE

    assert "yt-analytics.readonly" in YOUTUBE_UPLOAD_SCOPE
    txt = format_report_text({
        "ok": True,
        "channel_title": "QuantFlow FX",
        "window": "2026-11-06..2026-12-04",
        "channel_stats": {"subscriberCount": "2", "viewCount": "119", "videoCount": "6"},
        "analytics_summary": {"views": 196, "averageViewDuration": 34.2, "averageViewPercentage": 74.5, "subscribersGained": 2, "shares": 1},
        "per_video_retention": {"v1": {"averageViewDuration": 36.0, "estimatedMinutesWatched": 26}},
        "videos": [{"id": "v1", "title": "ICT Short", "views": 44, "likes": 2, "comments": 1}],
        "traffic_sources": [{"insightTrafficSourceType": "SHORTS", "views": 180}],
    })
    assert "QuantFlow FX" in txt
    assert "avg_pct=74.5%" in txt
    assert "SHORTS: 180 views" in txt


def test_educational_curriculum_focuses_on_high_engagement_pairs():
    from core.marketing.content_scheduler import EDUCATIONAL_CURRICULUM

    pairs = [item["pair"] for item in EDUCATIONAL_CURRICULUM]
    assert set(pairs).issubset({"XAUUSD", "USDJPY", "EURUSD"})
    assert pairs.count("XAUUSD") >= pairs.count("USDJPY") >= pairs.count("EURUSD")


def test_instagram_bytes_publisher_and_storage_upload(monkeypatch):
    from core.marketing.social_autopublisher import (
        publish_reel_to_instagram_bytes,
        upload_public_reel_video,
    )

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert upload_public_reel_video(b"mp4", "test.mp4") is None

    monkeypatch.delenv("ENABLE_INSTAGRAM_AUTOPOST", raising=False)
    monkeypatch.delenv("INSTAGRAM_WEBHOOK_URL", raising=False)
    res_disabled = publish_reel_to_instagram_bytes(b"mp4", "cap", "test_reel")
    assert res_disabled["ok"] is False and res_disabled["skipped"] is True

    monkeypatch.setenv("ENABLE_INSTAGRAM_AUTOPOST", "true")
    monkeypatch.setenv("ALLOW_TEST_AUTOPOST_MOCK", "1")
    monkeypatch.setattr(
        "core.marketing.social_autopublisher.upload_public_reel_video",
        lambda vb, name: "https://cdn.example.com/reels/test_reel.mp4",
    )
    monkeypatch.setattr(
        "core.marketing.social_autopublisher.publish_to_instagram_reels",
        lambda url, cap: {"ok": True, "media_id": "ig_999", "url": url},
    )
    res_ok = publish_reel_to_instagram_bytes(b"mp4", "cap", "test_reel")
    assert res_ok["ok"] is True
    assert res_ok["media_id"] == "ig_999"
    assert res_ok["url"] == "https://cdn.example.com/reels/test_reel.mp4"


def test_instagram_webhook_bridge(monkeypatch):
    from core.marketing.social_autopublisher import publish_reel_to_instagram_bytes

    monkeypatch.setenv("ENABLE_INSTAGRAM_AUTOPOST", "true")
    monkeypatch.setenv("ALLOW_TEST_AUTOPOST_MOCK", "1")
    monkeypatch.setenv("INSTAGRAM_WEBHOOK_URL", "https://hook.eu2.make.com/test123")
    monkeypatch.setattr(
        "core.marketing.social_autopublisher.upload_public_reel_video",
        lambda vb, name: "https://cdn.example.com/reels/wb_reel.mp4",
    )

    class _FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    captured = {}
    def _fake_urlopen(req, timeout=20):
        captured["url"] = req.full_url
        captured["body"] = req.data.decode("utf-8")
        return _FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    res = publish_reel_to_instagram_bytes(b"mp4", "Clean IG Caption", "wb_reel")
    assert res["ok"] is True
    assert res["via"] == "webhook"
    assert captured["url"] == "https://hook.eu2.make.com/test123"
    assert "wb_reel.mp4" in captured["body"]


def test_curriculum_has_200_plus_aligned_topics_and_6_playlists():
    from core.marketing.content_curriculum import (
        ALL_PLAYLISTS,
        CURRICULUM_TOPICS,
        PLAYLIST_ICT_COURSE,
        get_next_unposted_topic_for_playlist,
    )
    from core.marketing.shorts_generator import apply_viral_format_to_script, get_script_for_pair_and_style

    assert len(CURRICULUM_TOPICS) >= 200
    keys = [t["topic_key"] for t in CURRICULUM_TOPICS]
    assert len(keys) == len(set(keys))
    playlists_present = {t["playlist"] for t in CURRICULUM_TOPICS}
    assert playlists_present == set(ALL_PLAYLISTS)

    for topic in CURRICULUM_TOPICS:
        assert len(topic["steps"]) == 5
        assert topic["chart_mode"] in ("ict", "smc", "pa", "ind_ema", "ind_bb", "quiz")
        assert topic["badge"]
        assert topic["hook"]
        assert topic["title"]
        assert topic["core"]

    # ICT Complete Course advances sequentially Ep. 01 -> Ep. 02 -> Ep. 03
    ep1 = get_next_unposted_topic_for_playlist(PLAYLIST_ICT_COURSE, [])
    ep2 = get_next_unposted_topic_for_playlist(PLAYLIST_ICT_COURSE, [ep1["topic_key"]])
    ep3 = get_next_unposted_topic_for_playlist(PLAYLIST_ICT_COURSE, [ep1["topic_key"], ep2["topic_key"]])
    assert ep1["episode_num"] == 1 and ep2["episode_num"] == 2 and ep3["episode_num"] == 3

    # Script builder aligns points, badge, chart_mode, and voiceover with topic
    base = get_script_for_pair_and_style(ep1["pair"], style=ep1["methodology"], direction="LONG")
    aligned = apply_viral_format_to_script(base, ep1["pair"], style=ep1["methodology"], strategy_topic=ep1)
    assert aligned["points"] == ep1["steps"]
    assert aligned["badge"] == ep1["badge"]
    assert aligned["chart_mode"] == ep1["chart_mode"]
    assert "Episode 1" in aligned["voiceover"]


def test_spaced_auto_slots_morning_evening_weekend(db_session, monkeypatch):
    from core.marketing.content_scheduler import run_automated_content_schedule

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (b"fake_mp4_bytes", {"ig_caption": "cap", "title": (kwargs.get("strategy_topic") or {}).get("title", "Setup")}),
    )

    # 12:15 UTC Mon -> morning slot (1 action reel)
    mon_am = datetime(2026, 12, 7, 12, 15, tzinfo=timezone.utc)
    res_am = run_automated_content_schedule(now_utc=mon_am, session=db_session, slot="auto")
    assert res_am["slot"] == "morning"
    assert len(res_am["daily_published"]) == 1
    assert res_am["education_published"] is None

    # 22:15 UTC Mon -> evening slot (1 structured education/course/trap reel)
    mon_pm = datetime(2026, 12, 7, 22, 15, tzinfo=timezone.utc)
    res_pm = run_automated_content_schedule(now_utc=mon_pm, session=db_session, slot="auto")
    assert res_pm["slot"] == "evening"
    assert len(res_pm["daily_published"]) == 0
    assert res_pm["education_published"] is not None

    # 14:15 UTC Sat -> weekend study slot (ICT Course sequential Ep 01)
    sat = datetime(2026, 12, 12, 14, 15, tzinfo=timezone.utc)
    res_sat = run_automated_content_schedule(now_utc=sat, session=db_session, slot="auto")
    assert res_sat["slot"] == "weekend"
    assert len(res_sat["daily_published"]) == 0
    assert res_sat["education_published"] is not None
    assert "ict_course_01_" in res_sat["education_published"]["topic_key"]
    assert res_sat["education_published"]["instagram"]["reason"] == "instagram_5k_journal_only"


def test_instagram_exclusively_5k_journal_with_human_voice(db_session, monkeypatch):
    from core.marketing.content_scheduler import run_automated_content_schedule
    from core.marketing.shorts_generator import apply_viral_format_to_script, get_script_for_pair_and_style
    from core.marketing.social_autopublisher import format_instagram_journal_caption

    cap = format_instagram_journal_caption(
        pair="EURUSD",
        headline="$5,000 Account Journal: EUR/USD BUY Trade",
        bullets=["Fixed 0.50% risk ($25)", "Liquidity sweep + 15M confirmation", "1:1.50R logged"],
        direction="LONG",
    )
    assert "$5,000 Prop Account Journal" in cap
    assert cap.count("#") <= 4
    assert "Shorts" not in cap

    base = get_script_for_pair_and_style("EURUSD", style="smc", direction="LONG")
    ig_script = apply_viral_format_to_script(base, "EURUSD", style="smc", format_mode="instagram_5k_journal")
    assert "$5K ACCOUNT JOURNAL" in ig_script["badge"]
    assert "five thousand dollar prop account" in ig_script["voiceover"].lower()
    assert len(ig_script["points"]) == 5

    captured_formats = []
    def _fake_gen(**kwargs):
        captured_formats.append(kwargs.get("format_mode"))
        return b"fake_mp4_bytes", {"ig_caption": "cap", "title": "Journal"}

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.delenv("ENABLE_INSTAGRAM_AUTOPOST", raising=False)
    monkeypatch.setattr("core.marketing.shorts_generator.generate_trading_short_video", _fake_gen)

    tue_am = datetime(2026, 12, 8, 12, 15, tzinfo=timezone.utc)
    res = run_automated_content_schedule(now_utc=tue_am, session=db_session, slot="auto")
    assert len(res["daily_published"]) == 1
    assert "instagram_5k_journal" in captured_formats


def test_youtube_title_deduplicates_shorts_hashtag(monkeypatch):
    import json

    monkeypatch.setenv("ENABLE_YOUTUBE_AUTOPOST", "true")
    monkeypatch.setenv("ALLOW_TEST_AUTOPOST_MOCK", "1")
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "dummy_cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "dummy_csec")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "dummy_rtok")
    monkeypatch.setattr("core.marketing.social_autopublisher._refresh_youtube_access_token", lambda *_a: "fake_tok")

    captured_meta = {}

    class _FakeResp:
        def __init__(self, headers=None, payload=b"{}"):
            self.headers = headers or {}
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=20):
        if "uploadType=resumable" in req.full_url:
            captured_meta.update(json.loads(req.data.decode("utf-8")))
            return _FakeResp(headers={"Location": "https://upload.example.com/session1"})
        return _FakeResp(payload=json.dumps({"id": "yt_123"}).encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    res = publish_to_youtube_shorts(b"fake_mp4", "How Institutions Trap Buyers #Shorts", "Clean desc")
    assert res["ok"] is True
    assert captured_meta["snippet"]["title"] == "How Institutions Trap Buyers #Shorts"
    assert captured_meta["snippet"]["title"].lower().count("#shorts") == 1


def test_curriculum_concept_playlists_use_high_engagement_pairs_only():
    from core.marketing.content_curriculum import CURRICULUM_TOPICS, PLAYLIST_BOT_JOURNAL

    concept_topics = [t for t in CURRICULUM_TOPICS if t["playlist"] != PLAYLIST_BOT_JOURNAL]
    bot_topics = [t for t in CURRICULUM_TOPICS if t["playlist"] == PLAYLIST_BOT_JOURNAL]

    assert concept_topics and bot_topics
    assert {t["pair"] for t in concept_topics}.issubset({"XAUUSD", "EURUSD", "GBPUSD", "USDCAD", "USDJPY"})
    assert {t["pair"] for t in bot_topics}.issubset({"EURUSD", "USDCAD", "USDCHF", "AUDUSD"})


def test_platform_cooldown_prevents_sequential_burst_uploads(db_session, monkeypatch):
    from datetime import timedelta
    from core.marketing.content_scheduler import (
        INSTAGRAM_MIN_SPACING_HOURS,
        YOUTUBE_MIN_SPACING_HOURS,
        can_publish_to_platform,
        run_automated_content_schedule,
    )

    t0 = datetime(2026, 12, 7, 12, 15, tzinfo=timezone.utc)
    assert can_publish_to_platform("youtube_shorts", YOUTUBE_MIN_SPACING_HOURS, now_utc=t0, session=db_session) is True
    assert can_publish_to_platform("instagram_reels", INSTAGRAM_MIN_SPACING_HOURS, now_utc=t0, session=db_session) is True

    record_content_publication(
        "DAILY_ANALYSIS", "EURUSD", "ict", "topic_1", "youtube_shorts,instagram_reels", "cap", external_post_id="yt1|ig1", now_utc=t0, session=db_session
    )

    # 3 hours later: both YouTube (<8h) and Instagram (<20h) must be blocked
    t_3h = t0 + timedelta(hours=3)
    assert can_publish_to_platform("youtube_shorts", YOUTUBE_MIN_SPACING_HOURS, now_utc=t_3h, session=db_session) is False
    assert can_publish_to_platform("instagram_reels", INSTAGRAM_MIN_SPACING_HOURS, now_utc=t_3h, session=db_session) is False

    # Evening slot at +10h: YouTube (>8h) is allowed again, Instagram (<20h) is still blocked
    t_10h = t0 + timedelta(hours=10)
    assert can_publish_to_platform("youtube_shorts", YOUTUBE_MIN_SPACING_HOURS, now_utc=t_10h, session=db_session) is True
    assert can_publish_to_platform("instagram_reels", INSTAGRAM_MIN_SPACING_HOURS, now_utc=t_10h, session=db_session) is False

    # Next day (+24h): both YouTube and Instagram are allowed again
    t_24h = t0 + timedelta(hours=24)
    assert can_publish_to_platform("youtube_shorts", YOUTUBE_MIN_SPACING_HOURS, now_utc=t_24h, session=db_session) is True
    assert can_publish_to_platform("instagram_reels", INSTAGRAM_MIN_SPACING_HOURS, now_utc=t_24h, session=db_session) is True

    # Ensure spaced auto-evening skips cleanly if YouTube cooldown (<8h) is still active
    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (b"fake_mp4_bytes", {"ig_caption": "cap", "title": "Setup"}),
    )
    res_blocked = run_automated_content_schedule(now_utc=t0 + timedelta(hours=6), session=db_session, slot="evening")
    assert res_blocked["education_published"] is None


def test_youtube_excludes_5k_journal_while_instagram_keeps_clean_human_journal(db_session, monkeypatch):
    from core.marketing.content_curriculum import PLAYLIST_BOT_JOURNAL
    from core.marketing.content_scheduler import run_automated_content_schedule
    from core.marketing.social_autopublisher import format_instagram_journal_caption

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.delenv("ENABLE_INSTAGRAM_AUTOPOST", raising=False)
    captured_calls = []

    def _fake_gen(**kwargs):
        captured_calls.append(kwargs)
        return b"fake_mp4_bytes", {
            "ig_caption": "cap",
            "title": "Clean Setup",
            "journal_stats": {
                "episode": 4,
                "current_balance": 5112.50,
                "trade_pnl_usd": 37.50,
                "trade_r": 1.50,
                "net_pct": 2.25,
                "win_rate_pct": 75.0,
                "wins": 3,
                "losses": 1,
                "total_trades": 4,
            },
        }

    monkeypatch.setattr("core.marketing.shorts_generator.generate_trading_short_video", _fake_gen)

    # Run across 7 distinct mornings to ensure YouTube NEVER picks PLAYLIST_BOT_JOURNAL or challenge_diary
    for day in range(1, 8):
        dt = datetime(2026, 12, day, 12, 15, tzinfo=timezone.utc)
        res = run_automated_content_schedule(now_utc=dt, session=db_session, slot="morning")
        for item in res["daily_published"]:
            assert item["playlist"] != PLAYLIST_BOT_JOURNAL

    yt_calls = [c for c in captured_calls if c.get("format_mode") != "instagram_5k_journal"]
    assert yt_calls and all(c.get("format_mode") != "challenge_diary" for c in yt_calls)

    cap = format_instagram_journal_caption(
        pair="EURUSD",
        headline="$5,000 Trading Journal Ep. 4: EUR/USD BUY",
        bullets=["Waited for sweep", "Fixed $25 risk", "Hit +1.50R target"],
        direction="LONG",
        journal_stats={"episode": 4, "current_balance": 5112.50, "trade_pnl_usd": 37.50, "trade_r": 1.50, "net_pct": 2.25, "win_rate_pct": 75.0, "wins": 3, "losses": 1, "total_trades": 4},
    )
    assert "Ep. 4" in cap
    assert "$5,112.50" in cap
    assert "Win Rate: 75%" in cap
    cap_body = cap.split("https://")[0].lower()
    for forbidden in ("python", "quant", "bot", "automated", "ccrs", "algorithm", "engine"):
        assert forbidden not in cap_body


def test_weekend_slot_publishes_instagram_5k_journal_when_enabled(db_session, monkeypatch):
    from core.marketing.content_scheduler import run_automated_content_schedule

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (
            b"fake_mp4_bytes",
            {"ig_caption": "cap", "title": (kwargs.get("strategy_topic") or {}).get("title", "Journal Ep")},
        ),
    )
    monkeypatch.setattr(
        "core.marketing.social_autopublisher.publish_reel_to_instagram_bytes",
        lambda *a, **kw: {"ok": True, "media_id": "ig_wk_1"},
    )

    sat = datetime(2026, 12, 12, 14, 15, tzinfo=timezone.utc)
    res_sat = run_automated_content_schedule(now_utc=sat, session=db_session, slot="auto")
    assert res_sat["slot"] == "weekend"
    assert res_sat["daily_published"] == []
    assert res_sat["education_published"]["instagram"]["reason"] == "instagram_5k_journal_only"
    assert res_sat["weekend_instagram_journal"]["ok"] is True
    assert res_sat["weekend_instagram_journal"]["media_id"] == "ig_wk_1"

    # Second call 2 hours later must respect 20h Instagram spacing cooldown
    sat_later = datetime(2026, 12, 12, 16, 15, tzinfo=timezone.utc)
    res_later = run_automated_content_schedule(now_utc=sat_later, session=db_session, slot="weekend", include_education=False)
    assert res_later["weekend_instagram_journal"]["skipped"] is True
    assert res_later["weekend_instagram_journal"]["reason"] == "cooldown_20h_spacing"


def test_youtube_scheduler_excludes_low_performing_quiz_and_avoids_pair_repeats(db_session, monkeypatch):
    from core.marketing.content_curriculum import (
        PLAYLIST_QUIZ,
        PLAYLIST_STRATEGIES,
        get_next_unposted_topic_for_playlist,
        get_topics_for_playlist,
    )
    from core.marketing.content_scheduler import run_automated_content_schedule

    monkeypatch.delenv("ENABLE_YOUTUBE_AUTOPOST", raising=False)
    monkeypatch.setattr(
        "core.marketing.shorts_generator.generate_trading_short_video",
        lambda **kwargs: (b"fake_mp4_bytes", {"ig_caption": "cap", "title": (kwargs.get("strategy_topic") or {}).get("title", "Setup")}),
    )

    for day in range(1, 10):
        dt_am = datetime(2026, 12, day, 12, 15, tzinfo=timezone.utc)
        res_am = run_automated_content_schedule(now_utc=dt_am, session=db_session, slot="morning")
        for item in res_am["daily_published"]:
            assert item["playlist"] != PLAYLIST_QUIZ

        dt_pm = datetime(2026, 12, day, 22, 15, tzinfo=timezone.utc)
        res_pm = run_automated_content_schedule(now_utc=dt_pm, session=db_session, slot="evening")
        if res_pm["education_published"]:
            assert res_pm["education_published"]["playlist"] != PLAYLIST_QUIZ

    strat_topics = get_topics_for_playlist(PLAYLIST_STRATEGIES)
    first = strat_topics[0]
    first_concept = first["topic_key"].rsplit("_", 1)[0]
    # Pick next topic with the first topic posted; should not pick another pair of the exact same concept or repeat pair
    for seed in range(len(strat_topics)):
        nxt = get_next_unposted_topic_for_playlist(
            PLAYLIST_STRATEGIES, [first["topic_key"]], day_seed=seed, avoid_pairs=[first["pair"]]
        )
        assert nxt["topic_key"].rsplit("_", 1)[0] != first_concept
        assert nxt["pair"] != first["pair"]

    # YouTube descriptions omit external Telegram links when include_link=False
    yt_no_link = format_premium_reel_caption(
        pair="EURUSD",
        methodology="ict",
        headline="Why 90% Lose Breakout Trades Above Highs",
        bullets=["Avoid chasing the first breakout candle above obvious resistance."],
        is_educational=True,
        include_link=False,
    )
    assert "t.me/" not in yt_no_link



def test_youtube_and_instagram_descriptions_stay_human_and_unbloated():
    from core.marketing.content_curriculum import CURRICULUM_TOPICS
    from core.marketing.shorts_generator import apply_viral_format_to_script, get_script_for_pair_and_style
    from core.marketing.social_autopublisher import format_instagram_journal_caption

    yt_cap = format_premium_reel_caption(
        pair="EURUSD",
        methodology="smc",
        headline="EUR/USD LONG · TAKE PROFIT RESOLVED",
        bullets=[
            "Playlist: High-Probability Trading Strategies",
            "1H 7-currency CCRS macro flow alignment",
            "2.0x ATR volatility-anchored risk framework",
            "Waited for the sweep before entering the retest into +1.50R.",
        ],
    )
    assert "EUR/USD" in yt_cap
    assert "Waited for the sweep" in yt_cap
    for bloat in ("Playlist:", "7-currency CCRS", "2.0x ATR", "free VIP Telegram", "• "):
        assert bloat not in yt_cap
    assert yt_cap.count("#") <= 4

    ig_cap = format_instagram_journal_caption(
        pair="EURUSD",
        headline="$5,000 Account Journal: EUR/USD LONG",
        bullets=["Waited for liquidity to clear before entering with $25 risk"],
        direction="LONG",
        journal_stats={"episode": 5, "current_balance": 5150.00, "net_pct": 3.00, "trade_pnl_usd": 37.50, "trade_r": 1.50, "win_rate_pct": 80.0, "wins": 4, "losses": 1, "total_trades": 5},
    )
    assert "$5,000 Prop Account Journal · Ep. 5 · EUR/USD (LONG)" in ig_cap
    assert "Balance: $5,150.00 (+3.00%)" in ig_cap
    assert "$5,000 Trading Journal" not in ig_cap
    for spam in ("1️⃣", "👇", "• ", "tap heart", "mathematical discipline"):
        assert spam.lower() not in ig_cap.lower()
    assert ig_cap.count("#") <= 4

    for pair in ("EURUSD", "USDCAD", "USDCHF", "AUDUSD", "XAUUSD"):
        for style in ("pa", "smc", "ict"):
            meta_cap = get_script_for_pair_and_style(pair, style=style)["ig_caption"]
            assert meta_cap.count("#") <= 4
            assert "1️⃣" not in meta_cap
            assert "free VIP Telegram" not in meta_cap

    topic_cap = apply_viral_format_to_script(
        get_script_for_pair_and_style("EURUSD", style="ict"),
        "EURUSD",
        style="ict",
        strategy_topic=CURRICULUM_TOPICS[0],
    )["ig_caption"]
    assert topic_cap.count("#") <= 4
    assert "1️⃣" not in topic_cap


def test_simulated_test_records_never_block_real_instagram_or_youtube_cooldowns(db_session):
    from datetime import timedelta
    from core.marketing.content_scheduler import (
        INSTAGRAM_MIN_SPACING_HOURS,
        YOUTUBE_MIN_SPACING_HOURS,
        can_publish_to_platform,
    )

    t0 = datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc)
    # Simulated test IDs or local_render rows must never trigger real-platform cooldown blocks
    record_content_publication(
        "LIVE_SIGNAL_IG", "EURUSD", "smc", "ig_signal_eurusd_open", "instagram_reels", "cap", external_post_id="ig_test_001", now_utc=t0, session=db_session
    )
    record_content_publication(
        "LIVE_SIGNAL", "EURUSD", "smc", "signal_eurusd_open", "youtube_shorts", "cap", external_post_id="yt_test_001", now_utc=t0, session=db_session
    )
    record_content_publication(
        "DAILY_ANALYSIS", "EURUSD", "smc", "topic_x", "local_render", "cap", external_post_id=None, now_utc=t0, session=db_session
    )

    t_2h = t0 + timedelta(hours=2)
    assert can_publish_to_platform("instagram_reels", INSTAGRAM_MIN_SPACING_HOURS, now_utc=t_2h, session=db_session) is True
    assert can_publish_to_platform("youtube_shorts", YOUTUBE_MIN_SPACING_HOURS, now_utc=t_2h, session=db_session) is True


def test_instagram_webhook_and_direct_include_cover_thumbnail_and_offset(monkeypatch):
    import json
    from core.marketing.social_autopublisher import publish_reel_to_instagram_bytes

    monkeypatch.setenv("ENABLE_INSTAGRAM_AUTOPOST", "true")
    monkeypatch.setenv("ALLOW_TEST_AUTOPOST_MOCK", "1")
    monkeypatch.setenv("INSTAGRAM_WEBHOOK_URL", "https://hook.eu2.make.com/test_cover")

    uploaded = []

    def _fake_upload(data_bytes, object_name, content_type="video/mp4"):
        uploaded.append((object_name, content_type, len(data_bytes)))
        return f"https://cdn.example.com/reels/{object_name}"

    monkeypatch.setattr("core.marketing.social_autopublisher.upload_public_reel_file", _fake_upload)

    class _FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    captured_payloads = []
    def _fake_urlopen(req, timeout=20):
        captured_payloads.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    res = publish_reel_to_instagram_bytes(
        b"mp4_bytes",
        "Clean caption",
        "20261206_AUDUSD_5k_journal",
        thumbnail_bytes=b"\xff\xd8\xff\xe0fake_jpg",
        thumb_offset_ms=26500,
    )
    assert res["ok"] is True
    assert res["cover_url"] == "https://cdn.example.com/reels/20261206_AUDUSD_5k_journal_cover.jpg"
    assert ("20261206_AUDUSD_5k_journal.mp4", "video/mp4", 9) in uploaded
    assert ("20261206_AUDUSD_5k_journal_cover.jpg", "image/jpeg", 12) in uploaded
    assert captured_payloads[0]["cover_url"] == "https://cdn.example.com/reels/20261206_AUDUSD_5k_journal_cover.jpg"
    assert captured_payloads[0]["thumb_offset"] == 26500


def test_content_autopost_workflow_wires_kv_secrets_and_explicit_schedule_slots():
    from pathlib import Path

    wf_path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "content_autopost.yml"
    wf_text = wf_path.read_text(encoding="utf-8")
    assert "WEBHOOK_SECRET:" in wf_text
    assert "WORKER_ADMIN_SECRET:" in wf_text
    assert 'TARGET_SLOT="morning"' in wf_text
    assert 'TARGET_SLOT="evening"' in wf_text
    assert 'TARGET_SLOT="weekend"' in wf_text


def test_setup_youtube_oauth_upsert_env_var(tmp_path):
    from scripts.setup_youtube_oauth import upsert_env_var

    env_file = tmp_path / ".env"
    env_file.write_text("FOO=bar\nYOUTUBE_REFRESH_TOKEN=old_tok\nBAZ=1\n", encoding="utf-8")
    upsert_env_var(str(env_file), "YOUTUBE_REFRESH_TOKEN", "new_tok_123")
    content = env_file.read_text(encoding="utf-8")
    assert "YOUTUBE_REFRESH_TOKEN=new_tok_123" in content
    assert "old_tok" not in content
    assert "FOO=bar" in content

    upsert_env_var(str(env_file), "NEW_KEY", "val_x")
    assert "NEW_KEY=val_x" in env_file.read_text(encoding="utf-8")







