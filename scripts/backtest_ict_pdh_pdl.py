#!/usr/bin/env python3
"""
Backtest Port of Archived `backtest_FINAL_ICT_STRATEGY.py` (PDH/PDL + Session Sweep)
====================================================================================
Adapts the archived MT5 ICT PDH/PDL Sweep + 1H Displacement + 15M MSS + OTE strategy
to pure pandas on `archives/data_cache_orb.pkl` (18 months, 6 Forex pairs, realistic costs).
"""

from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import CANONICAL_TRANSACTION_COSTS
from core.engine.data_feed import SYMBOLS
from scripts.run_canonical_backtest import load_historical_forex_data


def find_swing_points(window: pd.DataFrame):
    highs, lows = window["high"], window["low"]
    swing_low_idx = lows[1:-1][(lows.shift(1) > lows) & (lows.shift(-1) > lows)].index
    swing_high_idx = highs[1:-1][(highs.shift(1) < highs) & (highs.shift(-1) < highs)].index
    return swing_high_idx, swing_low_idx


def backtest_ict_archived(
    data_15m: Dict[str, pd.DataFrame] = None,
    use_session_sweeps: bool = False,
    disp_mult: float = 1.15,
    fallback_rr: float = 1.5,
):
    if data_15m is None:
        data_15m = load_historical_forex_data()

    all_trades = []
    cutoff = max(df["time"].max() for df in data_15m.values()) - pd.Timedelta(days=540)

    for sym, df_raw in data_15m.items():
        df_m15 = df_raw[df_raw["time"] >= cutoff - pd.Timedelta(days=30)].copy().reset_index(drop=True)
        df_h1 = (
            df_m15.set_index("time")
            .resample("1h")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
            .dropna()
            .reset_index()
        )
        df_d1 = (
            df_m15.set_index("time")
            .resample("1D")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
            .dropna()
            .reset_index()
        )

        # Daily PDH/PDL context
        daily_ctx = {}
        for i in range(1, len(df_d1)):
            daily_ctx[df_d1.iloc[i]["time"].date()] = {
                "pdh": float(df_d1.iloc[i - 1]["high"]),
                "pdl": float(df_d1.iloc[i - 1]["low"]),
            }

        # Asian session high/low context (00:00 - 06:00 UTC)
        asia_ctx = {}
        if use_session_sweeps:
            asia_bars = df_h1[(df_h1["time"].dt.hour >= 0) & (df_h1["time"].dt.hour < 6)]
            for dt_d, grp in asia_bars.groupby(asia_bars["time"].dt.date):
                asia_ctx[dt_d] = {"ah": float(grp["high"].max()), "al": float(grp["low"].min())}

        seen_keys = set()
        for i in range(100, len(df_h1) - 4):
            bar = df_h1.iloc[i]
            if bar["time"] < cutoff:
                continue
            b_date = bar["time"].date()

            levels = []
            if b_date in daily_ctx:
                levels.append((daily_ctx[b_date]["pdh"], daily_ctx[b_date]["pdl"], "PD"))
            if use_session_sweeps and b_date in asia_ctx and bar["time"].hour >= 6:
                levels.append((asia_ctx[b_date]["ah"], asia_ctx[b_date]["al"], "ASIA"))

            for hi_lvl, lo_lvl, tag in levels:
                sweep_dir = None
                wick_ext = None
                level = None
                if float(bar["high"]) > hi_lvl and float(bar["close"]) < hi_lvl:
                    sweep_dir, level, wick_ext = "bearish", hi_lvl, float(bar["high"])
                elif float(bar["low"]) < lo_lvl and float(bar["close"]) > lo_lvl:
                    sweep_dir, level, wick_ext = "bullish", lo_lvl, float(bar["low"])
                if not sweep_dir:
                    continue

                # Check 1H displacement within next 3 bars
                recent_h1 = df_h1.iloc[i - 20:i]
                avg_rng = float((recent_h1["high"] - recent_h1["low"]).mean())
                disp_idx = None
                for k in range(i + 1, min(i + 4, len(df_h1))):
                    cb = df_h1.iloc[k]
                    rng = float(cb["high"] - cb["low"])
                    body = abs(float(cb["close"] - cb["open"]))
                    if rng >= avg_rng * disp_mult and body >= rng * 0.6:
                        if (sweep_dir == "bullish" and cb["close"] > cb["open"]) or (
                            sweep_dir == "bearish" and cb["close"] < cb["open"]
                        ):
                            disp_idx = k
                            break
                if disp_idx is None:
                    continue

                disp_time = df_h1.iloc[disp_idx]["time"]
                win_h1 = df_h1.iloc[i + 1:disp_idx + 1]
                imp_end = float(win_h1["high"].max()) if sweep_dir == "bullish" else float(win_h1["low"].min())
                diff = imp_end - level

                # 15M MSS within 40 bars after displacement
                m15_after = df_m15[df_m15["time"] > disp_time].index
                if len(m15_after) == 0:
                    continue
                s_idx = m15_after[0]
                mss_idx = None
                for j in range(s_idx, min(s_idx + 40, len(df_m15))):
                    if j < 20:
                        continue
                    win15 = df_m15.iloc[j - 20:j]
                    sh, sl_i = find_swing_points(win15)
                    lc = float(df_m15.iloc[j]["close"])
                    if sweep_dir == "bullish" and len(sh) > 0 and lc > float(df_m15["high"].loc[sh[-1]]):
                        mss_idx = j
                        break
                    if sweep_dir == "bearish" and len(sl_i) > 0 and lc < float(df_m15["low"].loc[sl_i[-1]]):
                        mss_idx = j
                        break
                if mss_idx is None:
                    continue

                # OTE 0.50 - 0.618 retracement entry
                entry_price = imp_end - diff * 0.55 if sweep_dir == "bullish" else imp_end - diff * 0.55
                sl_price = wick_ext + (imp_end - wick_ext) * -0.10  # Slight wick buffer
                if sweep_dir == "bullish":
                    sl_price = wick_ext - abs(imp_end - wick_ext) * 0.15
                    sl_dist = entry_price - sl_price
                else:
                    sl_price = wick_ext + abs(wick_ext - imp_end) * 0.15
                    sl_dist = sl_price - entry_price

                if sl_dist <= 0:
                    continue

                key = (sym, str(b_date), tag, sweep_dir)
                if key in seen_keys:
                    continue
                seen_keys.add(key)

                # Wait for retracement fill on 15M within next 24 bars (6 hours)
                fill_idx = None
                for f_i in range(mss_idx + 1, min(mss_idx + 25, len(df_m15))):
                    fb = df_m15.iloc[f_i]
                    if float(fb["low"]) <= entry_price <= float(fb["high"]):
                        fill_idx = f_i
                        break
                if fill_idx is None:
                    continue

                tp_price = entry_price + sl_dist * fallback_rr if sweep_dir == "bullish" else entry_price - sl_dist * fallback_rr

                # Simulate outcome (pessimistic SL first)
                outcome = "no_fill"
                raw_r = 0.0
                for o_i in range(fill_idx + 1, min(fill_idx + 160, len(df_m15))):
                    ob = df_m15.iloc[o_i]
                    if sweep_dir == "bullish":
                        if float(ob["low"]) <= sl_price:
                            outcome, raw_r = "LOSS", -1.0
                            break
                        if float(ob["high"]) >= tp_price:
                            outcome, raw_r = "WIN", fallback_rr
                            break
                    else:
                        if float(ob["high"]) >= sl_price:
                            outcome, raw_r = "LOSS", -1.0
                            break
                        if float(ob["low"]) <= tp_price:
                            outcome, raw_r = "WIN", fallback_rr
                            break
                if outcome == "no_fill":
                    continue

                pip = SYMBOLS[sym]["pip"]
                sl_pips = sl_dist / pip
                cost_pips = CANONICAL_TRANSACTION_COSTS.get(sym, {}).get("total_pips", 1.5)
                net_r = raw_r - (cost_pips / sl_pips if sl_pips > 0 else 0.1)
                all_trades.append({
                    "sym": sym,
                    "time": df_m15.iloc[fill_idx]["time"],
                    "outcome": outcome,
                    "r": net_r,
                })

    all_trades.sort(key=lambda x: x["time"])
    n = len(all_trades)
    if n == 0:
        return {"n": 0}
    wins = sum(1 for t in all_trades if t["outcome"] == "WIN")
    gw = sum(t["r"] for t in all_trades if t["r"] > 0)
    gl = abs(sum(t["r"] for t in all_trades if t["r"] < 0))
    pf = gw / gl if gl > 0 else 99.0
    net_r = sum(t["r"] for t in all_trades)
    max_cl, cur_cl = 0, 0
    for t in all_trades:
        if t["outcome"] == "LOSS":
            cur_cl += 1
            max_cl = max(max_cl, cur_cl)
        else:
            cur_cl = 0
    return {
        "n": n,
        "tr_wk": round(n / (540.0 / 7.0), 1),
        "wr": round(wins / n * 100.0, 1),
        "pf": round(pf, 2),
        "net_r": round(net_r, 1),
        "max_cl": max_cl,
    }


if __name__ == "__main__":
    data = load_historical_forex_data()
    for label, sess, rr in [
        ("Archived ICT PDH/PDL (1:1.50)", False, 1.50),
        ("Archived ICT PDH/PDL (1:2.00)", False, 2.00),
        ("ICT PDH/PDL + Asia Sweep (1:1.50)", True, 1.50),
        ("ICT PDH/PDL + Asia Sweep (1:1.25)", True, 1.25),
    ]:
        res = backtest_ict_archived(data, use_session_sweeps=sess, fallback_rr=rr)
        print(f"{label:<38} | n={res['n']:>4} | {res['tr_wk']:>4.1f}/wk | WR={res['wr']:>4.1f}% | PF={res['pf']:>4.2f} | NetR={res['net_r']:>+6.1f} | MaxCL={res['max_cl']}")
