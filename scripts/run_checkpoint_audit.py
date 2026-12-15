#!/usr/bin/env python3
"""On-demand status & 25-trade checkpoint audit runner."""

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import PROP_FIRM_RISK_PCT
from core.trade_checkpoint_audit import (
    CHECKPOINT_INTERVAL,
    check_and_run_checkpoint_audit,
    compute_trade_block_metrics,
    evaluate_regime_health,
    filter_valid_completed_trades,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect progress or execute 25-trade checkpoint audits.")
    parser.add_argument("--write", action="store_true", help="Persist any completed 25-trade checkpoint files.")
    parser.add_argument("--records", default=str(ROOT_DIR / "trade_records.json"), help="Path to trade_records.json")
    parser.add_argument("--state", default=str(ROOT_DIR / "market_scanner_state.json"), help="Path to state JSON")
    args = parser.parse_args()

    with open(args.records, "r", encoding="utf-8") as f:
        records = json.load(f)
    state = {}
    if Path(args.state).exists():
        with open(args.state, "r", encoding="utf-8") as f:
            state = json.load(f)

    valid = filter_valid_completed_trades(records.get("completed_trades", []))
    total = len(valid)
    last_cp = int(state.get("last_audit_trade_count", 0) or 0)
    next_cp = ((total // CHECKPOINT_INTERVAL) + 1) * CHECKPOINT_INTERVAL

    print(f"Executed Valid Trades: {total} | Last Audited Milestone: #{last_cp} | Next Auto-Audit: #{next_cp} ({next_cp - total} trades away)")
    if total > 0:
        cum = compute_trade_block_metrics(valid, risk_pct=PROP_FIRM_RISK_PCT)
        status, notes = evaluate_regime_health(cum)
        print(f"Current Live Cumulative ({cum['count']} trades): WR={cum['win_rate_pct']:.1f}% | PF={cum['profit_factor']:.2f} | Net={cum['net_r']:+.2f}R ({cum['net_pips']:+.1f}p) | MaxDD={cum['max_dd_r']:.2f}R | Regime={status}")
        for note in notes:
            print(f"  - {note}")

    if args.write:
        reports = check_and_run_checkpoint_audit(state, records)
        print(f"Generated {len(reports)} new checkpoint report(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
