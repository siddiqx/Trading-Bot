"""Auto-trading executor for PROP6: safe Paper Auto-Trader + optional cTrader CFD adapter."""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from core.prop6.config import PROP6_INSTRUMENTS, Prop6Config

logger = logging.getLogger("prop6.executor")


def resolve_ctrader_prop6_symbol(symbol_key: str, symbol_map: Dict[str, int]) -> Tuple[Optional[str], Optional[int]]:
    """Match a PROP6 key to an actual broker symbol name/ID using normalized alias lookup."""
    aliases = PROP6_INSTRUMENTS.get(symbol_key, {}).get("aliases", (symbol_key,))
    upper_map = {k.upper().replace("/", "").replace("_", ""): (k, v) for k, v in symbol_map.items()}
    for alias in aliases:
        norm = alias.upper().replace("/", "").replace("_", "")
        if norm in upper_map:
            return upper_map[norm]
    # Soft substring fallback for broker suffixes like US500.r or BTCUSDm
    for alias in aliases:
        norm = alias.upper().replace("/", "").replace("_", "")
        for u_key, orig_pair in upper_map.items():
            if u_key.startswith(norm) and len(u_key) <= len(norm) + 4:
                return orig_pair
    return None, None


def compute_safe_broker_lots(
    notional_usd: float,
    price: float,
    sl_pct: float,
    account_usd: float,
    max_risk_per_pos_pct: float,
    contract_size: float = 1.0,
    min_lot: float = 0.01,
    lot_step: float = 0.01,
) -> Tuple[float, str]:
    """
    Floor-truncate lot size to lot_step.
    Refuses to round UP if min_lot would push single-position risk above max_risk_per_pos_pct!
    """
    if price <= 0 or contract_size <= 0 or lot_step <= 0 or notional_usd <= 0:
        return 0.0, "INVALID_INPUT"
    raw_lots = notional_usd / (price * contract_size)
    steps = math.floor((raw_lots + 1e-12) / lot_step)
    lots = round(steps * lot_step, 6)
    if lots < min_lot:
        min_notional = min_lot * price * contract_size
        min_risk_pct = (min_notional * (sl_pct / 100.0)) / account_usd * 100.0
        if min_risk_pct > max_risk_per_pos_pct:
            return 0.0, f"SKIPPED_LOT_TOO_LARGE (min {min_lot} risks {min_risk_pct:.2f}% > {max_risk_per_pos_pct:.2f}%)"
        return min_lot, "FLOOR_TO_MIN_SAFE"
    return lots, "OK"


def _apply_paper_swaps_and_stops(
    active: Dict[str, dict],
    closed: List[dict],
    snapshot: Dict[str, Any],
    data_map: Dict[str, pd.DataFrame],
    account_state: Dict[str, Any],
    now_iso: str,
) -> List[Dict[str, Any]]:
    """Accrue daily CFD overnight swap drag and check intraday hard SL hits on completed D1 bars."""
    events: List[Dict[str, Any]] = []
    as_of = snapshot["as_of_date"]
    last_swap_date = account_state.get("last_swap_date") or as_of
    days_elapsed = max(0, (pd.Timestamp(as_of) - pd.Timestamp(last_swap_date)).days)

    if days_elapsed > 0:
        for key, pos in list(active.items()):
            swap_ann = PROP6_INSTRUMENTS[key]["swap_ann_pct"] / 100.0
            swap_usd = pos["notional_usd"] * swap_ann * (days_elapsed / 365.0)
            pos["swap_usd"] = round(pos.get("swap_usd", 0.0) + swap_usd, 4)
            account_state["equity_usd"] = round(account_state["equity_usd"] - swap_usd, 2)
        account_state["last_swap_date"] = as_of

    # Hard protective SL check against completed daily low (only on bars AFTER entry_date)
    for key, pos in list(active.items()):
        df = data_map.get(key)
        if df is None or df.empty:
            continue
        last_bar_date = str(pd.Timestamp(df["date"].iloc[-1]).date())
        if last_bar_date <= pos.get("entry_date", ""):
            continue
        bar_low = float(df["low"].iloc[-1]) if "low" in df.columns else float(df["close"].iloc[-1])
        hard_sl = float(pos["hard_sl"])
        if bar_low <= hard_sl:
            exit_px = hard_sl
            cost_bps = PROP6_INSTRUMENTS[key]["rt_cost_bps"]
            gross_pnl = pos["notional_usd"] * (exit_px / pos["entry_price"] - 1.0)
            cost_usd = pos["notional_usd"] * (cost_bps / 10000.0)
            swap_usd = float(pos.get("swap_usd", 0.0))
            net_pnl = gross_pnl - cost_usd - swap_usd
            trade = {
                **pos,
                "exit_date": last_bar_date,
                "exit_time_utc": now_iso,
                "exit_price": round(exit_px, 4),
                "exit_reason": "HARD_SL",
                "gross_pnl_usd": round(gross_pnl, 2),
                "cost_usd": round(cost_usd, 2),
                "net_pnl_usd": round(net_pnl, 2),
                "return_pct": round((exit_px / pos["entry_price"] - 1.0) * 100.0, 2),
                "status": "CLOSED",
            }
            closed.append(trade)
            del active[key]
            account_state["equity_usd"] = round(account_state["equity_usd"] + gross_pnl - cost_usd, 2)
            events.append({"type": "HARD_SL_EXIT", "trade": trade})

    return events


def run_paper_auto_execution(
    snapshot: Dict[str, Any],
    data_map: Dict[str, pd.DataFrame],
    state: Dict[str, Any],
    cfg: Prop6Config,
) -> List[Dict[str, Any]]:
    """
    Reconcile virtual paper positions against latest completed-bar PROP6 targets.
    Mirrors live broker execution identically: entries, hard SLs, signal exits, swaps, and DD guards.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    as_of = snapshot["as_of_date"]
    active: Dict[str, dict] = state.setdefault("active_trades", {})
    closed: List[dict] = state.setdefault("closed_trades", [])
    acct: Dict[str, Any] = state.setdefault("account", {
        "init_usd": cfg.initial_balance,
        "equity_usd": cfg.account_equity,
        "peak_usd": cfg.account_equity,
        "day_start_date": as_of,
        "day_start_equity_usd": cfg.account_equity,
        "max_dd_pct": 0.0,
        "stage": "STEP_1",
        "status": "ACTIVE",
        "last_swap_date": as_of,
    })

    if acct["day_start_date"] != as_of:
        acct["day_start_date"] = as_of
        acct["day_start_equity_usd"] = acct["equity_usd"]

    events = _apply_paper_swaps_and_stops(active, closed, snapshot, data_map, acct, now_iso)
    plan = snapshot["plans"][snapshot["primary_plan_key"]]
    targets = {p["symbol"]: p for p in plan["positions"]}

    # 1. Close any open position whose signal flipped to FLAT
    for key, pos in list(active.items()):
        tgt = targets.get(key)
        if tgt is None or not tgt["active"]:
            exit_px = float(snapshot["signals"][key]["raw_close"])
            cost_bps = PROP6_INSTRUMENTS[key]["rt_cost_bps"]
            gross_pnl = pos["notional_usd"] * (exit_px / pos["entry_price"] - 1.0)
            cost_usd = pos["notional_usd"] * (cost_bps / 10000.0)
            swap_usd = float(pos.get("swap_usd", 0.0))
            net_pnl = gross_pnl - cost_usd - swap_usd
            reason = "SIGNAL_EXIT"
            trade = {
                **pos,
                "exit_date": as_of,
                "exit_time_utc": now_iso,
                "exit_price": round(exit_px, 4),
                "exit_reason": reason,
                "gross_pnl_usd": round(gross_pnl, 2),
                "cost_usd": round(cost_usd, 2),
                "net_pnl_usd": round(net_pnl, 2),
                "return_pct": round((exit_px / pos["entry_price"] - 1.0) * 100.0, 2),
                "status": "CLOSED",
            }
            closed.append(trade)
            del active[key]
            acct["equity_usd"] = round(acct["equity_usd"] + gross_pnl - cost_usd, 2)
            events.append({"type": "EXIT", "trade": trade})

    # 2. Update mark-to-market unrealized PnL and check challenge DD/target guards
    unrealized_total = 0.0
    for key, pos in active.items():
        cur_px = float(snapshot["signals"][key]["raw_close"])
        pos["current_price"] = round(cur_px, 4)
        mtm = pos["notional_usd"] * (cur_px / pos["entry_price"] - 1.0) - pos.get("swap_usd", 0.0)
        pos["unrealized_pnl_usd"] = round(mtm, 2)
        pos["unrealized_pct"] = round((cur_px / pos["entry_price"] - 1.0) * 100.0, 2)
        unrealized_total += mtm

    live_eq = round(acct["equity_usd"] + unrealized_total, 2)
    acct["live_equity_usd"] = live_eq
    acct["peak_usd"] = round(max(acct["peak_usd"], live_eq), 2)
    dd_from_init = (live_eq / acct["init_usd"] - 1.0) * 100.0
    dd_from_day = (live_eq / max(1.0, acct["day_start_equity_usd"]) - 1.0) * 100.0
    acct["max_dd_pct"] = round(min(acct["max_dd_pct"], dd_from_init), 2)
    acct["daily_pnl_pct"] = round(dd_from_day, 2)
    acct["total_pnl_pct"] = round(dd_from_init, 2)

    rules = cfg.rules
    if acct["status"] == "ACTIVE":
        if dd_from_day <= -rules["daily_dd_pct"] or dd_from_init <= -rules["total_dd_pct"]:
            acct["status"] = "BREACHED"
            events.append({"type": "GUARD_BREACHED", "dd_daily_pct": round(dd_from_day, 2), "dd_total_pct": round(dd_from_init, 2)})
        elif acct["stage"] == "STEP_1" and dd_from_init >= rules["s1_pct"]:
            if rules["s2_pct"] <= 0:
                acct["stage"] = "FUNDED"
                acct["status"] = "PASSED"
                events.append({"type": "CHALLENGE_PASSED", "stage": "FUNDED"})
            else:
                acct["stage"] = "STEP_2"
                acct["equity_usd"] = acct["init_usd"]
                acct["live_equity_usd"] = acct["init_usd"]
                acct["peak_usd"] = acct["init_usd"]
                events.append({"type": "STEP1_PASSED", "stage": "STEP_2"})
        elif acct["stage"] == "STEP_2" and dd_from_init >= rules["s2_pct"]:
            acct["stage"] = "FUNDED"
            acct["status"] = "PASSED"
            events.append({"type": "CHALLENGE_PASSED", "stage": "FUNDED"})

    # 3. Open missing LONG entries (only if account is ACTIVE, daily guard allows, and NOT stopped out on this bar)
    stopped_this_bar = {ev["trade"]["symbol"] for ev in events if ev["type"] == "HARD_SL_EXIT" and "trade" in ev}
    if acct["status"] == "ACTIVE" and plan["guard_status"] != "BREACH_RISK_EXCEEDS_DAILY_CAP":
        for key, tgt in targets.items():
            if not tgt["active"] or key in active or key in stopped_this_bar:
                continue
            entry_px = float(tgt["price"])
            trade_id = f"PROP6-{key}-{as_of}-{uuid.uuid4().hex[:6]}"
            pos = {
                "trade_id": trade_id,
                "symbol": key,
                "cfd_name": tgt["cfd_name"],
                "direction": "LONG",
                "mode": "PAPER_AUTO",
                "entry_date": as_of,
                "entry_time_utc": now_iso,
                "entry_price": round(entry_px, 4),
                "current_price": round(entry_px, 4),
                "hard_sl": tgt["hard_sl"],
                "sl_pct": tgt["sl_pct"],
                "target_wt_pct": tgt["target_wt_pct"],
                "notional_usd": tgt["notional_usd"],
                "risk_usd": tgt["risk_usd"],
                "risk_pct": tgt["risk_pct"],
                "exit_rule": tgt["exit_rule"],
                "swap_usd": 0.0,
                "unrealized_pnl_usd": 0.0,
                "unrealized_pct": 0.0,
                "status": "OPEN",
            }
            active[key] = pos
            events.append({"type": "ENTRY", "trade": pos})

    return events


def execute_ctrader_prop6_sync(
    snapshot: Dict[str, Any],
    data_map: Dict[str, pd.DataFrame],
    state: Dict[str, Any],
    cfg: Prop6Config,
) -> List[Dict[str, Any]]:
    """
    Production execution entrypoint.
    ALWAYS runs paper auto-tracking first; routes live cTrader orders ONLY when
    ENABLE_CTRADER_EXECUTION=true AND valid credentials + broker symbols exist.
    """
    if not cfg.enable_ctrader_execution:
        return run_paper_auto_execution(snapshot, data_map, state, cfg)

    # Lazy import keeps unit tests & paper runs 100% isolated from TLS/protobuf/env hooks.
    try:
        import core.ctrader_executor as cx
    except Exception as exc:
        logger.warning("cTrader executor unavailable (%s); falling back to PAPER_AUTO.", exc)
        return run_paper_auto_execution(snapshot, data_map, state, cfg)

    if not cx.has_valid_credentials():
        logger.warning("ENABLE_CTRADER_EXECUTION=true but cTrader credentials missing; running PAPER_AUTO.")
        return run_paper_auto_execution(snapshot, data_map, state, cfg)

    account_ids = cx.get_target_account_ids(auto_discover=True)
    if not account_ids:
        logger.warning("No pinned cTrader account IDs found; failing closed to PAPER_AUTO.")
        return run_paper_auto_execution(snapshot, data_map, state, cfg)

    events = run_paper_auto_execution(snapshot, data_map, state, cfg)
    if not events:
        return events
    try:
        broker_map = cx.fetch_broker_symbol_map(account_ids[0]) or {}
    except Exception as exc:
        logger.warning("cTrader symbol discovery failed (%s); keeping PAPER_AUTO state only.", exc)
        return events
    plan = snapshot["plans"][snapshot["primary_plan_key"]]

    for ev in events:
        tr = ev.get("trade")
        if not tr:
            continue
        sym_key = tr["symbol"]
        broker_sym, _sym_id = resolve_ctrader_prop6_symbol(sym_key, broker_map)
        if not broker_sym:
            logger.warning("Broker symbol alias not found for %s — skipping live order.", sym_key)
            ev["live_status"] = "SKIPPED_NO_BROKER_SYMBOL"
            continue

        if ev["type"] == "ENTRY":
            lots, lot_note = compute_safe_broker_lots(
                notional_usd=tr["notional_usd"],
                price=tr["entry_price"],
                sl_pct=tr["sl_pct"],
                account_usd=plan["account_usd"],
                max_risk_per_pos_pct=cfg.max_risk_per_pos_pct,
            )
            if lots <= 0:
                logger.warning("Skipping live entry for %s: %s", sym_key, lot_note)
                ev["live_status"] = lot_note
                continue
            sig_payload = {
                "pair": broker_sym,
                "direction": "BUY",
                "entry_price": tr["entry_price"],
                "stop_loss": tr["hard_sl"],
                "take_profit": 0.0,
                "lots": lots,
                "risk_pct": tr["risk_pct"],
                "trade_id": tr["trade_id"],
                "strategy": cfg.strategy_version,
                "label": f"PROP6_{sym_key}",
            }
            res = cx.execute_multi_account_orders(sig_payload, account_ids=account_ids)
            ev["live_status"] = "SUBMITTED"
            ev["live_result_count"] = len(res) if isinstance(res, list) else 1
        elif ev["type"] in ("EXIT", "HARD_SL_EXIT"):
            for aid in account_ids:
                try:
                    cx.close_ctrader_position(
                        pair=broker_sym,
                        trade_id=tr.get("trade_id"),
                        account_id=aid,
                        reason=ev["type"],
                    )
                except Exception as exc:
                    logger.warning("Live close failed for %s on acct %s: %s", broker_sym, aid, exc)
            ev["live_status"] = "CLOSE_REQUESTED"

    return events
