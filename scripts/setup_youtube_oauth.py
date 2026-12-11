#!/usr/bin/env python3
"""
One-time YouTube Data API v3 OAuth2 Refresh Token Setup & Verification Helper.

Usage:
  1. Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in .env (or pass via env).
  2. Run:
       .venv_linux/bin/python scripts/setup_youtube_oauth.py
  3. Authorize your YouTube channel in the browser. The local callback server
     captures the code and prints your YOUTUBE_REFRESH_TOKEN.
  4. Verify an existing refresh token without uploading:
       .venv_linux/bin/python scripts/setup_youtube_oauth.py --verify
"""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Dict, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
except Exception:
    pass

YOUTUBE_UPLOAD_SCOPE = (
    "https://www.googleapis.com/auth/youtube.upload "
    "https://www.googleapis.com/auth/youtube.force-ssl "
    "https://www.googleapis.com/auth/yt-analytics.readonly"
)
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/callback"


def build_youtube_auth_url(
    client_id: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    scope: str = YOUTUBE_UPLOAD_SCOPE,
) -> str:
    """Builds the Google OAuth2 offline consent URL for YouTube Shorts uploads."""
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": scope,
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return f"https://accounts.google.com/o/oauth2/v2/auth?{params}"


def exchange_code_for_tokens(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
) -> Dict[str, str]:
    """Exchanges an OAuth2 authorization code for access and refresh tokens."""
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code.strip(),
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _wait_for_callback_code(port: int = 8765) -> Optional[str]:
    captured: Dict[str, Optional[str]] = {"code": None, "error": None}

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            captured["code"] = qs.get("code", [None])[0]
            captured["error"] = qs.get("error", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = (
                "<h2>Authorization received. You can close this tab and return to the terminal.</h2>"
                if captured["code"]
                else f"<h2>Authorization failed: {captured['error']}</h2>"
            )
            self.wfile.write(msg.encode("utf-8"))

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", port), _Handler)
    server.handle_request()
    server.server_close()
    if captured["error"]:
        raise RuntimeError(f"OAuth authorization error: {captured['error']}")
    return captured["code"]


def main() -> int:
    parser = argparse.ArgumentParser(description="YouTube Data API v3 OAuth2 Setup Helper")
    parser.add_argument("--verify", action="store_true", help="Verify existing YOUTUBE_REFRESH_TOKEN")
    parser.add_argument("--code", type=str, default=None, help="Manual OAuth code (headless fallback)")
    parser.add_argument("--port", type=int, default=8765, help="Local callback port (default: 8765)")
    args = parser.parse_args()

    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()

    if not client_id or not client_secret:
        print("ERROR: Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in your environment/.env first.")
        return 1

    if args.verify:
        refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
        if not refresh_token:
            print("ERROR: YOUTUBE_REFRESH_TOKEN is not set.")
            return 1
        from core.marketing.social_autopublisher import _refresh_youtube_access_token

        try:
            token = _refresh_youtube_access_token(client_id, client_secret, refresh_token)
        except Exception as exc:
            print(f"ERROR: Token refresh failed ({exc}). Re-authorize using scripts/setup_youtube_oauth.py.")
            return 1
        if token:
            print("OK: YouTube OAuth refresh token verified successfully.")
            return 0
        print("ERROR: Failed to refresh YouTube access token.")
        return 1

    redirect_uri = f"http://127.0.0.1:{args.port}/callback"
    auth_url = build_youtube_auth_url(client_id, redirect_uri=redirect_uri)
    print("\n1. Open this URL in your browser and authorize your YouTube channel:\n")
    print(auth_url)
    print("\nWaiting for OAuth callback on", redirect_uri, "...\n")

    code = args.code or _wait_for_callback_code(port=args.port)
    if not code:
        print("ERROR: No authorization code received.")
        return 1

    tokens = exchange_code_for_tokens(client_id, client_secret, code, redirect_uri=redirect_uri)
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        print("ERROR: Google did not return a refresh_token. Ensure prompt=consent and a Desktop/Web OAuth client.")
        return 1

    print("SUCCESS! Add these to your .env and GitHub Repository Secrets:")
    print("  YOUTUBE_REFRESH_TOKEN=<printed below — keep secret!>")
    print(f"\n{refresh_token}\n")
    print("Then test with:")
    print("  .venv_linux/bin/python scripts/setup_youtube_oauth.py --verify")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
