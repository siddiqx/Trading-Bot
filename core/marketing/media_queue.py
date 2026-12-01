"""
Async Media Render Queue & Per-User Deduplication
=================================================
Decouples Telegram command acknowledgment (<200ms) from CPU-intensive
1080x1920 MP4 rendering (`ffmpeg` + `edge-tts`) using a bounded worker pool
and in-flight `(chat_id, style, pair)` deduplication.
"""

from concurrent.futures import Future, ThreadPoolExecutor
import logging
import os
import sys
import threading
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger("MediaQueue")

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="media-worker")
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_KEYS: set[str] = set()


def _make_job_key(chat_id: str, style: str, pair: str) -> str:
    return f"{str(chat_id).strip()}:{str(style).lower().strip()}:{str(pair).upper().strip()}"


def is_render_inflight(chat_id: str, style: str, pair: str) -> bool:
    key = _make_job_key(chat_id, style, pair)
    with _INFLIGHT_LOCK:
        return key in _INFLIGHT_KEYS


def _run_render_job(
    job_key: str,
    chat_id: str,
    pair: str,
    timeframe: str,
    voice_enabled: bool,
    style: str,
    style_title: str,
    reply_markup: Optional[dict],
    bot_token: Optional[str],
    trade: Optional[Dict[str, Any]] = None,
) -> bool:
    try:
        from core.marketing.contents_bot import send_contents_message, send_contents_video
        from core.marketing.shorts_generator import generate_trading_short_video

        v_bytes, v_meta = generate_trading_short_video(
            pair=pair,
            timeframe=timeframe,
            voice_enabled=voice_enabled,
            style=style,
            trade=trade,
        )
        if v_bytes:
            caption = (
                f"🎬 <b>{style_title.upper()} SHORT VIDEO · {pair}</b>\n"
                f"<i>1080x1920 (9:16) · Watermark-Free · Live Market Replay</i>\n\n"
                f"Ready to publish to <b>YouTube Shorts</b> & <b>Instagram Reels</b>!"
            )
            send_contents_video(
                chat_id,
                v_bytes,
                caption=caption,
                reply_markup=reply_markup,
                bot_token=bot_token,
            )
            ig_cap = v_meta.get("ig_caption", "")
            if ig_cap:
                send_contents_message(
                    chat_id,
                    f"📱 <b>COPY CAPTION:</b>\n<code>{ig_cap}</code>",
                    bot_token=bot_token,
                )
            return True

        send_contents_message(
            chat_id,
            f"⚠️ Unable to render video for {pair} right now.",
            bot_token=bot_token,
        )
        return False
    except Exception as e:
        logger.error(f"Async media render failed for {job_key}: {e}", exc_info=True)
        try:
            from core.marketing.contents_bot import send_contents_message
            send_contents_message(
                chat_id,
                f"⚠️ Video render encountered an error for {pair}. Please try again.",
                bot_token=bot_token,
            )
        except Exception:
            pass
        return False
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT_KEYS.discard(job_key)


def enqueue_video_render(
    chat_id: str,
    pair: str,
    timeframe: str = "15M",
    voice_enabled: bool = True,
    style: str = "smc",
    style_title: str = "Smart Money",
    reply_markup: Optional[dict] = None,
    bot_token: Optional[str] = None,
    trade: Optional[Dict[str, Any]] = None,
    force_sync: Optional[bool] = None,
) -> Tuple[bool, Optional[Future]]:
    """
    Queues a 1080x1920 video render on the background worker pool.
    Returns `(accepted, future_or_none)`:
      - `(False, None)` if an identical `(chat_id, style, pair)` render is already in flight.
      - `(True, Future)` when queued asynchronously (or `(True, None)` when executed synchronously in tests).
    """
    job_key = _make_job_key(chat_id, style, pair)
    with _INFLIGHT_LOCK:
        if job_key in _INFLIGHT_KEYS:
            return False, None
        _INFLIGHT_KEYS.add(job_key)

    run_sync = force_sync if force_sync is not None else bool(
        os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules
    )
    if run_sync:
        _run_render_job(
            job_key, chat_id, pair, timeframe, voice_enabled,
            style, style_title, reply_markup, bot_token, trade,
        )
        return True, None

    fut = _EXECUTOR.submit(
        _run_render_job,
        job_key, chat_id, pair, timeframe, voice_enabled,
        style, style_title, reply_markup, bot_token, trade,
    )
    return True, fut
