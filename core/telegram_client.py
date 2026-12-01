"""
Centralized Rate-Aware Telegram HTTP Client
=========================================
Handles Telegram Bot API calls with:
  - 429 Too Many Requests: honors Telegram's `parameters.retry_after`
  - 5xx / transient network errors: bounded exponential backoff
  - 400 / 401 / 403 / 404: fail-fast without pointless retries
"""

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Optional

logger = logging.getLogger("TelegramClient")


def telegram_post_with_retry(
    url: str,
    data: bytes,
    headers: dict,
    timeout: float = 15.0,
    max_retries: int = 3,
) -> bool:
    """
    Executes an HTTP POST against Telegram Bot API with rate-limit and transient retry handling.
    Returns True on HTTP 200, False otherwise.
    """
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status == 200
        except urllib.error.HTTPError as e:
            status = e.code
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass

            if status == 429 and attempt < max_retries:
                retry_after = 2.0
                try:
                    parsed = json.loads(body)
                    retry_after = float(parsed.get("parameters", {}).get("retry_after", 2.0))
                except Exception:
                    pass
                sleep_sec = min(max(retry_after, 0.5) + 0.5, 30.0)
                logger.warning(f"Telegram 429 rate limit hit. Sleeping {sleep_sec:.1f}s (attempt {attempt + 1}/{max_retries}).")
                time.sleep(sleep_sec)
                continue

            if status >= 500 and attempt < max_retries:
                sleep_sec = float(2 ** attempt)
                logger.warning(f"Telegram HTTP {status} server error. Retrying in {sleep_sec:.1f}s...")
                time.sleep(sleep_sec)
                continue

            # Fail-fast on 400, 401, 403, 404 or exhausted retries
            logger.error(f"Telegram API HTTP {status} error: {body[:300]}")
            return False
        except Exception as e:
            if attempt < max_retries:
                sleep_sec = float(2 ** attempt)
                logger.warning(f"Telegram network error ({e}). Retrying in {sleep_sec:.1f}s...")
                time.sleep(sleep_sec)
                continue
            logger.error(f"Telegram request failed after {max_retries + 1} attempts: {e}")
            return False

    return False
