"""
Quantitative Trade Chart Generator (v3.4.0)
Generates institutional TradingView dark charts anchored strictly to true OHLC
timestamps, entry/exit bars, methodology overlays (PA / SMC / ICT), and
collision-free TradingView Long/Short Position projections & axis price badges.
"""

import io
import logging
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")  # Headless non-interactive backend
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

logger = logging.getLogger("ChartGenerator")


def _extract_time_index(df: pd.DataFrame) -> Optional[pd.DatetimeIndex]:
    """Extracts a UTC DatetimeIndex aligned row-for-row with df, or None."""
    try:
        if "time_dt" in df.columns:
            ts = pd.to_datetime(df["time_dt"], utc=True, errors="coerce")
            if ts.notna().all():
                return pd.DatetimeIndex(ts)
        if "time" in df.columns:
            raw_t = df["time"]
            if pd.api.types.is_numeric_dtype(raw_t):
                ts = pd.to_datetime(raw_t, unit="s", utc=True, errors="coerce")
            else:
                ts = pd.to_datetime(raw_t, utc=True, errors="coerce")
            if ts.notna().all():
                return pd.DatetimeIndex(ts)
        if isinstance(df.index, pd.DatetimeIndex):
            idx = df.index
            return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        if len(df) > 0 and hasattr(df.index[0], "strftime"):
            ts = pd.to_datetime(df.index, utc=True, errors="coerce")
            if ts.notna().all():
                return pd.DatetimeIndex(ts)
    except Exception:
        pass
    return None


def _parse_utc_ts(raw_val: Any) -> Optional[pd.Timestamp]:
    if not raw_val:
        return None
    try:
        ts = pd.to_datetime(raw_val, utc=True, errors="coerce")
        if pd.isna(ts):
            return None
        return ts
    except Exception:
        return None


def _find_bar_for_timestamp(
    ts_index: Optional[pd.DatetimeIndex],
    target_ts: Optional[pd.Timestamp],
) -> Optional[int]:
    """Finds the positional index of the latest bar at or before target_ts."""
    if ts_index is None or target_ts is None or len(ts_index) == 0:
        return None
    pos = int(ts_index.searchsorted(target_ts, side="right")) - 1
    if pos < 0:
        # If target_ts precedes earliest bar slightly, only snap if within 1 bar
        if (ts_index[0] - target_ts).total_seconds() <= 3600:
            return 0
        return None
    return min(pos, len(ts_index) - 1)


def _locate_trade_bars(
    df: pd.DataFrame,
    sig: Dict[str, Any],
    is_tp_hit: bool,
    is_running: bool,
    bars_to_display: int,
) -> Tuple[int, int, int, int]:
    """
    Determines exact full-df slice [win_start, win_end) and local coordinates
    (entry_x, exit_x) so projections anchor to actual trade timestamps & price fills.
    """
    total = len(df)
    ts_index = _extract_time_index(df)
    is_long = str(sig.get("direction", "LONG")).upper() == "LONG"
    tp = float(sig.get("take_profit", df.iloc[-1]["close"]))

    opened_ts = _parse_utc_ts(sig.get("opened_at") or sig.get("entry_time") or sig.get("filled_at") or sig.get("time"))
    closed_ts = _parse_utc_ts(sig.get("closed_at") or sig.get("exit_time"))

    entry_full = _find_bar_for_timestamp(ts_index, opened_ts)
    if entry_full is None:
        if is_tp_hit:
            entry_full = max(0, total - min(18, max(6, total // 3)))
        elif is_running:
            entry_full = max(0, total - min(12, max(4, total // 4)))
        else:
            entry_full = total - 1

    if is_tp_hit:
        exit_full = _find_bar_for_timestamp(ts_index, closed_ts)
        # Refine or detect exact candle touching TP after entry
        lows = df["low"].astype(float).values
        highs = df["high"].astype(float).values
        scan_end = min(total, (exit_full + 2) if exit_full is not None else total)
        touch_idx = None
        for idx in range(min(entry_full, total - 1), scan_end):
            if (is_long and highs[idx] >= tp) or ((not is_long) and lows[idx] <= tp):
                touch_idx = idx
                break
        if touch_idx is not None:
            exit_full = touch_idx
        elif exit_full is None or exit_full <= entry_full:
            exit_full = min(total - 1, max(entry_full + 4, total - 1))

        win_end = min(total, max(exit_full + 5, entry_full + 10))
        desired_len = max(bars_to_display, (win_end - entry_full) + 28)
        win_start = max(0, win_end - desired_len)
        if entry_full - win_start < 12 and win_start > 0:
            shift = min(win_start, 12 - (entry_full - win_start))
            win_start -= shift
    elif is_running:
        win_end = total
        exit_full = total - 1
        win_start = max(0, min(total - bars_to_display, entry_full - 24))
    else:
        # OPEN signal: signal bar is the right edge of historical candles
        win_end = min(total, entry_full + 1)
        win_start = max(0, win_end - bars_to_display)
        exit_full = entry_full

    entry_x = max(0, min((win_end - win_start) - 1, entry_full - win_start))
    exit_x = max(entry_x, min((win_end - win_start) - 1, exit_full - win_start))
    return win_start, win_end, entry_x, exit_x


def _detect_real_fvg(
    plot_df: pd.DataFrame,
    start_x: int,
    end_x: int,
    is_long: bool,
) -> Optional[Tuple[int, float, float]]:
    """Finds the most recent genuine 3-candle Fair Value Gap inside [start_x, end_x]."""
    highs = plot_df["high"].astype(float).values
    lows = plot_df["low"].astype(float).values
    lo_bound = max(0, start_x)
    hi_bound = min(len(plot_df) - 3, end_x - 2)
    for i in range(hi_bound, lo_bound - 1, -1):
        if is_long and lows[i + 2] > highs[i]:
            return i, float(highs[i]), float(lows[i + 2])
        if (not is_long) and highs[i + 2] < lows[i]:
            return i, float(highs[i + 2]), float(lows[i])
    return None


def _place_label_no_overlap(
    ax: plt.Axes,
    x: float,
    y: float,
    text: str,
    color: str,
    x_span: float,
    y_span: float,
    placed_boxes: List[Tuple[float, float, float, float]],
    ha: str = "left",
    va: str = "center",
    fontsize: float = 7.5,
    y_bounds: Tuple[float, float] = (-1e9, 1e9),
    bbox_style: Optional[Dict[str, Any]] = None,
    zorder: int = 6,
) -> float:
    """Places a text label while nudging vertically out of any previously placed label bounds."""
    est_w = max(4.0, len(text) * (x_span * 0.0115))
    est_h = y_span * (0.048 if "\n" not in text else 0.088)

    if ha == "left":
        x0, x1 = x, x + est_w
    elif ha == "right":
        x0, x1 = x - est_w, x
    else:
        x0, x1 = x - est_w * 0.5, x + est_w * 0.5

    step = y_span * 0.052
    offsets = [0.0]
    for mult in range(1, 8):
        offsets.extend([mult * step, -mult * step])

    y_min_b, y_max_b = y_bounds
    chosen_y = y
    for dy in offsets:
        cand_y = y + dy
        if cand_y < y_min_b or cand_y > y_max_b:
            continue
        if va == "bottom":
            y0, y1 = cand_y, cand_y + est_h
        elif va == "top":
            y0, y1 = cand_y - est_h, cand_y
        else:
            y0, y1 = cand_y - est_h * 0.5, cand_y + est_h * 0.5

        collides = any(
            not (x1 < bx0 or x0 > bx1 or y1 < by0 or y0 > by1)
            for bx0, bx1, by0, by1 in placed_boxes
        )
        if not collides:
            chosen_y = cand_y
            placed_boxes.append((x0, x1, y0, y1))
            break
    else:
        chosen_y = max(y_min_b, min(y_max_b, y))
        placed_boxes.append((x0, x1, chosen_y - est_h * 0.5, chosen_y + est_h * 0.5))

    ax.text(
        x, chosen_y, text,
        color=color, fontsize=fontsize, weight="bold",
        ha=ha, va=va, bbox=bbox_style, zorder=zorder,
    )
    return chosen_y


def _render_right_axis_badges(
    ax: plt.Axes,
    badges: List[Tuple[float, str, str, str]],
    digits: int,
    y_min: float,
    y_max: float,
) -> None:
    """
    Renders non-overlapping right-axis price badges and suppresses nearby default ticks
    so price labels never collide with each other or grid tick text.
    """
    y_span = max(y_max - y_min, 1e-6)
    min_gap = y_span * 0.058

    # Deduplicate identical price/label badges and sort bottom-to-top
    ordered = sorted(badges, key=lambda b: b[0])
    placed_ys: List[float] = []
    for raw_y, _, _, _ in ordered:
        py = max(y_min + y_span * 0.02, min(y_max - y_span * 0.02, raw_y))
        if placed_ys and (py - placed_ys[-1]) < min_gap:
            py = placed_ys[-1] + min_gap
        placed_ys.append(py)

    # Pull downward from top if nudging pushed past y_max
    if placed_ys and placed_ys[-1] > y_max - y_span * 0.02:
        placed_ys[-1] = y_max - y_span * 0.02
        for i in range(len(placed_ys) - 2, -1, -1):
            if (placed_ys[i + 1] - placed_ys[i]) < min_gap:
                placed_ys[i] = max(y_min + y_span * 0.02, placed_ys[i + 1] - min_gap)

    # Filter default matplotlib y-ticks so none collide with any rendered badge
    existing_ticks = list(ax.get_yticks())
    filtered_ticks = [
        tk for tk in existing_ticks
        if y_min <= tk <= y_max and all(abs(tk - py) >= min_gap * 0.85 for py in placed_ys)
    ]
    ax.set_yticks(filtered_ticks)

    for (raw_y, fg, bg, _tag), draw_y in zip(ordered, placed_ys):
        ax.text(
            1.010, draw_y, f" {raw_y:.{digits}f} ",
            transform=ax.get_yaxis_transform(),
            color=fg, backgroundcolor=bg, fontsize=8.3, weight="bold", va="center", ha="left",
            clip_on=False, zorder=8,
        )


def generate_trade_chart(
    df: pd.DataFrame,
    sig: Dict[str, Any],
    trade_status: str = "OPEN",
    bars_to_display: int = 60,
    projection_bars: int = 20,
    style: str = "smc"
) -> Optional[bytes]:
    """
    Renders an institutional-grade TradingView chart tailored to the selected methodology:
      - 'pa': Pure Price Action (Key Horizontal Support/Resistance & Retest)
      - 'smc': Smart Money Concepts (Liquidity Pools, Sweep & Order Block)
      - 'ict': Inner Circle Trader (Draw on Liquidity, Displacement, MSS & FVG)
    """
    if df is None or df.empty or len(df) < 5:
        logger.warning("generate_trade_chart: Insufficient candle data provided.")
        return None

    try:
        st = style.lower().strip()
        raw_pair = sig.get("pair", "EURUSD").upper()
        display_pair = f"{raw_pair[:3]}/{raw_pair[3:]}" if len(raw_pair) == 6 else raw_pair
        is_long = sig.get("direction", "LONG").upper() == "LONG"
        timeframe_raw = str(sig.get("timeframe", "15M")).strip().upper()
        tf_display = timeframe_raw if timeframe_raw.endswith(("M", "H", "D")) else f"{timeframe_raw}M"

        entry = float(sig.get("entry", df.iloc[-1]["close"]))
        sl = float(sig.get("stop_loss", entry * (0.998 if is_long else 1.002)))
        tp = float(sig.get("take_profit", entry * (1.003 if is_long else 0.997)))
        rr_val = float(
            sig.get("risk_reward")
            or sig.get("rr")
            or (abs(tp - entry) / abs(entry - sl) if abs(entry - sl) > 0 else 1.50)
        )

        is_jpy = "JPY" in raw_pair
        is_gold = "XAU" in raw_pair or "GOLD" in raw_pair
        digits = 3 if is_jpy else (2 if is_gold else 5)

        status_u = trade_status.upper().strip()
        is_running = status_u in ("HALFWAY", "RUNNING")
        is_tp_hit = status_u in ("TP_HIT", "RESOLVED", "WIN")
        is_outlook = status_u in ("OUTLOOK", "TREND", "MACRO")

        # Anchor slice directly to real trade timestamps & actual TP/SL fills
        if is_outlook:
            win_start = max(0, len(df) - bars_to_display)
            win_end = len(df)
            entry_x = len(df) - 1 - win_start
            exit_x = entry_x
        else:
            win_start, win_end, entry_x, exit_x = _locate_trade_bars(
                df, sig, is_tp_hit=is_tp_hit, is_running=is_running, bars_to_display=bars_to_display
            )

        ema20_full = df["close"].astype(float).ewm(span=20, adjust=False).mean()
        plot_df = df.iloc[win_start:win_end].copy()
        ema20_slice = ema20_full.iloc[win_start:win_end].values
        n = len(plot_df)
        cur_px = float(plot_df.iloc[-1]["close"])

        opens = plot_df["open"].astype(float).values
        highs = plot_df["high"].astype(float).values
        lows = plot_df["low"].astype(float).values
        closes = plot_df["close"].astype(float).values

        # Scale reference span across candles + SL/TP for resolution-safe sizing
        price_candidates = [float(np.min(lows)), float(np.max(highs))]
        if not is_outlook:
            price_candidates.extend([sl, tp, entry])
        raw_min = min(price_candidates)
        raw_max = max(price_candidates)
        px_span = max(raw_max - raw_min, abs(entry) * 0.001, 1e-5)

        # Canvas Setup (13.0 x 7.2 inches @ 150 DPI) with generous header & right-badge margins
        fig = plt.figure(figsize=(13.0, 7.2), dpi=150, facecolor="#131722")
        ax = fig.add_axes([0.035, 0.085, 0.840, 0.795], facecolor="#131722")
        for spine in ax.spines.values():
            spine.set_color("#2A2E39")

        x = np.arange(n)
        w_candle = 0.62
        min_body = px_span * 0.004

        up_color = "#2962FF"       # Institutional Royal Blue (Bullish)
        down_body = "#4B5563"      # Solid Charcoal Slate (Bearish)
        down_wick = "#8E94A5"      # Crisp Slate Wick

        up_mask = closes >= opens
        down_mask = ~up_mask

        if np.any(up_mask):
            ux = x[up_mask]
            ubot = opens[up_mask]
            uh = np.maximum(closes[up_mask] - opens[up_mask], min_body)
            ax.vlines(ux, lows[up_mask], highs[up_mask], color=up_color, linewidth=1.15, zorder=3)
            ax.bar(ux, uh, w_candle, bottom=ubot, color=up_color, edgecolor=up_color, linewidth=0.5, zorder=3.2)

        if np.any(down_mask):
            dx = x[down_mask]
            dbot = np.minimum(opens[down_mask], closes[down_mask])
            dh = np.maximum(opens[down_mask] - closes[down_mask], min_body)
            ax.vlines(dx, lows[down_mask], highs[down_mask], color=down_wick, linewidth=1.15, zorder=3)
            ax.bar(dx, dh, w_candle, bottom=dbot, color=down_body, edgecolor=down_wick, linewidth=0.5, zorder=3.2)

        # Subtle real 20 EMA trend curve (always genuine computed price EMA)
        if n >= 5 and not is_outlook:
            ax.plot(x, ema20_slice, color="#00E5FF", linewidth=0.95, alpha=0.45, zorder=2.5)

        placed_boxes: List[Tuple[float, float, float, float]] = []
        # Register occupied candle columns lightly so labels prefer open air above/below
        y_min = raw_min - px_span * 0.11
        y_max = raw_max + px_span * 0.17  # Top headroom hosts docked HUD pill cleanly
        label_y_bounds = (y_min + px_span * 0.03, y_max - px_span * 0.14)

        if is_outlook:
            if "sma50" not in plot_df.columns:
                sma_vals = plot_df["close"].astype(float).rolling(min(30, n), min_periods=5).mean()
            else:
                sma_vals = plot_df["sma50"]
            ax.plot(x, sma_vals, color="#00E5FF", linewidth=1.2, linestyle="--", alpha=0.80, zorder=4)

            res_px = float(np.max(highs[-min(35, n):]))
            sup_px = float(np.min(lows[-min(35, n):]))
            zone_h = px_span * 0.035

            ax.add_patch(patches.Rectangle(
                (0, res_px - zone_h), n + 8, zone_h,
                linewidth=0.9, edgecolor="#FF5252", facecolor="#FF5252", alpha=0.14, zorder=2
            ))
            ax.hlines(res_px, 0, n + 7, colors="#FF5252", linestyles="-", linewidth=1.1, zorder=4)
            _place_label_no_overlap(
                ax, n + 6, res_px + px_span * 0.012, "Major Supply / Key Resistance",
                "#FF5252", n + 10, px_span, placed_boxes, ha="right", va="bottom", y_bounds=label_y_bounds,
            )

            ax.add_patch(patches.Rectangle(
                (0, sup_px), n + 8, zone_h,
                linewidth=0.9, edgecolor="#00E676", facecolor="#00E676", alpha=0.14, zorder=2
            ))
            ax.hlines(sup_px, 0, n + 7, colors="#00E676", linestyles="-", linewidth=1.1, zorder=4)
            _place_label_no_overlap(
                ax, n + 6, sup_px - px_span * 0.012, "Major Demand / Key Support",
                "#00E676", n + 10, px_span, placed_boxes, ha="right", va="top", y_bounds=label_y_bounds,
            )

            ax.axhline(cur_px, color="#787B86", linestyle=":", linewidth=0.8, alpha=0.65, zorder=4)
            trend_dir = "Bullish" if cur_px >= float(np.mean(closes)) else "Bearish"
            pill_text = (
                f"Market Trend Outlook ({tf_display})  •  {trend_dir} Flow\n"
                f"Game Plan: Awaiting Key Zone Reaction"
            )
            ax.text(
                0.014, 0.972, pill_text, transform=ax.transAxes,
                color="#FFFFFF", fontsize=8.3, weight="bold", va="top", ha="left", zorder=7,
                bbox=dict(boxstyle="round,pad=0.38", facecolor="#1E222D", edgecolor="#00E5FF", alpha=0.90, linewidth=0.9),
            )

            ax.set_xlim(-1, n + 9)
            ax.set_ylim(y_min, y_max)
            ax.yaxis.tick_right()
            ax.yaxis.set_label_position("right")
            ax.tick_params(colors="#787B86", labelsize=8.8, length=4)
            ax.grid(True, color="#2A2E39", linestyle="-", linewidth=0.5, alpha=0.45)

            _render_right_axis_badges(
                ax,
                [
                    (res_px, "#FFFFFF", "#FF5252", "RES"),
                    (cur_px, "#FFFFFF", "#363A45", "CUR"),
                    (sup_px, "#131722", "#00E676", "SUP"),
                ],
                digits=digits, y_min=y_min, y_max=y_max,
            )

            step = max(1, n // 6)
            tick_locs = list(range(0, n, step))
            ts_idx = _extract_time_index(plot_df)
            if ts_idx is not None and len(ts_idx) == n:
                ax.set_xticks(tick_locs)
                ax.set_xticklabels([ts_idx[i].strftime("%d %b %H:%M") for i in tick_locs], color="#787B86", fontsize=8.5)
            else:
                ax.set_xticks([])

            fig.text(0.035, 0.950, f"{display_pair}  •  {tf_display}", fontsize=14, weight="bold", color="#FFFFFF")
            fig.text(0.035, 0.916, "Higher-Timeframe Trend Structure • 20 EMA / 30 SMA • Key Zones", fontsize=8.5, color="#8E94A5")
            fig.text(0.875, 0.950, "QuantFlow Institutional Analysis", fontsize=9.5, color="#8E94A5", ha="right")

            buf = io.BytesIO()
            plt.savefig(buf, format="png", dpi=150, facecolor=fig.get_facecolor(), edgecolor="none")
            plt.close(fig)
            buf.seek(0)
            return buf.getvalue()

        # ==============================================================================
        # EXACT ANCHORED TRADINGVIEW PROJECTION GEOMETRY
        # ==============================================================================
        if is_tp_hit:
            box_start = float(entry_x)
            box_end = float(max(entry_x + 4, exit_x))
            box_width = max(4.0, box_end - box_start)
            x_right_limit = max(n + 2.0, box_end + 4.0)
        elif is_running:
            box_start = float(entry_x)
            box_end = float(max(n - 1 + max(10, projection_bars // 2), entry_x + projection_bars))
            box_width = box_end - box_start
            x_right_limit = box_end + 3.0
        else:
            box_start = float(entry_x)
            box_width = float(max(12, projection_bars))
            box_end = box_start + box_width
            x_right_limit = box_end + 3.0

        x_span = x_right_limit + 1.0

        # ==============================================================================
        # DATA-DRIVEN SETUP OVERLAYS (STRICTLY PRIOR TO ENTRY_X, ZERO PROJECTION OVERLAP)
        # ==============================================================================
        sw_start = max(0, entry_x - 24)
        sw_end = max(sw_start + 2, entry_x + 1)
        sw_lows = lows[sw_start:sw_end]
        sw_highs = highs[sw_start:sw_end]

        if st in ("pa", "priceaction", "price_action"):
            sup_level = float(np.min(sw_lows))
            res_level = float(np.max(sw_highs))
            ax.hlines(sup_level, sw_start, box_start, colors="#00E676", linestyles="--", linewidth=1.1, alpha=0.85, zorder=3)
            _place_label_no_overlap(
                ax, sw_start + 0.5, sup_level - px_span * 0.014, "Support Level",
                "#00E676", x_span, px_span, placed_boxes, ha="left", va="top", y_bounds=label_y_bounds,
            )
            ax.hlines(res_level, sw_start, box_start, colors="#FF5252", linestyles="--", linewidth=1.1, alpha=0.85, zorder=3)
            _place_label_no_overlap(
                ax, sw_start + 0.5, res_level + px_span * 0.014, "Resistance Level",
                "#FF5252", x_span, px_span, placed_boxes, ha="left", va="bottom", y_bounds=label_y_bounds,
            )

        elif st in ("ict", "innercircle", "inner_circle"):
            if len(sw_lows) >= 2:
                if is_long:
                    rel_sw = int(np.argmin(sw_lows))
                    sweep_x = sw_start + rel_sw
                    sweep_level = float(lows[sweep_x])
                    ax.hlines(sweep_level, max(0, sweep_x - 3), box_start, colors="#FF5252", linestyles="--", linewidth=0.95, zorder=3)
                    ax.plot(sweep_x, sweep_level, "x", color="#FF5252", markersize=6, markeredgewidth=1.5, zorder=5)
                    _place_label_no_overlap(
                        ax, sweep_x, sweep_level - px_span * 0.018, "Liquidity Purge (SSL)",
                        "#FF5252", x_span, px_span, placed_boxes, ha="center", va="top", y_bounds=label_y_bounds,
                    )

                    pre_end = max(sw_start + 1, sweep_x + 1)
                    rel_mss = int(np.argmax(highs[sw_start:pre_end]))
                    mss_x = sw_start + rel_mss
                    mss_level = float(highs[mss_x])
                    if mss_x < entry_x:
                        ax.hlines(mss_level, mss_x, box_start, colors="#00E5FF", linestyles=":", linewidth=1.1, zorder=4)
                        _place_label_no_overlap(
                            ax, mss_x, mss_level + px_span * 0.015, "MSS ▴",
                            "#00E5FF", x_span, px_span, placed_boxes, ha="left", va="bottom", y_bounds=label_y_bounds,
                        )
                else:
                    rel_sw = int(np.argmax(sw_highs))
                    sweep_x = sw_start + rel_sw
                    sweep_level = float(highs[sweep_x])
                    ax.hlines(sweep_level, max(0, sweep_x - 3), box_start, colors="#FF5252", linestyles="--", linewidth=0.95, zorder=3)
                    ax.plot(sweep_x, sweep_level, "x", color="#FF5252", markersize=6, markeredgewidth=1.5, zorder=5)
                    _place_label_no_overlap(
                        ax, sweep_x, sweep_level + px_span * 0.018, "Liquidity Purge (BSL)",
                        "#FF5252", x_span, px_span, placed_boxes, ha="center", va="bottom", y_bounds=label_y_bounds,
                    )

                    pre_end = max(sw_start + 1, sweep_x + 1)
                    rel_mss = int(np.argmin(lows[sw_start:pre_end]))
                    mss_x = sw_start + rel_mss
                    mss_level = float(lows[mss_x])
                    if mss_x < entry_x:
                        ax.hlines(mss_level, mss_x, box_start, colors="#00E5FF", linestyles=":", linewidth=1.1, zorder=4)
                        _place_label_no_overlap(
                            ax, mss_x, mss_level - px_span * 0.015, "MSS ▾",
                            "#00E5FF", x_span, px_span, placed_boxes, ha="left", va="top", y_bounds=label_y_bounds,
                        )

                # Authentic 3-candle FVG strictly inside [sweep_x, entry_x] (never fabricated)
                fvg = _detect_real_fvg(plot_df, sweep_x, entry_x, is_long=is_long)
                if fvg is not None:
                    fvg_x, fvg_bot, fvg_top = fvg
                    fvg_w = max(2.0, box_start - fvg_x)
                    ax.add_patch(patches.Rectangle(
                        (fvg_x, fvg_bot), fvg_w, max(fvg_top - fvg_bot, px_span * 0.008),
                        linewidth=0.9, edgecolor="#FFB300", facecolor="#FFB300", alpha=0.18, linestyle=":", zorder=2,
                    ))
                    _place_label_no_overlap(
                        ax, fvg_x + 0.3, (fvg_bot + fvg_top) * 0.5, "FVG",
                        "#FFB300", x_span, px_span, placed_boxes, ha="left", va="center", y_bounds=label_y_bounds,
                    )

        else:  # smc
            if len(sw_lows) >= 2:
                ob_slice_start = max(0, entry_x - 18)
                ob_slice_end = max(ob_slice_start + 1, entry_x)
                if is_long:
                    cand = [i for i in range(ob_slice_start, ob_slice_end) if closes[i] <= opens[i]]
                    ob_x = min(cand, key=lambda i: lows[i]) if cand else max(0, entry_x - 4)
                    ob_top = float(max(opens[ob_x], closes[ob_x]))
                    ob_bottom = float(lows[ob_x])
                    ob_col, ob_lbl = "#00E676", f"+OB ({tf_display.lower()})"
                else:
                    cand = [i for i in range(ob_slice_start, ob_slice_end) if closes[i] >= opens[i]]
                    ob_x = max(cand, key=lambda i: highs[i]) if cand else max(0, entry_x - 4)
                    ob_top = float(highs[ob_x])
                    ob_bottom = float(min(opens[ob_x], closes[ob_x]))
                    ob_col, ob_lbl = "#FF5252", f"-OB ({tf_display.lower()})"

                ob_len = max(1.5, box_start - (ob_x - 0.5))
                ax.add_patch(patches.Rectangle(
                    (ob_x - 0.5, ob_bottom), ob_len, max(ob_top - ob_bottom, px_span * 0.01),
                    linewidth=0.85, edgecolor=ob_col, facecolor=ob_col, alpha=0.14, zorder=2,
                ))
                _place_label_no_overlap(
                    ax, ob_x, ob_top + px_span * 0.010 if is_long else ob_bottom - px_span * 0.010,
                    ob_lbl, ob_col, x_span, px_span, placed_boxes,
                    ha="left", va="bottom" if is_long else "top", y_bounds=label_y_bounds,
                )

                if is_long:
                    sweep_x = sw_start + int(np.argmin(sw_lows))
                    sweep_level = float(lows[sweep_x])
                    ax.hlines(sweep_level, max(0, sweep_x - 3), box_start, colors="#FF5252", linestyles="--", linewidth=0.95, zorder=3)
                    ax.plot(sweep_x, sweep_level, "x", color="#FF5252", markersize=6, markeredgewidth=1.5, zorder=5)
                    _place_label_no_overlap(
                        ax, sweep_x, sweep_level - px_span * 0.018, "Liquidity Sweep",
                        "#FF5252", x_span, px_span, placed_boxes, ha="center", va="top", y_bounds=label_y_bounds,
                    )
                else:
                    sweep_x = sw_start + int(np.argmax(sw_highs))
                    sweep_level = float(highs[sweep_x])
                    ax.hlines(sweep_level, max(0, sweep_x - 3), box_start, colors="#FF5252", linestyles="--", linewidth=0.95, zorder=3)
                    ax.plot(sweep_x, sweep_level, "x", color="#FF5252", markersize=6, markeredgewidth=1.5, zorder=5)
                    _place_label_no_overlap(
                        ax, sweep_x, sweep_level + px_span * 0.018, "Liquidity Sweep",
                        "#FF5252", x_span, px_span, placed_boxes, ha="center", va="bottom", y_bounds=label_y_bounds,
                    )

        # ==============================================================================
        # TRADINGVIEW LONG / SHORT POSITION BOXES (ANCHORED AT ENTRY_X)
        # ==============================================================================
        if is_long:
            tp_box = patches.Rectangle(
                (box_start, entry), box_width, max(tp - entry, px_span * 0.005),
                linewidth=1.0, edgecolor="#2962FF", facecolor="#2962FF", alpha=0.20, zorder=2.1,
            )
            sl_box = patches.Rectangle(
                (box_start, sl), box_width, max(entry - sl, px_span * 0.005),
                linewidth=1.0, edgecolor="#787B86", facecolor="#787B86", alpha=0.18, zorder=2.1,
            )
        else:
            sl_box = patches.Rectangle(
                (box_start, entry), box_width, max(sl - entry, px_span * 0.005),
                linewidth=1.0, edgecolor="#787B86", facecolor="#787B86", alpha=0.18, zorder=2.1,
            )
            tp_box = patches.Rectangle(
                (box_start, tp), box_width, max(entry - tp, px_span * 0.005),
                linewidth=1.0, edgecolor="#2962FF", facecolor="#2962FF", alpha=0.20, zorder=2.1,
            )

        ax.add_patch(tp_box)
        ax.add_patch(sl_box)

        # Entry divider line & trajectory anchored strictly to real bars
        ax.axvline(box_start, color="#D1D4DC", linestyle=":", linewidth=0.9, alpha=0.45, zorder=2.5)
        ax.plot(box_start, entry, "o", color="#D1D4DC", markersize=4.5, zorder=6)

        if is_tp_hit:
            ax.plot([box_start, exit_x], [entry, tp], color="#00E676", linestyle=":", linewidth=1.4, alpha=0.9, zorder=4)
            ax.plot(exit_x, tp, "*", color="#00E676", markersize=9, zorder=7)
        elif is_running:
            ax.plot([box_start, n - 1], [entry, cur_px], color="#2962FF", linestyle=":", linewidth=1.25, alpha=0.85, zorder=4)
            ax.plot([n - 1, box_end], [cur_px, tp], color="#2962FF", linestyle=":", linewidth=0.95, alpha=0.60, zorder=4)
        else:
            ax.plot([box_start, box_end], [entry, tp], color="#2962FF", linestyle=":", linewidth=1.25, alpha=0.85, zorder=4)

        ax.hlines(entry, box_start, box_end, colors="#D1D4DC", linestyles="--", linewidth=1.0, zorder=5)
        ax.hlines(tp, box_start, box_end, colors="#2962FF" if not is_tp_hit else "#00E676", linestyles="-", linewidth=1.25, zorder=5)
        ax.hlines(sl, box_start, box_end, colors="#787B86", linestyles="-", linewidth=1.25, zorder=5)

        # Methodology-specific Target & SL outer labels (right-aligned along box_end, outside boxes)
        if st in ("pa", "priceaction", "price_action"):
            tp_target_name = "Target: Key Level"
            invalidation_name = "Invalidation (SL)"
            target_badge = "Target Hit"
            method_badge_text = "Price Action"
        elif st in ("ict", "innercircle", "inner_circle"):
            tp_target_name = "DOL Target: BSL" if is_long else "DOL Target: SSL"
            invalidation_name = "Invalidation (SL)"
            target_badge = "DOL Target"
            method_badge_text = "ICT Model"
        else:
            tp_target_name = "Target: BSL" if is_long else "Target: SSL"
            invalidation_name = "Order Block SL"
            target_badge = "BSL Target" if is_long else "SSL Target"
            method_badge_text = "SMC Setup"

        _place_label_no_overlap(
            ax, box_end, tp + (px_span * 0.015 if is_long else -px_span * 0.015),
            tp_target_name, "#00E676" if is_tp_hit else "#2962FF",
            x_span, px_span, placed_boxes,
            ha="right", va="bottom" if is_long else "top", y_bounds=label_y_bounds, zorder=6,
        )
        _place_label_no_overlap(
            ax, box_end, sl - (px_span * 0.015 if is_long else -px_span * 0.015),
            invalidation_name, "#9CA3AF",
            x_span, px_span, placed_boxes,
            ha="right", va="top" if is_long else "bottom", fontsize=7.0, y_bounds=label_y_bounds, zorder=6,
        )

        # Current market crosshair (subtle)
        ax.axhline(cur_px, color="#787B86", linestyle=":", linewidth=0.7, alpha=0.55, zorder=3.5)

        # Docked Status HUD Pill at top-left headroom (ZERO overlap with candles or boxes)
        pip_mult = 100 if is_jpy else (10 if is_gold else 10000)
        if is_running:
            pnl_pips = (cur_px - entry) * pip_mult if is_long else (entry - cur_px) * pip_mult
            sl_pips_val = float(sig.get("sl_pips") or max(abs(entry - sl) * pip_mult, 1.0))
            r_val = pnl_pips / sl_pips_val if sl_pips_val > 0 else 0.0
            pill_text = f"{method_badge_text}  •  Open PnL: {pnl_pips:+.1f} pips ({r_val:+.2f}R)  |  R:R 1:{rr_val:.2f}"
            edge_col = "#2962FF"
        elif is_tp_hit:
            tp_pips_val = float(sig.get("realized_pips") or sig.get("tp_pips") or abs(tp - entry) * pip_mult)
            realized_r_val = float(sig.get("realized_r") or rr_val)
            pill_text = f"{target_badge} Reached: +{tp_pips_val:.1f} pips (+{realized_r_val:.2f}R)  |  Status: CLOSED WIN"
            edge_col = "#00E676"
        else:
            tp_pips_val = float(sig.get("tp_pips") or abs(tp - entry) * pip_mult)
            sl_pips_val = float(sig.get("sl_pips") or abs(entry - sl) * pip_mult)
            pill_text = f"{method_badge_text}  •  SL {sl_pips_val:.1f}p / TP +{tp_pips_val:.1f}p  |  R:R 1:{rr_val:.2f}"
            edge_col = "#2962FF"

        ax.text(
            0.014, 0.972, pill_text, transform=ax.transAxes,
            color="#FFFFFF", fontsize=8.3, weight="bold", va="top", ha="left", zorder=8,
            bbox=dict(boxstyle="round,pad=0.38", facecolor="#1E222D", edgecolor=edge_col, alpha=0.92, linewidth=0.95),
        )

        # Configure axes & non-overlapping right price badges
        ax.set_xlim(-1, x_right_limit)
        ax.set_ylim(y_min, y_max)
        ax.yaxis.tick_right()
        ax.yaxis.set_label_position("right")
        ax.tick_params(colors="#787B86", labelsize=8.8, length=4)
        ax.grid(True, color="#2A2E39", linestyle="-", linewidth=0.5, alpha=0.45)

        cur_px_bg = "#2962FF" if (is_running or is_tp_hit) else "#363A45"
        badges: List[Tuple[float, str, str, str]] = [
            (tp, "#FFFFFF", "#00B248" if is_tp_hit else "#2962FF", "TP"),
            (entry, "#131722", "#D1D4DC", "ENTRY"),
            (sl, "#FFFFFF", "#6B7280", "SL"),
        ]
        # Only add CUR badge separately if it isn't an exact duplicate of ENTRY
        if abs(cur_px - entry) > px_span * 0.008:
            badges.append((cur_px, "#FFFFFF", cur_px_bg, "CUR"))
        _render_right_axis_badges(ax, badges, digits=digits, y_min=y_min, y_max=y_max)

        # X-Axis timestamps strictly on historical bars (including entry bar)
        step = max(1, n // 6)
        tick_locs = list(range(0, n, step))
        ts_idx = _extract_time_index(plot_df)
        if ts_idx is not None and len(ts_idx) == n:
            ax.set_xticks(tick_locs)
            ax.set_xticklabels([ts_idx[i].strftime("%d %b %H:%M") for i in tick_locs], color="#787B86", fontsize=8.5)
        else:
            ax.set_xticks([])

        if st in ("pa", "priceaction", "price_action"):
            sub_title = "Pure Price Action • Key Horizontal Support & Resistance • Clean Retest Flow"
        elif st in ("ict", "innercircle", "inner_circle"):
            sub_title = "ICT Model • Draw on Liquidity • Market Structure Shift • Fair Value Gaps"
        else:
            sub_title = "Smart Money Concepts (SMC) • Liquidity Sweeps • Order Blocks • 20 EMA"

        fig.text(0.035, 0.950, f"{display_pair}  •  {tf_display}", fontsize=14, weight="bold", color="#FFFFFF")
        fig.text(0.035, 0.916, sub_title, fontsize=8.5, color="#8E94A5")
        fig.text(0.875, 0.950, "QuantFlow Institutional Analysis", fontsize=9.5, color="#8E94A5", ha="right")

        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=150, facecolor=fig.get_facecolor(), edgecolor="none")
        plt.close(fig)
        buf.seek(0)
        return buf.getvalue()

    except Exception as e:
        logger.error(f"generate_trade_chart failed: {e}", exc_info=True)
        try:
            plt.close("all")
        except Exception:
            pass
        return None
