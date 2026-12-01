"""
Pure Technical Indicators & Session Quality Model
=================================================
Zero network I/O, 100% deterministic feature computation for CCRS & ICT/SMC signals.
"""

from datetime import datetime
import numpy as np
import pandas as pd


def compute_indicators(df: pd.DataFrame, donchian_len: int = 20) -> pd.DataFrame:
    """Compute technical indicators matching strategy specifications."""
    df = df.copy()

    df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema20_slope"] = df["ema20"] - df["ema20"].shift(2)

    df["std20"] = df["close"].rolling(20).std()
    df["bb_upper"] = df["ema20"] + (2.0 * df["std20"])
    df["bb_lower"] = df["ema20"] - (2.0 * df["std20"])

    df["donch_high"] = df["high"].shift(1).rolling(donchian_len).max()
    df["donch_low"] = df["low"].shift(1).rolling(donchian_len).min()
    df["donch_high10"] = df["high"].shift(1).rolling(10).max()
    df["donch_low10"] = df["low"].shift(1).rolling(10).min()

    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - df["close"].shift(1)).abs(),
        (df["low"] - df["close"].shift(1)).abs()
    ], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1.0 / 14.0, adjust=False).mean()

    delta = df["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, adjust=False).mean()
    rs = avg_gain / (avg_loss + 1e-9)
    df["rsi"] = 100.0 - (100.0 / (1.0 + rs))

    high = df["high"]
    low = df["low"]
    prev_high = high.shift(1)
    prev_low = low.shift(1)
    plus_dm = (high - prev_high).clip(lower=0)
    minus_dm = (prev_low - low).clip(lower=0)
    cond_plus = plus_dm > minus_dm
    cond_minus = minus_dm > plus_dm
    plus_dm_clean = np.where(cond_plus, plus_dm, 0.0)
    minus_dm_clean = np.where(cond_minus, minus_dm, 0.0)
    tr14 = tr.ewm(alpha=1.0 / 14.0, adjust=False).mean()
    plus_di = 100.0 * pd.Series(plus_dm_clean, index=df.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / (tr14 + 1e-9)
    minus_di = 100.0 * pd.Series(minus_dm_clean, index=df.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / (tr14 + 1e-9)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di + 1e-9)
    df["adx"] = dx.ewm(alpha=1.0 / 14.0, adjust=False).mean()
    df["plus_di"] = plus_di
    df["minus_di"] = minus_di

    df["sw10_high"] = high.where(high == high.rolling(15, center=True).max()).shift(8).ffill()
    df["sw10_low"] = low.where(low == low.rolling(15, center=True).min()).shift(8).ffill()

    if "time" in df.columns:
        times_dt = pd.to_datetime(df["time"], utc=True)
        asian_mask = (times_dt.dt.hour >= 0) & (times_dt.dt.hour < 6)
        asian_bars = df[asian_mask]
        if not asian_bars.empty:
            asia_h_map = asian_bars.groupby(times_dt[asian_mask].dt.date)["high"].max().to_dict()
            asia_l_map = asian_bars.groupby(times_dt[asian_mask].dt.date)["low"].min().to_dict()
            df["asia_high"] = times_dt.dt.date.map(asia_h_map).ffill()
            df["asia_low"] = times_dt.dt.date.map(asia_l_map).ffill()
        else:
            df["asia_high"] = np.nan
            df["asia_low"] = np.nan
    else:
        df["asia_high"] = np.nan
        df["asia_low"] = np.nan

    return df


def get_session_quality(now_utc: datetime) -> tuple[str, float, str]:
    """Returns (session_name, score_multiplier, session_icon) based on UTC hour."""
    h = now_utc.hour
    if 6 <= h < 12:
        return "London Institutional Session", 1.05, "🇬🇧"
    elif 12 <= h < 17:
        return "London/NY Overlap Session", 1.0, "🇬🇧🇺🇸"
    elif 17 <= h < 21:
        return "Late New York (Off-Peak)", 0.85, "🇺🇸"
    else:
        return "Asian Night Mean-Reversion Session", 1.15, "🌏🌙"
