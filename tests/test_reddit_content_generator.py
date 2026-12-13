from core.marketing.reddit_content_generator import (
    generate_reddit_discussion_post,
    generate_reddit_trade_breakdown,
    validate_reddit_post_safety,
)


def test_reddit_trade_breakdown_passes_anti_ban_safety_checks():
    trade = {
        "pair": "EURUSD",
        "direction": "LONG",
        "entry": "1.08420",
        "take_profit": "1.08750",
        "timeframe": "15M",
    }
    for sub in ("r/Forex", "r/PropFirm", "r/Daytrading"):
        post = generate_reddit_trade_breakdown(trade, realized_pips=33.0, realized_r=1.50, target_subreddit=sub)
        assert post["subreddit"] == sub
        violations = validate_reddit_post_safety(post["title"], post["body"])
        assert violations == [], f"Unexpected safety violations for {sub}: {violations}"
        assert "1.08420" in post["body"]
        assert ("+1.50R" in post["title"] or "+33.0 pips" in post["title"])


def test_reddit_discussion_posts_rotate_cleanly_without_spam_triggers():
    seen_titles = set()
    for idx in range(3):
        post = generate_reddit_discussion_post(pair="USDCAD", seed=idx)
        seen_titles.add(post["title"])
        violations = validate_reddit_post_safety(post["title"], post["body"])
        assert violations == [], f"Unexpected safety violations at seed {idx}: {violations}"
        assert "USD/CAD" in post["title"]
    assert len(seen_titles) == 3


def test_validate_reddit_post_safety_flags_spam_signatures():
    bad = validate_reddit_post_safety(
        "📊 Check out our model on EURUSD",
        "Join https://t.me/ccrs_forex_signals for VIP Club signals!\n━━━━━━━━━━",
    )
    assert len(bad) >= 2
