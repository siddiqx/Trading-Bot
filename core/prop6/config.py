"""Single source of truth for PROP6 ('The Prop-Firm All-Rounder') configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Tuple


def env_str(key: str, default: str) -> str:
    raw = os.getenv(key)
    if raw is None:
        return default
    val = raw.strip()
    return val if val else default


def env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    try:
        return int(float(raw.strip()))
    except ValueError:
        return default


def env_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# Universal CFD Prop Universe (PROP6)
# Mapping: internal_key -> {yf_symbol, cfd_name, aliases, kind, rt_cost_bps, swap_ann_pct}
PROP6_INSTRUMENTS: Dict[str, dict] = {
    "US500": {
        "yf_symbol": "SPY",
        "cfd_name": "US500",
        "aliases": ("US500", "SPX500", "SP500", "US500.cash", "SPY"),
        "kind": "index_rsi2",
        "rt_cost_bps": 1.5,
        "swap_ann_pct": 6.0,
    },
    "NAS100": {
        "yf_symbol": "QQQ",
        "cfd_name": "NAS100",
        "aliases": ("NAS100", "USTEC", "NDX100", "US100", "NAS100.cash", "QQQ"),
        "kind": "index_rsi2",
        "rt_cost_bps": 1.5,
        "swap_ann_pct": 6.0,
    },
    "GER40": {
        "yf_symbol": "^GDAXI",
        "cfd_name": "GER40",
        "aliases": ("GER40", "DE40", "DAX40", "GER30", "DE30", "GDAXI"),
        "kind": "index_rsi2",
        "rt_cost_bps": 3.0,
        "swap_ann_pct": 6.0,
    },
    "JPN225": {
        "yf_symbol": "^N225",
        "cfd_name": "JPN225",
        "aliases": ("JPN225", "JP225", "NIKKEI", "NI225", "N225"),
        "kind": "index_rsi2",
        "rt_cost_bps": 3.5,
        "swap_ann_pct": 6.0,
    },
    "XAUUSD": {
        "yf_symbol": "GLD",
        "cfd_name": "XAUUSD",
        "aliases": ("XAUUSD", "GOLD", "XAUUSD.", "GLD"),
        "kind": "gold_trend",
        "rt_cost_bps": 2.0,
        "swap_ann_pct": 5.0,
    },
    "BTCUSD": {
        "yf_symbol": "BTC-USD",
        "cfd_name": "BTCUSD",
        "aliases": ("BTCUSD", "BTCUSDT", "BITCOIN", "BTC-USD"),
        "kind": "crypto_vol40",
        "rt_cost_bps": 10.0,
        "swap_ann_pct": 10.0,
    },
    "ETHUSD": {
        "yf_symbol": "ETH-USD",
        "cfd_name": "ETHUSD",
        "aliases": ("ETHUSD", "ETHUSDT", "ETHEREUM", "ETH-USD"),
        "kind": "crypto_vol40",
        "rt_cost_bps": 10.0,
        "swap_ann_pct": 10.0,
    },
    "SOLUSD": {
        "yf_symbol": "SOL-USD",
        "cfd_name": "SOLUSD",
        "aliases": ("SOLUSD", "SOLUSDT", "SOLANA", "SOL-USD"),
        "kind": "crypto_vol40",
        "rt_cost_bps": 12.0,
        "swap_ann_pct": 10.0,
    },
}

INDEX_KEYS: Tuple[str, ...] = ("US500", "NAS100", "GER40", "JPN225")
CRYPTO_KEYS: Tuple[str, ...] = ("BTCUSD", "ETHUSD", "SOLUSD")

PACE_CONFIGS: Dict[str, Dict[str, float]] = {
    "standard": {"idx_gross": 1.50, "gld_wt": 0.30, "btc_max": 0.25},
    "medfast": {"idx_gross": 2.00, "gld_wt": 0.30, "btc_max": 0.30},
}

CHALLENGE_RULES: Dict[str, Dict[str, float]] = {
    "1step": {"s1_pct": 10.0, "s2_pct": 0.0, "daily_dd_pct": 5.0, "total_dd_pct": 6.0},
    "2step": {"s1_pct": 8.0, "s2_pct": 5.0, "daily_dd_pct": 5.0, "total_dd_pct": 10.0},
}

DEFAULT_ACCOUNT_SIZES: Tuple[float, ...] = (2500.0, 5000.0, 10000.0)


@dataclass(frozen=True)
class Prop6Config:
    strategy_version: str = "4.0.0-prop6"
    strategy_name: str = "The Prop-Firm All-Rounder (PROP6)"
    challenge: str = "1step"
    pace: str = "standard"
    account_equity: float = 2500.0
    initial_balance: float = 2500.0
    excluded_symbols: FrozenSet[str] = field(default_factory=frozenset)
    max_risk_per_pos_pct: float = 1.50
    daily_soft_cap_pct: float = 4.00
    atr_sl_mult: float = 2.50
    rsi_entry_threshold: float = 10.0
    rsi_exit_sma_len: int = 5
    index_trend_sma_len: int = 200
    gold_trend_sma_len: int = 200
    btc_trend_sma_len: int = 50
    btc_vol_window: int = 30
    btc_target_vol_ann: float = 0.40
    # Financial safety invariant: defaults strictly FALSE (paper/dry-run auto-trading).
    enable_ctrader_execution: bool = False
    daily_brief_hour_utc: int = 0
    worker_url: str = ""
    worker_admin_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    @property
    def rules(self) -> Dict[str, float]:
        return CHALLENGE_RULES.get(self.challenge, CHALLENGE_RULES["1step"])

    @property
    def pace_params(self) -> Dict[str, float]:
        return PACE_CONFIGS.get(self.pace, PACE_CONFIGS["standard"])

    @classmethod
    def from_env(cls) -> "Prop6Config":
        excl_raw = env_str("PROP6_EXCLUDE_SYMBOLS", "")
        excluded = frozenset(x.strip().upper() for x in excl_raw.split(",") if x.strip())
        challenge = env_str("PROP6_CHALLENGE", "1step").lower()
        if challenge not in CHALLENGE_RULES:
            challenge = "1step"
        pace = env_str("PROP6_PACE", "standard").lower()
        if pace not in PACE_CONFIGS:
            pace = "standard"
        # Default PROP6 prop account is $10,000 (override via PROP6_ACCOUNT_EQUITY or ACCOUNT_EQUITY).
        # Avoid legacy INITIAL_BALANCE=5000 / ACCOUNT_EQUITY=10000 mismatches falsely triggering PASSED!
        acct_eq = env_float("PROP6_ACCOUNT_EQUITY", env_float("ACCOUNT_EQUITY", 10000.0))
        if acct_eq <= 0:
            acct_eq = 10000.0
        init_bal = env_float("PROP6_INITIAL_BALANCE", acct_eq)
        if init_bal <= 0:
            init_bal = acct_eq
        return cls(
            challenge=challenge,
            pace=pace,
            account_equity=acct_eq,
            initial_balance=init_bal,
            excluded_symbols=excluded,
            max_risk_per_pos_pct=env_float("PROP6_MAX_RISK_PER_POS_PCT", 1.50),
            daily_soft_cap_pct=env_float("PROP6_DAILY_SOFT_CAP_PCT", 4.00),
            atr_sl_mult=env_float("PROP6_ATR_SL_MULT", 2.50),
            enable_ctrader_execution=env_bool("ENABLE_CTRADER_EXECUTION", False),
            daily_brief_hour_utc=env_int("PROP6_DAILY_BRIEF_HOUR_UTC", 0),
            worker_url=env_str("CLOUDFLARE_WORKER_URL", env_str("WORKER_URL", "")),
            worker_admin_secret=env_str("WORKER_ADMIN_SECRET", env_str("ADMIN_SECRET", "")),
            telegram_bot_token=env_str("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=env_str("TELEGRAM_CHAT_ID", ""),
        )
