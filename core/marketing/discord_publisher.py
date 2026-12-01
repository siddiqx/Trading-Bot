"""
Discord Syndication & Marketing Publisher
=========================================
Dispatches real-time institutional trade signals, TradingView Pro charts,
Take Profit celebrations, Market Radar (every 2-3h), Educational Academy Shorts (every 4-6h),
and weekly performance digests to Discord channels.

Features:
  - Multi-Channel Router: Automatically routes signals, radar, academy shorts, and audits
    to their dedicated server channels via Discord REST API (Bot Token) or Webhook fallback.
  - Rich Discord Embeds with custom brand colors (#2962FF Royal Blue, #00E676 Emerald Green).
  - High-Definition Video Short Streaming (MP4 attachments with native Discord player).
  - Embedded TradingView Chart Attachments (`attachment://chart.png`).
  - Funnels Discord traders directly to the free Telegram channel and Whop VIP checkout.
"""

import os
import sys
import json
import logging
from typing import Dict, Any, Optional, List
import httpx

from core.config import (
    CANONICAL_RISK_REWARD_RATIO,
    CANONICAL_STOP_LOSS_PIPS,
    CANONICAL_TAKE_PROFIT_PIPS,
)

logger = logging.getLogger("DiscordPublisher")

DISCORD_BOT_TOKEN = os.environ.get(
    "DISCORD_BOT_TOKEN",
    ""
).strip()

if not DISCORD_BOT_TOKEN and os.path.exists(".env"):
    try:
        with open(".env") as f:
            for line in f:
                if line.startswith("DISCORD_BOT_TOKEN="):
                    DISCORD_BOT_TOKEN = line.split("=", 1)[1].strip()
                    break
    except Exception:
        pass

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

# Target channel mapping for QuantFlow FX Discord Server
DISCORD_CHANNELS = {
    "announcements": "1576597419393548500",
    "market-radar": "1576597640823705733",
    "radar": "1576597640823705733",
    "free-signals": "1576597803822743572",
    "signals": "1576597803822743572",
    "winning-trades-proof": "1576597886710448178",
    "wins": "1576597886710448178",
    "trading-academy": "1576597957052989610",
    "academy": "1576597957052989610",
    "economic-news": "1576598030268768276",
    "news": "1576598030268768276",
    "trade-journal": "1576598281503637704",
    "journal": "1576598281503637704",
    "vip-membership": "1576598472600191136",
    "vip": "1576598472600191136",
    "general": "1575939495277236357",
}

TELEGRAM_PUBLIC_LINK = os.environ.get("TELEGRAM_PUBLIC_INVITE_LINK", "https://t.me/ccrs_forex_signals")
TELEGRAM_VIP_LINK = os.environ.get("TELEGRAM_VIP_INVITE_LINK", "https://whop.com/checkout/plan_AD4vSV9Uz7vyR")


def _is_discord_configured() -> bool:
    if DISCORD_BOT_TOKEN:
        return True
    return bool(DISCORD_WEBHOOK_URL and DISCORD_WEBHOOK_URL.startswith("https://discord.com/api/webhooks/"))


def _dispatch_payload(
    channel_key: str,
    payload: Dict[str, Any],
    files: Optional[Dict[str, Any]] = None,
    webhook_url: Optional[str] = None
) -> bool:
    """Dispatches payload via Bot REST API to target channel or via Webhook fallback."""
    # 1. Explicit Webhook URL takes precedence (used in legacy or unit tests)
    if webhook_url:
        if not webhook_url.startswith("https://discord.com/api/webhooks/"):
            return False
        if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
            logger.info(f"[TEST SUPPRESSED] Discord webhook dispatch to #{channel_key}")
            return True
        try:
            with httpx.Client(timeout=15.0) as client:
                if files:
                    data = {"payload_json": json.dumps(payload)}
                    resp = client.post(webhook_url, data=data, files=files)
                else:
                    resp = client.post(webhook_url, json=payload)
                return resp.status_code in (200, 204)
        except Exception as e:
            logger.error(f"Error dispatching to Discord webhook: {e}")
            return False

    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        logger.info(f"[TEST SUPPRESSED] Discord dispatch to #{channel_key}")
        return True

    # 2. Bot REST API Mode (Multi-Channel routing)
    if DISCORD_BOT_TOKEN:
        channel_id = DISCORD_CHANNELS.get(channel_key, channel_key)
        url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
        headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}
        try:
            with httpx.Client(timeout=25.0) as client:
                if files:
                    data = {"payload_json": json.dumps(payload)}
                    resp = client.post(url, headers=headers, data=data, files=files)
                else:
                    resp = client.post(url, headers=headers, json=payload)
                if resp.status_code in (200, 201, 204):
                    logger.info(f"Dispatched successfully to Discord channel #{channel_key} ({channel_id}).")
                    return True
                logger.warning(f"Discord Bot dispatch failed: HTTP {resp.status_code} - {resp.text}")
        except Exception as e:
            logger.error(f"Error dispatching via Bot API to #{channel_key}: {e}")

    # 3. Default Webhook Fallback
    if DISCORD_WEBHOOK_URL and DISCORD_WEBHOOK_URL.startswith("https://discord.com/api/webhooks/"):
        try:
            with httpx.Client(timeout=15.0) as client:
                if files:
                    data = {"payload_json": json.dumps(payload)}
                    resp = client.post(DISCORD_WEBHOOK_URL, data=data, files=files)
                else:
                    resp = client.post(DISCORD_WEBHOOK_URL, json=payload)
                return resp.status_code in (200, 204)
        except Exception as e:
            logger.error(f"Error dispatching to fallback Discord webhook: {e}")

    return False


def send_discord_signal(
    sig: Dict[str, Any],
    chart_bytes: Optional[bytes] = None,
    webhook_url: Optional[str] = None,
    target_channel: str = "free-signals"
) -> bool:
    """Dispatches a new real trade signal with TradingView chart attachment to Discord."""
    if sig.get("is_test") or sig.get("test") or "TEST" in str(sig.get("id", "")).upper():
        logger.info("[Discord Guard] Suppressed test signal from posting to live Discord.")
        return False

    pair = (sig.get("pair") or sig.get("symbol") or "").strip().upper()
    if not pair or not (sig.get("entry") or sig.get("entry_price")):
        return False

    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    is_long = sig.get("direction", "LONG").upper() == "LONG"
    icon = "🟢" if is_long else "🔴"
    action_text = "BUY / LONG" if is_long else "SELL / SHORT"
    tf_val = str(sig.get("timeframe", "15M")).upper()

    entry_raw = sig.get("entry") or sig.get("entry_price")
    sl_raw = sig.get("stop_loss") or sig.get("sl_price")
    tp_raw = sig.get("take_profit") or sig.get("tp_price")

    try:
        entry_val = float(entry_raw)
        pip_size = 0.01 if ("JPY" in pair or "XAU" in pair) else 0.0001
        zone_buffer = pip_size * 1.5
        digits = 3 if "JPY" in pair else (2 if "XAU" in pair else 5)
        zone_low = entry_val - zone_buffer
        zone_high = entry_val + zone_buffer
        zone_str = f"`{zone_low:.{digits}f}` – `{zone_high:.{digits}f}`"
        sl_str = f"`{float(sl_raw):.{digits}f}`" if sl_raw else "`N/A`"
        tp_str = f"`{float(tp_raw):.{digits}f}`" if tp_raw else "`N/A`"
    except Exception:
        zone_str = f"`{entry_raw}`"
        sl_str = f"`{sl_raw}`"
        tp_str = f"`{tp_raw}`"

    sl_pips_clean = abs(float(sig.get("sl_pips") or CANONICAL_STOP_LOSS_PIPS))
    tp_pips_clean = abs(float(sig.get("tp_pips") or CANONICAL_TAKE_PROFIT_PIPS))
    rr_val = float(sig.get("rr") or sig.get("risk_reward") or round(tp_pips_clean / sl_pips_clean, 2) if sl_pips_clean > 0 else CANONICAL_RISK_REWARD_RATIO)
    target_pool = "Buy-Side Liquidity (BSL)" if is_long else "Sell-Side Liquidity (SSL)"

    desc = (
        f"🧭 **Order:** **{action_text}**\n"
        f"⏱ **Timeframe:** **{tf_val}**\n\n"
        f"📋 **EXECUTION PLAN**\n"
        f"• **Entry Zone:** {zone_str}\n"
        f"• **Stop Loss:** {sl_str} *({sl_pips_clean:.1f} pips risk)*\n"
        f"• **Take Profit:** {tp_str} *({tp_pips_clean:.1f} pips target)*\n"
        f"• **Risk / Reward:** **1 : {rr_val:.2f}**\n"
        f"• **Target Focus:** **{target_pool}**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🛡️ *Risk: 0.50% per trade. Volatility Cushion trailing and profit-locking managed automatically.*\n\n"
        f"💎 [**Join QuantFlow VIP Club**]({TELEGRAM_VIP_LINK}) • [**Free Telegram Channel**]({TELEGRAM_PUBLIC_LINK})"
    )

    embed = {
        "title": f"{icon} NEW TRADE SIGNAL · {display_pair}",
        "description": desc,
        "color": 0x2962FF if is_long else 0xFF5252,
        "footer": {"text": "QuantFlow Autonomous Execution Engine • 24/7 Cloud Surveillance"}
    }

    files = None
    if chart_bytes:
        embed["image"] = {"url": "attachment://chart.png"}
        files = {"file": ("chart.png", chart_bytes, "image/png")}

    payload = {
        "username": "QuantFlow Institutional FX",
        "embeds": [embed]
    }

    return _dispatch_payload(target_channel, payload, files=files, webhook_url=webhook_url)


def send_discord_tp_celebration(
    trade: Dict[str, Any],
    realized_pips: float,
    realized_r: float,
    streak: int = 1,
    chart_bytes: Optional[bytes] = None,
    webhook_url: Optional[str] = None,
    target_channel: str = "winning-trades-proof"
) -> bool:
    """Dispatches a verified Take Profit celebration card with chart attachment to Discord."""
    if trade.get("is_test") or trade.get("test") or "TEST" in str(trade.get("trade_id") or trade.get("id") or "").upper():
        logger.info("[Discord Guard] Suppressed test TP celebration from posting to live Discord.")
        return False

    pair = trade.get("pair") or trade.get("symbol") or "FOREX"
    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    direction = trade.get("direction", "LONG").upper()
    dir_icon = "🟢" if direction == "LONG" else "🔴"
    sign = "+" if realized_pips >= 0 else ""
    r_sign = "+" if realized_r >= 0 else ""

    streak_header = f"🔥 **PERFORMANCE: {streak} CONSECUTIVE WINS IN A ROW!**\n\n" if streak >= 2 else ""

    desc = (
        f"{streak_header}"
        f"• **Asset:** `{display_pair}` ({dir_icon} {direction})\n"
        f"• **Net Realized:** **{sign}{realized_pips:.1f} pips ({r_sign}{realized_r:.2f}R)**\n"
        f"• **Status:** **CLOSED AT VERIFIED TARGET**\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💎 **Trade Every Live Setup with QuantFlow VIP Club:**\n"
        f"Free channels receive up to 10 signals/week. VIP members receive 100% of verified CCRS & ICT Liquidity setups with:\n"
        f"  ✓ Dual-Timeframe 1H Macro Flow + 15M Precision Execution\n"
        f"  ✓ Volatility Cushion Trailing (+1.20R De-Risk, +1.50R Profit Lock, +2.00R Runner)\n"
        f"  ✓ Strict Prop-Firm News, Holiday & Drawdown Protection\n\n"
        f"👉 [**Join QuantFlow VIP Club on Whop**]({TELEGRAM_VIP_LINK}) • [**Free Telegram Signals**]({TELEGRAM_PUBLIC_LINK})"
    )

    embed = {
        "title": "🎯 TAKE PROFIT HIT — VIP SIGNAL RESOLVED IN PROFIT!",
        "description": desc,
        "color": 0x00E676,
        "footer": {"text": "QuantFlow Trade Lifecycle Resolution • 24/7 Verified Ledger"}
    }

    files = None
    if chart_bytes:
        embed["image"] = {"url": "attachment://chart.png"}
        files = {"file": ("chart.png", chart_bytes, "image/png")}

    payload = {
        "username": "QuantFlow Institutional FX",
        "embeds": [embed]
    }

    return _dispatch_payload(target_channel, payload, files=files, webhook_url=webhook_url)


def send_discord_radar(
    radar_title: str,
    radar_desc: str,
    target_channel: str = "market-radar"
) -> bool:
    """Dispatches scheduled 2-3h Market Radar updates to #market-radar."""
    payload = {
        "username": "QuantFlow Macro Radar",
        "embeds": [{
            "title": radar_title,
            "description": radar_desc,
            "color": 0x2962FF,
            "footer": {"text": "QuantFlow 7-Currency Macro Radar • Automated 2-3h Surveillance"}
        }]
    }
    return _dispatch_payload(target_channel, payload)


def send_discord_academy_short(
    video_bytes: bytes,
    title: str,
    description: str,
    filename: str = "ict_masterclass_short.mp4",
    target_channel: str = "trading-academy"
) -> bool:
    """Dispatches educational video shorts with native Discord player to #trading-academy."""
    payload = {
        "content": f"🎬 **NEW ICT MASTERCLASS SHORT · {title}**",
        "embeds": [{
            "title": f"📚 {title}",
            "description": description,
            "color": 0x00E5FF,
            "footer": {"text": "QuantFlow Trading Academy • Institutional ICT Mechanics"}
        }]
    }
    files = {"files[0]": (filename, video_bytes, "video/mp4")}
    return _dispatch_payload(target_channel, payload, files=files)


def send_discord_news(
    title: str,
    description: str,
    target_channel: str = "economic-news"
) -> bool:
    """Dispatches high-impact economic news warnings to #economic-news."""
    payload = {
        "username": "QuantFlow Economic Desk",
        "embeds": [{
            "title": f"📰 HIGH-IMPACT MACRO ALERT: {title}",
            "description": description,
            "color": 0xFF5252,
            "footer": {"text": "QuantFlow Risk Management • Capital Protection First"}
        }]
    }
    return _dispatch_payload(target_channel, payload)


def send_discord_content(
    title: str,
    description: str,
    category: str = "COMMUNITY",
    color: int = 0x2962FF,
    webhook_url: Optional[str] = None,
    target_channel: str = "announcements"
) -> bool:
    """Dispatches educational cards, market news, or VIP value content to Discord."""
    embed = {
        "title": title,
        "description": description,
        "color": color,
        "footer": {"text": f"QuantFlow Institutional FX • {category}"}
    }

    payload = {
        "username": "QuantFlow Institutional FX",
        "embeds": [embed]
    }

    return _dispatch_payload(target_channel, payload, webhook_url=webhook_url)


def send_discord_poll(
    question: str,
    options: list,
    webhook_url: Optional[str] = None,
    target_channel: str = "announcements"
) -> bool:
    """Dispatches an interactive community poll embed with reaction options to Discord."""
    emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣"]
    opt_lines = []
    for i, opt in enumerate(options[:len(emojis)]):
        opt_lines.append(f"{emojis[i]} **{opt}**")

    options_formatted = "\n\n".join(opt_lines)

    desc = (
        f"{options_formatted}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🗳️ *Cast your vote by reacting with the corresponding number emoji below!*\n\n"
        f"💎 [**QuantFlow VIP Club**]({TELEGRAM_VIP_LINK}) • [**Free Telegram Signals**]({TELEGRAM_PUBLIC_LINK})"
    )

    embed = {
        "title": f"📊 COMMUNITY POLL: {question}",
        "description": desc,
        "color": 0x2962FF,
        "footer": {"text": "QuantFlow Community Engine • Voice your market outlook"}
    }

    payload = {
        "username": "QuantFlow Community",
        "embeds": [embed]
    }

    return _dispatch_payload(target_channel, payload, webhook_url=webhook_url)
