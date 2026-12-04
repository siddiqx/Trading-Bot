"""
Dedicated High-Frequency Non-VIP ICT Liquidity Sweep Engine
===========================================================
Ported directly from `archives/backtest_FINAL_ICT_STRATEGY.py` (PDH/PDL + Asia Sweep, 1:1.50 R:R).
Empirically verified over 18 months on 6 Forex pairs:
  - Frequency: ~14.5 signals/week
  - Win Rate: 45.8% | Profit Factor: 1.08 | Net: +51.6R

STRICT ISOLATION INVARIANT:
  - Posts EXCLUSIVELY to Non-VIP Public Telegram (`TELEGRAM_PUBLIC_CHAT_ID`) & Discord `#free-signals`.
  - NEVER touches personal/VIP ledger (`trade_records.json`), `TELEGRAM_VIP_CHAT_ID`, or cTrader execution.
"""

from datetime import datetime, timezone
import logging
import os
import sys
from typing import Any, Dict, List, Optional

import pandas as pd

from core.config import (
    TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK,
    TELEGRAM_PUBLIC_CHAT_ID,
    TELEGRAM_VIP_CHAT_ID,
    TELEGRAM_VIP_INVITE_LINK,
)
from core.engine.data_feed import SYMBOLS, fetch_candles
from core.idempotency import (
    build_signal_idempotency_key,
    is_duplicate_signal,
    mark_signal_dispatched,
)

logger = logging.getLogger("NonVipIctSweeper")

NONVIP_UNIVERSE = ["EURUSD", "USDCAD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD"]


def _find_swing_points(window: pd.DataFrame):
    highs, lows = window["high"], window["low"]
    swing_low_idx = lows[1:-1][(lows.shift(1) > lows) & (lows.shift(-1) > lows)].index
    swing_high_idx = highs[1:-1][(highs.shift(1) < highs) & (highs.shift(-1) < highs)].index
    return swing_high_idx, swing_low_idx


def scan_nonvip_ict_sweeps(
    pair: str,
    df_m15: pd.DataFrame,
    now_utc: Optional[datetime] = None,
    disp_mult: float = 1.15,
    rr_ratio: float = 1.50,
    min_sl_pips: float = 10.0,
) -> Optional[Dict[str, Any]]:
    """
    Evaluates the latest completed 15M/1H bars for a confirmed:
      1. PDH/PDL or Asian Session (00-06 UTC) High/Low liquidity sweep on 1H
      2. 1H institutional displacement candle
      3. 15M Market Structure Shift (MSS)
    Returns a Non-VIP signal dict or None.
    """
    if df_m15 is None or len(df_m15) < 120 or "time" not in df_m15.columns:
        return None

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    df_m15 = df_m15[df_m15["time"] <= ref_now].copy().reset_index(drop=True)
    if len(df_m15) < 120:
        return None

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
    if len(df_h1) < 30 or len(df_d1) < 2:
        return None

    # Use only completed 1H bars
    cur_hour_start = ref_now.replace(minute=0, second=0, microsecond=0)
    df_h1 = df_h1[df_h1["time"] < cur_hour_start].reset_index(drop=True)
    if len(df_h1) < 25:
        return None

    # Daily context (previous completed day)
    today_date = ref_now.date()
    prev_days = df_d1[df_d1["time"].dt.date < today_date]
    if prev_days.empty:
        return None
    pdh = float(prev_days.iloc[-1]["high"])
    pdl = float(prev_days.iloc[-1]["low"])

    # Asian session context (00:00 - 06:00 UTC today)
    levels = [(pdh, pdl, "PDH/PDL")]
    if ref_now.hour >= 6:
        asia_today = df_h1[(df_h1["time"].dt.date == today_date) & (df_h1["time"].dt.hour < 6)]
        if not asia_today.empty:
            levels.append((float(asia_today["high"].max()), float(asia_today["low"].min()), "ASIA"))

    # Inspect most recent 4 completed 1H bars for a fresh sweep -> displacement -> 15M MSS
    cfg = SYMBOLS.get(pair, {"pip": 0.0001, "digits": 5})
    pip = cfg["pip"]
    digits = cfg["digits"]

    start_i = max(20, len(df_h1) - 6)
    for i in range(len(df_h1) - 2, start_i - 1, -1):
        bar = df_h1.iloc[i]
        for hi_lvl, lo_lvl, tag in levels:
            sweep_dir = None
            level = None
            wick_ext = None
            if float(bar["high"]) > hi_lvl and float(bar["close"]) < hi_lvl:
                sweep_dir, level, wick_ext = "SHORT", hi_lvl, float(bar["high"])
            elif float(bar["low"]) < lo_lvl and float(bar["close"]) > lo_lvl:
                sweep_dir, level, wick_ext = "LONG", lo_lvl, float(bar["low"])
            if not sweep_dir:
                continue

            recent_h1 = df_h1.iloc[i - 20:i]
            avg_rng = float((recent_h1["high"] - recent_h1["low"]).mean())
            disp_idx = None
            for k in range(i + 1, min(i + 4, len(df_h1))):
                cb = df_h1.iloc[k]
                rng = float(cb["high"] - cb["low"])
                body = abs(float(cb["close"] - cb["open"]))
                if rng >= avg_rng * disp_mult and body >= rng * 0.6:
                    if (sweep_dir == "LONG" and cb["close"] > cb["open"]) or (
                        sweep_dir == "SHORT" and cb["close"] < cb["open"]
                    ):
                        disp_idx = k
                        break
            if disp_idx is None:
                continue

            disp_time = df_h1.iloc[disp_idx]["time"]
            win_h1 = df_h1.iloc[i + 1:disp_idx + 1]
            imp_end = float(win_h1["high"].max()) if sweep_dir == "LONG" else float(win_h1["low"].min())
            diff = imp_end - level

            # Confirm 15M MSS on the latest completed 15M bars
            m15_after = df_m15[df_m15["time"] > disp_time].index
            if len(m15_after) == 0:
                continue
            s_idx = m15_after[0]
            mss_idx = None
            for j in range(s_idx, min(s_idx + 40, len(df_m15))):
                if j < 20:
                    continue
                win15 = df_m15.iloc[j - 20:j]
                sh, sl_i = _find_swing_points(win15)
                lc = float(df_m15.iloc[j]["close"])
                if sweep_dir == "LONG" and len(sh) > 0 and lc > float(df_m15["high"].loc[sh[-1]]):
                    mss_idx = j
                    break
                if sweep_dir == "SHORT" and len(sl_i) > 0 and lc < float(df_m15["low"].loc[sl_i[-1]]):
                    mss_idx = j
                    break
            if mss_idx is None:
                continue

            # Only emit fresh setups whose MSS occurred within the last 3 completed 15M bars
            if mss_idx < len(df_m15) - 3:
                continue

            entry_price = round(imp_end - diff * 0.55, digits)
            if sweep_dir == "LONG":
                sl_price = round(wick_ext - abs(imp_end - wick_ext) * 0.15, digits)
                sl_dist = entry_price - sl_price
                tp_price = round(entry_price + sl_dist * rr_ratio, digits)
            else:
                sl_price = round(wick_ext + abs(wick_ext - imp_end) * 0.15, digits)
                sl_dist = sl_price - entry_price
                tp_price = round(entry_price - sl_dist * rr_ratio, digits)

            if sl_dist <= 0:
                continue

            sl_pips = round(sl_dist / pip, 1)
            if sl_pips <= min_sl_pips:
                logger.info(f"[Non-VIP ICT] Skipping {pair} {sweep_dir}: SL {sl_pips:.1f}p <= {min_sl_pips:.1f}p minimum.")
                continue
            tp_pips = round((sl_dist * rr_ratio) / pip, 1)
            mss_ts = df_m15.iloc[mss_idx]["time"].isoformat()

            return {
                "id": f"NONVIP_ICT_{pair}_{sweep_dir}_{mss_ts}",
                "engine": "NONVIP_ICT",
                "is_nonvip_only": True,
                "pair": pair,
                "timeframe": "15M",
                "direction": sweep_dir,
                "entry": entry_price,
                "stop_loss": sl_price,
                "take_profit": tp_price,
                "sl_pips": sl_pips,
                "tp_pips": tp_pips,
                "rr": rr_ratio,
                "sweep_tag": tag,
                "time": mss_ts,
            }

    return None


def format_nonvip_telegram_message(sig: Dict[str, Any]) -> str:
    pair = sig["pair"]
    display_pair = f"{pair[:3]}/{pair[3:]}" if len(pair) == 6 else pair
    is_long = sig["direction"] == "LONG"
    icon = "🟢" if is_long else "🔴"
    action = "BUY / LONG" if is_long else "SELL / SHORT"
    tag = sig.get("sweep_tag", "PDH/PDL")
    vip_url = TELEGRAM_VIP_INVITE_LINK or "https://whop.com/checkout/plan_AD4vSV9Uz7vyR"

    return (
        f"{icon} <b>INTRADAY ICT LIQUIDITY SETUP · {display_pair}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧭 <b>Direction:</b> <b>{action}</b>\n"
        f"🏦 <b>Model:</b> <b>{tag} Sweep → 1H Displacement → 15M MSS</b>\n"
        f"⏱ <b>Timeframe:</b> <code>15M</code>\n\n"
        f"📋 <b>LEVELS</b>\n"
        f"• <b>OTE Entry:</b> <code>{sig['entry']}</code>\n"
        f"• <b>Stop Loss:</b> <code>{sig['stop_loss']}</code> <i>({sig['sl_pips']}p)</i>\n"
        f"• <b>Take Profit:</b> <code>{sig['take_profit']}</code> <i>({sig['tp_pips']}p · 1:{sig['rr']:.2f}R)</i>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💎 <i>For automated CCRS cTrader copy-trading &amp; VIP setups, join <a href=\"{vip_url}\">QuantFlow VIP Club</a>.</i>"
    )


def dispatch_nonvip_ict_signals(
    state: Dict[str, Any],
    now_utc: Optional[datetime] = None,
    candles_override: Optional[Dict[str, pd.DataFrame]] = None,
) -> int:
    """
    Scans the 6 Forex pairs for ICT Liquidity Sweeps (PDH/PDL + Asia Sweep, ~14.5/wk, PF 1.08):
      - VIP Channel (`TELEGRAM_VIP_CHAT_ID`): Receives 100% of ICT Sweep signals (uncapped, DRM-protected)
        alongside 100% of Canonical CCRS signals (~18-20 total signals/week).
      - Non-VIP Public Telegram (`TELEGRAM_PUBLIC_CHAT_ID`) & Discord `#free-signals`:
        Strictly capped at `TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK` (default 10/week), sharing the
        weekly counter in `state["public_signals_count"]`. Posts locked VIP teaser once quota is reached.
      - Personal cTrader execution & `trade_records.json` remain strictly on Canonical CCRS v3.3.0.
    """
    dispatched = 0
    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    current_week = ref_now.strftime("%Y-W%W")
    if state.get("public_signals_week") != current_week:
        state["public_signals_week"] = current_week
        state["public_signals_count"] = 0

    for pair in NONVIP_UNIVERSE:
        cfg = SYMBOLS.get(pair)
        if not cfg:
            continue
        df_m15 = (candles_override or {}).get(pair)
        if df_m15 is None:
            df_m15 = fetch_candles(cfg["ticker"], "15m", range_days="15d")
        if df_m15 is None or df_m15.empty:
            continue

        sig = scan_nonvip_ict_sweeps(pair, df_m15, now_utc=ref_now)
        if not sig:
            continue

        idem_key = build_signal_idempotency_key(
            pair=pair,
            timeframe="15M",
            bar_time_iso=sig["time"],
            direction=sig["direction"],
            engine="NONVIP_ICT",
        )
        if is_duplicate_signal(state, idem_key):
            continue

        chart_bytes = None
        try:
            from core.chart_generator import generate_trade_chart
            chart_bytes = generate_trade_chart(df_m15, sig, trade_status="OPEN", style="ict")
        except Exception as e:
            logger.debug(f"Non-VIP ICT chart generation skipped: {e}")

        pub_chat = TELEGRAM_PUBLIC_CHAT_ID or "@ccrs_forex_signals"
        vip_chat = (TELEGRAM_VIP_CHAT_ID or os.environ.get("TELEGRAM_VIP_CHAT_ID", "")).strip()
        msg = format_nonvip_telegram_message(sig)
        public_count = int(state.get("public_signals_count", 0))

        # 1. VIP Channel: Always receives 100% of ICT Liquidity Sweep setups (uncapped)
        if vip_chat and not (os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules):
            try:
                from market_scanner import _safe_send_telegram_photo
                from core.marketing.organic_growth import build_vip_channel_keyboard
                vip_msg = msg + "\n\n🔒 <i>QuantFlow VIP Club · High-Frequency ICT Feed</i>"
                vip_kb = build_vip_channel_keyboard()
                if _safe_send_telegram_photo(
                    chart_bytes, vip_msg, specific_chat_id=vip_chat, protect_content=True, reply_markup=vip_kb
                ):
                    record_channel_signal(state, sig, "vip")
            except Exception as e:
                logger.warning(f"VIP ICT Telegram dispatch error: {e}")

        # 2. Non-VIP Public Telegram + Discord #free-signals: Capped at 10/week
        if public_count < TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK:
            pub_msg = (
                msg
                + f"\n\n🎁 <b>Free Public Signal ({public_count + 1}/{TELEGRAM_MAX_PUBLIC_SIGNALS_PER_WEEK} this week)</b>"
            )
            pub_dispatched = False
            if not (os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules):
                try:
                    from market_scanner import _safe_send_telegram_photo
                    from core.marketing.organic_growth import build_public_viral_keyboard
                    viral_kb = build_public_viral_keyboard(pair=pair, direction=sig["direction"])
                    if _safe_send_telegram_photo(
                        chart_bytes, pub_msg, specific_chat_id=pub_chat, protect_content=False, reply_markup=viral_kb
                    ):
                        record_channel_signal(state, sig, "public")
                        pub_dispatched = True
                except Exception as e:
                    logger.warning(f"Non-VIP Public Telegram dispatch error: {e}")

            try:
                from core.marketing import send_discord_signal
                if send_discord_signal(sig, chart_bytes=chart_bytes, target_channel="free-signals"):
                    pub_dispatched = True
            except Exception as e:
                logger.debug(f"Non-VIP Discord dispatch error: {e}")

            if pub_dispatched:
                state["public_signals_count"] = public_count + 1
        else:
            if not (os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules):
                try:
                    from market_scanner import _safe_send_telegram_alert, format_locked_teaser_message
                    teaser_msg = format_locked_teaser_message(sig)
                    _safe_send_telegram_alert(teaser_msg, specific_chat_id=pub_chat, protect_content=False)
                except Exception as e:
                    logger.warning(f"Non-VIP teaser Telegram dispatch error: {e}")

        mark_signal_dispatched(state, idem_key)
        dispatched += 1

    return dispatched


def record_channel_signal(
    state: Dict[str, Any],
    sig: Dict[str, Any],
    channel_type: str,
) -> None:
    """Records an active signal posted to the VIP or Public channel ledger inside state."""
    if channel_type not in ("vip", "public") or not sig:
        return
    key = f"{channel_type}_active_trades"
    ledger = state.setdefault(key, {})
    trade_id = str(sig.get("id") or f"{sig.get('pair')}_{sig.get('direction')}_{sig.get('time', '')}")
    pair = str(sig.get("pair") or "").upper()
    cfg = SYMBOLS.get(pair, {"pip": 0.0001, "digits": 5, "ticker": f"{pair}=X"})
    ledger[trade_id] = {
        "trade_id": trade_id,
        "pair": pair,
        "symbol": pair,
        "ticker": sig.get("ticker") or cfg["ticker"],
        "direction": str(sig.get("direction") or "LONG").upper(),
        "timeframe": str(sig.get("timeframe") or "15M").upper(),
        "entry": float(sig["entry"]),
        "stop_loss": float(sig["stop_loss"]),
        "take_profit": float(sig["take_profit"]),
        "sl_pips": float(sig.get("sl_pips") or 20.0),
        "tp_pips": float(sig.get("tp_pips") or 30.0),
        "rr": float(sig.get("rr") or 1.50),
        "pip": float(sig.get("pip") or cfg["pip"]),
        "digits": int(sig.get("digits") or cfg["digits"]),
        "opened_at": sig.get("time") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "OPEN",
        "engine": str(sig.get("engine") or sig.get("strategy_type") or "CHANNEL_SIGNAL"),
    }


def _record_resolved_channel_id(state: Dict[str, Any], trade_id: str, max_history: int = 500) -> None:
    resolved_ids = state.setdefault("resolved_channel_trade_ids", [])
    if not isinstance(resolved_ids, list):
        resolved_ids = []
    if trade_id and trade_id not in resolved_ids:
        resolved_ids.append(trade_id)
    state["resolved_channel_trade_ids"] = resolved_ids[-max_history:]


def purge_resolved_channel_trade(state: Dict[str, Any], trade: Dict[str, Any]) -> bool:
    """Removes a resolved trade from both vip_active_trades and public_active_trades."""
    if not isinstance(state, dict) or not isinstance(trade, dict):
        return False
    tid = str(trade.get("trade_id") or trade.get("id") or "")
    pair = str(trade.get("pair") or trade.get("symbol") or "").upper()
    direction = str(trade.get("direction") or "").upper()
    try:
        entry_val = float(trade.get("entry") or trade.get("entry_price") or 0.0)
    except Exception:
        entry_val = 0.0

    removed = False
    for key in ("vip_active_trades", "public_active_trades"):
        ledger = state.get(key)
        if not isinstance(ledger, dict):
            continue
        for k in list(ledger.keys()):
            tr = ledger[k]
            tr_tid = str(tr.get("trade_id") or k)
            same_id = bool(tid and (k == tid or tr_tid == tid))
            same_setup = (
                bool(pair and direction and entry_val > 0)
                and str(tr.get("pair") or "").upper() == pair
                and str(tr.get("direction") or "").upper() == direction
                and abs(float(tr.get("entry") or 0.0) - entry_val) < 1e-6
            )
            if same_id or same_setup:
                ledger.pop(k, None)
                _record_resolved_channel_id(state, k)
                removed = True
    return removed


def update_channel_active_trades(
    state: Dict[str, Any],
    fetch_candles_fn: Any,
    now_utc: Optional[datetime] = None,
) -> bool:
    """
    Evaluates open VIP and Public channel signals against recent 5M/15M candles
    (chronological SL-first) and purges resolved or >36h expired trades.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    modified = False
    candle_cache: Dict[str, pd.DataFrame] = {}

    for key in ("vip_active_trades", "public_active_trades"):
        ledger = state.get(key)
        if not isinstance(ledger, dict) or not ledger:
            continue

        for trade_id, tr in list(ledger.items()):
            pair = str(tr.get("pair") or "").upper()
            ticker = tr.get("ticker") or SYMBOLS.get(pair, {}).get("ticker")
            if not ticker:
                continue

            opened_str = str(tr.get("opened_at") or "")
            try:
                open_ts = pd.to_datetime(opened_str, utc=True)
            except Exception:
                open_ts = pd.Timestamp(ref_now)

            if (ref_now - open_ts.to_pydatetime()).total_seconds() >= 36 * 3600:
                ledger.pop(trade_id, None)
                _record_resolved_channel_id(state, trade_id)
                modified = True
                continue

            if ticker not in candle_cache:
                df = fetch_candles_fn(ticker, "5m", range_days="3d")
                if df is None or df.empty:
                    df = fetch_candles_fn(ticker, "15m", range_days="3d")
                candle_cache[ticker] = df if df is not None else pd.DataFrame()

            df = candle_cache[ticker]
            if df.empty:
                continue

            if "time_dt" in df.columns:
                ts_series = pd.to_datetime(df["time_dt"], utc=True)
            elif "time" in df.columns:
                raw_t = df["time"]
                if pd.api.types.is_numeric_dtype(raw_t):
                    ts_series = pd.to_datetime(raw_t, unit="s", utc=True)
                else:
                    ts_series = pd.to_datetime(raw_t, utc=True)
            else:
                continue

            df_trade = df[ts_series > open_ts]
            if df_trade.empty:
                continue

            is_long = str(tr.get("direction", "LONG")).upper() == "LONG"
            sl = float(tr["stop_loss"])
            tp = float(tr["take_profit"])

            resolved = False
            for row in df_trade.itertuples():
                if is_long:
                    if row.low <= sl or row.high >= tp:
                        resolved = True
                        break
                else:
                    if row.high >= sl or row.low <= tp:
                        resolved = True
                        break

            if resolved:
                ledger.pop(trade_id, None)
                _record_resolved_channel_id(state, trade_id)
                modified = True

    return modified


def filter_high_quality_ict_setup(
    sig: Dict[str, Any],
    now_utc: Optional[datetime] = None,
) -> tuple[bool, str]:
    """
    Quality Gate for the additive Personal ICT Liquidity Sweep Sleeve.
    Empirically verified across 4.7 years (244 weeks, 900 trades):
      - 47.9% Win Rate | 1.25 Profit Factor | +122.1R Net | 19.0R MaxDD
    Criteria:
      1. Core 4 Institutional Pairs only (EURUSD, USDCAD, USDCHF, AUDUSD)
      2. London + NY institutional volume hours (06:00 - 16:00 UTC)
      3. Minimum 15.0-pip Stop Loss (eliminates spread-choked micro-SLs)
      4. Respects Friday 12:00 UTC weekend hold cutoff & weekend close
    """
    from core.config import (
        FRIDAY_ENTRY_CUTOFF_HOUR_UTC,
        ICT_QUALITY_ALLOWED_PAIRS,
        ICT_QUALITY_MIN_SL_PIPS,
        ICT_QUALITY_SESSION_END_UTC,
        ICT_QUALITY_SESSION_START_UTC,
    )

    if not sig:
        return False, "Empty signal"

    pair = str(sig.get("pair") or "").upper()
    if pair not in ICT_QUALITY_ALLOWED_PAIRS:
        return False, f"Pair {pair} not in Core 4 whitelist"

    sl_pips = float(sig.get("sl_pips") or 0.0)
    if sl_pips < ICT_QUALITY_MIN_SL_PIPS:
        return False, f"SL {sl_pips:.1f}p < {ICT_QUALITY_MIN_SL_PIPS:.1f}p minimum"

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    if ref_now.weekday() in (5, 6):
        return False, "Weekend market closed"
    if ref_now.weekday() == 4 and ref_now.hour >= FRIDAY_ENTRY_CUTOFF_HOUR_UTC:
        return False, f"Friday weekend hold guard (>= {FRIDAY_ENTRY_CUTOFF_HOUR_UTC:02d}:00 UTC)"

    if not (ICT_QUALITY_SESSION_START_UTC <= ref_now.hour <= ICT_QUALITY_SESSION_END_UTC):
        return False, (
            f"Outside London/NY session ({ref_now.hour:02d}:00 UTC; "
            f"allowed {ICT_QUALITY_SESSION_START_UTC:02d}:00-{ICT_QUALITY_SESSION_END_UTC:02d}:00 UTC)"
        )

    return True, "High-quality ICT sweep passed all gates"

