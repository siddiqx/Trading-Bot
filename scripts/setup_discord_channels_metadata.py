"""
Discord Channel Metadata & Forum Setup Utility
==============================================
Configures Channel Topics, Descriptions, Forum Guidelines, and Tags
for the QuantFlow FX Discord server.
"""

import os
import sys
import logging
import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("DiscordMetadata")

# Read token from env or .env
token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
if not token and os.path.exists(".env"):
    with open(".env") as f:
        for line in f:
            if line.startswith("DISCORD_BOT_TOKEN="):
                token = line.split("=", 1)[1].strip()
                break

if not token:
    logger.error("DISCORD_BOT_TOKEN not found in environment or .env")
    sys.exit(1)

HEADERS = {"Authorization": f"Bot {token}"}

# Channel Topics & Metadata
CHANNEL_METADATA = {
    "1576597419393548500": {
        "name": "📢announcements",
        "topic": "Official community announcements, bot engine upgrades, broker guidelines, and institutional risk rules."
    },
    "1576597640823705733": {
        "name": "📊market-radar",
        "topic": "⚡ Real-time 7-Currency Macro Radar & Institutional Watchlist • Automated updates every 2–3 hours."
    },
    "1576597803822743572": {
        "name": "🎯free-signals",
        "topic": "Verified institutional CCRS + ICT trade setups with entry zones, SL, and 1:1.50R TP targets."
    },
    "1576597886710448178": {
        "name": "🏆winning-trades-proof",
        "topic": "Live Take Profit resolutions, realized pips, R-multiples, and verified win streak tracking."
    },
    "1576597957052989610": {
        "name": "📚trading-academy",
        "topic": "Institutional ICT mechanics, video replay masterclasses, and liquidity trap case studies."
    },
    "1576598030268768276": {
        "name": "📰economic-news",
        "topic": "High-impact macro event warnings (NFP, CPI, FOMC) to protect prop firm capital."
    },
    "1576598281503637704": {
        "name": "📓trade-journal",
        "topic": "Transparent, look-ahead-free algorithmic performance ledger and forward audit."
    },
    "1576598472600191136": {
        "name": "💎vip-membership",
        "topic": "QuantFlow VIP Club onboarding, cTrader copy-trading perks, and Whop subscription link."
    },
    "1575939495277236357": {
        "name": "general",
        "topic": "QuantFlow Community Hub • General discussion, trader chat, and sentiment polls."
    },
    "1575939567696089129": {
        "name": "forex-trading",
        "topic": "Member discussion on Forex setups, pairs, and market conditions."
    },
}

# Forum metadata for #💬traders-lounge (ID: 1576598392417681600)
FORUM_CHANNEL_ID = "1576598392417681600"
FORUM_GUIDELINES = (
    "Welcome to the Traders Lounge! When posting a trade setup or idea, please:\n"
    "1. Mention the pair and timeframe (e.g. XAU/USD 15M).\n"
    "2. Attach a chart screenshot.\n"
    "3. Apply the relevant asset tag (Gold, EUR/USD, ICT & SMC, etc.).\n"
    "4. Be respectful. No selling, spam, or unsolicited DMs."
)

FORUM_TAGS = [
    {"name": "🟡 Gold (XAUUSD)", "moderated": False},
    {"name": "🔵 EUR/USD", "moderated": False},
    {"name": "🟢 USD/CAD", "moderated": False},
    {"name": "🔴 USD/CHF", "moderated": False},
    {"name": "🟣 AUD/USD", "moderated": False},
    {"name": "📚 ICT & SMC", "moderated": False},
    {"name": "💡 Trade Idea", "moderated": False},
    {"name": "❓ Question", "moderated": False},
    {"name": "🏆 Win / Review", "moderated": False},
]


def update_channel_metadata():
    logger.info("Updating Discord channel topics...")
    with httpx.Client(timeout=10.0) as client:
        for cid, data in CHANNEL_METADATA.items():
            res = client.patch(
                f"https://discord.com/api/v10/channels/{cid}",
                headers=HEADERS,
                json={"topic": data["topic"]}
            )
            if res.status_code == 200:
                logger.info(f"✓ Updated topic for #{data['name']}")
            else:
                logger.warning(f"Could not update #{data['name']}: HTTP {res.status_code} (Requires 'Manage Channels' permission)")

        # Update Forum Channel
        logger.info("Updating #💬traders-lounge forum settings...")
        forum_data = {
            "topic": "Community forum for chart analysis, trade setups, questions, and discussion.",
            "available_tags": FORUM_TAGS,
        }
        res_forum = client.patch(
            f"https://discord.com/api/v10/channels/{FORUM_CHANNEL_ID}",
            headers=HEADERS,
            json=forum_data
        )
        if res_forum.status_code == 200:
            logger.info("✓ Updated #💬traders-lounge forum guidelines and tags.")
        else:
            logger.warning(f"Could not update forum: HTTP {res_forum.status_code} (Requires 'Manage Channels' permission)")


if __name__ == "__main__":
    update_channel_metadata()
