"""Atomic state persistence, post-mortem journals, Cloudflare KV sync, and Telegram alerts for PROP6."""

from __future__ import annotations

import csv
import fcntl
import json
import logging
import os
import tempfile
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List

from core.prop6.config import CRYPTO_KEYS, Prop6Config

logger = logging.getLogger("prop6.journal")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = REPO_ROOT / "data"
JOURNAL_DIR = REPO_ROOT / "journals" / "prop6"
STATE_FILE = DATA_DIR / "prop6_state.json"
LOCK_FILE = DATA_DIR / ".prop6_scanner.lock"
ACTIVE_FILE = JOURNAL_DIR / "active_trades.json"
CLOSED_FILE = JOURNAL_DIR / "closed_trades.json"
EQUITY_CSV = JOURNAL_DIR / "equity_curve.csv"
DECISION_LOG = JOURNAL_DIR / "decision_log.jsonl"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@contextmanager
def prop6_file_lock(lock_path: Path = LOCK_FILE) -> Iterator[None]:
    """Cross-process exclusive lock to prevent overlapping cron cycles from double-firing."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def load_prop6_state(path: Path = STATE_FILE) -> Dict[str, Any]:
    if not path.exists():
        return {"active_trades": {}, "closed_trades": [], "alerted_dates": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("active_trades", {})
            data.setdefault("closed_trades", [])
            data.setdefault("alerted_dates", [])
            return data
    except Exception as exc:
        logger.warning("Failed to parse %s (%s); starting fresh state.", path, exc)
    return {"active_trades": {}, "closed_trades": [], "alerted_dates": []}


def save_prop6_state_and_journals(
    state: Dict[str, Any],
    snapshot: Dict[str, Any],
    events: List[Dict[str, Any]],
    state_path: Path = STATE_FILE,
    journal_dir: Path = JOURNAL_DIR,
) -> None:
    """Persist full PROP6 state, active/closed trade ledgers, equity CSV, and decision audit log."""
    journal_dir.mkdir(parents=True, exist_ok=True)
    state["last_snapshot"] = snapshot
    state["updated_at_utc"] = snapshot["generated_at_utc"]
    # Bound decision/alert date memory cleanly
    state["alerted_dates"] = state.get("alerted_dates", [])[-90:]

    _atomic_write_text(state_path, json.dumps(state, indent=2))
    _atomic_write_text(journal_dir / "active_trades.json", json.dumps(state.get("active_trades", {}), indent=2))
    _atomic_write_text(journal_dir / "closed_trades.json", json.dumps(state.get("closed_trades", []), indent=2))

    # Append equity curve row once per completed as_of_date
    eq_csv = journal_dir / "equity_curve.csv"
    acct = state.get("account", {})
    as_of = snapshot["as_of_date"]
    existing_dates = set()
    if eq_csv.exists():
        with open(eq_csv, "r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                existing_dates.add(row.get("date", ""))
    if as_of not in existing_dates and acct:
        write_hdr = not eq_csv.exists()
        with open(eq_csv, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if write_hdr:
                w.writerow(["date", "equity_usd", "live_equity_usd", "stage", "status", "max_dd_pct", "open_count", "closed_count"])
            w.writerow([
                as_of,
                acct.get("equity_usd", 0.0),
                acct.get("live_equity_usd", acct.get("equity_usd", 0.0)),
                acct.get("stage", "STEP_1"),
                acct.get("status", "ACTIVE"),
                acct.get("max_dd_pct", 0.0),
                len(state.get("active_trades", {})),
                len(state.get("closed_trades", [])),
            ])

    # Append structured decision log line
    dec_fp = journal_dir / "decision_log.jsonl"
    entry = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "as_of_date": as_of,
        "execution_mode": snapshot["execution_mode"],
        "signals": {k: v["state"] for k, v in snapshot["signals"].items()},
        "events": [e["type"] + ":" + (e["trade"]["symbol"] if "trade" in e else "") for e in events],
    }
    with open(dec_fp, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def compute_prop6_stats(closed_trades: List[dict]) -> Dict[str, Any]:
    n = len(closed_trades)
    if n == 0:
        return {"n_closed": 0, "wins": 0, "losses": 0, "win_rate_pct": 0.0, "net_pnl_usd": 0.0, "profit_factor": 0.0}
    pnls = [float(t.get("net_pnl_usd", 0.0)) for t in closed_trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_w = sum(wins)
    gross_l = abs(sum(losses))
    pf = round(gross_w / gross_l, 2) if gross_l > 0 else (99.9 if gross_w > 0 else 0.0)
    return {
        "n_closed": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / n * 100.0, 1),
        "net_pnl_usd": round(sum(pnls), 2),
        "profit_factor": pf,
    }


def format_telegram_brief(snapshot: Dict[str, Any], state: Dict[str, Any]) -> str:
    """Format concise HTML Telegram brief for PROP6 ('The Prop-Firm All-Rounder')."""
    plan = snapshot["plans"][snapshot["primary_plan_key"]]
    acct = state.get("account", {})
    stats = compute_prop6_stats(state.get("closed_trades", []))
    sigs = snapshot["signals"]

    lines = [
        f"📡 <b>Daily Signals Brief</b> <i>({'Live Broker' if snapshot['execution_mode']=='LIVE_CTRADER' else 'Paper Auto'})</i>",
        f"📅 Date: <code>{snapshot['as_of_date']}</code> | Mode: <code>{snapshot['challenge'].upper()} / {snapshot['pace']}</code>",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for key in ("US500", "NAS100", "GER40", "JPN225"):
        s = sigs[key]
        icon = "🟢" if s["state"] == "LONG" else "⚪"
        lines.append(f"{icon} <b>{key}</b>: RSI(2)=<code>{s['rsi2']:.1f}</code> | Trend: <code>{s['dist_trend_pct']:+.1f}%</code> → <b>{s['state']}</b>")
    xg = sigs["XAUUSD"]
    lines.append(f"{'🟢' if xg['state']=='LONG' else '⚪'} <b>XAUUSD</b>: vs SMA200 <code>{xg['dist_trend_pct']:+.1f}%</code> → <b>{xg['state']}</b>")
    for ckey in CRYPTO_KEYS:
        if ckey in sigs:
            bt = sigs[ckey]
            lines.append(f"{'🟢' if bt['state']=='LONG' else '⚪'} <b>{ckey}</b>: <code>${bt['close']:,.0f}</code> vs SMA50 <code>${bt['sma_trend']:,.0f}</code> (vol <code>{bt['vol30_ann_pct']:.0f}%</code>) → <b>{bt['state']}</b>")
    lines.extend([
        "━━━━━━━━━━━━━━━━━━",
        f"💼 <b>Account ${plan['account_usd']:,.0f}</b> | Stage: <code>{acct.get('stage','STEP_1')}</code> | Status: <code>{acct.get('status','ACTIVE')}</code>",
        f"• Live Eq: <code>${acct.get('live_equity_usd', plan['account_usd']):,.2f}</code> | Max DD: <code>{acct.get('max_dd_pct', 0.0):.2f}%</code>",
        f"• Open Risk: <code>${plan['total_open_risk_usd']:,.2f}</code> (<code>{plan['total_open_risk_pct']:.2f}%</code>) | Guard: <code>{plan['guard_status']}</code>",
        f"• Closed: <code>{stats['n_closed']}</code> (WR <code>{stats['win_rate_pct']:.1f}%</code>, Net <code>${stats['net_pnl_usd']:+.2f}</code>)",
    ])
    return "\n".join(lines)


def format_event_alert(ev: Dict[str, Any], snapshot: Dict[str, Any]) -> str:
    etype = ev["type"]
    tr = ev.get("trade", {})
    plan = snapshot.get("plans", {}).get(snapshot.get("primary_plan_key", ""), {})
    acct_usd = float(plan.get("account_usd", 10000.0))
    mode_lbl = "Live Broker" if tr.get("mode") == "LIVE_CTRADER" else "Paper Auto"
    if etype == "ENTRY":
        exit_plain = (
            "Price closes back below its 50-day average (bot alerts you)"
            if tr.get("symbol") in CRYPTO_KEYS
            else (
                "Price closes back below its 200-day average (bot alerts you)"
                if tr.get("symbol") == "XAUUSD"
                else "Price closes back above its 5-day average (bot alerts you)"
            )
        )
        return (
            f"🟢 <b>BUY SIGNAL — {tr['cfd_name']}</b> <i>({mode_lbl})</i>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Account Balance:</b> <code>${acct_usd:,.0f}</code>\n"
            f"• <b>How Much to Buy:</b> <code>${tr['notional_usd']:,.2f}</code> (<code>{tr['target_wt_pct']:.1f}%</code> of account)\n"
            f"• <b>Entry Price:</b> <code>{tr['entry_price']:,.2f}</code>\n"
            f"• <b>Stop-Loss (SL):</b> <code>{tr['hard_sl']:,.2f}</code> (<code>-{tr['sl_pct']:.1f}%</code> price drop)\n"
            f"• <b>Worst Loss if SL Hits:</b> <code>${tr['risk_usd']:,.2f}</code> (<code>{tr['risk_pct']:.2f}%</code> of account)\n"
            f"• <b>Take-Profit (TP):</b> None — let winners run\n"
            f"• <b>When to Exit:</b> {exit_plain}"
        )
    if etype in ("EXIT", "HARD_SL_EXIT"):
        pnl = float(tr.get("net_pnl_usd", 0.0))
        if etype == "HARD_SL_EXIT":
            emoji, title = "🛑", "EXIT SIGNAL (STOP-LOSS HIT)"
        elif pnl > 0:
            emoji, title = "✅", "EXIT SIGNAL — PROFIT LOCKED"
        else:
            emoji, title = "🔴", "EXIT SIGNAL — CLOSE TRADE NOW"
        reason_plain = (
            "Price dropped to your Hard Stop-Loss."
            if etype == "HARD_SL_EXIT"
            else (
                "Daily close fell back below its 50-day average."
                if tr.get("symbol") in CRYPTO_KEYS
                else (
                    "Daily close fell back below its 200-day average."
                    if tr.get("symbol") == "XAUUSD"
                    else "Price bounced back above its 5-day average."
                )
            )
        )
        pnl = float(tr.get("net_pnl_usd", 0.0))
        return (
            f"{emoji} <b>{title} — {tr['cfd_name']}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Action:</b> Close your <code>{tr['cfd_name']}</code> BUY position now\n"
            f"• <b>Why Exit:</b> {reason_plain}\n"
            f"• <b>Entry Price:</b> <code>{tr['entry_price']:,.2f}</code>\n"
            f"• <b>Exit Price:</b> <code>{tr['exit_price']:,.2f}</code> (<code>{tr['return_pct']:+.2f}%</code> move)\n"
            f"• <b>Profit / Loss (after fees &amp; swap):</b> <b>{'+' if pnl >= 0 else ''}${pnl:,.2f}</b>"
        )
    return f"⚠️ <b>ACCOUNT ALERT:</b> <code>{etype}</code>"


def send_telegram_html(text: str, cfg: Prop6Config) -> bool:
    if not cfg.telegram_bot_token or not cfg.telegram_chat_id:
        return False
    url = f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage"
    body = json.dumps({
        "chat_id": cfg.telegram_chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; PROP6-Scanner/4.0)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        logger.warning("Telegram send failed: %s", exc)
        return False


def fetch_prop6_manual_equity(cfg: Prop6Config) -> float | None:
    """Pull owner's latest Telegram-set balance from Cloudflare KV so sizing always stays in sync."""
    if not cfg.worker_url or not cfg.worker_admin_secret:
        return None
    url = cfg.worker_url.rstrip("/") + "/export_prop6"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {cfg.worker_admin_secret}",
            "User-Agent": "Mozilla/5.0 (compatible; PROP6-Scanner/4.0)",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                raw = data.get("prop6_equity_override")
                if raw is not None:
                    val = float(raw)
                    if val > 0:
                        return val
    except Exception as exc:
        logger.debug("fetch_prop6_manual_equity skipped: %s", exc)
    return None


def sync_prop6_to_cloudflare(snapshot: Dict[str, Any], state: Dict[str, Any], cfg: Prop6Config) -> bool:
    """Push latest PROP6 snapshot, active/closed trades, and stats to Cloudflare Worker KV."""
    if not cfg.worker_url or not cfg.worker_admin_secret:
        return False
    url = cfg.worker_url.rstrip("/")
    payload = {
        "event": "sync_prop6",
        "prop6_state": {
            "version": cfg.strategy_version,
            "strategy_name": cfg.strategy_name,
            "as_of_date": snapshot["as_of_date"],
            "generated_at_utc": snapshot["generated_at_utc"],
            "execution_mode": snapshot["execution_mode"],
            "challenge": snapshot["challenge"],
            "pace": snapshot["pace"],
            "excluded": snapshot["excluded"],
            "tbill_ann_pct": snapshot["tbill_ann_pct"],
            "signals": snapshot["signals"],
            "plans": snapshot["plans"],
            "primary_plan_key": snapshot["primary_plan_key"],
            "account": state.get("account", {}),
            "active_trades": state.get("active_trades", {}),
            "closed_trades": state.get("closed_trades", [])[-100:],
            "stats": compute_prop6_stats(state.get("closed_trades", [])),
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg.worker_admin_secret}",
            "User-Agent": "Mozilla/5.0 (compatible; PROP6-Scanner/4.0)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        logger.warning("Cloudflare KV sync_prop6 failed: %s", exc)
        return False
