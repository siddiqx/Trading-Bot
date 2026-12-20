#!/usr/bin/env python3
"""
PROP6 ('The Prop-Firm All-Rounder') Production Market Scanner & Auto-Trader.

Universal CFD Prop Universe: US500, NAS100, GER40, JPN225, XAUUSD, BTCUSD
  - Safe default: ENABLE_CTRADER_EXECUTION=false -> automated PAPER trading + full journals + KV sync
  - Live routing: ENABLE_CTRADER_EXECUTION=true (requires verified credentials + static proxy)
  - Legacy v3.3.0 CCRS remains untouched in market_scanner.py & archives/legacy_v330_backup_20261220/
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone

from core.prop6.config import Prop6Config
from core.prop6.executor import execute_ctrader_prop6_sync
from core.prop6.journal import (
    fetch_prop6_manual_equity,
    format_event_alert,
    format_telegram_brief,
    load_prop6_state,
    prop6_file_lock,
    save_prop6_state_and_journals,
    send_telegram_html,
    sync_prop6_to_cloudflare,
)
from core.prop6.strategy import evaluate_prop6_signals, fetch_all_prop6_data

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("prop6_scanner")


def run_scan_cycle(cfg: Prop6Config, dry_run: bool = False, force_brief: bool = False) -> dict:
    with prop6_file_lock():
        if not dry_run:
            override_eq = fetch_prop6_manual_equity(cfg)
            if override_eq is not None and override_eq > 0:
                cfg = replace(cfg, account_equity=override_eq, initial_balance=override_eq)
        logger.info(
            "Running PROP6 scan | challenge=%s pace=%s eq=%.2f exec=%s excluded=%s",
            cfg.challenge, cfg.pace, cfg.account_equity,
            "LIVE_CTRADER" if cfg.enable_ctrader_execution else "PAPER_AUTO",
            sorted(cfg.excluded_symbols),
        )
        data_map = fetch_all_prop6_data(days_back=420)
        snapshot = evaluate_prop6_signals(data_map, cfg)
        state = load_prop6_state()
        # Self-heal legacy bug where mismatched INITIAL_BALANCE=5000 vs $10,000 falsely marked account FUNDED with 0 closed trades
        acct = state.get("account")
        if isinstance(acct, dict) and acct.get("status") == "PASSED" and len(state.get("closed_trades", [])) == 0 and not state.get("active_trades"):
            acct["init_usd"] = cfg.account_equity
            acct["equity_usd"] = cfg.account_equity
            acct["live_equity_usd"] = cfg.account_equity
            acct["peak_usd"] = cfg.account_equity
            acct["stage"] = "STEP_1"
            acct["status"] = "ACTIVE"
            acct["max_dd_pct"] = 0.0
        events = execute_ctrader_prop6_sync(snapshot, data_map, state, cfg)

        brief_html = format_telegram_brief(snapshot, state)
        print(brief_html.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "").replace("<code>", "").replace("</code>", ""))

        if not dry_run:
            save_prop6_state_and_journals(state, snapshot, events)
            kv_ok = sync_prop6_to_cloudflare(snapshot, state, cfg)
            logger.info("State saved. Events=%d | KV sync=%s", len(events), "OK" if kv_ok else "SKIPPED/FAIL")

            for ev in events:
                send_telegram_html(format_event_alert(ev, snapshot), cfg)

            today_key = snapshot["as_of_date"]
            now_h = datetime.now(timezone.utc).hour
            if force_brief or (now_h == cfg.daily_brief_hour_utc and today_key not in state.get("alerted_dates", [])):
                if send_telegram_html(brief_html, cfg):
                    state.setdefault("alerted_dates", []).append(today_key)
                    save_prop6_state_and_journals(state, snapshot, [])
        else:
            logger.info("Dry-run complete (no state saved, no alerts sent). Events=%d", len(events))

        return {"snapshot": snapshot, "events": events, "account": state.get("account", {})}


def main() -> int:
    parser = argparse.ArgumentParser(description="PROP6 ('The Prop-Firm All-Rounder') Scanner")
    parser.add_argument("--dry-run", action="store_true", help="Compute signals without saving state or sending alerts")
    parser.add_argument("--daily-brief", action="store_true", help="Force sending the daily Telegram brief")
    parser.add_argument("--challenge", choices=["1step", "2step"], default=None)
    parser.add_argument("--pace", choices=["standard", "medfast"], default=None)
    parser.add_argument("--exclude", type=str, default=None, help="Comma-separated symbols to exclude (e.g. BTCUSD,JPN225)")
    parser.add_argument("--account-size", type=float, default=None)
    parser.add_argument("--loop", action="store_true", help="Run continuously every 15 minutes")
    parser.add_argument("--test", action="store_true", help="Send a test alert to Telegram")
    args = parser.parse_args()

    cfg = Prop6Config.from_env()
    if args.challenge:
        cfg = replace(cfg, challenge=args.challenge)
    if args.pace:
        cfg = replace(cfg, pace=args.pace)
    if args.exclude is not None:
        cfg = replace(cfg, excluded_symbols=frozenset(x.strip().upper() for x in args.exclude.split(",") if x.strip()))
    if args.account_size and args.account_size > 0:
        cfg = replace(cfg, account_equity=args.account_size, initial_balance=args.account_size)

    if args.test:
        data_map = fetch_all_prop6_data(days_back=420)
        snapshot = evaluate_prop6_signals(data_map, cfg)
        state = load_prop6_state()
        ok = send_telegram_html(format_telegram_brief(snapshot, state), cfg)
        logger.info("PROP6 live test brief sent=%s (8 markets, as_of=%s)", ok, snapshot["as_of_date"])
        return 0 if ok else 1

    if args.loop:
        while True:
            try:
                run_scan_cycle(cfg, dry_run=args.dry_run, force_brief=False)
            except Exception as exc:
                logger.exception("PROP6 cycle failed: %s", exc)
            time.sleep(900)

    run_scan_cycle(cfg, dry_run=args.dry_run, force_brief=args.daily_brief)
    return 0


if __name__ == "__main__":
    sys.exit(main())
