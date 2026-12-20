"""Zero-look-ahead daily signal generator and risk-capped sizing engine for PROP6."""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from core.prop6.config import CRYPTO_KEYS, DEFAULT_ACCOUNT_SIZES, INDEX_KEYS, PROP6_INSTRUMENTS, Prop6Config


def fetch_yf_daily_completed(symbol: str, days_back: int = 420, timeout: int = 20, retries: int = 2) -> pd.DataFrame:
    """Fetch public Yahoo Finance daily OHLC, strictly excluding any in-progress UTC bar."""
    end_unix = int(time.time())
    start_unix = end_unix - days_back * 86400
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(symbol)}"
        f"?period1={start_unix}&period2={end_unix}&interval=1d&events=div%2Csplits"
    )
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (PROP6-Scanner/4.0)"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["chart"]["result"][0]
            ts = res.get("timestamp", [])
            q = res["indicators"]["quote"][0]
            adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose", q.get("close"))
            df = pd.DataFrame({
                "date": pd.to_datetime(ts, unit="s", utc=True).normalize().tz_localize(None),
                "open": q.get("open"),
                "high": q.get("high", q.get("close")),
                "low": q.get("low", q.get("close")),
                "close": q.get("close"),
                "adj_close": adj,
            })
            df = df.dropna(subset=["close"]).drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
            today_utc = pd.Timestamp(datetime.now(timezone.utc).date())
            # Strict completed-bar discipline: never peek at today's forming candle.
            df = df[df["date"] < today_utc].reset_index(drop=True)
            return df
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch Yahoo Finance data for {symbol}: {last_err}")


def fetch_all_prop6_data(days_back: int = 420) -> Dict[str, pd.DataFrame]:
    """Download completed daily OHLC bars for all 6 PROP6 markets + 3M T-bill (^IRX)."""
    out: Dict[str, pd.DataFrame] = {}
    for key, meta in PROP6_INSTRUMENTS.items():
        df = fetch_yf_daily_completed(meta["yf_symbol"], days_back=days_back)
        if len(df) < 206:
            raise RuntimeError(f"Insufficient completed daily bars for {key} ({meta['yf_symbol']}): {len(df)}")
        out[key] = df
    try:
        out["IRX"] = fetch_yf_daily_completed("^IRX", days_back=60, retries=1)
    except Exception:
        out["IRX"] = pd.DataFrame({"date": [pd.Timestamp(datetime.now(timezone.utc).date())], "close": [0.0]})
    return out


def compute_rsi2(close_s: pd.Series) -> pd.Series:
    d = close_s.diff()
    gain = d.clip(lower=0.0).ewm(alpha=0.5, adjust=False).mean()
    loss = (-d.clip(upper=0.0)).ewm(alpha=0.5, adjust=False).mean()
    return 100.0 - 100.0 / (1.0 + gain / (loss + 1e-12))


def compute_atr14(df: pd.DataFrame) -> float:
    h = df["high"].astype(float) if "high" in df.columns else df["close"].astype(float)
    l = df["low"].astype(float) if "low" in df.columns else df["close"].astype(float)
    c = df["close"].astype(float)
    pc = c.shift(1)
    tr = pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    val = tr.rolling(14, min_periods=5).mean().iloc[-1]
    if np.isfinite(val) and val > 0:
        return float(val)
    return float(c.iloc[-1] * 0.02)


def evaluate_rsi2_state(
    close_s: pd.Series,
    entry_threshold: float = 10.0,
    exit_sma_len: int = 5,
    trend_sma_len: int = 200,
) -> Dict[str, Any]:
    """Run deterministic stateful 2-Day Stock Dip Buyer machine on completed daily closes."""
    rv = compute_rsi2(close_s).to_numpy(dtype=float)
    s_exit = close_s.rolling(exit_sma_len).mean().to_numpy(dtype=float)
    s_trend = close_s.rolling(trend_sma_len).mean().to_numpy(dtype=float)
    c = close_s.to_numpy(dtype=float)

    cur = 0
    start_idx = max(trend_sma_len, exit_sma_len)
    for i in range(start_idx, len(c)):
        if not (np.isfinite(c[i]) and np.isfinite(rv[i]) and np.isfinite(s_exit[i])):
            continue
        if cur == 0 and rv[i] < entry_threshold and np.isfinite(s_trend[i]) and c[i] > s_trend[i]:
            cur = 1
        elif cur == 1 and c[i] >= s_exit[i]:
            cur = 0

    return {
        "close": float(c[-1]),
        "rsi2": float(rv[-1]),
        "sma_exit": float(s_exit[-1]),
        "sma_trend": float(s_trend[-1]),
        "state": "LONG" if cur == 1 else "FLAT",
    }


def _size_single_position(
    key: str,
    price: float,
    atr14: float,
    base_weight: float,
    active: bool,
    account_usd: float,
    max_risk_per_pos_pct: float,
    atr_sl_mult: float,
    exit_rule: str,
    min_stop_price: Optional[float] = None,
) -> Dict[str, Any]:
    hard_sl = price - atr_sl_mult * atr14
    if min_stop_price is not None and min_stop_price < price:
        hard_sl = max(hard_sl, min_stop_price)
    sl_dist = max(price - hard_sl, price * 0.005)
    sl_pct = sl_dist / price
    max_risk_usd = account_usd * (max_risk_per_pos_pct / 100.0)

    if not active or base_weight <= 0.0:
        return {
            "symbol": key,
            "cfd_name": PROP6_INSTRUMENTS[key]["cfd_name"],
            "active": False,
            "signal": "FLAT",
            "price": round(price, 4),
            "hard_sl": round(hard_sl, 4),
            "sl_pct": round(sl_pct * 100.0, 2),
            "target_wt_pct": 0.0,
            "notional_usd": 0.0,
            "risk_usd": 0.0,
            "risk_pct": 0.0,
            "capped_by_sl": False,
            "exit_rule": exit_rule,
        }

    desired_notional = account_usd * base_weight
    max_notional_by_risk = max_risk_usd / sl_pct
    capped = max_notional_by_risk < desired_notional
    notional = min(desired_notional, max_notional_by_risk)
    risk_usd = notional * sl_pct
    return {
        "symbol": key,
        "cfd_name": PROP6_INSTRUMENTS[key]["cfd_name"],
        "active": True,
        "signal": "LONG",
        "price": round(price, 4),
        "hard_sl": round(hard_sl, 4),
        "sl_pct": round(sl_pct * 100.0, 2),
        "target_wt_pct": round((notional / account_usd) * 100.0, 2),
        "notional_usd": round(notional, 2),
        "risk_usd": round(risk_usd, 2),
        "risk_pct": round((risk_usd / account_usd) * 100.0, 2),
        "capped_by_sl": bool(capped),
        "exit_rule": exit_rule,
    }


def build_account_plan(
    signals: Dict[str, Dict[str, Any]],
    data_map: Dict[str, pd.DataFrame],
    cfg: Prop6Config,
    account_usd: float,
) -> Dict[str, Any]:
    rules = cfg.rules
    pace_p = cfg.pace_params
    excl = cfg.excluded_symbols

    active_idx_keys = [k for k in INDEX_KEYS if k not in excl and k in signals]
    per_idx_wt = pace_p["idx_gross"] / max(1, len(active_idx_keys))
    positions: List[Dict[str, Any]] = []

    for key in active_idx_keys:
        sig = signals[key]
        df = data_map[key]
        positions.append(
            _size_single_position(
                key=key,
                price=float(df["close"].iloc[-1]),
                atr14=compute_atr14(df),
                base_weight=per_idx_wt,
                active=(sig["state"] == "LONG"),
                account_usd=account_usd,
                max_risk_per_pos_pct=cfg.max_risk_per_pos_pct,
                atr_sl_mult=cfg.atr_sl_mult,
                exit_rule=f"Close >= SMA({cfg.rsi_exit_sma_len}) ({sig['sma_exit']:.2f}) OR Hard SL",
            )
        )

    if "XAUUSD" not in excl and "XAUUSD" in signals:
        sig = signals["XAUUSD"]
        df = data_map["XAUUSD"]
        positions.append(
            _size_single_position(
                key="XAUUSD",
                price=float(df["close"].iloc[-1]),
                atr14=compute_atr14(df),
                base_weight=pace_p["gld_wt"],
                active=(sig["state"] == "LONG"),
                account_usd=account_usd,
                max_risk_per_pos_pct=cfg.max_risk_per_pos_pct,
                atr_sl_mult=cfg.atr_sl_mult,
                exit_rule=f"Daily Close < SMA({cfg.gold_trend_sma_len}) ({sig['sma_trend']:.2f}) OR Hard SL",
                min_stop_price=sig["sma_trend"],
            )
        )

    active_crypto_keys = [k for k in CRYPTO_KEYS if k not in excl and k in signals]
    per_crypto_max = pace_p["btc_max"] / max(1, len(active_crypto_keys))
    for key in active_crypto_keys:
        sig = signals[key]
        df = data_map[key]
        c_wt = min(per_crypto_max, per_crypto_max * sig["vol_scalar"])
        positions.append(
            _size_single_position(
                key=key,
                price=float(df["close"].iloc[-1]),
                atr14=compute_atr14(df),
                base_weight=c_wt,
                active=(sig["state"] == "LONG"),
                account_usd=account_usd,
                max_risk_per_pos_pct=cfg.max_risk_per_pos_pct,
                atr_sl_mult=cfg.atr_sl_mult,
                exit_rule=f"Daily UTC Close < SMA({cfg.btc_trend_sma_len}) ({sig['sma_trend']:,.2f}) OR Hard SL",
                min_stop_price=sig["sma_trend"],
            )
        )

    raw_total_risk_pct = round(sum(p["risk_pct"] for p in positions), 2)
    scale_factor = 1.0
    if raw_total_risk_pct > cfg.daily_soft_cap_pct and raw_total_risk_pct > 0:
        scale_factor = round(cfg.daily_soft_cap_pct / raw_total_risk_pct, 4)
        for p in positions:
            if p["active"]:
                p["target_wt_pct"] = round(p["target_wt_pct"] * scale_factor, 2)
                p["notional_usd"] = round(p["notional_usd"] * scale_factor, 2)
                p["risk_usd"] = round(p["risk_usd"] * scale_factor, 2)
                p["risk_pct"] = round(p["risk_pct"] * scale_factor, 2)
                p["capped_by_sl"] = True

    total_notional = round(sum(p["notional_usd"] for p in positions), 2)
    total_risk_usd = round(sum(p["risk_usd"] for p in positions), 2)
    total_risk_pct = round((total_risk_usd / account_usd) * 100.0, 2)
    guard_status = (
        "BREACH_RISK_EXCEEDS_DAILY_CAP" if total_risk_pct >= rules["daily_dd_pct"]
        else ("SCALED_BY_SOFT_CAP" if scale_factor < 1.0 else "OK_WITHIN_GUARD")
    )

    return {
        "account_usd": round(account_usd, 2),
        "challenge": cfg.challenge,
        "pace": cfg.pace,
        "excluded": sorted(excl),
        "s1_target_usd": round(account_usd * rules["s1_pct"] / 100.0, 2),
        "s2_target_usd": round(account_usd * rules["s2_pct"] / 100.0, 2),
        "daily_guard_usd": round(account_usd * rules["daily_dd_pct"] / 100.0, 2),
        "total_dd_limit_usd": round(account_usd * rules["total_dd_pct"] / 100.0, 2),
        "total_notional_usd": total_notional,
        "gross_leverage_x": round(total_notional / account_usd, 2),
        "total_open_risk_usd": total_risk_usd,
        "total_open_risk_pct": total_risk_pct,
        "guard_status": guard_status,
        "guard_scale_factor": scale_factor,
        "positions": positions,
    }


def evaluate_prop6_signals(
    data_map: Dict[str, pd.DataFrame],
    cfg: Prop6Config,
    account_sizes: Tuple[float, ...] = DEFAULT_ACCOUNT_SIZES,
) -> Dict[str, Any]:
    """Compute complete completed-bar PROP6 snapshot (signals + sizing plans)."""
    signals: Dict[str, Dict[str, Any]] = {}

    for key in INDEX_KEYS:
        df = data_map[key]
        s = df["adj_close"].astype(float) if "adj_close" in df.columns else df["close"].astype(float)
        st = evaluate_rsi2_state(
            s,
            entry_threshold=cfg.rsi_entry_threshold,
            exit_sma_len=cfg.rsi_exit_sma_len,
            trend_sma_len=cfg.index_trend_sma_len,
        )
        bar_date = str(pd.Timestamp(df["date"].iloc[-1]).date())
        signals[key] = {
            "symbol": key,
            "cfd_name": PROP6_INSTRUMENTS[key]["cfd_name"],
            "kind": "index_rsi2",
            "date": bar_date,
            "close": round(st["close"], 2),
            "raw_close": round(float(df["close"].iloc[-1]), 2),
            "rsi2": round(st["rsi2"], 1),
            "sma_exit": round(st["sma_exit"], 2),
            "sma_trend": round(st["sma_trend"], 2),
            "dist_trend_pct": round((st["close"] / st["sma_trend"] - 1.0) * 100.0, 2),
            "state": st["state"],
        }

    # Gold Ride-the-Wave (XAUUSD: GLD proxy > SMA200)
    gdf = data_map["XAUUSD"]
    gs = gdf["adj_close"].astype(float) if "adj_close" in gdf.columns else gdf["close"].astype(float)
    g_sma = float(gs.rolling(cfg.gold_trend_sma_len).mean().iloc[-1])
    g_close = float(gs.iloc[-1])
    signals["XAUUSD"] = {
        "symbol": "XAUUSD",
        "cfd_name": "XAUUSD",
        "kind": "gold_trend",
        "date": str(pd.Timestamp(gdf["date"].iloc[-1]).date()),
        "close": round(g_close, 2),
        "raw_close": round(float(gdf["close"].iloc[-1]), 2),
        "sma_trend": round(g_sma, 2),
        "dist_trend_pct": round((g_close / g_sma - 1.0) * 100.0, 2),
        "state": "LONG" if g_close > g_sma else "FLAT",
    }

    # Crypto Ride-the-Wave (BTCUSD, ETHUSD, SOLUSD > SMA50, VOL40 scaled)
    for key in CRYPTO_KEYS:
        cdf = data_map[key]
        cs = cdf["close"].astype(float)
        c_sma = float(cs.rolling(cfg.btc_trend_sma_len).mean().iloc[-1])
        c_close = float(cs.iloc[-1])
        c_vol30 = max(float(cs.pct_change().rolling(cfg.btc_vol_window, min_periods=15).std().iloc[-1] * np.sqrt(365.0)), 0.15)
        c_above = c_close > c_sma
        c_vol_scalar = min(1.0, cfg.btc_target_vol_ann / c_vol30) if c_above else 0.0
        signals[key] = {
            "symbol": key,
            "cfd_name": PROP6_INSTRUMENTS[key]["cfd_name"],
            "kind": "crypto_vol40",
            "date": str(pd.Timestamp(cdf["date"].iloc[-1]).date()),
            "close": round(c_close, 2),
            "raw_close": round(c_close, 2),
            "sma_trend": round(c_sma, 2),
            "dist_trend_pct": round((c_close / c_sma - 1.0) * 100.0, 2),
            "vol30_ann_pct": round(c_vol30 * 100.0, 1),
            "vol_scalar": round(c_vol_scalar, 4),
            "state": "LONG" if c_above else "FLAT",
        }

    tbill_pct = 0.0
    if "IRX" in data_map and not data_map["IRX"].empty:
        tbill_pct = round(max(0.0, float(data_map["IRX"]["close"].iloc[-1])), 2)

    all_sizes = tuple(sorted(set(account_sizes) | {cfg.account_equity}))
    plans = {
        f"PROP_{int(round(sz))}": build_account_plan(signals, data_map, cfg, sz)
        for sz in all_sizes
    }
    primary_key = f"PROP_{int(round(cfg.account_equity))}"
    as_of_date = signals["BTCUSD"]["date"]

    return {
        "strategy_version": cfg.strategy_version,
        "strategy_name": cfg.strategy_name,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "as_of_date": as_of_date,
        "challenge": cfg.challenge,
        "pace": cfg.pace,
        "excluded": sorted(cfg.excluded_symbols),
        "tbill_ann_pct": tbill_pct,
        "execution_mode": "LIVE_CTRADER" if cfg.enable_ctrader_execution else "PAPER_AUTO",
        "signals": signals,
        "plans": plans,
        "primary_plan_key": primary_key,
    }
