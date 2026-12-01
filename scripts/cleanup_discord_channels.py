#!/usr/bin/env python3
"""
Discord Channel Hygiene & Spam Cleanup Utility
==============================================
Uses Discord bulk-delete (up to 100 messages < 14 days old per call)
to remove bot test spam and Disboard/Fibo bump clutter from `#general`
(preserving all human member messages) and clears test signals/TP spam
from `#free-signals` and `#winning-trades-proof`.
"""

import os
import time
import httpx

CHANNELS = {
    "general": "1575939495277236357",
    "free-signals": "1576597803822743572",
    "winning-trades-proof": "1576597886710448178",
}


def cleanup_channels(dry_run: bool = False) -> dict:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN is required.")

    headers = {"Authorization": f"Bot {token}"}
    deleted_counts = {k: 0 for k in CHANNELS}

    with httpx.Client(timeout=15.0) as client:
        for ch_name, ch_id in CHANNELS.items():
            resp = client.get(
                f"https://discord.com/api/v10/channels/{ch_id}/messages?limit=100",
                headers=headers,
            )
            if resp.status_code != 200:
                print(f"Failed to list #{ch_name}: HTTP {resp.status_code}")
                continue

            to_delete = []
            for m in resp.json():
                author = m.get("author", {})
                is_bot = bool(author.get("bot"))
                username = str(author.get("username", ""))

                if ch_name == "general":
                    if is_bot or username in ("BOT_TOKEN", "DISBOARD", "Fibo"):
                        to_delete.append(m["id"])
                else:
                    if is_bot and username == "BOT_TOKEN":
                        to_delete.append(m["id"])

            if not to_delete:
                continue

            if dry_run:
                deleted_counts[ch_name] = len(to_delete)
                continue

            if len(to_delete) >= 2:
                bulk = client.post(
                    f"https://discord.com/api/v10/channels/{ch_id}/messages/bulk-delete",
                    headers=headers,
                    json={"messages": to_delete[:100]},
                )
                if bulk.status_code in (200, 204):
                    deleted_counts[ch_name] = len(to_delete[:100])
                    continue

            for mid in to_delete:
                del_resp = client.delete(
                    f"https://discord.com/api/v10/channels/{ch_id}/messages/{mid}",
                    headers=headers,
                )
                if del_resp.status_code in (200, 204):
                    deleted_counts[ch_name] += 1
                elif del_resp.status_code == 429:
                    time.sleep(float(del_resp.json().get("retry_after", 1.5)) + 0.2)
                time.sleep(0.25)

    return deleted_counts


if __name__ == "__main__":
    res = cleanup_channels(dry_run=False)
    print("Discord cleanup complete:", res)
