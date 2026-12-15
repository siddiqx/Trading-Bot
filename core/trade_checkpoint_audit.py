"""
Automated 25-Trade Performance & Regime Checkpoint Audit Engine
===============================================================
Evaluates completed trades automatically every 25 valid executions (#25, #50, #75, ...)
to provide early regime-health diagnostics, drawdown safety warnings, and pair/hour attribution
before prolonged drawdowns threaten prop firm equity rules.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.config import PROP_FIRM_RISK_PCT
from core.persistence import atomic_write_json, atomic_write_text

logger = logging.getLogger("CheckpointAudit")

BASE_DIR = Path(__file__).resolve().parent.parent
CHECKPOINT_INTERVAL: int = 25
CHECKPOINT_JSON_DIR = BASE_DIR / "data" / "patterns" / "checkpoints"
CHECKPOINT_MD_DIR = BASE_DIR / "journals" / "checkpoints"

_EXCLUDED_OUTCOMES = {"CANCELLED", "CANCELED", "SKIPPED", "REJECTED"}


def filter_valid_completed_trades(completed_trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return executed completed trades sorted chronologically, excluding cancelled/skipped & duplicate entries."""
    valid: List[Dict[str, Any]] = []
    seen_ids = set()
    for tr in (completed_trades or []):
        if not isinstance(tr, dict):
            continue
        if str(tr.get("outcome") or "").upper() in _EXCLUDED_OUTCOMES:
            continue
        tid = str(tr.get("trade_id") or "").strip()
        if tid:
            if tid in seen_ids:
                continue
            seen_ids.add(tid)
        valid.append(tr)
    valid.sort(key=lambda t: str(t.get("closed_at") or t.get("opened_at") or t.get("time") or ""))
    return valid


def _extract_trade_r(tr: Dict[str, Any]) -> float:
    for key in ("realized_r", "r_multiple"):
        raw = tr.get(key)
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    outcome = str(tr.get("outcome") or "").upper()
    if outcome == "WIN":
        try:
            return float(tr.get("rr") or 1.59)
        except (TypeError, ValueError):
            return 1.59
    if outcome == "LOSS":
        return -1.0
    return 0.0


def _extract_trade_pips(tr: Dict[str, Any]) -> float:
    raw = tr.get("realized_pips")
    if raw is not None:
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    try:
        sl_pips = float(tr.get("sl_pips") or 22.0)
        return round(_extract_trade_r(tr) * sl_pips, 1)
    except (TypeError, ValueError):
        return 0.0


def _extract_entry_hour(tr: Dict[str, Any]) -> str:
    ts_raw = str(tr.get("opened_at") or tr.get("filled_at") or tr.get("time") or "").strip()
    if not ts_raw:
        return "UNKNOWN"
    try:
        dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        return f"{dt.astimezone(timezone.utc).hour:02d}:00"
    except Exception:
        return "UNKNOWN"


def compute_trade_block_metrics(
    trades: List[Dict[str, Any]],
    risk_pct: float = PROP_FIRM_RISK_PCT,
) -> Dict[str, Any]:
    """Compute quantitative performance, drawdown, and attribution metrics for a slice of trades."""
    n = len(trades)
    if n == 0:
        return {
            "count": 0,
            "wins": 0,
            "losses": 0,
            "other": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "net_r": 0.0,
            "net_pips": 0.0,
            "expectancy_r": 0.0,
            "max_dd_r": 0.0,
            "max_dd_pct": 0.0,
            "max_loss_streak": 0,
            "by_pair": {},
            "by_hour": {},
            "by_strategy": {},
        }

    wins = losses = other = 0
    gross_win_r = 0.0
    gross_loss_r = 0.0
    net_r = 0.0
    net_pips = 0.0
    cum_r = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    cur_loss_streak = 0
    max_loss_streak = 0

    by_pair: Dict[str, Dict[str, Any]] = {}
    by_hour: Dict[str, Dict[str, Any]] = {}
    by_strategy: Dict[str, Dict[str, Any]] = {}

    for tr in trades:
        r_val = _extract_trade_r(tr)
        pips_val = _extract_trade_pips(tr)
        outcome = str(tr.get("outcome") or "").upper()

        if outcome == "WIN" or (outcome not in ("LOSS", "BE") and r_val > 0.0):
            wins += 1
            cur_loss_streak = 0
        elif outcome == "LOSS" or (outcome not in ("WIN", "BE") and r_val < 0.0):
            losses += 1
            cur_loss_streak += 1
            max_loss_streak = max(max_loss_streak, cur_loss_streak)
        else:
            other += 1
            cur_loss_streak = 0

        if r_val > 0:
            gross_win_r += r_val
        elif r_val < 0:
            gross_loss_r += abs(r_val)

        net_r += r_val
        net_pips += pips_val
        cum_r += r_val
        peak_r = max(peak_r, cum_r)
        max_dd_r = max(max_dd_r, peak_r - cum_r)

        pair = str(tr.get("pair") or tr.get("symbol") or "UNKNOWN").upper()
        hr = _extract_entry_hour(tr)
        strat = str(tr.get("strategy_type") or "CANONICAL").upper()

        for bucket_map, key in ((by_pair, pair), (by_hour, hr), (by_strategy, strat)):
            entry = bucket_map.setdefault(key, {"count": 0, "wins": 0, "losses": 0, "net_r": 0.0})
            entry["count"] += 1
            if outcome == "WIN" or r_val > 0:
                entry["wins"] += 1
            elif outcome == "LOSS" or r_val < 0:
                entry["losses"] += 1
            entry["net_r"] = round(entry["net_r"] + r_val, 2)

    pf = round(gross_win_r / gross_loss_r, 2) if gross_loss_r > 0 else (99.9 if gross_win_r > 0 else 0.0)
    win_rate = round((wins / n) * 100.0, 1)

    return {
        "count": n,
        "wins": wins,
        "losses": losses,
        "other": other,
        "win_rate_pct": win_rate,
        "profit_factor": pf,
        "net_r": round(net_r, 2),
        "net_pips": round(net_pips, 1),
        "expectancy_r": round(net_r / n, 3),
        "max_dd_r": round(max_dd_r, 2),
        "max_dd_pct": round(max_dd_r * float(risk_pct), 2),
        "max_loss_streak": max_loss_streak,
        "by_pair": dict(sorted(by_pair.items(), key=lambda x: x[1]["net_r"], reverse=True)),
        "by_hour": dict(sorted(by_hour.items())),
        "by_strategy": dict(sorted(by_strategy.items(), key=lambda x: x[1]["net_r"], reverse=True)),
    }


def evaluate_regime_health(block_metrics: Dict[str, Any]) -> Tuple[str, List[str]]:
    """Classify block regime health and produce actionable diagnostic callouts."""
    pf = float(block_metrics.get("profit_factor", 0.0))
    net_r = float(block_metrics.get("net_r", 0.0))
    max_dd_pct = float(block_metrics.get("max_dd_pct", 0.0))
    notes: List[str] = []

    if net_r <= -5.0 or pf < 0.90 or max_dd_pct >= 6.0:
        status = "ACTION_REQUIRED"
        notes.append(
            f"Block drawdown/expectancy warning (PF {pf:.2f}, {net_r:+.2f}R, {max_dd_pct:.2f}% est. DD). "
            "Pause scaling and inspect losing drivers before risking more capital."
        )
    elif pf < 1.15 or net_r < 0:
        status = "WATCH"
        notes.append(
            f"Borderline block expectancy (PF {pf:.2f}, {net_r:+.2f}R). "
            "Maintain conservative 0.75% risk and monitor next 25 trades."
        )
    else:
        status = "HEALTHY"
        notes.append(
            f"Strong positive block expectancy (PF {pf:.2f}, {net_r:+.2f}R, {block_metrics.get('win_rate_pct', 0.0):.1f}% WR)."
        )

    for pair, stats in (block_metrics.get("by_pair") or {}).items():
        if stats["count"] >= 4 and stats["net_r"] <= -3.0:
            notes.append(f"Pair drag: {pair} lost {stats['net_r']:+.2f}R across {stats['count']} trades.")

    for hr, stats in (block_metrics.get("by_hour") or {}).items():
        if stats["count"] >= 4 and stats["net_r"] <= -3.0:
            notes.append(f"Hour drag: {hr} UTC lost {stats['net_r']:+.2f}R across {stats['count']} trades.")

    return status, notes


def build_checkpoint_report(
    valid_trades: List[Dict[str, Any]],
    checkpoint_num: int,
    checkpoint_size: int = CHECKPOINT_INTERVAL,
    risk_pct: float = PROP_FIRM_RISK_PCT,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Build structured JSON payload, Markdown journal, and Telegram HTML alert for a 25-trade milestone."""
    dt = now_utc or datetime.now(timezone.utc)
    block_start_idx = max(0, checkpoint_num - checkpoint_size)
    block_trades = valid_trades[block_start_idx:checkpoint_num]
    cum_trades = valid_trades[:checkpoint_num]

    block_m = compute_trade_block_metrics(block_trades, risk_pct=risk_pct)
    cum_m = compute_trade_block_metrics(cum_trades, risk_pct=risk_pct)
    status, diagnostics = evaluate_regime_health(block_m)

    return {
        "checkpoint": checkpoint_num,
        "block_range": f"#{block_start_idx + 1}–#{checkpoint_num}",
        "generated_at_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "risk_pct_reference": float(risk_pct),
        "regime_status": status,
        "diagnostics": diagnostics,
        "block": block_m,
        "cumulative": cum_m,
    }


def render_checkpoint_markdown(report: Dict[str, Any]) -> str:
    """Format checkpoint audit report as clean Markdown for journals/checkpoints/."""
    b = report["block"]
    c = report["cumulative"]
    lines = [
        f"# QuantFlow 25-Trade Auto-Analysis · Checkpoint #{report['checkpoint']:03d}",
        "",
        f"- **Block Evaluated:** Trades `{report['block_range']}`",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Regime Health:** **{report['regime_status']}**",
        f"- **Reference Risk/Trade:** `{report['risk_pct_reference']:.2f}%`",
        "",
        "## Block vs Cumulative Summary",
        "",
        "| Metric | This 25-Trade Block | Cumulative Lifetime |",
        "| :--- | :---: | :---: |",
        f"| **Executed Trades** | `{b['count']}` | `{c['count']}` |",
        f"| **W / L / Other** | `{b['wins']} / {b['losses']} / {b['other']}` | `{c['wins']} / {c['losses']} / {c['other']}` |",
        f"| **Win Rate** | **{b['win_rate_pct']:.1f}%** | **{c['win_rate_pct']:.1f}%** |",
        f"| **Profit Factor** | `{b['profit_factor']:.2f}` | `{c['profit_factor']:.2f}` |",
        f"| **Net R / Pips** | `{b['net_r']:+.2f}R` (`{b['net_pips']:+.1f}p`) | `{c['net_r']:+.2f}R` (`{c['net_pips']:+.1f}p`) |",
        f"| **Expectancy** | `{b['expectancy_r']:+.3f}R/trade` | `{c['expectancy_r']:+.3f}R/trade` |",
        f"| **Max Drawdown** | `{b['max_dd_r']:.2f}R` (~`{b['max_dd_pct']:.2f}%`) | `{c['max_dd_r']:.2f}R` (~`{c['max_dd_pct']:.2f}%`) |",
        f"| **Max Loss Streak** | `{b['max_loss_streak']}` | `{c['max_loss_streak']}` |",
        "",
        "## Pair Attribution (Block)",
        "",
        "| Pair | Trades | Wins | Losses | Net R |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for pair, ps in (b.get("by_pair") or {}).items():
        lines.append(f"| **{pair}** | `{ps['count']}` | `{ps['wins']}` | `{ps['losses']}` | `{ps['net_r']:+.2f}R` |")

    lines.extend(["", "## Diagnostic Findings & Action Items", ""])
    for note in report.get("diagnostics", []):
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def render_checkpoint_telegram_html(report: Dict[str, Any]) -> str:
    """Format concise private Telegram HTML alert for every 25-trade checkpoint."""
    b = report["block"]
    c = report["cumulative"]
    status = report["regime_status"]
    badge = "🟢" if status == "HEALTHY" else ("🟡" if status == "WATCH" else "🔴")
    pair_lines = ", ".join(
        f"{p} {s['net_r']:+.1f}R" for p, s in (b.get("by_pair") or {}).items()
    ) or "N/A"
    diag_text = "\n".join(f"• {d}" for d in report.get("diagnostics", [])[:3])

    return (
        f"{badge} <b>AUTO 25-TRADE CHECKPOINT #{report['checkpoint']}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Block ({report['block_range']}):</b> <b>{b['wins']}W / {b['losses']}L</b> (<code>{b['win_rate_pct']:.1f}% WR</code>)\n"
        f"• <b>Block PF / Net R:</b> <code>PF {b['profit_factor']:.2f}</code> · <b>{b['net_r']:+.2f}R</b> (<code>{b['net_pips']:+.1f}p</code>)\n"
        f"• <b>Block Max DD:</b> <code>{b['max_dd_r']:.2f}R</code> (<code>~{b['max_dd_pct']:.2f}%</code> @ {report['risk_pct_reference']:.2f}%)\n"
        f"• <b>Pairs:</b> <code>{pair_lines}</code>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>Cumulative ({c['count']} trades):</b> <code>{c['win_rate_pct']:.1f}% WR</code> · <code>PF {c['profit_factor']:.2f}</code> · <b>{c['net_r']:+.2f}R</b>\n"
        f"🔍 <b>Regime ({status}):</b>\n{diag_text}"
    )


def check_and_run_checkpoint_audit(
    state: Dict[str, Any],
    records: Dict[str, Any],
    send_alert_fn: Optional[Callable[[str], Any]] = None,
    save_state_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    checkpoint_size: int = CHECKPOINT_INTERVAL,
    risk_pct: float = PROP_FIRM_RISK_PCT,
    json_dir: Path = CHECKPOINT_JSON_DIR,
    md_dir: Path = CHECKPOINT_MD_DIR,
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """
    Idempotently run and persist 25-trade performance checkpoint audits whenever completed trades
    cross a new multiple of `checkpoint_size`.
    """
    if not isinstance(state, dict) or not isinstance(records, dict):
        return []
    valid_trades = filter_valid_completed_trades(records.get("completed_trades", []))
    total_valid = len(valid_trades)
    if checkpoint_size < 1 or total_valid < checkpoint_size:
        return []

    last_audited = int(state.get("last_audit_trade_count", 0) or 0)
    latest_milestone = (total_valid // checkpoint_size) * checkpoint_size
    if latest_milestone <= last_audited:
        return []

    first_pending = ((last_audited // checkpoint_size) + 1) * checkpoint_size
    reports: List[Dict[str, Any]] = []

    for cp in range(first_pending, latest_milestone + 1, checkpoint_size):
        report = build_checkpoint_report(
            valid_trades=valid_trades,
            checkpoint_num=cp,
            checkpoint_size=checkpoint_size,
            risk_pct=risk_pct,
            now_utc=now_utc,
        )
        json_path = Path(json_dir) / f"checkpoint_{cp:03d}.json"
        md_path = Path(md_dir) / f"checkpoint_{cp:03d}_trades.md"
        atomic_write_json(json_path, report, indent=2)
        atomic_write_text(md_path, render_checkpoint_markdown(report), encoding="utf-8")
        logger.info(
            f"[Checkpoint Audit #{cp}] Saved report ({report['regime_status']}: "
            f"PF {report['block']['profit_factor']:.2f}, {report['block']['net_r']:+.2f}R)."
        )

        if send_alert_fn is not None:
            try:
                send_alert_fn(render_checkpoint_telegram_html(report))
            except Exception as exc:
                logger.warning(f"Checkpoint Telegram alert failed: {exc}")

        state["last_audit_trade_count"] = cp
        if save_state_fn is not None:
            try:
                save_state_fn(state)
            except Exception as exc:
                logger.warning(f"Checkpoint state persistence warning: {exc}")

        reports.append(report)

    return reports
