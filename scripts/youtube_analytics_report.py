#!/usr/bin/env python3
"""
QuantFlow FX — YouTube Data & Analytics Report Utility.

Fetches live channel stats (subscribers, views), per-Short engagement,
retention metrics (averageViewDuration, averageViewPercentage), and traffic
sources from YouTube Data API v3 + YouTube Analytics API v2.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
except Exception:
    pass


def _api_get(url: str, access_token: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_youtube_channel_report(
    access_token: str,
    days: int = 28,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Fetches channel stats, per-video metrics, and YouTube Analytics retention/traffic data."""
    ref = now_utc or datetime.now(timezone.utc)
    end_date = ref.strftime("%Y-%m-%d")
    start_date = (ref - timedelta(days=days)).strftime("%Y-%m-%d")

    ch_resp = _api_get(
        "https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics,contentDetails&mine=true",
        access_token,
    )
    items = ch_resp.get("items", [])
    if not items:
        return {"ok": False, "error": "No YouTube channel found for token"}

    ch = items[0]
    channel_id = ch["id"]
    uploads_pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]

    pl_items = _api_get(
        f"https://www.googleapis.com/youtube/v3/playlistItems?part=snippet&playlistId={uploads_pl}&maxResults=25",
        access_token,
    ).get("items", [])
    video_ids = [it["snippet"]["resourceId"]["videoId"] for it in pl_items]

    videos: List[Dict[str, Any]] = []
    if video_ids:
        v_resp = _api_get(
            f"https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics&id={','.join(video_ids)}",
            access_token,
        )
        for v in v_resp.get("items", []):
            st = v.get("statistics", {})
            videos.append({
                "id": v["id"],
                "title": v["snippet"]["title"],
                "published_at": v["snippet"]["publishedAt"],
                "views": int(st.get("viewCount", 0)),
                "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
            })

    analytics_summary: Dict[str, Any] = {}
    per_video_retention: Dict[str, Dict[str, Any]] = {}
    traffic_sources: List[Dict[str, Any]] = []
    analytics_error: Optional[str] = None

    try:
        base_q = (
            f"https://youtubeanalytics.googleapis.com/v2/reports"
            f"?ids=channel%3D%3D{channel_id}&startDate={start_date}&endDate={end_date}"
        )
        sum_resp = _api_get(
            f"{base_q}&metrics=views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes,comments,shares",
            access_token,
        )
        headers = [h["name"] for h in sum_resp.get("columnHeaders", [])]
        rows = sum_resp.get("rows", [])
        if rows:
            analytics_summary = dict(zip(headers, rows[0]))

        vid_resp = _api_get(
            f"{base_q}&dimensions=video&metrics=views,estimatedMinutesWatched,averageViewDuration,likes&sort=-views&maxResults=25",
            access_token,
        )
        v_headers = [h["name"] for h in vid_resp.get("columnHeaders", [])]
        for row in vid_resp.get("rows", []):
            rec = dict(zip(v_headers, row))
            per_video_retention[str(rec.get("video"))] = rec

        tr_resp = _api_get(
            f"{base_q}&dimensions=insightTrafficSourceType&metrics=views,estimatedMinutesWatched&sort=-views&maxResults=10",
            access_token,
        )
        t_headers = [h["name"] for h in tr_resp.get("columnHeaders", [])]
        for row in tr_resp.get("rows", []):
            traffic_sources.append(dict(zip(t_headers, row)))
    except Exception as e:
        analytics_error = str(e)

    return {
        "ok": True,
        "channel_title": ch["snippet"]["title"],
        "channel_stats": ch.get("statistics", {}),
        "videos": videos,
        "analytics_summary": analytics_summary,
        "per_video_retention": per_video_retention,
        "traffic_sources": traffic_sources,
        "analytics_error": analytics_error,
        "window": f"{start_date}..{end_date}",
    }


def format_report_text(report: Dict[str, Any]) -> str:
    """Formats the YouTube channel & retention report cleanly for terminal or Telegram."""
    if not report.get("ok"):
        return f"YouTube Analytics Error: {report.get('error', 'Unknown error')}"

    st = report.get("channel_stats", {})
    an = report.get("analytics_summary", {})
    ret = report.get("per_video_retention", {})
    lines = [
        f"📊 {report['channel_title']} — YouTube Performance ({report['window']})",
        f"Subscribers: {st.get('subscriberCount', 0)} | Channel Views: {st.get('viewCount', 0)} | Videos: {st.get('videoCount', 0)}",
    ]
    if an:
        lines.append(
            f"Analytics ({report['window']}): views={an.get('views', 0)} | "
            f"avg_duration={float(an.get('averageViewDuration', 0)):.1f}s | "
            f"avg_pct={float(an.get('averageViewPercentage', 0)):.1f}% | "
            f"subs_gained=+{an.get('subscribersGained', 0)} | shares={an.get('shares', 0)}"
        )
    elif report.get("analytics_error"):
        lines.append(f"Analytics API note: {report['analytics_error']}")

    lines.append("\nPer-Short Breakdown:")
    for v in report.get("videos", []):
        r = ret.get(v["id"], {})
        ret_str = (
            f" | avg={float(r.get('averageViewDuration', 0)):.1f}s ({float(r.get('estimatedMinutesWatched', 0)):.0f}m)"
            if r
            else ""
        )
        lines.append(
            f"- {v['id']} | {v['views']} views | {v['likes']} likes | {v['comments']} cmts{ret_str} | {v['title']}"
        )

    if report.get("traffic_sources"):
        lines.append("\nTop Traffic Sources:")
        for t in report["traffic_sources"][:5]:
            lines.append(f"- {t.get('insightTrafficSourceType')}: {t.get('views', 0)} views")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="QuantFlow FX YouTube Analytics Report")
    parser.add_argument("--days", type=int, default=28, help="Analytics lookback days (default: 28)")
    parser.add_argument("--telegram", action="store_true", help="Send summary to Admin Telegram")
    args = parser.parse_args()

    from core.marketing.social_autopublisher import _refresh_youtube_access_token

    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rt = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rt):
        print("ERROR: Missing YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN.")
        return 1

    acc = _refresh_youtube_access_token(cid, csec, rt)
    if not acc:
        print("ERROR: Failed to refresh YouTube access token.")
        return 1

    report = fetch_youtube_channel_report(acc, days=args.days)
    text = format_report_text(report)
    print(text)

    if args.telegram and report.get("ok"):
        from market_scanner import _safe_send_telegram_alert
        _safe_send_telegram_alert(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
