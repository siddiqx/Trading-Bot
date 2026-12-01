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
    assert "https://t.me/ccrs_forex_signals" in c1
    assert "https://t.me/ccrs_forex_signals" in c2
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
