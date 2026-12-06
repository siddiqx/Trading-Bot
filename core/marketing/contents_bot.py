"""
Contents Marketing Bot Engine (@contents7_bot)
==============================================
Dedicated social media content generator & Telegram command cockpit.
Keeps personal trading bot (Columbina Raiden) 100% clean of marketing noise.

Supported Commands:
  • /signal  (⚡ Latest Signal)       -> Unified cross-platform signal & chart for Twitter & Reddit
  • /chart   (📊 Chart)               -> Live high-res candlestick chart with clean ICT/SMC levels
  • /twitter (🐦 Twitter Thread)      -> 3-tweet thread ready for 1-tap mobile copying
  • /reddit  (📝 Reddit Post)         -> Structured case study post for r/Forex & r/PropFirm
  • /outlook (🌐 4H Trend Outlook)    -> 4H higher-timeframe market structure & trend analysis
  • /tradingview (📈 TradingView)     -> Professional publication pack with clean narrative
  • /help    (ℹ️ Help & Menu)         -> Command options and posting tips
"""

import os
import sys
import json
import logging
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Tuple, List

import random
import numpy as np
import pandas as pd

logger = logging.getLogger("ContentsBot")
logger.setLevel(logging.INFO)

TELEGRAM_MARKETING_BOT_TOKEN = (os.environ.get("TELEGRAM_MARKETING_BOT_TOKEN") or "").strip()
if not TELEGRAM_MARKETING_BOT_TOKEN and os.path.exists(".env") and not (os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules):
    try:
        with open(".env") as _f:
            for _line in _f:
                if _line.startswith("TELEGRAM_MARKETING_BOT_TOKEN="):
                    TELEGRAM_MARKETING_BOT_TOKEN = _line.split("=", 1)[1].strip()
                    break
    except Exception:
        pass
TELEGRAM_CHAT_ID = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
DEFAULT_CHANNEL_URL = "https://t.me/ccrs_forex_signals"

# Institutional universe with Gold (XAUUSD) as primary focus alongside major Forex pairs
ACTIVE_PAIRS = ["XAUUSD", "EURUSD", "USDCAD", "USDCHF", "AUDUSD"]

_RECENT_PAIRS_HISTORY: List[str] = []


def _load_recent_pairs_history() -> List[str]:
    """Loads recent marketing pair selection history from persistent state file."""
    global _RECENT_PAIRS_HISTORY
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return list(_RECENT_PAIRS_HISTORY)
    state_file = "market_scanner_state.json"
    if os.path.exists(state_file):
        try:
            with open(state_file, "r") as f:
                data = json.load(f)
                hist = data.get("recent_marketing_pairs", [])
                if isinstance(hist, list) and hist:
                    _RECENT_PAIRS_HISTORY = [p for p in hist if p in ACTIVE_PAIRS]
        except Exception as e:
            logger.debug(f"Could not load recent marketing pairs: {e}")
    return list(_RECENT_PAIRS_HISTORY)


def _record_pair_selection(pair: str) -> None:
    """Records pair selection in-memory and persists to state file."""
    global _RECENT_PAIRS_HISTORY
    if pair not in ACTIVE_PAIRS:
        return
    _RECENT_PAIRS_HISTORY.append(pair)
    if len(_RECENT_PAIRS_HISTORY) > 10:
        _RECENT_PAIRS_HISTORY = _RECENT_PAIRS_HISTORY[-10:]
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return

    state_file = "market_scanner_state.json"
    try:
        data = {}
        if os.path.exists(state_file):
            try:
                with open(state_file, "r") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        data["recent_marketing_pairs"] = list(_RECENT_PAIRS_HISTORY)
        with open(state_file, "w") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        logger.debug(f"Could not persist recent marketing pairs: {e}")


def normalize_asset_symbol(raw: str) -> str:
    """Normalizes asset symbols and aliases (e.g. 'gold', 'xau' -> 'XAUUSD')."""
    s = (raw or "").upper().replace("/", "").replace("=", "").strip()
    if s in ("GOLD", "XAU", "GC", "GCF", "XAUUSD"):
        return "XAUUSD"
    if s in ("EUR", "EURUSD"):
        return "EURUSD"
    if s in ("CAD", "USDCAD"):
        return "USDCAD"
    if s in ("CHF", "USDCHF"):
        return "USDCHF"
    if s in ("AUD", "AUDUSD"):
        return "AUDUSD"
    return s if s in ACTIVE_PAIRS else "XAUUSD"


def select_dynamic_market_pair(preferred_pair: Optional[str] = None) -> str:
    """
    Intelligently selects an asset based on live market conditions, recent volatility,
    and persistent anti-repetition tracking across the active portfolio:
    (XAUUSD, EURUSD, USDCAD, USDCHF, AUDUSD).
    
    Invariants:
      1. If preferred_pair is explicitly passed by user, honors that choice and records it.
      2. If an active trade is newly open in the ledger and was NOT the immediately preceding featured pair,
         prioritizes that live trade pair.
      3. Anti-Repetition Hard Rule: The candidate pool strictly DISQUALIFIES the immediately preceding
         featured pair (last_featured) so consecutive selections NEVER pick the same asset.
      4. Smooth Universe Cycling: Remaining eligible pairs are scored by Least Recently Used (LRU)
         recency distance plus live 14-period ATR volatility and Donchian liquidity proximity.
    """
    if preferred_pair:
        norm = normalize_asset_symbol(preferred_pair)
        if norm in ACTIVE_PAIRS:
            _record_pair_selection(norm)
            return norm

    history = _load_recent_pairs_history()
    last_featured = history[-1] if history else None

    # Check for active live trade
    try:
        active_trade = get_latest_active_trade()
        if active_trade:
            raw_p = active_trade.get("pair") or active_trade.get("symbol")
            trade_pair = normalize_asset_symbol(raw_p) if raw_p else None
            if trade_pair in ACTIVE_PAIRS and trade_pair != last_featured:
                _record_pair_selection(trade_pair)
                return trade_pair
    except Exception as e:
        logger.debug(f"Error checking active trade for pair selection: {e}")

    # Strict anti-repetition: exclude immediately preceding pair
    eligible_pairs = [p for p in ACTIVE_PAIRS if p != last_featured]
    if not eligible_pairs:
        eligible_pairs = list(ACTIVE_PAIRS)

    scores: Dict[str, float] = {}
    for pair in eligible_pairs:
        try:
            df = fetch_candles_for_pair(pair, interval="1h", range_days="4d")
            if df is not None and len(df) >= 15:
                highs = df["high"].values
                lows = df["low"].values
                closes = df["close"].values
                tr = np.maximum(highs[1:] - lows[1:], np.maximum(np.abs(highs[1:] - closes[:-1]), np.abs(lows[1:] - closes[:-1])))
                atr = float(np.mean(tr[-14:]))
                recent_range = float(np.max(highs[-3:]) - np.min(lows[-3:]))
                vol_ratio = (recent_range / atr) if atr > 0 else 1.0

                recent_max = float(np.max(highs[-20:]))
                recent_min = float(np.min(lows[-20:]))
                cur_px = float(closes[-1])
                pos = (cur_px - recent_min) / (recent_max - recent_min) if (recent_max - recent_min) > 0 else 0.5
                sweep_proximity = 1.0 - 2.0 * abs(pos - 0.5)

                market_score = vol_ratio * 1.5 + sweep_proximity * 1.0
            else:
                market_score = 1.0
        except Exception:
            market_score = 1.0

        # LRU recency score: pairs not in history or appearing further back get higher bonus
        if pair not in history:
            lru_bonus = 20.0
        else:
            idx_from_end = len(history) - 1 - max(i for i, p in enumerate(history) if p == pair)
            lru_bonus = float(idx_from_end) * 3.0

        scores[pair] = market_score + lru_bonus

    sorted_pairs = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    best_pair = sorted_pairs[0][0]
    _record_pair_selection(best_pair)
    return best_pair


def get_persistent_menu_keyboard() -> dict:
    """
    Keeps the typing area 100% clean by removing any bottom reply keyboards.
    Commands are accessed purely via the Telegram 3-dot / Menu (/) button.
    """
    return {"remove_keyboard": True}


def get_inline_action_keyboard(pair: str = "EURUSD") -> dict:
    """
    Returns minimal inline buttons for refreshing the live chart or 4H macro outlook.
    """
    p = pair.upper()
    return {
        "inline_keyboard": [
            [
                {"text": "📊 Refresh Chart", "callback_data": f"btn_ch_{p}"},
                {"text": "🌐 4H Outlook", "callback_data": f"btn_ot_{p}"}
            ]
        ]
    }


def get_methodology_keyboard(pair: str = "EURUSD", current_style: str = "smc") -> dict:
    """
    Returns inline buttons for 1-tap switching between the 3 distinct methodologies:
      • Pure Price Action (PA)
      • Smart Money Concepts (SMC)
      • Inner Circle Trader (ICT)
    Plus 1-tap video generation for the selected style.
    """
    p = pair.upper()
    st = current_style.lower().strip()
    if st in ("pa", "priceaction", "price_action"):
        st_clean = "pa"
        vid_btn = {"text": "🎬 Generate Price Action Video", "callback_data": f"btn_sh_pa_{p}"}
        switch_row = [
            {"text": "🏦 View SMC Analysis", "callback_data": f"btn_smc_{p}"},
            {"text": "🎯 View ICT Model", "callback_data": f"btn_ict_{p}"}
        ]
    elif st in ("ict", "innercircle", "inner_circle"):
        st_clean = "ict"
        vid_btn = {"text": "🎬 Generate ICT Video", "callback_data": f"btn_sh_ict_{p}"}
        switch_row = [
            {"text": "📈 View Price Action", "callback_data": f"btn_pa_{p}"},
            {"text": "🏦 View SMC Analysis", "callback_data": f"btn_smc_{p}"}
        ]
    else:  # smc
        st_clean = "smc"
        vid_btn = {"text": "🎬 Generate SMC Video", "callback_data": f"btn_sh_smc_{p}"}
        switch_row = [
            {"text": "📈 View Price Action", "callback_data": f"btn_pa_{p}"},
            {"text": "🎯 View ICT Model", "callback_data": f"btn_ict_{p}"}
        ]

    return {
        "inline_keyboard": [
            [vid_btn],
            switch_row,
            [
                {"text": "📊 Refresh Chart", "callback_data": f"btn_ch_{st_clean}_{p}"},
                {"text": "🌐 4H Trend Outlook", "callback_data": f"btn_ot_{p}"}
            ]
        ]
    }


def send_contents_message(
    chat_id: str,
    text: str,
    reply_markup: Optional[dict] = None,
    bot_token: Optional[str] = None
) -> bool:
    """Send HTML message via Contents Bot API."""
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token or not chat_id:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        logger.info(f"[TEST SUPPRESSED] send_contents_message to {chat_id}: {text[:80]}...")
        return True

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": str(chat_id).strip(),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    from core.telegram_client import telegram_post_with_retry
    data = json.dumps(payload).encode("utf-8")
    return telegram_post_with_retry(url, data=data, headers={"Content-Type": "application/json"}, timeout=10.0)


def send_contents_photo(
    chat_id: str,
    photo_bytes: bytes,
    caption: str = "",
    reply_markup: Optional[dict] = None,
    bot_token: Optional[str] = None
) -> bool:
    """Send photo with HTML caption via Contents Bot API."""
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token or not chat_id or not photo_bytes:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        logger.info(f"[TEST SUPPRESSED] send_contents_photo to {chat_id}")
        return True

    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    boundary = "----WebKitFormBoundaryContentsBot7MA"
    body = bytearray()

    def add_field(name: str, value: str):
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(f"{value}\r\n".encode())

    add_field("chat_id", str(chat_id).strip())
    add_field("caption", caption[:1024])
    add_field("parse_mode", "HTML")
    if reply_markup:
        add_field("reply_markup", json.dumps(reply_markup))

    body.extend(f"--{boundary}\r\n".encode())
    body.extend(f'Content-Disposition: form-data; name="photo"; filename="chart.png"\r\n'.encode())
    body.extend(b"Content-Type: image/png\r\n\r\n")
    body.extend(photo_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    from core.telegram_client import telegram_post_with_retry
    ok = telegram_post_with_retry(
        url,
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=15.0,
    )
    if not ok:
        return send_contents_message(chat_id, caption, reply_markup=reply_markup, bot_token=token)
    return True


def send_contents_video(
    chat_id: str,
    video_bytes: bytes,
    caption: str = "",
    reply_markup: Optional[dict] = None,
    bot_token: Optional[str] = None
) -> bool:
    """Send MP4 video with HTML caption via Telegram sendVideo API."""
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token or not chat_id or not video_bytes:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        logger.info(f"[TEST SUPPRESSED] send_contents_video to {chat_id}")
        return True

    url = f"https://api.telegram.org/bot{token}/sendVideo"
    boundary = "----WebKitFormBoundaryContentsBotVideo7MA"
    body = bytearray()

    def add_field(name: str, value: str):
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(f"{value}\r\n".encode())

    add_field("chat_id", str(chat_id).strip())
    add_field("caption", caption[:1024])
    add_field("parse_mode", "HTML")
    add_field("supports_streaming", "true")
    add_field("width", "1080")
    add_field("height", "1920")
    if reply_markup:
        add_field("reply_markup", json.dumps(reply_markup))

    body.extend(f"--{boundary}\r\n".encode())
    body.extend(f'Content-Disposition: form-data; name="video"; filename="short.mp4"\r\n'.encode())
    body.extend(b"Content-Type: video/mp4\r\n\r\n")
    body.extend(video_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    from core.telegram_client import telegram_post_with_retry
    return telegram_post_with_retry(
        url,
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=35.0,
    )


def setup_contents_bot_commands(bot_token: Optional[str] = None) -> bool:
    """
    Registers the command list with Telegram API so that tapping the Menu (/)
    or 3-dot options immediately shows the commands cleanly.
    """
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token or os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return True

    url = f"https://api.telegram.org/bot{token}/setMyCommands"
    commands = [
        {"command": "pa", "description": "📈 Pure Price Action Analysis + Chart"},
        {"command": "smc", "description": "🏦 Smart Money Concepts Analysis + Chart"},
        {"command": "ict", "description": "🎯 Inner Circle Trader Analysis + Chart"},
        {"command": "chart", "description": "📊 Live High-Res Candlestick Chart"},
        {"command": "outlook", "description": "🌐 4H Macro Trend & Liquidity Map"},
        {"command": "comment", "description": "💬 Step-by-step live YouTube comment builder"},
        {"command": "help", "description": "ℹ️ Command Cockpit & Status"}
    ]
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps({"commands": commands}).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            ok = resp.status == 200
        # Enforce clean QuantFlow FX bot profile descriptions on every boot
        for ep, body in (
            ("setMyDescription", {"description": "QuantFlow FX Contents Cockpit — Automated ICT, SMC & Price Action chart analysis."}),
            ("setMyShortDescription", {"short_description": "QuantFlow FX Institutional Market Analysis & Chart Studio"}),
        ):
            try:
                d_req = urllib.request.Request(
                    f"https://api.telegram.org/bot{token}/{ep}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(d_req, timeout=6).close()
            except Exception:
                pass
        return ok
    except Exception as e:
        logger.warning(f"Could not register commands with Telegram: {e}")
        return False


def edit_contents_message(
    chat_id: str,
    message_id: Optional[int],
    text: str,
    reply_markup: Optional[dict] = None,
    bot_token: Optional[str] = None,
) -> bool:
    """Edits an existing Telegram message in place (with send fallback)."""
    if not message_id:
        return send_contents_message(chat_id, text, reply_markup=reply_markup, bot_token=bot_token)
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return True
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/editMessageText",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except Exception:
        return send_contents_message(chat_id, text, reply_markup=reply_markup, bot_token=bot_token)


def _comment_pair_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "🇪🇺 EUR/USD", "callback_data": "cmt_pair_EURUSD"},
                {"text": "🇨🇦 USD/CAD", "callback_data": "cmt_pair_USDCAD"},
            ],
            [
                {"text": "🇨🇭 USD/CHF", "callback_data": "cmt_pair_USDCHF"},
                {"text": "🇦🇺 AUD/USD", "callback_data": "cmt_pair_AUDUSD"},
            ],
            [
                {"text": "🥇 XAU/USD (Gold)", "callback_data": "cmt_pair_XAUUSD"},
                {"text": "🇬🇧 GBP/USD", "callback_data": "cmt_pair_GBPUSD"},
            ],
        ]
    }


def _comment_timeframe_keyboard(pair: str) -> dict:
    p = pair.upper()
    return {
        "inline_keyboard": [
            [
                {"text": "5M Scalp", "callback_data": f"cmt_tf_{p}_5M"},
                {"text": "15M Intraday", "callback_data": f"cmt_tf_{p}_15M"},
            ],
            [
                {"text": "1H Structure", "callback_data": f"cmt_tf_{p}_1H"},
                {"text": "4H Swing", "callback_data": f"cmt_tf_{p}_4H"},
            ],
            [{"text": "⬅️ Change Pair", "callback_data": "cmt_start"}],
        ]
    }


def _comment_timeline_keyboard(pair: str, tf: str) -> dict:
    p, t = pair.upper(), tf.upper()
    return {
        "inline_keyboard": [
            [
                {"text": "⚡ Today · Live", "callback_data": f"cmt_go_{p}_{t}_today-live"},
                {"text": "🌅 Today · London", "callback_data": f"cmt_go_{p}_{t}_today-london"},
            ],
            [
                {"text": "🗽 Today · NY", "callback_data": f"cmt_go_{p}_{t}_today-ny"},
                {"text": "📅 Yesterday · London", "callback_data": f"cmt_go_{p}_{t}_yest-london"},
            ],
            [
                {"text": "📅 Yesterday · NY", "callback_data": f"cmt_go_{p}_{t}_yest-ny"},
                {"text": "📊 This Week (5D)", "callback_data": f"cmt_go_{p}_{t}_week-all"},
            ],
            [{"text": "⬅️ Change Timeframe", "callback_data": f"cmt_pair_{p}"}],
        ]
    }


_COMMENT_CANDLE_CACHE: Dict[str, Tuple[float, pd.DataFrame]] = {}


def _get_cached_candles(pair: str, interval: str, range_days: str) -> Optional[pd.DataFrame]:
    """60s in-memory cache so real market data stays fresh and instant across button taps."""
    import time
    key = f"{pair}:{interval}:{range_days}"
    now_ts = time.time()
    cached = _COMMENT_CANDLE_CACHE.get(key)
    if cached and (now_ts - cached[0]) < 60.0:
        return cached[1]
    df = fetch_candles_for_pair(pair, interval=interval, range_days=range_days)
    if df is not None and not df.empty:
        _COMMENT_CANDLE_CACHE[key] = (now_ts, df)
    return df


def _slice_df_for_session_window(df: pd.DataFrame, timeline: str) -> Tuple[pd.DataFrame, str]:
    """Slices candle DataFrame to the requested date + session window (UTC)."""
    from datetime import datetime, timedelta, timezone

    tl = timeline.lower().strip()
    now_utc = datetime.now(timezone.utc)
    if "time_dt" in df.columns:
        ts_col = pd.to_datetime(df["time_dt"], utc=True)
    elif isinstance(df.index, pd.DatetimeIndex):
        idx_utc = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
        ts_col = pd.Series(idx_utc, index=df.index)
    else:
        return df.tail(30).copy(), "recent price action"

    if tl == "week-all":
        return df.tail(120).copy(), "this week's price action"

    if tl.startswith("yest-"):
        days_back = 3 if now_utc.weekday() == 0 else (2 if now_utc.weekday() == 6 else 1)
        target_date = (now_utc - timedelta(days=days_back)).date()
        day_word = "yesterday's"
    else:
        target_date = now_utc.date()
        day_word = "today's"
    date_str = target_date.strftime("%b %d")

    if tl.endswith("-london"):
        sess_name, h_start, h_end = "London session", 7, 13
    elif tl.endswith("-ny"):
        sess_name, h_start, h_end = "NY session", 13, 21
    else:
        return df.tail(30).copy(), f"today's live session ({date_str})"

    mask = (ts_col.dt.date == target_date) & (ts_col.dt.hour >= h_start) & (ts_col.dt.hour < h_end)
    sliced = df.loc[mask].copy()
    if len(sliced) >= 6:
        return sliced, f"{day_word} {sess_name} ({date_str})"

    day_mask = (ts_col.dt.date == target_date)
    day_sliced = df.loc[day_mask].copy()
    if len(day_sliced) >= 6:
        return day_sliced.tail(30), f"{day_word} {sess_name} ({date_str})"

    return df.tail(30).copy(), f"{day_word} {sess_name} ({date_str})"


def build_live_youtube_comments(
    pair: str,
    timeframe: str,
    timeline: str,
    candle_df: Optional[pd.DataFrame] = None,
    variant: int = 0,
) -> Dict[str, Any]:
    """
    Generates natural, engagement-first YouTube comments grounded in real market
    session behavior (trend, range expansion/chop, wick sweeps) — zero signal prices.
    """
    norm_pair = normalize_asset_symbol(pair)
    display_pair = "Gold" if norm_pair == "XAUUSD" else (
        f"{norm_pair[:3]}/{norm_pair[3:]}" if len(norm_pair) == 6 else norm_pair
    )
    tf = timeframe.upper()
    tf_map = {
        "5M": ("5m", "3d"),
        "15M": ("15m", "5d"),
        "1H": ("1h", "10d"),
        "4H": ("1h", "20d"),
    }
    interval, rng = tf_map.get(tf, ("15m", "5d"))

    df = candle_df if (candle_df is not None and not candle_df.empty) else _get_cached_candles(
        norm_pair, interval, rng
    )
    if df is None or len(df) < 8:
        return {
            "ok": False,
            "pair": display_pair,
            "tf": tf,
            "timeline": timeline.replace("-", " "),
            "comments": [
                f"Clean {tf} breakdown on {display_pair}. Waiting out the early chop before trusting a directional move makes all the difference.",
                f"Solid {tf} read on {display_pair} — do you usually wait for a full {tf} close for confirmation or scale in on the retest?",
            ],
        }

    recent, tl_phrase = _slice_df_for_session_window(df, timeline)
    recent = recent.tail(30).copy()
    opens = recent["open"].astype(float)
    closes = recent["close"].astype(float)
    highs = recent["high"].astype(float)
    lows = recent["low"].astype(float)

    pip_unit = 0.10 if norm_pair == "XAUUSD" else (0.01 if "JPY" in norm_pair else 0.0001)
    sess_open = float(opens.iloc[0])
    sess_close = float(closes.iloc[-1])
    sess_high = float(highs.max())
    sess_low = float(lows.min())
    range_pips = round((sess_high - sess_low) / pip_unit, 1)
    net_pips = (sess_close - sess_open) / pip_unit
    ema20 = float(closes.ewm(span=min(20, len(closes)), adjust=False).mean().iloc[-1])

    # Classify real observed market behavior without exposing signal coordinates
    if abs(net_pips) <= max(6.0, range_pips * 0.18):
        behavior = f"chopped inside a {range_pips:.0f}-pip range"
        trap_note = "forcing entries mid-range before a real liquidity sweep"
    elif net_pips > 0 and sess_close >= ema20:
        behavior = f"pushed higher across a {range_pips:.0f}-pip range"
        trap_note = "chasing extended green candles without waiting for a pullback"
    elif net_pips < 0 and sess_close <= ema20:
        behavior = f"sold off cleanly across a {range_pips:.0f}-pip range"
        trap_note = "trying to catch the falling knife before structure actually shifts"
    else:
        behavior = f"swept liquidity across a {range_pips:.0f}-pip swing"
        trap_note = "getting shaken out on the initial fake-out wick"

    insight_pool = [
        f"Spot-on {tf} read on {display_pair} — it really {behavior} during {tl_phrase}, and {trap_note} is what catches most traders offside.",
        f"Clean breakdown on {display_pair}. Seeing how it {behavior} in {tl_phrase} shows why waiting for clean {tf} confirmation pays off.",
        f"Appreciate this {display_pair} {tf} review for {tl_phrase}. After a session that {behavior}, staying patient instead of {trap_note} is huge.",
        f"Great perspective on {display_pair} ({tf}). {tl_phrase.capitalize()} {behavior}, so discipline around execution timing really stood out here.",
    ]
    question_pool = [
        f"With {display_pair} moving across a {range_pips:.0f}-pip range in {tl_phrase}, do you adjust your stop buffer or keep fixed risk?",
        f"On {tf} sessions like {tl_phrase} where {display_pair} {behavior}, do you wait for a full candle close before entering?",
        f"Solid {tf} walkthrough — when {display_pair} behaves like it did in {tl_phrase}, what's your main cue to sit on hands?",
        f"Nice {display_pair} breakdown for {tl_phrase}. Do you execute directly off the {tf} structure or drop to a lower timeframe for timing?",
    ]

    idx = int(variant) % len(insight_pool)
    return {
        "ok": True,
        "pair": display_pair,
        "tf": tf,
        "timeline": tl_phrase,
        "behavior": behavior,
        "comments": [insight_pool[idx], question_pool[idx]],
    }


def answer_callback(callback_query_id: str, text: str = "", bot_token: Optional[str] = None) -> bool:
    """Acknowledge Telegram callback query to dismiss loading spinner."""
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token or not callback_query_id:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return True
    try:
        url = f"https://api.telegram.org/bot{token}/answerCallbackQuery"
        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


_ACTIVE_TRADE_CACHE = None
_ACTIVE_TRADE_CACHE_TS = 0.0
_CHART_CACHE: Dict[str, Tuple[float, bytes]] = {}


def get_latest_active_trade() -> Optional[dict]:
    """
    Retrieves the currently open active trade from the ledger.
    Returns None if there are NO active trades open in the trading system.
    Never invents or fabricates fake mock trades.
    """
    global _ACTIVE_TRADE_CACHE, _ACTIVE_TRADE_CACHE_TS
    import time
    now = time.time()
    if _ACTIVE_TRADE_CACHE is not None and (now - _ACTIVE_TRADE_CACHE_TS < 15.0):
        return _ACTIVE_TRADE_CACHE

    try:
        from market_scanner import load_trade_records
        records = load_trade_records()
        active = records.get("active_trades", {})
        if active:
            latest_key = list(active.keys())[-1]
            trade = dict(active[latest_key])
            _ACTIVE_TRADE_CACHE = trade
            _ACTIVE_TRADE_CACHE_TS = now
            return trade
    except Exception as e:
        logger.warning(f"Failed to fetch active trade from ledger: {e}")

    _ACTIVE_TRADE_CACHE = None
    _ACTIVE_TRADE_CACHE_TS = now
    return None


def get_recent_completed_trade() -> Optional[Tuple[dict, float, float]]:
    """Retrieves the most recent verified completed trade from the ledger."""
    try:
        from market_scanner import load_trade_records
        records = load_trade_records()
        completed = records.get("completed_trades", [])
        if completed:
            latest = dict(completed[-1])
            pips = float(latest.get("realized_pips") or latest.get("pips", 0.0))
            r_val = float(latest.get("realized_r") or latest.get("r_multiple", 0.0))
            return latest, pips, r_val
    except Exception as e:
        logger.warning(f"Failed to query completed trades: {e}")
    return None


def fetch_candles_for_pair(pair: str, interval: str = "15m", range_days: str = "3d") -> Optional[pd.DataFrame]:
    """Fetches real market candle data for chart generation across Gold and Forex pairs."""
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return None
    norm_pair = normalize_asset_symbol(pair)
    try:
        # Dedicated Gold (XAUUSD) continuous futures/spot query
        if norm_pair == "XAUUSD":
            for ticker in ("GC=F", "XAUUSD=X"):
                try:
                    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range={range_days}&interval={interval}"
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                        result = data.get("chart", {}).get("result")
                        if result:
                            chart = result[0]
                            ts = chart.get("timestamp", [])
                            q = chart.get("indicators", {}).get("quote", [{}])[0]
                            if ts and q and "open" in q and q.get("open"):
                                df = pd.DataFrame({
                                    "time": ts,
                                    "open": q.get("open"),
                                    "high": q.get("high"),
                                    "low": q.get("low"),
                                    "close": q.get("close"),
                                    "volume": q.get("volume", [0] * len(ts)),
                                }).dropna().reset_index(drop=True)
                                if not df.empty:
                                    df["time_dt"] = pd.to_datetime(df["time"], unit="s", utc=True)
                                    df["close_time"] = df["time_dt"] + pd.Timedelta(minutes=15 if interval == "15m" else 60)
                                    return df.sort_values("time_dt").reset_index(drop=True)
                except Exception:
                    continue

        from market_scanner import fetch_candles, SYMBOLS
        ticker = SYMBOLS.get(norm_pair, {}).get("ticker", f"{norm_pair}=X")
        return fetch_candles(ticker, interval, range_days=range_days)
    except Exception as e:
        logger.warning(f"Error fetching candles for {norm_pair}: {e}")
        return None


def generate_chart_bytes(
    trade: dict,
    trade_status: str = "OPEN",
    df: Optional[pd.DataFrame] = None,
    style: str = "smc"
) -> Optional[bytes]:
    """
    Generates high-resolution candlestick chart with methodology markup.
    Cached for 60s per pair and style to prevent redundant heavy re-renders.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRtest"

    import time
    pair = trade.get("pair") or trade.get("symbol") or "EURUSD"
    tf = str(trade.get("timeframe", "15M")).upper()
    cache_key = f"{pair}_{tf}_{trade_status}_{style}"
    now = time.time()

    if df is None and cache_key in _CHART_CACHE:
        ts, cached_b = _CHART_CACHE[cache_key]
        if now - ts < 60.0:
            return cached_b

    try:
        from core.chart_generator import generate_trade_chart
        if df is None:
            df = fetch_candles_for_pair(pair, interval=tf.lower(), range_days="3d" if tf == "15M" else "10d")
        if df is not None and not df.empty:
            chart_bytes = generate_trade_chart(df, trade, trade_status=trade_status, style=style)
            if chart_bytes:
                _CHART_CACHE[cache_key] = (now, chart_bytes)
            return chart_bytes
    except Exception as e:
        logger.warning(f"Error generating chart bytes: {e}")
    return None


def generate_pa_analysis(pair: str, trade: Optional[dict] = None, df: Optional[pd.DataFrame] = None) -> Tuple[str, dict]:
    """
    Generates pure Price Action analysis without any SMC or ICT jargon:
    Key Horizontal Support/Resistance levels, Breakout & Retest mechanics, and 1:1.50R target.
    """
    norm_pair = normalize_asset_symbol(pair)
    display_pair = f"{norm_pair[:3]}/{norm_pair[3:]}" if len(norm_pair) == 6 else norm_pair
    tf = "15M"

    digits = 3 if "JPY" in norm_pair else (2 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 5)
    pip_mult = 100 if "JPY" in norm_pair else (10 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 10000)
    min_risk = 1.20 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 0.0015

    if df is None:
        df = fetch_candles_for_pair(norm_pair, interval="15m", range_days="4d")

    if trade:
        direction = trade.get("direction", "LONG").upper()
        entry = float(trade.get("entry", 0.0))
        sl = float(trade.get("stop_loss", 0.0))
        tp = float(trade.get("take_profit", 0.0))
        rr = float(trade.get("rr", 1.50))
    elif df is not None and len(df) >= 20:
        highs = df["high"].values
        lows = df["low"].values
        closes = df["close"].values
        opens = df["open"].values
        cur_px = float(closes[-1])
        is_long = cur_px >= float(opens[-15])
        direction = "LONG" if is_long else "SHORT"

        sup_level = float(np.min(lows[-25:]))
        res_level = float(np.max(highs[-25:]))
        entry = cur_px
        risk_dist = max(entry - sup_level if is_long else res_level - entry, min_risk)
        sl = entry - risk_dist if is_long else entry + risk_dist
        tp = entry + risk_dist * 1.5 if is_long else entry - risk_dist * 1.5
        rr = 1.50
    else:
        direction = "LONG"
        entry = 1.08500
        sl = 1.08280
        tp = 1.08830
        rr = 1.50

    is_long = (direction == "LONG")
    action_type = "BUY / LONG" if is_long else "SELL / SHORT"
    dir_emoji = "🟢" if is_long else "🔴"

    if df is not None and len(df) >= 20:
        sup_level = float(np.min(df["low"].values[-25:]))
        res_level = float(np.max(df["high"].values[-25:]))
    else:
        sup_level = min(entry, sl) - min_risk * 0.2
        res_level = max(entry, tp) + min_risk * 0.2

    sl_pips = abs(entry - sl) * pip_mult if entry and sl else 22.0
    tp_pips = abs(tp - entry) * pip_mult if entry and tp else sl_pips * rr

    sig = {
        "pair": norm_pair,
        "direction": direction,
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "sl_pips": sl_pips,
        "tp_pips": tp_pips,
        "rr": rr,
        "timeframe": tf
    }

    text = (
        f"📈 <b>PURE PRICE ACTION ANALYSIS · {display_pair}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<b>Methodology:</b> Classical Horizontal Support & Resistance\n"
        f"<b>Setup Structure:</b> Breakout & Retest Confirmation\n"
        f"<b>Direction:</b> {dir_emoji} {action_type}\n"
        f"<b>Execution Timeframe:</b> {tf} Precision\n\n"
        f"<b>Key Price Levels:</b>\n"
        f"• <b>Key Resistance:</b> <code>{res_level:.{digits}f}</code>\n"
        f"• <b>Key Support:</b> <code>{sup_level:.{digits}f}</code>\n"
        f"• <b>Execution Entry:</b> <code>{entry:.{digits}f}</code> (Retest Confirmation)\n"
        f"• <b>Stop Loss:</b> <code>{sl:.{digits}f}</code> ({sl_pips:.1f} pips — S/R Invalidation)\n"
        f"• <b>Take Profit Target:</b> <code>{tp:.{digits}f}</code> (+{tp_pips:.1f} pips | 1:{rr:.2f}R)\n\n"
        f"<b>Price Action Breakdown:</b>\n"
        f"1️⃣ <b>Horizontal Level Identification:</b> Price established well-defined horizontal support and resistance boundaries over recent sessions.\n"
        f"2️⃣ <b>Breakout Confirmation:</b> Decisive candlestick closed through the boundary with clear range expansion.\n"
        f"3️⃣ <b>Pullback & Retest Entry:</b> Patiently waited for a pullback retest into the broken level, confirming the support/resistance polarity flip.\n"
        f"4️⃣ <b>Disciplined Risk:</b> Mathematical 1:{rr:.2f}R risk-to-reward ratio targeting the next key horizontal level.\n\n"
        f"💡 <i>Zero indicators, zero lagging oscillators — strictly pure candle geometry and horizontal key levels.</i>\n\n"
        f"<code>${norm_pair} #PriceAction #Forex #SupportResistance #TradingView</code>\n"
        f"👉 <i>Live Alerts & Setups: {DEFAULT_CHANNEL_URL}</i>"
    )
    return text, sig


def generate_smc_analysis(pair: str, trade: Optional[dict] = None, df: Optional[pd.DataFrame] = None) -> Tuple[str, dict]:
    """
    Generates Smart Money Concepts (SMC) analysis:
    Equal Highs/Lows Liquidity Pools, Liquidity Sweep (Stop Hunt),
    Break of Structure (BOS), and Order Block (+OB/-OB) mitigation entry.
    """
    norm_pair = normalize_asset_symbol(pair)
    display_pair = f"{norm_pair[:3]}/{norm_pair[3:]}" if len(norm_pair) == 6 else norm_pair
    tf = "15M"

    digits = 3 if "JPY" in norm_pair else (2 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 5)
    pip_mult = 100 if "JPY" in norm_pair else (10 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 10000)
    min_risk = 1.20 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 0.0015

    if df is None:
        df = fetch_candles_for_pair(norm_pair, interval="15m", range_days="4d")

    if trade:
        direction = trade.get("direction", "LONG").upper()
        entry = float(trade.get("entry", 0.0))
        sl = float(trade.get("stop_loss", 0.0))
        tp = float(trade.get("take_profit", 0.0))
        rr = float(trade.get("rr", 1.50))
    elif df is not None and len(df) >= 20:
        highs = df["high"].values
        lows = df["low"].values
        closes = df["close"].values
        opens = df["open"].values
        cur_px = float(closes[-1])
        is_long = cur_px >= float(opens[-15])
        direction = "LONG" if is_long else "SHORT"

        sweep_idx = np.argmin(lows[-25:-5]) + (len(df) - 25) if is_long else np.argmax(highs[-25:-5]) + (len(df) - 25)
        sweep_level = float(lows[sweep_idx]) if is_long else float(highs[sweep_idx])
        entry = cur_px
        risk_dist = max(abs(entry - sweep_level), min_risk)
        sl = sweep_level - risk_dist * 0.15 if is_long else sweep_level + risk_dist * 0.15
        tp = entry + risk_dist * 1.5 if is_long else entry - risk_dist * 1.5
        rr = 1.50
    else:
        direction = "LONG"
        entry = 1.08500
        sl = 1.08280
        tp = 1.08830
        rr = 1.50

    is_long = (direction == "LONG")
    action_type = "BUY / LONG" if is_long else "SELL / SHORT"
    dir_emoji = "🟢" if is_long else "🔴"

    sweep_target = "Sell-Side Liquidity (SSL)" if is_long else "Buy-Side Liquidity (BSL)"
    opp_target = "Buy-Side Liquidity (BSL)" if is_long else "Sell-Side Liquidity (SSL)"
    ob_name = "+Order Block (+OB Demand)" if is_long else "-Order Block (-OB Supply)"

    if df is not None and len(df) >= 20:
        sweep_idx = np.argmin(df["low"].values[-25:-5]) + (len(df) - 25) if is_long else np.argmax(df["high"].values[-25:-5]) + (len(df) - 25)
        sweep_level = float(df["low"].values[sweep_idx]) if is_long else float(df["high"].values[sweep_idx])
        ob_lvl = float(df["open"].values[sweep_idx])
    else:
        sweep_level = sl
        ob_lvl = entry

    sl_pips = abs(entry - sl) * pip_mult if entry and sl else 22.0
    tp_pips = abs(tp - entry) * pip_mult if entry and tp else sl_pips * rr

    sig = {
        "pair": norm_pair,
        "direction": direction,
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "sl_pips": sl_pips,
        "tp_pips": tp_pips,
        "rr": rr,
        "timeframe": tf
    }

    text = (
        f"🏦 <b>SMART MONEY CONCEPTS (SMC) · {display_pair}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<b>Methodology:</b> Institutional Liquidity & Order Block Mitigation\n"
        f"<b>Market Phase:</b> Liquidity Sweep → Order Block Reaction\n"
        f"<b>Direction:</b> {dir_emoji} {action_type}\n"
        f"<b>Execution Timeframe:</b> {tf} Precision\n\n"
        f"<b>Institutional Levels:</b>\n"
        f"• <b>Engineered Liquidity:</b> Resting Stop Pool ({sweep_target})\n"
        f"• <b>Liquidity Sweep:</b> <code>{sweep_level:.{digits}f}</code> (Stop Hunt Cleared)\n"
        f"• <b>Institutional Zone:</b> {ob_name} at <code>{ob_lvl:.{digits}f}</code>\n"
        f"• <b>Mitigation Entry:</b> <code>{entry:.{digits}f}</code>\n"
        f"• <b>Protected Stop Loss:</b> <code>{sl:.{digits}f}</code> ({sl_pips:.1f} pips)\n"
        f"• <b>Opposing Liquidity Target:</b> <code>{tp:.{digits}f}</code> (+{tp_pips:.1f} pips | 1:{rr:.2f}R)\n\n"
        f"<b>Smart Money Breakdown:</b>\n"
        f"1️⃣ <b>Liquidity Pool Build-Up:</b> Retail traders placed obvious stop losses at equal highs/lows ({sweep_target}).\n"
        f"2️⃣ <b>The Stop Hunt:</b> Institutional volume swept beneath the liquidity pool to engineer counterparty fills.\n"
        f"3️⃣ <b>Break of Structure (BOS):</b> Aggressive institutional displacement produced a confirmed Break of Structure.\n"
        f"4️⃣ <b>Order Block Mitigation:</b> Price returned into the unmitigated Order Block, providing our protected entry.\n"
        f"5️⃣ <b>Opposing Liquidity Target:</b> Targeting resting stops at opposing {opp_target} with 1:{rr:.2f}R asymmetric payoff.\n\n"
        f"💡 <i>Strictly tracking institutional order flow, liquidity sweeps, and order block mitigation.</i>\n\n"
        f"<code>${norm_pair} #SMC #SmartMoneyConcepts #OrderBlock #LiquiditySweep</code>\n"
        f"👉 <i>Live Alerts & Setups: {DEFAULT_CHANNEL_URL}</i>"
    )
    return text, sig


def generate_ict_analysis(pair: str, trade: Optional[dict] = None, df: Optional[pd.DataFrame] = None) -> Tuple[str, dict]:
    """
    Generates Inner Circle Trader (ICT) analysis:
    Draw on Liquidity (DOL), Displacement leaving Fair Value Gaps (FVG),
    Market Structure Shift (MSS), and Optimal Trade Entry (OTE).
    Fair Value Gaps (FVG), Market Structure Shift (MSS), and Optimal Trade Entry (OTE).
    """
    norm_pair = normalize_asset_symbol(pair)
    display_pair = f"{norm_pair[:3]}/{norm_pair[3:]}" if len(norm_pair) == 6 else norm_pair
    tf = "15M"

    digits = 3 if "JPY" in norm_pair else (2 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 5)
    pip_mult = 100 if "JPY" in norm_pair else (10 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 10000)
    min_risk = 1.20 if ("XAU" in norm_pair or "GOLD" in norm_pair) else 0.0015

    if df is None:
        df = fetch_candles_for_pair(norm_pair, interval="15m", range_days="4d")

    if trade:
        direction = trade.get("direction", "LONG").upper()
        entry = float(trade.get("entry", 0.0))
        sl = float(trade.get("stop_loss", 0.0))
        tp = float(trade.get("take_profit", 0.0))
        rr = float(trade.get("rr", 1.50))
    elif df is not None and len(df) >= 20:
        highs = df["high"].values
        lows = df["low"].values
        closes = df["close"].values
        opens = df["open"].values
        cur_px = float(closes[-1])
        is_long = cur_px >= float(opens[-15])
        direction = "LONG" if is_long else "SHORT"

        sweep_idx = np.argmin(lows[-25:-5]) + (len(df) - 25) if is_long else np.argmax(highs[-25:-5]) + (len(df) - 25)
        sweep_level = float(lows[sweep_idx]) if is_long else float(highs[sweep_idx])
        entry = cur_px
        risk_dist = max(abs(entry - sweep_level), min_risk)
        sl = sweep_level - risk_dist * 0.15 if is_long else sweep_level + risk_dist * 0.15
        tp = entry + risk_dist * 1.5 if is_long else entry - risk_dist * 1.5
        rr = 1.50
    else:
        direction = "LONG"
        entry = 1.08500
        sl = 1.08280
        tp = 1.08830
        rr = 1.50

    is_long = (direction == "LONG")
    action_type = "BUY / LONG" if is_long else "SELL / SHORT"
    dir_emoji = "🟢" if is_long else "🔴"

    internal_dol = "Sell-Side Liquidity (SSL)" if is_long else "Buy-Side Liquidity (BSL)"
    external_dol = "Buy-Side Liquidity (BSL)" if is_long else "Sell-Side Liquidity (SSL)"

    if df is not None and len(df) >= 20:
        sweep_idx = np.argmin(df["low"].values[-25:-5]) + (len(df) - 25) if is_long else np.argmax(df["high"].values[-25:-5]) + (len(df) - 25)
        mss_idx = np.argmax(df["high"].values[max(0, sweep_idx - 8):sweep_idx]) + max(0, sweep_idx - 8) if is_long else np.argmin(df["low"].values[max(0, sweep_idx - 8):sweep_idx]) + max(0, sweep_idx - 8)
        mss_level = float(df["high"].values[mss_idx]) if is_long else float(df["low"].values[mss_idx])
    else:
        mss_level = (entry + tp) / 2

    sl_pips = abs(entry - sl) * pip_mult if entry and sl else 22.0
    tp_pips = abs(tp - entry) * pip_mult if entry and tp else sl_pips * rr

    sig = {
        "pair": norm_pair,
        "direction": direction,
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "sl_pips": sl_pips,
        "tp_pips": tp_pips,
        "rr": rr,
        "timeframe": tf
    }

    text = (
        f"🎯 <b>INNER CIRCLE TRADER (ICT) · {display_pair}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<b>Methodology:</b> Time & Price Algorithm / Fair Value Gaps (FVG)\n"
        f"<b>Execution Model:</b> Draw on Liquidity → Displacement → Market Structure Shift\n"
        f"<b>Direction:</b> {dir_emoji} {action_type}\n"
        f"<b>Execution Timeframe:</b> {tf} Precision\n\n"
        f"<b>Algorithmic Delivery Levels:</b>\n"
        f"• <b>Internal Draw on Liquidity (DOL):</b> {internal_dol} Purged\n"
        f"• <b>Market Structure Shift (MSS):</b> <code>{mss_level:.{digits}f}</code>\n"
        f"• <b>Fair Value Gap (FVG):</b> 15M Institutional Imbalance Zone\n"
        f"• <b>Optimal Trade Entry (OTE):</b> <code>{entry:.{digits}f}</code> (FVG Rebalance)\n"
        f"• <b>Displacement Invalidation (SL):</b> <code>{sl:.{digits}f}</code> ({sl_pips:.1f} pips)\n"
        f"• <b>External Liquidity Target:</b> <code>{tp:.{digits}f}</code> (+{tp_pips:.1f} pips | 1:{rr:.2f}R)\n\n"
        f"<b>ICT Algorithmic Breakdown:</b>\n"
        f"1️⃣ <b>Internal Draw on Liquidity:</b> The interbank algorithm first purged resting internal {internal_dol}.\n"
        f"2️⃣ <b>Aggressive Displacement:</b> Violent directional delivery followed, leaving a pristine Fair Value Gap (FVG).\n"
        f"3️⃣ <b>Market Structure Shift:</b> Prior swing pivot broken decisively with body closure, confirming the MSS.\n"
        f"4️⃣ <b>FVG / OTE Rebalance:</b> Price rebalanced into the Fair Value Gap at the Optimal Trade Entry zone for confirmed entry.\n"
        f"5️⃣ <b>External DOL Target:</b> Expanding toward opposing external {external_dol} for a clean 1:{rr:.2f}R expansion delivery.\n\n"
        f"💡 <i>Pure ICT algorithm model — Fair Value Gaps, Market Structure Shifts, and Optimal Trade Entries.</i>\n\n"
        f"<code>${norm_pair} #ICT #InnerCircleTrader #FairValueGap #FVG #OTE</code>\n"
        f"👉 <i>Live Alerts & Setups: {DEFAULT_CHANNEL_URL}</i>"
    )
    return text, sig


def generate_unified_cross_platform_signal(
    trade: dict,
    realized_pips: Optional[float] = None,
    realized_r: Optional[float] = None
) -> str:
    """
    Generates a clean, punchy, non-cluttered trade signal suitable for
    posting to BOTH Twitter/X and Reddit.
    Zero robotic jargon, human-readable levels, and clear ICT rationale.
    """
    pair = trade.get("pair") or trade.get("symbol") or "EURUSD"
    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    direction = trade.get("direction", "LONG").upper()
    dir_emoji = "🟢" if direction == "LONG" else "🔴"
    action_type = "BUY / LONG" if direction == "LONG" else "SELL / SHORT"
    tf = str(trade.get("timeframe", "15M")).upper()

    digits = 3 if "JPY" in pair else (2 if "XAU" in pair else 5)
    pip_mult = 100 if "JPY" in pair else (10 if "XAU" in pair else 10000)

    entry = float(trade.get("entry", 0.0))
    sl = float(trade.get("stop_loss", 0.0))
    tp = float(trade.get("take_profit", 0.0))
    rr = float(trade.get("rr", 1.50))

    sl_pips = abs(entry - sl) * pip_mult if entry and sl else 22.0
    tp_pips = abs(tp - entry) * pip_mult if entry and tp else sl_pips * rr

    is_win = realized_r is not None and realized_r > 0
    status_header = f"🎯 <b>FULL TAKE PROFIT HIT (+{realized_pips:.1f} Pips / +{realized_r:.2f}R)</b>" if is_win else f"{dir_emoji} <b>INSTITUTIONAL TRADE SETUP</b>"

    sweep_target = "Sell-Side Liquidity (SSL)" if direction == "LONG" else "Buy-Side Liquidity (BSL)"
    opp_target = "Buy-Side Liquidity (BSL)" if direction == "LONG" else "Sell-Side Liquidity (SSL)"
    ob_name = "+Order Block (+OB)" if direction == "LONG" else "-Order Block (-OB)"

    cross_platform_text = (
        f"{status_header}\n\n"
        f"<b>Asset:</b> {display_pair} ({action_type})\n"
        f"<b>Timeframe:</b> {tf} Execution\n"
        f"<b>Entry Price:</b> <code>{entry:.{digits}f}</code>\n"
        f"<b>Take Profit Target:</b> <code>{tp:.{digits}f}</code> (+{tp_pips:.1f} pips | 1:{rr:.2f}R)\n"
        f"<b>Stop Loss:</b> <code>{sl:.{digits}f}</code> ({sl_pips:.1f} pips)\n\n"
        f"<b>Trade Breakdown:</b>\n"
        f"Higher-timeframe currency strength favored {display_pair} while "
        f"15M price swept resting {sweep_target} to clean out early orders. Confirmed structure shift (MSS) with clean rejection off "
        f"confirmed order block equilibrium. Targeting opposing {opp_target} with a disciplined 1:{rr:.2f}R target.\n\n"
        f"Are you trading {display_pair} today or staying on the sidelines? Let us know below 👇\n\n"
        f"<code>${pair} #Forex #ICT #TradingView #PropFirm #FTMO</code>\n"
        f"👉 <i>Free Surveillance & Alerts: {DEFAULT_CHANNEL_URL}</i>"
    )
    return cross_platform_text


def format_master_social_hub(
    trade: dict,
    realized_pips: Optional[float] = None,
    realized_r: Optional[float] = None
) -> str:
    """
    Formats the complete social media content pack into a clean, unconfused,
    single master hub with clearly separated 1-tap copy blocks.
    Prevents chat flooding while giving immediate access to Twitter and Reddit.
    """
    pair = trade.get("pair") or trade.get("symbol") or "EURUSD"
    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    direction = trade.get("direction", "LONG").upper()
    tf = str(trade.get("timeframe", "15M")).upper()

    from core.marketing.case_study_generator import generate_twitter_thread, generate_reddit_case_study

    pips_val = realized_pips if realized_pips is not None else float(trade.get("tp_pips", 35.0))
    r_val = realized_r if realized_r is not None else float(trade.get("rr", 1.50))

    tweets = generate_twitter_thread(trade, realized_pips=pips_val, realized_r=r_val)
    reddit_post = generate_reddit_case_study(trade, realized_pips=pips_val, realized_r=r_val)

    hub_msg = (
        f"🚀 <b>CONTENTS HUB · {display_pair} ({direction})</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⚡ <b>1. QUICK COPY (Twitter & Reddit Blurb):</b>\n"
        f"<i>Tap below to copy short post:</i>\n"
        f"<code>{tweets[0]}</code>\n\n"
        f"🐦 <b>2. TWITTER / X THREAD (3 Tweets):</b>\n"
        f"• <b>Tweet 1 (Hook):</b>\n"
        f"<code>{tweets[0]}</code>\n\n"
        f"• <b>Tweet 2 (Anatomy):</b>\n"
        f"<code>{tweets[1]}</code>\n\n"
        f"• <b>Tweet 3 (Risk & Link):</b>\n"
        f"<code>{tweets[2]}</code>\n\n"
        f"📝 <b>3. REDDIT CASE STUDY (r/Forex · r/PropFirm):</b>\n"
        f"• <b>Post Title:</b>\n"
        f"<code>{reddit_post['title']}</code>\n\n"
        f"• <b>Post Body (Markdown):</b>\n"
        f"<pre>{reddit_post['body']}</pre>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 <i>Tip: Attach the chart above to your post for 3x higher engagement!</i>"
    )
    return hub_msg


def dispatch_automated_market_content(
    trade: dict,
    event_type: str = "SIGNAL",
    realized_pips: Optional[float] = None,
    realized_r: Optional[float] = None,
    chart_bytes: Optional[bytes] = None,
    df: Optional[pd.DataFrame] = None,
    bot_token: Optional[str] = None
) -> bool:
    """
    Dispatches automated content to the user on market triggers (Trade Open or TP Hit).
    Structured as:
      1. Chart Photo with concise summary caption.
      2. Master Social Hub containing clean Twitter & Reddit copy-blocks with inline buttons.
      3. High-definition 1080x1920 Video Short using live candle replay and exact trade levels.
    Never messy, never flooding.
    """
    admin_id = (
        (os.environ.get("TELEGRAM_CHAT_ID") or TELEGRAM_CHAT_ID).split(",")[0].strip()
        if (os.environ.get("TELEGRAM_CHAT_ID") or TELEGRAM_CHAT_ID)
        else ""
    )
    if not admin_id or admin_id.startswith("@"):
        return False

    pair = trade.get("pair") or trade.get("symbol") or "EURUSD"
    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    direction = str(trade.get("direction", "LONG")).upper()
    tf = str(trade.get("timeframe", "15M")).upper()

    status = "TP_HIT" if (event_type == "TP_HIT" or (realized_r is not None and realized_r > 0)) else "OPEN"

    # Normalize trade coordinates
    entry = trade.get("entry") or trade.get("entry_price") or 0.0
    tp = trade.get("take_profit") or trade.get("tp_price") or trade.get("tp") or 0.0
    sl = trade.get("stop_loss") or trade.get("sl_price") or trade.get("sl") or 0.0

    trade_norm = dict(trade)
    trade_norm["pair"] = pair
    trade_norm["symbol"] = pair
    trade_norm["direction"] = direction
    trade_norm["entry"] = entry
    trade_norm["entry_price"] = entry
    trade_norm["take_profit"] = tp
    trade_norm["tp_price"] = tp
    trade_norm["stop_loss"] = sl
    trade_norm["sl_price"] = sl

    # 1. Generate chart if not supplied
    if not chart_bytes:
        chart_bytes = generate_chart_bytes(trade_norm, trade_status=status, df=df)

    # 2. Dispatch chart photo first
    caption_title = "🎯 <b>TAKE PROFIT RESOLVED</b>" if status == "TP_HIT" else "⚡ <b>NEW MARKET SIGNAL</b>"
    photo_caption = (
        f"{caption_title} · <b>{display_pair} ({direction})</b> • <code>{tf}</code>\n"
        f"Entry: <code>{entry}</code> | TP: <code>{tp}</code> | SL: <code>{sl}</code>\n"
        f"<i>Verified chart ready to attach to Twitter / Reddit.</i>"
    )

    if chart_bytes:
        send_contents_photo(admin_id, chart_bytes, caption=photo_caption, bot_token=bot_token)

    # 3. Dispatch Master Social Hub with clean copy blocks & inline buttons
    hub_text = format_master_social_hub(trade_norm, realized_pips=realized_pips, realized_r=realized_r)
    inline_kb = get_inline_action_keyboard(pair)
    hub_sent = send_contents_message(admin_id, hub_text, reply_markup=inline_kb, bot_token=bot_token)

    # 4. Automatically generate 1080x1920 video short using real market data and exact execution parameters
    try:
        from core.marketing.shorts_generator import generate_trading_short_video
        v_bytes, v_meta = generate_trading_short_video(
            pair=pair,
            timeframe=tf,
            candle_df=df,
            style="smc",
            trade=trade_norm
        )
        if v_bytes:
            v_title = "TAKE PROFIT RESOLVED" if status == "TP_HIT" else "LIVE EXECUTION SIGNAL"
            v_caption = (
                f"🎬 <b>{v_title} · {display_pair} ({direction})</b>\n"
                f"<i>1080x1920 (9:16) · Real Live Execution Replay</i>\n\n"
                f"Ready to publish to <b>YouTube Shorts</b> & <b>Instagram Reels</b>!"
            )
            send_contents_video(
                admin_id,
                v_bytes,
                caption=v_caption,
                reply_markup=get_methodology_keyboard(pair, current_style="smc"),
                bot_token=bot_token
            )
            short_caption = v_meta.get("ig_caption", "")
            if short_caption:
                send_contents_message(
                    admin_id,
                    f"📱 <b>VIDEO REEL / SHORTS CAPTION (Tap to copy)</b>\n━━━━━━━━━━━━━━━━━━\n<code>{short_caption}</code>",
                    bot_token=bot_token
                )
            try:
                from core.marketing.content_scheduler import (
                    INSTAGRAM_MIN_SPACING_HOURS,
                    YOUTUBE_MIN_SPACING_HOURS,
                    can_publish_to_platform,
                    record_content_publication,
                )
                from core.marketing.social_autopublisher import (
                    build_unique_youtube_first_comment,
                    format_instagram_journal_caption,
                    format_premium_reel_caption,
                    publish_reel_to_instagram_bytes,
                    publish_to_youtube_shorts,
                )
                yt_caption = format_premium_reel_caption(
                    pair=pair,
                    methodology="smc",
                    headline=f"{display_pair} {direction} · {v_title}",
                    bullets=[
                        f"Clean 15M liquidity sweep and confirmation setup on {display_pair} with a 1:1.50R target.",
                    ],
                    is_educational=False,
                )
                yt_res: Dict[str, Any] = {"ok": False, "skipped": True}
                if can_publish_to_platform("youtube_shorts", min_hours=YOUTUBE_MIN_SPACING_HOURS):
                    yt_res = publish_to_youtube_shorts(
                        v_bytes,
                        title=f"{display_pair} {direction} {v_title} | QuantFlow FX",
                        description=yt_caption,
                        playlist_title="SMC Order Block Setups",
                        first_comment=build_unique_youtube_first_comment(pair, "smc", is_educational=False),
                        thumbnail_bytes=(v_meta or {}).get("thumbnail_bytes"),
                    )
                    if yt_res.get("ok") and not yt_res.get("simulated"):
                        record_content_publication(
                            post_kind="LIVE_SIGNAL",
                            pair=pair,
                            methodology="smc",
                            topic_key=f"signal_{pair.lower()}_{status.lower()}",
                            platform="youtube_shorts",
                            caption_preview=yt_caption,
                            external_post_id=yt_res.get("video_id"),
                        )

                ig_enabled = os.environ.get("ENABLE_INSTAGRAM_AUTOPOST", "false").lower() in ("true", "1", "yes")
                if ig_enabled and can_publish_to_platform("instagram_reels", min_hours=INSTAGRAM_MIN_SPACING_HOURS):
                    ig_bytes, ig_meta = generate_trading_short_video(
                        pair=pair,
                        timeframe=tf,
                        candle_df=df,
                        style="smc",
                        trade=trade_norm,
                        format_mode="instagram_5k_journal",
                    )
                    if ig_bytes:
                        ig_journal_caption = format_instagram_journal_caption(
                            pair=pair,
                            headline=f"$5,000 Account Journal: {display_pair} {direction}",
                            bullets=[
                                f"Waited for liquidity to clear on {display_pair}, entered on confirmation with $25 fixed risk.",
                            ],
                            direction=direction,
                            journal_stats=(ig_meta or {}).get("journal_stats"),
                        )
                        ig_res = publish_reel_to_instagram_bytes(
                            ig_bytes,
                            caption=ig_journal_caption,
                            filename_hint=f"signal_{pair}_{status.lower()}",
                            thumbnail_bytes=(ig_meta or {}).get("thumbnail_bytes"),
                            thumb_offset_ms=(ig_meta or {}).get("thumb_offset_ms"),
                        )
                        if ig_res.get("ok") and not ig_res.get("simulated"):
                            record_content_publication(
                                post_kind="LIVE_SIGNAL_IG",
                                pair=pair,
                                methodology="smc",
                                topic_key=f"ig_signal_{pair.lower()}_{status.lower()}",
                                platform="instagram_reels",
                                caption_preview=ig_journal_caption,
                                external_post_id=ig_res.get("media_id"),
                            )
            except Exception as yt_err:
                logger.warning(f"Social Shorts/Reels auto-publish skipped/failed: {yt_err}")
    except Exception as e:
        logger.warning(f"Automated video short dispatch failed: {e}")

    return hub_sent


def _enqueue_video_response(
    chat_id: str,
    target_pair: str,
    style_mode: str,
    style_title: str,
    voice_mode: bool,
    token: str,
    intro_text: Optional[str] = None,
) -> bool:
    """Queues async 1080x1920 video rendering with in-flight deduplication."""
    from core.marketing.media_queue import enqueue_video_render

    accepted, _ = enqueue_video_render(
        chat_id=chat_id,
        pair=target_pair,
        timeframe="15M",
        voice_enabled=voice_mode,
        style=style_mode,
        style_title=style_title,
        reply_markup=get_methodology_keyboard(target_pair, current_style=style_mode),
        bot_token=token,
    )
    if not accepted:
        return send_contents_message(
            chat_id,
            f"⏳ <i>A {style_title} video render for {target_pair} is already in progress. Please wait a few seconds!</i>",
            bot_token=token,
        )
    msg = intro_text or (
        f"🎬 <i>Rendering {style_title} 1080x1920 Short for {target_pair}... (~3-4s)</i>"
    )
    return send_contents_message(chat_id, msg, bot_token=token)


def _is_authorized_contents_user(chat_id: str, user_id: str) -> bool:
    """Restricts @contents7_bot interactive commands to authorized admin chat IDs (strictly fail-closed)."""
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return True
    allowed_raw = (os.environ.get("TELEGRAM_CHAT_ID") or TELEGRAM_CHAT_ID or "").strip()
    if not allowed_raw:
        return False
    allowed = {c.strip() for c in allowed_raw.split(",") if c.strip()}
    return (str(chat_id).strip() in allowed) or (str(user_id).strip() in allowed)


def handle_contents_bot_update(update: dict, bot_token: Optional[str] = None) -> bool:
    """
    Handles incoming updates from Telegram for @contents7_bot.
    Supports slash commands, persistent keyboard buttons, and inline callback queries.
    """
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()

    msg_pre = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
    from_pre = (update.get("callback_query") or {}).get("from") or msg_pre.get("from") or {}
    chk_chat = str((msg_pre.get("chat") or {}).get("id") or "")
    chk_user = str(from_pre.get("id") or "")
    if not _is_authorized_contents_user(chk_chat, chk_user):
        logger.warning(f"Blocked unauthorized @contents7_bot access from chat={chk_chat} user={chk_user}")
        return False

    active_trade = get_latest_active_trade()
    recent_comp = get_recent_completed_trade()

    # 1. Handle Inline Callback Queries
    if "callback_query" in update:
        cb = update["callback_query"]
        cb_id = cb.get("id")
        data = cb.get("data", "")
        msg_obj = cb.get("message", {}) or {}
        msg_id = msg_obj.get("message_id")
        chat_id = str(msg_obj.get("chat", {}).get("id") or cb.get("from", {}).get("id"))
        answer_callback(cb_id, bot_token=token)

        if data == "cmt_start":
            return edit_contents_message(
                chat_id,
                msg_id,
                "💬 <b>YOUTUBE COMMENT BUILDER (Step 1/3)</b>\nSelect the pair from the video:",
                reply_markup=_comment_pair_keyboard(),
                bot_token=token,
            )

        if data.startswith("cmt_pair_"):
            p = data.replace("cmt_pair_", "", 1).upper()
            return edit_contents_message(
                chat_id,
                msg_id,
                f"💬 <b>YOUTUBE COMMENT BUILDER (Step 2/3)</b>\nPair: <b>{p}</b>\n\nSelect the chart timeframe:",
                reply_markup=_comment_timeframe_keyboard(p),
                bot_token=token,
            )

        if data.startswith("cmt_tf_"):
            parts = data.split("_")
            if len(parts) >= 4:
                p, tf_sel = parts[2].upper(), parts[3].upper()
                return edit_contents_message(
                    chat_id,
                    msg_id,
                    f"💬 <b>YOUTUBE COMMENT BUILDER (Step 3/3)</b>\nPair: <b>{p}</b> · Timeframe: <b>{tf_sel}</b>\n\nSelect the video date & session:",
                    reply_markup=_comment_timeline_keyboard(p, tf_sel),
                    bot_token=token,
                )

        if data.startswith("cmt_go_"):
            parts = data.split("_")
            if len(parts) >= 5:
                p, tf_sel, tl_sel = parts[2].upper(), parts[3].upper(), parts[4].lower()
                var_idx = int(parts[5]) if len(parts) >= 6 and parts[5].isdigit() else 0
                res = build_live_youtube_comments(p, tf_sel, tl_sel, variant=var_idx)
                next_var = (var_idx + 1) % 4
                txt = (
                    f"💬 <b>YOUTUBE COMMENTS · {res['pair']} ({res['tf']})</b>\n"
                    f"🕒 <i>{res['timeline']}</i>\n"
                    f"━━━━━━━━━━━━━━━━━━\n\n"
                    f"<b>Option 1 (Engagement Insight — Tap to copy):</b>\n<code>{res['comments'][0]}</code>\n\n"
                    f"<b>Option 2 (Reply Magnet Question):</b>\n<code>{res['comments'][1]}</code>"
                )
                kb = {
                    "inline_keyboard": [
                        [
                            {"text": "🔄 New Variations", "callback_data": f"cmt_go_{p}_{tf_sel}_{tl_sel}_{next_var}"},
                            {"text": "🆕 New Pair", "callback_data": "cmt_start"},
                        ]
                    ]
                }
                return edit_contents_message(chat_id, msg_id, txt, reply_markup=kb, bot_token=token)

        raw_target = data.split("_")[-1] if "_" in data else (active_trade.get("pair") if active_trade else "XAUUSD")
        target_pair = normalize_asset_symbol(raw_target)

        if data.startswith("btn_tw"):
            if active_trade:
                from core.marketing.case_study_generator import generate_twitter_thread
                tweets = generate_twitter_thread(
                    active_trade,
                    realized_pips=float(active_trade.get("tp_pips", 35.0)),
                    realized_r=float(active_trade.get("rr", 1.59)),
                )
                msg = (
                    f"🐦 <b>TWITTER / X THREAD · {target_pair} (Tap to copy)</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n\n"
                    f"📌 <b>TWEET 1 (Hook & Levels):</b>\n<code>{tweets[0]}</code>\n\n"
                    f"📌 <b>TWEET 2 (Setup Anatomy):</b>\n<code>{tweets[1]}</code>\n\n"
                    f"📌 <b>TWEET 3 (Risk & Link):</b>\n<code>{tweets[2]}</code>"
                )
            else:
                from core.marketing.ai_content_generator import generate_ai_twitter_educational_thread
                ai_pack = generate_ai_twitter_educational_thread(pair=target_pair)
                tweets = ai_pack["tweets"]
                msg = (
                    f"🐦 <b>TWITTER / X EDUCATIONAL THREAD · {target_pair} (Tap to copy)</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"Topic: <b>{ai_pack['topic']}</b>\n\n"
                    f"📌 <b>TWEET 1 (Hook):</b>\n<code>{tweets[0]}</code>\n\n"
                    f"📌 <b>TWEET 2 (Mechanics):</b>\n<code>{tweets[1]}</code>\n\n"
                    f"📌 <b>TWEET 3 (Takeaway & Link):</b>\n<code>{tweets[2]}</code>"
                )
            return send_contents_message(chat_id, msg, bot_token=token)

        elif data.startswith("btn_rd"):
            from core.marketing.reddit_content_generator import (
                generate_reddit_discussion_post,
                generate_reddit_trade_breakdown,
            )
            if active_trade:
                reddit_post = generate_reddit_trade_breakdown(
                    active_trade,
                    realized_pips=float(active_trade.get("tp_pips", 35.0)),
                    realized_r=float(active_trade.get("rr", 1.59)),
                )
                msg = (
                    f"📝 <b>REDDIT CASE STUDY · {target_pair}</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"📌 <b>TITLE:</b>\n<code>{reddit_post['title']}</code>\n\n"
                    f"📋 <b>BODY:</b>\n<pre>{reddit_post['body']}</pre>"
                )
            else:
                ai_pack = generate_reddit_discussion_post(pair=target_pair)
                msg = (
                    f"📝 <b>REDDIT EDUCATIONAL POST · {target_pair} ({ai_pack.get('subreddit', 'r/Forex')})</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"📌 <b>TITLE:</b>\n<code>{ai_pack['title']}</code>\n\n"
                    f"📋 <b>BODY:</b>\n<pre>{ai_pack['body']}</pre>"
                )
            return send_contents_message(chat_id, msg, bot_token=token)

        elif data.startswith("btn_pa_"):
            p = data.split("_")[-1]
            target_pair = normalize_asset_symbol(p)
            match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
            pa_text, sig = generate_pa_analysis(target_pair, trade=match_trade)
            chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="pa")
            if chart_bytes:
                caption = f"📈 <b>PURE PRICE ACTION CHART · {target_pair} (15M)</b>\n<i>Key horizontal support/resistance & confirmed retest.</i>"
                send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
            return send_contents_message(chat_id, pa_text, reply_markup=get_methodology_keyboard(target_pair, current_style="pa"), bot_token=token)

        elif data.startswith("btn_smc_"):
            p = data.split("_")[-1]
            target_pair = normalize_asset_symbol(p)
            match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
            smc_text, sig = generate_smc_analysis(target_pair, trade=match_trade)
            chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="smc")
            if chart_bytes:
                caption = f"🏦 <b>SMART MONEY CONCEPTS CHART · {target_pair} (15M)</b>\n<i>Liquidity sweep, BOS & Order Block mitigation.</i>"
                send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
            return send_contents_message(chat_id, smc_text, reply_markup=get_methodology_keyboard(target_pair, current_style="smc"), bot_token=token)

        elif data.startswith("btn_ict_"):
            p = data.split("_")[-1]
            target_pair = normalize_asset_symbol(p)
            match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
            ict_text, sig = generate_ict_analysis(target_pair, trade=match_trade)
            chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="ict")
            if chart_bytes:
                caption = f"🎯 <b>ICT MODEL CHART · {target_pair} (15M)</b>\n<i>Draw on Liquidity, MSS & Fair Value Gaps (FVG).</i>"
                send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
            return send_contents_message(chat_id, ict_text, reply_markup=get_methodology_keyboard(target_pair, current_style="ict"), bot_token=token)

        elif data.startswith("btn_ch"):
            parts_cb = data.split("_")
            if len(parts_cb) >= 4:
                style_cb = parts_cb[2]
            else:
                style_cb = "smc"
            match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
            chart_sig = {"pair": target_pair, "timeframe": "15M", "direction": (match_trade.get("direction") if match_trade else "NEUTRAL")}
            chart_bytes = generate_chart_bytes(chart_sig, trade_status="OPEN" if match_trade else "OUTLOOK", style=style_cb)
            if chart_bytes:
                caption = f"📊 <b>REAL MARKET CHART · {target_pair} (15M)</b>\n<i>Verified interbank price action ({style_cb.upper()}).</i>"
                return send_contents_photo(chat_id, chart_bytes, caption=caption, reply_markup=get_methodology_keyboard(target_pair, current_style=style_cb), bot_token=token)
            return send_contents_message(chat_id, "Could not render chart at this moment.", bot_token=token)

        elif data.startswith("btn_ot"):
            from core.marketing.case_study_generator import format_market_outlook_telegram_pack
            df_4h = fetch_candles_for_pair(target_pair, interval="1h", range_days="15d")
            outlook_text = format_market_outlook_telegram_pack(pair=target_pair, df=df_4h)
            outlook_sig = {"pair": target_pair, "timeframe": "4H", "direction": "NEUTRAL"}
            chart_bytes = generate_chart_bytes(outlook_sig, trade_status="OUTLOOK", df=df_4h)
            if chart_bytes:
                send_contents_photo(chat_id, chart_bytes, caption=f"🌐 <b>4H MARKET OUTLOOK · {target_pair}</b>", bot_token=token)
            return send_contents_message(chat_id, outlook_text, bot_token=token)

        elif data.startswith("btn_sh_pa_") or data.startswith("btn_sh_smc_") or data.startswith("btn_sh_ict_") or data.startswith("btn_sh"):
            if data.startswith("btn_sh_pa_"):
                st = "pa"
                st_name = "Price Action"
            elif data.startswith("btn_sh_ict_"):
                st = "ict"
                st_name = "ICT Model"
            else:
                st = "smc"
                st_name = "Smart Money"

            return _enqueue_video_response(
                chat_id=chat_id,
                target_pair=target_pair,
                style_mode=st,
                style_title=st_name,
                voice_mode=True,
                token=token,
                intro_text=f"🎬 <i>Rendering high-definition 1080x1920 video short for {target_pair} ({st_name}, 24fps, neural voiceover)... This takes ~3-4s.</i>",
            )

        return True

    # 2. Handle Text Messages & Slash Commands
    message = update.get("message") or update.get("channel_post")
    if not message:
        return False

    chat_id = str(message.get("chat", {}).get("id"))
    raw_text = (message.get("text") or "").strip()
    cmd = raw_text.lower()

    # Command: /start or /help
    if cmd in ("/start", "/help", "help", "menu", "info"):
        status_text = f"🟢 1 Active Trade Live ({active_trade.get('pair')})" if active_trade else "📡 Scanner Monitoring (No Active Setups)"
        welcome_text = (
            f"🚀 <b>QUANTFLOW CONTENTS COCKPIT (@contents7_bot)</b>\n"
            f"Engine Status: <b>{status_text}</b>\n"
            f"<i>YouTube Shorts & Instagram Reels auto-posting is active in the cloud.</i>\n\n"
            f"<b>On-Demand Analysis & Charts:</b>\n"
            f"• <code>/pa [PAIR]</code> — 📈 Pure Price Action + Chart\n"
            f"• <code>/smc [PAIR]</code> — 🏦 Smart Money Concepts + Chart\n"
            f"• <code>/ict [PAIR]</code> — 🎯 Inner Circle Trader + Chart\n"
            f"• <code>/chart [PAIR]</code> — 📊 Live Candlestick Chart\n"
            f"• <code>/outlook [PAIR]</code> — 🌐 4H Macro Liquidity Outlook\n"
            f"• <code>/comment</code> — 💬 Step-by-step live YouTube comment builder\n\n"
            f"💡 <i>Tap the Menu (/) button next to the typing bar to select commands!</i>"
        )
        return send_contents_message(chat_id, welcome_text, reply_markup=get_persistent_menu_keyboard(), bot_token=token)

    elif cmd.startswith("/comment"):
        return send_contents_message(
            chat_id,
            "💬 <b>YOUTUBE COMMENT BUILDER (Step 1/3)</b>\nSelect the pair from the video:",
            reply_markup=_comment_pair_keyboard(),
            bot_token=token,
        )

    # Command: Dedicated Video Shorts
    elif cmd.startswith("/pa_video"):
        parts = raw_text.split()
        voice_mode = not any(p.lower() in ("silent", "mute", "no-voice", "novoice") for p in parts[1:])
        req_p = next((p.upper() for p in parts[1:] if p.lower() not in ("silent", "mute", "no-voice", "novoice")), None)
        target_pair = select_dynamic_market_pair(req_p)
        return _enqueue_video_response(chat_id, target_pair, "pa", "Price Action", voice_mode, token)

    elif cmd.startswith("/smc_video"):
        parts = raw_text.split()
        voice_mode = not any(p.lower() in ("silent", "mute", "no-voice", "novoice") for p in parts[1:])
        req_p = next((p.upper() for p in parts[1:] if p.lower() not in ("silent", "mute", "no-voice", "novoice")), None)
        target_pair = select_dynamic_market_pair(req_p)
        return _enqueue_video_response(chat_id, target_pair, "smc", "Smart Money Concepts", voice_mode, token)

    elif cmd.startswith("/ict_video"):
        parts = raw_text.split()
        voice_mode = not any(p.lower() in ("silent", "mute", "no-voice", "novoice") for p in parts[1:])
        req_p = next((p.upper() for p in parts[1:] if p.lower() not in ("silent", "mute", "no-voice", "novoice")), None)
        target_pair = select_dynamic_market_pair(req_p)
        return _enqueue_video_response(chat_id, target_pair, "ict", "ICT Model", voice_mode, token)

    # Command: Dedicated Analysis Commands (/pa, /smc, /ict)
    elif cmd.startswith("/pa") or cmd.startswith("/priceaction") or cmd in ("📈 price action", "price action"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)
        match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
        pa_text, sig = generate_pa_analysis(target_pair, trade=match_trade)
        chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="pa")
        if chart_bytes:
            caption = f"📈 <b>PURE PRICE ACTION CHART · {target_pair} (15M)</b>\n<i>Classical horizontal support/resistance & confirmed retest.</i>"
            send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
        return send_contents_message(chat_id, pa_text, reply_markup=get_methodology_keyboard(target_pair, current_style="pa"), bot_token=token)

    elif cmd.startswith("/smc") or cmd in ("🏦 smart money", "smc"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)
        match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
        smc_text, sig = generate_smc_analysis(target_pair, trade=match_trade)
        chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="smc")
        if chart_bytes:
            caption = f"🏦 <b>SMART MONEY CONCEPTS CHART · {target_pair} (15M)</b>\n<i>Equal highs/lows liquidity sweep, BOS & Order Block.</i>"
            send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
        return send_contents_message(chat_id, smc_text, reply_markup=get_methodology_keyboard(target_pair, current_style="smc"), bot_token=token)

    elif cmd.startswith("/ict") or cmd in ("🎯 ict model", "ict"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)
        match_trade = active_trade if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else None
        ict_text, sig = generate_ict_analysis(target_pair, trade=match_trade)
        chart_bytes = generate_chart_bytes(sig, trade_status="OPEN" if match_trade else "OUTLOOK", style="ict")
        if chart_bytes:
            caption = f"🎯 <b>ICT MODEL CHART · {target_pair} (15M)</b>\n<i>Draw on Liquidity, MSS & Fair Value Gaps (FVG).</i>"
            send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)
        return send_contents_message(chat_id, ict_text, reply_markup=get_methodology_keyboard(target_pair, current_style="ict"), bot_token=token)

    # Command: /short or /video
    elif cmd.startswith("/short") or cmd.startswith("/video") or cmd in ("🎬 short video", "short", "video"):
        parts = raw_text.split()
        voice_mode = True
        requested_pair = None
        style_mode = "smc"
        for p in parts[1:]:
            p_low = p.lower()
            if p_low in ("silent", "mute", "no-voice", "novoice"):
                voice_mode = False
            elif p_low in ("pa", "priceaction", "price_action"):
                style_mode = "pa"
            elif p_low in ("ict", "innercircle", "inner_circle"):
                style_mode = "ict"
            elif p_low in ("smc", "smartmoney", "smart_money"):
                style_mode = "smc"
            else:
                requested_pair = p.upper()

        target_pair = select_dynamic_market_pair(requested_pair)
        voice_desc = "Natural Neural Voiceover" if voice_mode else "Silent (Ready for Trending Audio)"
        st_title = {"pa": "Price Action", "ict": "ICT Model", "smc": "Smart Money Concepts"}[style_mode]

        return _enqueue_video_response(
            chat_id=chat_id,
            target_pair=target_pair,
            style_mode=style_mode,
            style_title=st_title,
            voice_mode=voice_mode,
            token=token,
            intro_text=(
                f"🎬 <b>Rendering 1080x1920 Video Short for {target_pair}</b>\n"
                f"• Style: <b>{st_title}</b>\n"
                f"• Format: 9:16 Vertical HD (YouTube Shorts / IG Reels)\n"
                f"• Audio: {voice_desc}\n"
                f"⏳ <i>Generating frames and muxing audio... Please hold (~3-4s).</i>"
            ),
        )

    # Command: /signal
    elif cmd in ("/signal", "⚡ latest signal", "signal"):
        if active_trade:
            signal_text = generate_unified_cross_platform_signal(active_trade)
            chart_bytes = generate_chart_bytes(active_trade, trade_status="OPEN")
            if chart_bytes:
                send_contents_photo(
                    chat_id, chart_bytes,
                    caption=f"⚡ <b>VERIFIED ACTIVE TRADE · {active_trade.get('pair', 'EURUSD')} ({active_trade.get('direction', 'LONG')})</b>",
                    bot_token=token
                )
            return send_contents_message(
                chat_id, signal_text,
                reply_markup=get_inline_action_keyboard(active_trade.get("pair", "EURUSD")),
                bot_token=token
            )
        else:
            no_trade_msg = (
                "📡 <b>NO ACTIVE TRADES IDENTIFIED</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "The systematic CCRS quantitative engine currently monitors the institutional universe:\n\n"
                "• <b>Gold (XAU/USD):</b> Standby (High-priority commodity surveillance)\n"
                "• <b>EUR/USD:</b> Standby (Evaluating 1H currency relative strength)\n"
                "• <b>USD/CAD:</b> Neutral (No liquidity sweep identified)\n"
                "• <b>USD/CHF:</b> Balanced (Divergence below 1.75σ threshold)\n"
                "• <b>AUD/USD:</b> Standby\n\n"
                "⚡ <i>Authentic systematic trading requires patience. We execute strictly when mathematical edge confirms.</i>\n\n"
                "👉 Send <code>/outlook XAUUSD</code> for Gold 4H liquidity analysis.\n"
                "👉 Send <code>/twitter</code> or <code>/reddit</code> for educational content with real charts to post!"
            )
            return send_contents_message(chat_id, no_trade_msg, bot_token=token)

    # Command: /twitter
    elif cmd.startswith("/twitter") or cmd in ("🐦 twitter thread", "twitter"):
        from core.marketing.case_study_generator import generate_twitter_thread
        from core.marketing.ai_content_generator import generate_ai_twitter_educational_thread

        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)

        if active_trade and (not requested_pair or normalize_asset_symbol(active_trade.get("pair")) == target_pair):
            tweets = generate_twitter_thread(
                active_trade,
                realized_pips=float(active_trade.get("tp_pips", 35.0)),
                realized_r=float(active_trade.get("rr", 1.59)),
            )
            pair = active_trade.get("pair", target_pair)
            chart_bytes = generate_chart_bytes(active_trade, trade_status="OPEN")
            if chart_bytes:
                send_contents_photo(chat_id, chart_bytes, caption=f"📸 <b>REAL MARKET CHART · {pair} (15M)</b>\n<i>Attach this chart to your tweet.</i>", bot_token=token)
            msg = (
                f"🐦 <b>TWITTER / X THREAD · {pair} (Tap to copy)</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n\n"
                f"📌 <b>TWEET 1 (Hook & Levels):</b>\n<code>{tweets[0]}</code>\n\n"
                f"📌 <b>TWEET 2 (Setup Anatomy):</b>\n<code>{tweets[1]}</code>\n\n"
                f"📌 <b>TWEET 3 (Risk & Link):</b>\n<code>{tweets[2]}</code>\n\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"👉 <i>Post Tweet 1 with the chart photo above → Reply with Tweet 2 & 3.</i>"
            )
            return send_contents_message(chat_id, msg, bot_token=token)
        else:
            # Generate AI-powered authentic educational thread for selected/requested asset
            ai_pack = generate_ai_twitter_educational_thread(pair=target_pair)
            tweets = ai_pack["tweets"]
            pair = ai_pack["pair"]
            topic = ai_pack["topic"]

            # Real market chart generated from live candles to attach to tweet!
            chart_sig = {"pair": pair, "timeframe": "1H", "direction": "NEUTRAL"}
            df_chart = fetch_candles_for_pair(pair, interval="1h", range_days="10d")
            chart_bytes = generate_chart_bytes(chart_sig, trade_status="OUTLOOK", df=df_chart)
            if chart_bytes:
                caption = f"📸 <b>REAL MARKET CHART · {pair} (1H Structure)</b>\n<i>Attach this verified chart to your Twitter post.</i>"
                send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)

            msg = (
                f"🐦 <b>TWITTER / X EDUCATIONAL THREAD · {pair} (Tap to copy)</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"Topic: <b>{topic}</b>\n\n"
                f"📌 <b>TWEET 1 (Hook):</b>\n<code>{tweets[0]}</code>\n\n"
                f"📌 <b>TWEET 2 (Mechanics):</b>\n<code>{tweets[1]}</code>\n\n"
                f"📌 <b>TWEET 3 (Takeaway & Link):</b>\n<code>{tweets[2]}</code>\n\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"👉 <i>Post Tweet 1 with the chart photo above → Reply with Tweet 2 & 3.</i>"
            )
            return send_contents_message(chat_id, msg, bot_token=token)

    # Command: /reddit
    elif cmd.startswith("/reddit") or cmd in ("📝 reddit post", "reddit"):
        from core.marketing.reddit_content_generator import (
            generate_reddit_discussion_post,
            generate_reddit_trade_breakdown,
        )

        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)

        if active_trade and (not requested_pair or normalize_asset_symbol(active_trade.get("pair")) == target_pair):
            reddit_post = generate_reddit_trade_breakdown(
                active_trade,
                realized_pips=float(active_trade.get("tp_pips", 35.0)),
                realized_r=float(active_trade.get("rr", 1.59)),
            )
            pair = active_trade.get("pair", target_pair)
            chart_bytes = generate_chart_bytes(active_trade, trade_status="OPEN")
            if chart_bytes:
                send_contents_photo(chat_id, chart_bytes, caption=f"📸 <b>REAL MARKET CHART · {pair} (15M)</b>\n<i>Attach this chart to your Reddit post.</i>", bot_token=token)
            msg = (
                f"📝 <b>REDDIT CASE STUDY · {pair}</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📌 <b>TITLE:</b>\n<code>{reddit_post['title']}</code>\n\n"
                f"📋 <b>BODY:</b>\n<pre>{reddit_post['body']}</pre>"
            )
            return send_contents_message(chat_id, msg, bot_token=token)
        else:
            # Generate dedicated ban-safe Reddit discussion post
            ai_pack = generate_reddit_discussion_post(pair=target_pair)
            pair = ai_pack["pair"]
            sub = ai_pack.get("subreddit", "r/Forex")

            # Real market chart to attach!
            chart_sig = {"pair": pair, "timeframe": "1H", "direction": "NEUTRAL"}
            df_chart = fetch_candles_for_pair(pair, interval="1h", range_days="10d")
            chart_bytes = generate_chart_bytes(chart_sig, trade_status="OUTLOOK", df=df_chart)
            if chart_bytes:
                caption = f"📸 <b>REAL MARKET CHART · {pair} (1H Liquidity Structure)</b>\n<i>Attach this verified chart to your Reddit post.</i>"
                send_contents_photo(chat_id, chart_bytes, caption=caption, bot_token=token)

            msg = (
                f"📝 <b>REDDIT EDUCATIONAL POST · {pair} ({sub})</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📌 <b>POST TITLE:</b>\n<code>{ai_pack['title']}</code>\n\n"
                f"📋 <b>POST BODY (Markdown):</b>\n<pre>{ai_pack['body']}</pre>\n\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"👉 <i>Open Reddit → Create Post in {sub} → Paste Title & Body, and attach the chart above.</i>"
            )
            return send_contents_message(chat_id, msg, bot_token=token)

    # Command: /chart
    elif cmd.startswith("/chart") or cmd in ("📊 chart", "chart"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)

        chart_sig = {
            "pair": target_pair,
            "timeframe": "15M",
            "direction": (active_trade.get("direction") if active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair else "NEUTRAL")
        }
        chart_bytes = generate_chart_bytes(
            chart_sig,
            trade_status="OPEN" if (active_trade and normalize_asset_symbol(active_trade.get("pair")) == target_pair) else "OUTLOOK"
        )
        if chart_bytes:
            caption = (
                f"📊 <b>REAL MARKET CHART · {target_pair} (15M)</b>\n"
                f"<i>Verified interbank price action, 20-EMA curve, and Donchian liquidity bounds.</i>"
            )
            return send_contents_photo(chat_id, chart_bytes, caption=caption, reply_markup=get_inline_action_keyboard(target_pair), bot_token=token)
        return send_contents_message(chat_id, f"⚠️ Unable to render chart for {target_pair} right now.", bot_token=token)

    # Command: /outlook
    elif cmd.startswith("/outlook") or cmd in ("🌐 4h trend outlook", "outlook"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)

        from core.marketing.case_study_generator import format_market_outlook_telegram_pack
        df_4h = fetch_candles_for_pair(target_pair, interval="1h", range_days="15d")
        outlook_text = format_market_outlook_telegram_pack(pair=target_pair, df=df_4h)
        outlook_sig = {"pair": target_pair, "timeframe": "4H", "direction": "NEUTRAL"}
        chart_bytes = generate_chart_bytes(outlook_sig, trade_status="OUTLOOK", df=df_4h)
        if chart_bytes:
            send_contents_photo(chat_id, chart_bytes, caption=f"🌐 <b>4H TREND OUTLOOK · {target_pair}</b>", bot_token=token)
        return send_contents_message(chat_id, outlook_text, bot_token=token)

    # Command: /tradingview
    elif cmd.startswith("/tradingview") or cmd in ("📈 tradingview idea", "tradingview"):
        parts = raw_text.split()
        requested_pair = parts[1].upper() if len(parts) > 1 else None
        target_pair = select_dynamic_market_pair(requested_pair)

        if active_trade and (not requested_pair or normalize_asset_symbol(active_trade.get("pair")) == target_pair):
            from core.marketing.case_study_generator import format_tradingview_telegram_pack
            tv_msg = format_tradingview_telegram_pack(active_trade)
            return send_contents_message(chat_id, tv_msg, bot_token=token)
        else:
            from core.marketing.case_study_generator import format_market_outlook_telegram_pack
            df_4h = fetch_candles_for_pair(target_pair, interval="1h", range_days="15d")
            tv_msg = format_market_outlook_telegram_pack(pair=target_pair, df=df_4h)
            return send_contents_message(chat_id, tv_msg, bot_token=token)

    else:
        # Fallback helpful response
        return send_contents_message(
            chat_id,
            "👋 Send <code>/help</code> or tap the <b>Menu (/)</b> button next to the typing bar for available commands.",
            bot_token=token
        )


def _dispatch_updates_batch(updates: list, bot_token: str, offset: Optional[int] = None) -> Optional[int]:
    """Processes a batch of Telegram updates, advancing offset even if an update handler fails."""
    last_id = offset or 0
    for u in updates:
        uid = u.get("update_id", 0)
        if uid >= last_id:
            last_id = uid
        try:
            handle_contents_bot_update(u, bot_token=bot_token)
        except Exception as item_err:
            logger.error(f"Error handling Contents bot update {uid}: {item_err}", exc_info=True)
    return (last_id + 1) if updates else offset


_LAST_POLL_OK: bool = True


def process_contents_bot_pending_updates(bot_token: Optional[str] = None, offset: Optional[int] = None) -> Optional[int]:
    """
    Fetches and processes pending Telegram updates in a single pass.
    Can be invoked during scheduled scan cycles to keep commands responsive.
    Returns the next update_id offset.
    """
    global _LAST_POLL_OK
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    if not token:
        _LAST_POLL_OK = False
        return None
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        _LAST_POLL_OK = True
        return None

    url = f"https://api.telegram.org/bot{token}/getUpdates?timeout=25"
    if offset:
        url += f"&offset={offset}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ContentsBot/1.0"})
        with urllib.request.urlopen(req, timeout=32) as resp:
            data = json.loads(resp.read().decode())
            updates = data.get("result", [])
            _LAST_POLL_OK = True
            return _dispatch_updates_batch(updates, bot_token=token, offset=offset)
    except Exception as e:
        _LAST_POLL_OK = False
        logger.warning(f"Error checking Contents bot updates: {e}")
        return offset


def run_contents_bot_loop(
    poll_interval: float = 0.05,
    bot_token: Optional[str] = None,
    max_runtime_sec: Optional[float] = None
) -> None:
    """
    Runs a continuous long-polling listener for @contents7_bot.
    Enables sub-second interactive responses when run as a background service or GitHub Actions runner.
    """
    token = (bot_token or TELEGRAM_MARKETING_BOT_TOKEN).strip()
    setup_contents_bot_commands(bot_token=token)
    print(f"🚀 Contents Marketing Bot (@contents7_bot) live listener starting...")
    offset = None
    err_streak = 0
    import time
    start_time = time.time()
    while True:
        if max_runtime_sec and (time.time() - start_time >= max_runtime_sec):
            print(f"Reached max runtime of {max_runtime_sec}s. Exiting cleanly for next runner cycle.")
            break
        try:
            offset = process_contents_bot_pending_updates(bot_token=token, offset=offset)
            if _LAST_POLL_OK:
                err_streak = 0
                time.sleep(poll_interval)
            else:
                err_streak += 1
                backoff = min(30.0, float(2 ** min(err_streak, 5)))
                time.sleep(backoff)
        except KeyboardInterrupt:
            print("\nShutting down Contents Bot listener.")
            break
        except Exception as e:
            err_streak += 1
            backoff = min(30.0, float(2 ** min(err_streak, 5)))
            logger.error(f"Listener loop error: {e}; backing off {backoff:.1f}s")
            time.sleep(backoff)
