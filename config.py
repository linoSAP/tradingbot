import os
from dataclasses import dataclass, field
import json
import re
from typing import List

from dotenv import load_dotenv

load_dotenv()


def _parse_symbols(raw: str) -> List[str]:
    symbols = [symbol.strip().upper() for symbol in raw.split(",") if symbol.strip()]
    return symbols or ["EURUSD", "GBPUSD", "XAUUSD"]


def _parse_csv(raw: str) -> List[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class MT5Config:
    login: int = int(os.getenv("MT5_LOGIN", "0"))
    password: str = os.getenv("MT5_PASSWORD", "")
    server: str = os.getenv("MT5_SERVER", "")
    module: str = os.getenv("MT5_PYTHON_MODULE", "mt5linux")
    magic: int = int(os.getenv("MT5_MAGIC", "240427"))
    deviation: int = int(os.getenv("MT5_DEVIATION", "20"))


@dataclass(frozen=True)
class TelegramConfig:
    token: str = os.getenv("TELEGRAM_TOKEN", "")
    chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")
    channel_id: str = os.getenv("TELEGRAM_CHANNEL_ID", "")
    allowed_chat_id: str = os.getenv("TELEGRAM_ALLOWED_CHAT_ID", os.getenv("TELEGRAM_CHAT_ID", ""))


@dataclass(frozen=True)
class StrategyConfig:
    # Symboles tradés - par défaut XAUUSD uniquement pour spécialisation or
    symbols: List[str] = field(default_factory=lambda: _parse_symbols(os.getenv("TRADING_SYMBOLS", "XAUUSD")))
    scan_interval_seconds: int = int(os.getenv("SCAN_INTERVAL_SECONDS", "10"))
    status_interval_seconds: int = int(os.getenv("STATUS_INTERVAL_SECONDS", "30"))
    execution_sleep_seconds: float = float(os.getenv("EXECUTION_SLEEP_SECONDS", "1"))
    max_positions_total: int = int(os.getenv("MAX_POSITIONS_TOTAL", "2"))
    max_positions_per_symbol: int = int(os.getenv("MAX_POSITIONS_PER_SYMBOL", "1"))
    risk_per_trade_percent: float = float(os.getenv("RISK_PER_TRADE_PERCENT", "0.6"))
    max_daily_drawdown_percent: float = float(os.getenv("MAX_DAILY_DRAWDOWN_PERCENT", "3.0"))
    max_auto_lot: float = float(os.getenv("MAX_AUTO_LOT", "1.0"))
    allow_lot_above_one: bool = os.getenv("ALLOW_LOT_ABOVE_1", "0") == "1"
    allow_min_volume_risk_overrun: bool = os.getenv("ALLOW_MIN_VOLUME_RISK_OVERRUN", "1") == "1"
    max_min_volume_risk_percent: float = float(os.getenv("MAX_MIN_VOLUME_RISK_PERCENT", "10.0"))
    scalp_timeframe_entry: int = int(os.getenv("SCALP_TIMEFRAME_ENTRY", "5"))
    scalp_timeframe_confirm: int = int(os.getenv("SCALP_TIMEFRAME_CONFIRM", "5"))
    scalp_timeframe_trend: int = int(os.getenv("SCALP_TIMEFRAME_TREND", "15"))
    atr_period: int = int(os.getenv("ATR_PERIOD", "14"))
    rsi_period: int = int(os.getenv("RSI_PERIOD", "14"))
    ema_fast: int = int(os.getenv("EMA_FAST", "9"))
    ema_slow: int = int(os.getenv("EMA_SLOW", "21"))
    min_trend_gap_pips: float = float(os.getenv("MIN_TREND_GAP_PIPS", "2.0"))
    min_atr_pips_fx: float = float(os.getenv("MIN_ATR_PIPS_FX", "4.0"))
    min_atr_pips_gold: float = float(os.getenv("MIN_ATR_PIPS_GOLD", "80.0"))
    min_pullback_pips_fx: float = float(os.getenv("MIN_PULLBACK_PIPS_FX", "0.6"))
    min_pullback_pips_gold: float = float(os.getenv("MIN_PULLBACK_PIPS_GOLD", "18.0"))
    stop_atr_multiplier: float = float(os.getenv("STOP_ATR_MULTIPLIER", "1.5"))
    take_profit_rr: float = float(os.getenv("TAKE_PROFIT_RR", "2.0"))
    break_even_rr: float = float(os.getenv("BREAK_EVEN_RR", "0.8"))
    trail_atr_multiplier: float = float(os.getenv("TRAIL_ATR_MULTIPLIER", "0.8"))
    max_trade_duration_minutes: int = int(os.getenv("MAX_TRADE_DURATION_MINUTES", "30"))
    reentry_cooldown_minutes: int = int(os.getenv("REENTRY_COOLDOWN_MINUTES", "3"))
    max_spread_pips_fx: float = float(os.getenv("MAX_SPREAD_PIPS_FX", "2.0"))
    max_spread_pips_gold: float = float(os.getenv("MAX_SPREAD_PIPS_GOLD", "35.0"))
    max_spread_atr_ratio: float = float(os.getenv("MAX_SPREAD_ATR_RATIO", "0.25"))
    trading_start_hour_utc: int = int(os.getenv("TRADING_START_HOUR_UTC", "6"))
    trading_end_hour_utc: int = int(os.getenv("TRADING_END_HOUR_UTC", "20"))
    fx_preferred_start_hour_utc: int = int(os.getenv("FX_PREFERRED_START_HOUR_UTC", "6"))
    fx_preferred_end_hour_utc: int = int(os.getenv("FX_PREFERRED_END_HOUR_UTC", "17"))
    gold_preferred_start_hour_utc: int = int(os.getenv("GOLD_PREFERRED_START_HOUR_UTC", "11"))
    gold_preferred_end_hour_utc: int = int(os.getenv("GOLD_PREFERRED_END_HOUR_UTC", "20"))
    blocked_utc_windows: List[str] = field(default_factory=lambda: _parse_csv(os.getenv("BLOCKED_UTC_WINDOWS", "")))
    enable_latency_guard: bool = os.getenv("ENABLE_LATENCY_GUARD", "0") == "1"
    latency_target_host: str = os.getenv("LATENCY_TARGET_HOST", "1.1.1.1")
    max_latency_ms: float = float(os.getenv("MAX_LATENCY_MS", "250"))
    min_trend_slope_pips: float = float(os.getenv("MIN_TREND_SLOPE_PIPS", "0.2"))
    min_entry_body_atr_ratio: float = float(os.getenv("MIN_ENTRY_BODY_ATR_RATIO", "0.05"))
    max_entry_extension_atr: float = float(os.getenv("MAX_ENTRY_EXTENSION_ATR", "0.65"))
    min_signal_score: float = float(os.getenv("MIN_SIGNAL_SCORE", "118.0"))
    min_signal_score_fx: float = float(os.getenv("MIN_SIGNAL_SCORE_FX", "95.0"))
    min_signal_score_gold: float = float(os.getenv("MIN_SIGNAL_SCORE_GOLD", "118.0"))
    max_rejection_wick_atr_fx: float = float(os.getenv("MAX_REJECTION_WICK_ATR_FX", "0.45"))
    max_rejection_wick_atr_gold: float = float(os.getenv("MAX_REJECTION_WICK_ATR_GOLD", "0.60"))
    break_even_rr_fx: float = float(os.getenv("BREAK_EVEN_RR_FX", "0.9"))
    break_even_rr_gold: float = float(os.getenv("BREAK_EVEN_RR_GOLD", "0.7"))
    trail_activation_rr_fx: float = float(os.getenv("TRAIL_ACTIVATION_RR_FX", "0.7"))
    trail_activation_rr_gold: float = float(os.getenv("TRAIL_ACTIVATION_RR_GOLD", "0.55"))
    trail_atr_multiplier_fx: float = float(os.getenv("TRAIL_ATR_MULTIPLIER_FX", "0.9"))
    trail_atr_multiplier_gold: float = float(os.getenv("TRAIL_ATR_MULTIPLIER_GOLD", "0.7"))
    time_exit_profit_minutes_fx: int = int(os.getenv("TIME_EXIT_PROFIT_MINUTES_FX", "45"))
    time_exit_profit_minutes_gold: int = int(os.getenv("TIME_EXIT_PROFIT_MINUTES_GOLD", "30"))
    time_exit_hard_minutes_fx: int = int(os.getenv("TIME_EXIT_HARD_MINUTES_FX", "70"))
    time_exit_hard_minutes_gold: int = int(os.getenv("TIME_EXIT_HARD_MINUTES_GOLD", "50"))
    stagnation_exit_minutes_fx: int = int(os.getenv("STAGNATION_EXIT_MINUTES_FX", "25"))
    stagnation_exit_minutes_gold: int = int(os.getenv("STAGNATION_EXIT_MINUTES_GOLD", "15"))
    stagnation_rr_threshold: float = float(os.getenv("STAGNATION_RR_THRESHOLD", "0.12"))
    # Filtre de volatilité pour l'or - évite les périodes trop calmes ou trop agitées
    min_volatility_atr_gold: float = float(os.getenv("MIN_VOLATILITY_ATR_GOLD", "60.0"))
    max_volatility_atr_gold: float = float(os.getenv("MAX_VOLATILITY_ATR_GOLD", "300.0"))
    enable_partial_take_profit: bool = os.getenv("ENABLE_PARTIAL_TAKE_PROFIT", "1") == "1"
    partial_tp1_rr: float = float(os.getenv("PARTIAL_TP1_RR", "1.0"))
    partial_tp1_fraction: float = float(os.getenv("PARTIAL_TP1_FRACTION", "0.50"))
    partial_tp2_rr: float = float(os.getenv("PARTIAL_TP2_RR", "1.5"))
    partial_tp2_fraction: float = float(os.getenv("PARTIAL_TP2_FRACTION", "0.25"))
    expected_pip_value_xauusd: float = float(os.getenv("EXPECTED_PIP_VALUE_XAUUSD", "0"))
    allow_pip_value_mismatch: bool = os.getenv("ALLOW_PIP_VALUE_MISMATCH", "0") == "1"
    stop_atr_timeframe_gold: int = int(os.getenv("STOP_ATR_TIMEFRAME_GOLD", "5"))
    stop_atr_multiplier_gold: float = float(os.getenv("STOP_ATR_MULTIPLIER_GOLD", "2.0"))
    stop_swing_lookback_gold: int = int(os.getenv("STOP_SWING_LOOKBACK_GOLD", "10"))
    stop_swing_margin_pips_gold: float = float(os.getenv("STOP_SWING_MARGIN_PIPS_GOLD", "5.0"))
    stop_use_structural: bool = os.getenv("STOP_USE_STRUCTURAL", "1") == "1"
    enable_regime_filter: bool = os.getenv("ENABLE_REGIME_FILTER", "1") == "1"
    regime_timeframe: int = int(os.getenv("REGIME_TIMEFRAME", "15"))
    regime_adx_period: int = int(os.getenv("REGIME_ADX_PERIOD", "14"))
    regime_adx_trend_min: float = float(os.getenv("REGIME_ADX_TREND_MIN", "25"))
    regime_adx_range_max: float = float(os.getenv("REGIME_ADX_RANGE_MAX", "20"))
    regime_atr_period: int = int(os.getenv("REGIME_ATR_PERIOD", "14"))
    regime_atr_baseline_period: int = int(os.getenv("REGIME_ATR_BASELINE_PERIOD", "50"))
    regime_atr_extreme_ratio: float = float(os.getenv("REGIME_ATR_EXTREME_RATIO", "2.0"))
    regime_atr_high_ratio: float = float(os.getenv("REGIME_ATR_HIGH_RATIO", "1.5"))
    enable_h1_bias_filter: bool = os.getenv("ENABLE_H1_BIAS_FILTER", "1") == "1"
    h1_bias_ema_period: int = int(os.getenv("H1_BIAS_EMA_PERIOD", "50"))
    h1_bias_candles: int = int(os.getenv("H1_BIAS_CANDLES", "100"))
    h1_bias_buffer_pips: float = float(os.getenv("H1_BIAS_BUFFER_PIPS", "0"))
    cooldown_after_sl_minutes: int = int(os.getenv("COOLDOWN_AFTER_SL_MINUTES", "15"))
    cooldown_after_2sl_minutes: int = int(os.getenv("COOLDOWN_AFTER_2SL_MINUTES", "60"))
    cooldown_after_3sl_minutes: int = int(os.getenv("COOLDOWN_AFTER_3SL_MINUTES", "240"))
    cooldown_consecutive_sl_reset: bool = os.getenv("COOLDOWN_CONSECUTIVE_SL_RESET", "1") == "1"
    score_version: int = int(os.getenv("SCORE_VERSION", "2"))
    exit_mode: str = os.getenv("EXIT_MODE", "PARTIAL").upper()
    single_tp_rr: float = float(os.getenv("SINGLE_TP_RR", "2.0"))
    single_be_rr: float = float(os.getenv("SINGLE_BE_RR", "0.8"))
    single_be_buffer_pips: float = float(os.getenv("SINGLE_BE_BUFFER_PIPS", "2"))
    learning_affect_sizing: bool = os.getenv("LEARNING_AFFECT_SIZING", "0") == "1"
    learning_affect_rr: bool = os.getenv("LEARNING_AFFECT_RR", "0") == "1"
    learning_affect_score: bool = os.getenv("LEARNING_AFFECT_SCORE", "1") == "1"
    learning_min_trades: int = int(os.getenv("LEARNING_MIN_TRADES", "50"))
    learning_max_size_mult: float = float(os.getenv("LEARNING_MAX_SIZE_MULT", "1.2"))
    learning_min_size_mult: float = float(os.getenv("LEARNING_MIN_SIZE_MULT", "0.5"))
    learning_max_rr: float = float(os.getenv("LEARNING_MAX_RR", "3.0"))
    learning_min_rr: float = float(os.getenv("LEARNING_MIN_RR", "1.5"))
    learning_use_shadow: bool = os.getenv("LEARNING_USE_SHADOW", "0") == "1"
    learning_use_micro: bool = os.getenv("LEARNING_USE_MICRO", "0") == "1"
    learning_use_demo_account: bool = os.getenv("LEARNING_USE_DEMO_ACCOUNT", "0") == "1"
    enable_pro_pipeline: bool = os.getenv("ENABLE_PRO_PIPELINE", "0") == "1"
    enable_context_guard: bool = os.getenv("ENABLE_CONTEXT_GUARD", "1") == "1"
    enable_session_filter: bool = os.getenv("ENABLE_SESSION_FILTER", "1") == "1"
    min_session_activity: float = float(os.getenv("MIN_SESSION_ACTIVITY", "0.35"))
    enable_volume_filter: bool = os.getenv("ENABLE_VOLUME_FILTER", "1") == "1"
    min_relative_volume: float = float(os.getenv("MIN_RELATIVE_VOLUME", "1.1"))
    pro_min_score: float = float(os.getenv("PRO_MIN_SCORE", "80"))
    enable_intelligent_cooldown: bool = os.getenv("ENABLE_INTELLIGENT_COOLDOWN", "1") == "1"
    cooldown_after_win_minutes: int = int(os.getenv("COOLDOWN_AFTER_WIN_MINUTES", "3"))
    cooldown_after_loss_minutes: int = int(os.getenv("COOLDOWN_AFTER_LOSS_MINUTES", "20"))
    cooldown_min_minutes: int = int(os.getenv("COOLDOWN_MIN_MINUTES", "2"))
    cooldown_max_minutes: int = int(os.getenv("COOLDOWN_MAX_MINUTES", "240"))
    max_weekly_drawdown_percent: float = float(os.getenv("MAX_WEEKLY_DRAWDOWN_PERCENT", "8.0"))
    max_monthly_drawdown_percent: float = float(os.getenv("MAX_MONTHLY_DRAWDOWN_PERCENT", "15.0"))
    min_take_profit_rr: float = float(os.getenv("MIN_TAKE_PROFIT_RR", "1.5"))
    preferred_tp_rr_min: float = float(os.getenv("PREFERRED_TP_RR_MIN", "2.0"))
    preferred_tp_rr_max: float = float(os.getenv("PREFERRED_TP_RR_MAX", "4.0"))


@dataclass(frozen=True)
class NewsConfig:
    enabled: bool = os.getenv("ENABLE_NEWS_GUARD", "1") == "1"
    pause_before_minutes: int = int(os.getenv("NEWS_PAUSE_BEFORE_MINUTES", "30"))
    pause_after_minutes: int = int(os.getenv("NEWS_PAUSE_AFTER_MINUTES", "30"))
    high_impact_events_utc: List[str] = field(default_factory=lambda: _parse_csv(os.getenv(
        "NEWS_HIGH_IMPACT_EVENTS_UTC",
        "",
    )))


@dataclass(frozen=True)
class LogsConfig:
    file: str = os.getenv("LOG_FILE", "logs/bot.log")
    rotation_mb: int = int(os.getenv("LOG_ROTATION_MB", "5"))
    rotation_count: int = int(os.getenv("LOG_ROTATION_COUNT", "5"))
    level: str = os.getenv("LOG_LEVEL", "INFO").upper()


@dataclass(frozen=True)
class WebConfig:
    secret_key: str = os.getenv("WEB_SECRET_KEY", "")


MT5 = MT5Config()
TELEGRAM = TelegramConfig()
STRATEGY = StrategyConfig()
NEWS = NewsConfig()
LOGS = LogsConfig()
WEB = WebConfig()


def _slug(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_.-]+", "_", value.strip().lower())
    return value.strip("_") or "unknown"


ACCOUNT_KIND = "demo" if "demo" in MT5.server.lower() else "real"
ACCOUNT_KEY = _slug(os.getenv("TRADING_ACCOUNT_KEY", f"{ACCOUNT_KIND}_{MT5.server}_{MT5.login}"))
ACCOUNT_RUNTIME_DIR = os.path.join("runtime", "accounts", ACCOUNT_KEY)


def runtime_file(filename: str) -> str:
    return os.path.join(ACCOUNT_RUNTIME_DIR, filename)


def journal_file() -> str:
    return os.getenv("TRADE_JOURNAL_FILE", os.path.join("journal", f"trades_{ACCOUNT_KEY}.csv"))

STRATEGY_OVERRIDES_FILE = os.getenv("STRATEGY_OVERRIDES_FILE", "runtime/strategy_overrides.json")

STRATEGY_RUNTIME_FIELDS = {
    "risk_per_trade_percent": (float, 0.05, 5.0),
    "max_daily_drawdown_percent": (float, 0.5, 10.0),
    "max_positions_total": (int, 1, 10),
    "max_positions_per_symbol": (int, 1, 5),
    "max_auto_lot": (float, 0.01, 100.0),
    "max_min_volume_risk_percent": (float, 0.5, 50.0),
}

REQUIRED_ENV_VARS = [
    "MT5_LOGIN",
    "MT5_PASSWORD",
    "MT5_SERVER",
    "TELEGRAM_TOKEN",
    "TELEGRAM_CHAT_ID",
]


def validate_environment() -> List[str]:
    missing = [name for name in REQUIRED_ENV_VARS if not os.getenv(name)]
    server = os.getenv("MT5_SERVER", "").lower()
    if server and "demo" not in server and os.getenv("ALLOW_LIVE_TRADING", "0") != "1":
        missing.append("ALLOW_LIVE_TRADING=1 (obligatoire pour serveur MT5 reel)")
    return missing


def _coerce_runtime_value(value, typ, min_value, max_value):
    coerced = typ(value)
    return max(min_value, min(max_value, coerced))


def apply_strategy_overrides() -> None:
    if not os.path.exists(STRATEGY_OVERRIDES_FILE):
        return
    try:
        with open(STRATEGY_OVERRIDES_FILE, "r", encoding="utf-8") as handle:
            overrides = json.load(handle)
    except Exception:
        return

    for key, (typ, min_value, max_value) in STRATEGY_RUNTIME_FIELDS.items():
        if key not in overrides:
            continue
        try:
            value = _coerce_runtime_value(overrides[key], typ, min_value, max_value)
            object.__setattr__(STRATEGY, key, value)
        except Exception:
            continue


def update_strategy_runtime_config(data: dict) -> dict:
    updates = {}
    for key, (typ, min_value, max_value) in STRATEGY_RUNTIME_FIELDS.items():
        if key not in data:
            continue
        value = _coerce_runtime_value(data[key], typ, min_value, max_value)
        object.__setattr__(STRATEGY, key, value)
        updates[key] = value

    os.makedirs(os.path.dirname(STRATEGY_OVERRIDES_FILE), exist_ok=True)
    current = {}
    if os.path.exists(STRATEGY_OVERRIDES_FILE):
        try:
            with open(STRATEGY_OVERRIDES_FILE, "r", encoding="utf-8") as handle:
                current = json.load(handle)
        except Exception:
            current = {}
    current.update(updates)
    with open(STRATEGY_OVERRIDES_FILE, "w", encoding="utf-8") as handle:
        json.dump(current, handle, indent=2)
    return updates


apply_strategy_overrides()
