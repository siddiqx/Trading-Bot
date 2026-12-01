#!/usr/bin/env python3
"""
High-Frequency Non-VIP Public Strategy Comparator Backtest
==========================================================
Empirically backtests candidate High-Frequency copies of the CCRS engine
on real 15M historical data (archives/data_cache_orb.pkl) with:
  - Strict look-ahead elimination (closed bars only)
  - Pessimistic intra-candle SL-first assumption
  - Real transaction costs (spread + commission + slippage)
  - Tracks Trades/Week, Win Rate, Profit Factor, Max Consecutive Losses, Net R & Max DD.
"""

from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Dict, List, Any

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import CANONICAL_TRANSACTION_COSTS
from core.engine.data_feed import SYMBOLS
from core.engine.ccrs_model import compute_indicators
from core.engine.risk_manager import get_usd_directional_bias
from market_scanner import detect_pullback_confirmation, detect_ict_liquidity_sweep
from scripts.run_canonical_backtest import load_historical_forex_data


def build_ccrs_hourly_diff(data_15m: Dict[str, pd.DataFrame]) -> tuple[Dict[str, pd.Series], Dict[str, pd.Series]]:
    """Computes look-ahead-free 1H CCRS pairwise Z-score differences AND 4H trend bias."""
    hourly_closes = {}
    h4_trend = {}
    for sym, df in data_15m.items():
        s = df.set_index("time")["close"].resample("1h").last().dropna()
        hourly_closes[sym] = s
        s4 = df.set_index("time")["close"].resample("4h").last().dropna()
        e20_4h = s4.ewm(span=20, adjust=False).mean()
        e50_4h = s4.ewm(span=50, adjust=False).mean()
        # +1 bullish 4H, -1 bearish 4H (shifted 1 bar for zero look-ahead)
        h4_trend[sym] = np.sign(e20_4h - e50_4h).shift(1)

    df_h = pd.DataFrame(hourly_closes).dropna()
    log_ret = np.log(df_h / df_h.shift(120))

    currencies = ["USD", "EUR", "GBP", "CAD", "CHF", "JPY", "AUD"]
    raw_strength = pd.DataFrame(index=df_h.index, columns=currencies, dtype=float)
    raw_strength["EUR"] = log_ret["EURUSD"]
    raw_strength["GBP"] = log_ret["GBPUSD"]
    raw_strength["AUD"] = log_ret["AUDUSD"]
    raw_strength["CAD"] = -log_ret["USDCAD"]
    raw_strength["CHF"] = -log_ret["USDCHF"]
    raw_strength["JPY"] = -log_ret["USDJPY"]
    raw_strength["USD"] = 0.0

    mean_s = raw_strength.mean(axis=1)
    centered = raw_strength.sub(mean_s, axis=0)
    z_scores = (centered - centered.rolling(200).mean()) / (centered.rolling(200).std() + 1e-9)

    pair_diff = {}
    for sym in data_15m.keys():
        base, quote = sym[:3], sym[3:]
        pair_diff[sym] = (z_scores[base] - z_scores[quote]).shift(1)
    return pair_diff, h4_trend


def run_variant(
    name: str,
    data_15m: Dict[str, pd.DataFrame],
    pair_diff: Dict[str, pd.Series],
    h4_trend: Dict[str, pd.Series],
    symbols: List[str],
    z_thresh: float,
    sl_pips: float,
    tp_pips: float,
    active_hours: set,
    max_usd_exp: int = 2,
    cooldown_bars: int = 4,
    require_ema_trend: bool = False,
    min_adx: float = 0.0,
    require_4h: bool = True,
) -> Dict[str, Any]:
    # Precompute indicators per symbol
    ind_map = {}
    for sym in symbols:
        df = compute_indicators(data_15m[sym].copy())
        df["ccrs_d"] = df["time"].dt.floor("1h").map(pair_diff[sym])
        df["h4_dir"] = df["time"].dt.floor("4h").map(h4_trend[sym])
        ind_map[sym] = df

    # Build unified sorted timeline over the last 18 months for fast & relevant regime comparison
    cutoff = max(df["time"].max() for df in ind_map.values()) - pd.Timedelta(days=540)
    timeline = sorted(set().union(*[
        df.loc[df["time"] >= cutoff, "time"].tolist() for df in ind_map.values()
    ]))

    # Index lookup maps
    idx_lookup = {
        sym: {ts: i for i, ts in enumerate(df["time"])}
        for sym, df in ind_map.items()
    }

    open_trades: Dict[str, Dict[str, Any]] = {}
    closed_trades: List[Dict[str, Any]] = []
    last_loss_idx: Dict[str, int] = {}

    for step_i, ts in enumerate(timeline):
        # 1. Check exits on open trades (pessimistic SL first)
        to_close = []
        for sym, tr in open_trades.items():
            row_idx = idx_lookup[sym].get(ts)
            if row_idx is None:
                continue
            bar = ind_map[sym].iloc[row_idx]
            hi, lo = float(bar["high"]), float(bar["low"])
            if tr["dir"] == "LONG":
                if lo <= tr["sl"]:
                    to_close.append((sym, -1.0, "LOSS"))
                elif hi >= tr["tp"]:
                    to_close.append((sym, tr["rr"], "WIN"))
            else:
                if hi >= tr["sl"]:
                    to_close.append((sym, -1.0, "LOSS"))
                elif lo <= tr["tp"]:
                    to_close.append((sym, tr["rr"], "WIN"))

        for sym, raw_r, outcome in to_close:
            tr = open_trades.pop(sym)
            # Deduct realistic spread + commission + slippage friction
            cost_pips = CANONICAL_TRANSACTION_COSTS.get(sym, {}).get("total_pips", 1.5)
            net_r = raw_r - (cost_pips / sl_pips)
            closed_trades.append({"sym": sym, "r": net_r, "outcome": outcome, "time": ts})
            if outcome == "LOSS":
                last_loss_idx[sym] = step_i

        # 2. Check fresh entries
        if ts.hour not in active_hours:
            continue
        if ts.weekday() == 4 and ts.hour >= 16:
            continue
        if len(open_trades) >= 4:
            continue

        for sym in symbols:
            if sym in open_trades:
                continue
            if step_i - last_loss_idx.get(sym, -999) < cooldown_bars:
                continue
            row_idx = idx_lookup[sym].get(ts)
            if row_idx is None or row_idx < 25:
                continue

            df = ind_map[sym]
            cur = df.iloc[row_idx]
            prev = df.iloc[row_idx - 1]
            d_val = cur["ccrs_d"]
            if pd.isna(d_val) or abs(d_val) < z_thresh:
                continue

            direction = "LONG" if d_val > 0 else "SHORT"
            if require_4h:
                h4_v = cur["h4_dir"]
                if pd.isna(h4_v) or (direction == "LONG" and h4_v <= 0) or (direction == "SHORT" and h4_v >= 0):
                    continue
            bias = get_usd_directional_bias(sym, direction)
            same_bias_cnt = sum(
                1 for osym, otr in open_trades.items()
                if get_usd_directional_bias(osym, otr["dir"]) == bias
            )
            if same_bias_cnt >= max_usd_exp:
                continue

            # 15M precision trigger: actual CCRS detect_pullback_confirmation OR detect_ict_liquidity_sweep
            if ts.hour in (10, 14):
                continue
            c_o, c_h, c_l, c_c = float(cur["open"]), float(cur["high"]), float(cur["low"]), float(cur["close"])
            ema20 = float(cur["ema20"])
            ema50 = float(cur["ema50"])
            adx_val = float(cur["adx"]) if not pd.isna(cur["adx"]) else 0.0
            if min_adx > 0 and adx_val < min_adx:
                continue
            if direction == "LONG" and require_ema_trend and ema20 <= ema50:
                continue
            if direction == "SHORT" and require_ema_trend and ema20 >= ema50:
                continue

            closed_slice = df.iloc[max(0, row_idx - 15):row_idx + 1]
            pb_ok, _, _, _, _ = detect_pullback_confirmation(closed_slice, 20, direction == "LONG", max_lookback=6)
            sw_ok, _, _, _, _ = detect_ict_liquidity_sweep(closed_slice, 20, direction == "LONG")
            rsi_ok = (float(cur["rsi"]) <= 72.0) if direction == "LONG" else (float(cur["rsi"]) >= 28.0)

            if (pb_ok or sw_ok) and rsi_ok:
                pip = SYMBOLS[sym]["pip"]
                digits = SYMBOLS[sym]["digits"]
                entry = c_c
                if direction == "LONG":
                    sl = round(entry - sl_pips * pip, digits)
                    tp = round(entry + tp_pips * pip, digits)
                else:
                    sl = round(entry + sl_pips * pip, digits)
                    tp = round(entry - tp_pips * pip, digits)
                open_trades[sym] = {
                    "dir": direction,
                    "entry": entry,
                    "sl": sl,
                    "tp": tp,
                    "rr": tp_pips / sl_pips,
                }

    n = len(closed_trades)
    if n == 0:
        return {"name": name, "trades": 0}

    wins = sum(1 for t in closed_trades if t["outcome"] == "WIN")
    wr = (wins / n) * 100.0
    gross_win = sum(t["r"] for t in closed_trades if t["r"] > 0)
    gross_loss = abs(sum(t["r"] for t in closed_trades if t["r"] < 0))
    pf = gross_win / gross_loss if gross_loss > 0 else 99.0
    net_r = sum(t["r"] for t in closed_trades)
    weeks = 540.0 / 7.0
    trades_per_week = n / weeks

    # Max consecutive losses & max drawdown (R)
    max_consec_loss = 0
    cur_consec = 0
    equity = 0.0
    peak = 0.0
    max_dd_r = 0.0
    for t in closed_trades:
        if t["outcome"] == "LOSS":
            cur_consec += 1
            max_consec_loss = max(max_consec_loss, cur_consec)
        else:
            cur_consec = 0
        equity += t["r"]
        peak = max(peak, equity)
        max_dd_r = max(max_dd_r, peak - equity)

    return {
        "name": name,
        "trades": n,
        "trades_per_week": round(trades_per_week, 1),
        "win_rate": round(wr, 1),
        "profit_factor": round(pf, 2),
        "net_r": round(net_r, 1),
        "max_consec_losses": max_consec_loss,
        "max_dd_r": round(max_dd_r, 1),
    }


if __name__ == "__main__":
    data = load_historical_forex_data()
    pair_diff, h4_trend = build_ccrs_hourly_diff(data)
    core4 = ["EURUSD", "USDCAD", "USDCHF", "AUDUSD"]
    all6 = ["EURUSD", "USDCAD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD"]

    variants = [
        ("N: Core4 |D|>=1.40 4H+PB/SW 25/25p (1:1.00)", core4, 1.40, 25.0, 25.0, set(range(7, 18)), 2, True, 0.0, True),
        ("O: All6  |D|>=1.40 4H+PB/SW 22/28p (1:1.27)", all6,  1.40, 22.0, 28.0, set(range(7, 18)), 2, True, 0.0, True),
        ("P: All6  |D|>=1.45 4H+PB/SW 22/35p (1:1.59)", all6,  1.45, 22.0, 35.0, set(range(7, 18)), 2, True, 0.0, True),
        ("Q: Core4 |D|>=1.35 4H+PB/SW 22/35p (1:1.59)", core4, 1.35, 22.0, 35.0, set(range(7, 18)), 2, True, 0.0, True),
    ]

    print(f"{'Variant':<52} | {'Tr':>4} | {'Tr/Wk':>5} | {'WR%':>5} | {'PF':>4} | {'NetR':>6} | {'MaxCL':>5} | {'MaxDD_R':>7}")
    print("-" * 105)
    for name, syms, zt, slp, tpp, hrs, m_usd, req_ema, m_adx, req_4h in variants:
        r = run_variant(name, data, pair_diff, h4_trend, syms, zt, slp, tpp, hrs, max_usd_exp=m_usd, require_ema_trend=req_ema, min_adx=m_adx, require_4h=req_4h)
        print(f"{r['name']:<52} | {r['trades']:>4} | {r['trades_per_week']:>5.1f} | {r['win_rate']:>4.1f}% | {r['profit_factor']:>4.2f} | {r['net_r']:>+6.1f} | {r['max_consec_losses']:>5} | {r['max_dd_r']:>7.1f}")
