"""
Dedicated Ban-Safe Reddit Content Generation System
====================================================
Isolated from YouTube/Instagram/Twitter/Telegram content systems.
Produces plain-English, first-person peer-trader posts tailored for r/Forex,
r/Daytrading, and r/PropFirm without AI/bot formatting signatures or
AutoModerator spam triggers:
  - No Unicode divider bars, no emojis, no outbound URLs or Telegram handles
  - No "we/our model/signal/VIP" phrasing
  - Concise personal journal & discussion tone
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


_BANNED_PHRASES = (
    "t.me/",
    "http://",
    "https://",
    "telegram",
    "vip club",
    "join my",
    "dm me",
    "link in bio",
    "we systematically",
    "our model",
    "our system",
    "institutional stop run",
    "smart money concepts",
    "guaranteed",
)

_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\u2500-\u257F]"
)


def validate_reddit_post_safety(title: str, body: str) -> List[str]:
    """
    Checks a Reddit title/body for common AutoModerator & spam-filter triggers.
    Returns a list of violation descriptions (empty list means safe).
    """
    violations: List[str] = []
    combined = f"{title}\n{body}"
    low = combined.lower()

    if _EMOJI_RE.search(combined):
        violations.append("Contains emoji or Unicode box-drawing characters")

    for phrase in _BANNED_PHRASES:
        if phrase in low:
            violations.append(f"Contains banned/promo phrase: {phrase!r}")

    if len(title.strip()) < 12 or len(title.strip()) > 280:
        violations.append("Title length out of natural range (12-280 chars)")

    return violations


def _format_pair(pair: str) -> str:
    clean = str(pair or "EURUSD").upper().replace("/", "").replace("=", "").strip()
    if clean == "XAUUSD":
        return "XAU/USD"
    if len(clean) == 6:
        return f"{clean[:3]}/{clean[3:]}"
    return clean


def generate_reddit_trade_breakdown(
    trade: Dict[str, Any],
    realized_pips: float,
    realized_r: float,
    target_subreddit: str = "r/Forex",
) -> Dict[str, str]:
    """
    Generates a plain-English, first-person Reddit trade journal breakdown
    with zero emojis, zero dividers, and zero promotional language.
    """
    raw_pair = str(trade.get("pair") or trade.get("symbol") or "EURUSD").upper().replace("/", "")
    display_pair = _format_pair(raw_pair)
    direction = str(trade.get("direction", "LONG")).upper()
    side_word = "long" if direction == "LONG" else "short"
    entry = trade.get("entry", "N/A")
    exit_px = trade.get("exit_price") or trade.get("take_profit") or "N/A"
    timeframe = str(trade.get("timeframe", "15M")).upper()
    r_txt = f"{realized_r:+.2f}R"
    pips_txt = f"{realized_pips:+.1f} pips"

    sub_lower = target_subreddit.lower()
    if "prop" in sub_lower:
        title = f"{display_pair} {side_word} journal ({r_txt}): why I cut risk to 0.5% on funded accounts"
    elif "day" in sub_lower:
        title = f"Waited for the session sweep on {display_pair} instead of chasing the breakout ({pips_txt})"
    else:
        title = f"{display_pair} {timeframe} {side_word} recap ({r_txt}) - waiting for the stop run first"

    level_side = "session lows" if direction == "LONG" else "session highs"
    opposite_side = "prior highs" if direction == "LONG" else "prior lows"

    body = (
        f"Sharing a {display_pair} {side_word} I logged on the {timeframe} chart.\n\n"
        f"**Setup notes:**\n"
        f"- Pair: {display_pair} ({side_word})\n"
        f"- Entry: {entry} | Target: {exit_px}\n"
        f"- Outcome: {pips_txt} ({r_txt}) at 0.5% risk\n\n"
        f"**What I waited for:**\n"
        f"Earlier in the session I wanted to enter on the first push, which usually gets me stopped out on fakeouts. "
        f"Instead I sat on hands until price swept {level_side}, printed a clean {timeframe} close back inside the range, "
        f"and retested the 20 EMA.\n\n"
        f"**Takeaway:**\n"
        f"Putting my stop behind the sweep wick gave the trade breathing room without sizing up, and I aimed for "
        f"{opposite_side} at 1.5R rather than holding for a home run.\n\n"
        f"For people trading {display_pair} intraday: do you enter right on the rejection wick or wait for the candle close?"
    )

    return {
        "title": title,
        "body": body,
        "subreddit": target_subreddit,
        "pair": raw_pair,
        "flair": "Trade Journal" if "prop" in sub_lower else "Technical Analysis",
    }


def generate_reddit_discussion_post(
    pair: str = "EURUSD",
    target_subreddit: str = "r/Forex",
    seed: Optional[int] = None,
) -> Dict[str, str]:
    """
    Generates a human, peer-to-peer educational/discussion post for Reddit
    without AI formatting templates, emojis, or external links.
    """
    clean_pair = str(pair or "EURUSD").upper().replace("/", "").replace("=", "").strip()
    display_pair = _format_pair(clean_pair)
    idx_seed = seed if seed is not None else datetime.now(timezone.utc).timetuple().tm_yday

    templates = [
        {
            "subreddit": "r/Forex",
            "title": f"Anyone else notice {display_pair} loves sweeping London highs/lows before actually moving?",
            "body": (
                f"Been reviewing my past few weeks of {display_pair} 15M charts and almost every loss I took "
                f"came from entering the initial range breakout.\n\n"
                f"What changed my results most:\n"
                f"1. Marking the Asian/pre-London high and low and refusing to trade the first break.\n"
                f"2. Waiting for price to spike through that level and close back inside on the 15M.\n"
                f"3. Keeping risk fixed at 0.5% so a bad read barely dents the week.\n\n"
                f"Curious how others here filter out fakeouts on {display_pair} around session opens - "
                f"do you wait for a higher-timeframe close or just trade the retest?"
            ),
        },
        {
            "subreddit": "r/PropFirm",
            "title": f"Dropping risk to 0.5% per trade on {display_pair} completely changed how I handle drawdown",
            "body": (
                f"Used to risk 1.5% to 2% per setup trying to pass evaluations fast, and one bad London session "
                f"would put me right near the daily loss limit and ruin my decision-making.\n\n"
                f"Since switching to 0.5% fixed risk with a 1:1.5 target on {display_pair}:\n"
                f"- Even 4 losses in a row is only -2%.\n"
                f"- I stop moving stops or closing winners early out of fear.\n"
                f"- Two clean setups make back a losing streak without forcing revenge trades.\n\n"
                f"What risk per trade are you all using on 5K/10K challenges right now?"
            ),
        },
        {
            "subreddit": "r/Daytrading",
            "title": f"How I stopped getting wicked out on {display_pair} 15M pullbacks",
            "body": (
                f"One small tweak that saved me a lot of frustrating stop-outs on {display_pair}: "
                f"stop placing stops 5-8 pips tight just because a candle looks clean.\n\n"
                f"When I started anchoring my stop loss to 2x 14-period ATR (usually 20-25 pips on majors) "
                f"and adjusting my lot size down to keep dollar risk identical, my win rate jumped noticeably "
                f"even though my entries didn't change much.\n\n"
                f"Do you use fixed pip stops or ATR-based stops on intraday FX?"
            ),
        },
    ]

    chosen = templates[idx_seed % len(templates)]
    sub = target_subreddit if target_subreddit != "r/Forex" else chosen["subreddit"]
    return {
        "title": chosen["title"],
        "body": chosen["body"],
        "subreddit": sub,
        "pair": clean_pair,
        "flair": "Discussion",
    }
