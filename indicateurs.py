from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from config import STRATEGY
from logger import log_debug, log_info
from market_specs import get_pip_factor


@dataclass
class SignalTechnique:
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    atr_value: float
    atr_pips: float
    spread_pips: float
    reason: str
    timeframe: str
    score: float
    entry_body_pips: float
    pullback_depth_pips: float
    spread_atr_ratio: float
    session_label: str
    score_v1: float = 0.0
    score_v2: float = 0.0
    score_detail_trend: float = 0.0
    score_detail_slope: float = 0.0
    score_detail_pullback: float = 0.0
    score_detail_body: float = 0.0
    score_detail_rsi: float = 0.0
    score_detail_spread: float = 0.0
    score_detail_extension: float = 0.0
    score_detail_session: float = 0.0
    stop_atr_pips: float = 0.0
    stop_structural_pips: float = 0.0
    stop_final_pips: float = 0.0
    stop_justification: str = ""
    h1_bias: str = ""
    h1_ema: float = 0.0
    regime_label: str = ""


class AnalyseTechnique:
    def __init__(self):
        self._h1_bias_cache: dict[str, tuple[datetime, dict]] = {}
        self._setup_state_by_symbol: dict[str, dict] = {}

    @staticmethod
    def pip_factor(symbol: str, symbol_info=None) -> float:
        return get_pip_factor(symbol, symbol_info=symbol_info)

    def to_pips(self, symbol: str, price_delta: float, symbol_info=None) -> float:
        return abs(price_delta) * self.pip_factor(symbol, symbol_info=symbol_info)

    def ema(self, df: pd.DataFrame, period: int) -> pd.Series:
        return df["close"].ewm(span=period, adjust=False).mean()

    def rsi(self, df: pd.DataFrame, period: int) -> pd.Series:
        delta = df["close"].diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, pd.NA)
        return 100 - (100 / (1 + rs))

    def atr(self, df: pd.DataFrame, period: int) -> pd.Series:
        high = df["high"]
        low = df["low"]
        close = df["close"]
        tr = pd.concat(
            [
                high - low,
                (high - close.shift()).abs(),
                (low - close.shift()).abs(),
            ],
            axis=1,
        ).max(axis=1)
        return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    def enrich(self, df: pd.DataFrame) -> pd.DataFrame:
        enriched = df.copy()
        enriched["ema_fast"] = self.ema(enriched, STRATEGY.ema_fast)
        enriched["ema_slow"] = self.ema(enriched, STRATEGY.ema_slow)
        enriched["rsi"] = self.rsi(enriched, STRATEGY.rsi_period)
        enriched["atr"] = self.atr(enriched, STRATEGY.atr_period)
        return enriched.dropna().reset_index(drop=True)

    def _symbol_value(self, symbol: str, fx_value, gold_value):
        return gold_value if "XAU" in symbol else fx_value

    def _session_profile(self, symbol: str, ts: datetime) -> tuple[float, str]:
        hour = ts.hour
        if "XAU" in symbol:
            start = STRATEGY.gold_preferred_start_hour_utc
            end = STRATEGY.gold_preferred_end_hour_utc
            label = "gold_session"
        else:
            start = STRATEGY.fx_preferred_start_hour_utc
            end = STRATEGY.fx_preferred_end_hour_utc
            label = "fx_session"
        return (1.0, label) if start <= hour < end else (0.55, f"off_{label}")

    def _check_volatility_filter(self, symbol: str, atr_pips: float) -> bool:
        """Filtre de volatilité pour éviter les périodes trop calmes ou trop agitées."""
        if "XAU" not in symbol:
            return True  # Pas de filtre pour le forex
        # Valeurs par défaut si non définies dans la config
        min_vol = getattr(STRATEGY, "min_volatility_atr_gold", 60.0)
        max_vol = getattr(STRATEGY, "max_volatility_atr_gold", 300.0)
        return min_vol <= atr_pips <= max_vol

    def last_setup_state(self, symbol: str) -> dict:
        return self._setup_state_by_symbol.get(
            symbol,
            {"status": "N/A", "reason": "not_evaluated", "score": None},
        )

    def _set_setup_state(self, symbol: str, status: str, reason: str, score: Optional[float] = None) -> None:
        self._setup_state_by_symbol[symbol] = {
            "status": status,
            "reason": reason,
            "score": score,
        }

    def _reject_setup(self, symbol: str, direction: str, reason: str, detail: str) -> None:
        self._set_setup_state(symbol, "REJETÉ", reason)
        log_info("Setup", f"{symbol} {direction} rejeté — {detail}")

    def _reject_no_trend(
        self,
        symbol: str,
        ema_fast_m15: float,
        ema_slow_m15: float,
        ema_fast_m5: float,
        ema_slow_m5: float,
    ) -> None:
        self._set_setup_state(symbol, "REJETÉ", "tendance")
        log_info(
            "Setup",
            f"{symbol} — pas de tendance alignée M15/M5 "
            f"(ema_fast_m15={ema_fast_m15:.5f}, ema_slow_m15={ema_slow_m15:.5f}, "
            f"ema_fast_m5={ema_fast_m5:.5f}, ema_slow_m5={ema_slow_m5:.5f})",
        )

    def _log_tick(self, symbol: str, tick: dict) -> None:
        bid = float(tick.get("bid", 0.0) or 0.0)
        ask = float(tick.get("ask", 0.0) or 0.0)
        spread_pips = float(tick.get("spread_pips", 0.0) or 0.0)
        log_info("Tick", f"{symbol} bid={bid:.5f} ask={ask:.5f} spread={spread_pips:.1f} pips")

    def compute_stop_distance(self, direction: str, entry_price: float, df_m5: pd.DataFrame, symbol_info, atr_m5: float) -> tuple[float, dict]:
        symbol = getattr(symbol_info, "name", "XAUUSD")
        pip_factor = self.pip_factor(symbol, symbol_info=symbol_info)
        multiplier = STRATEGY.stop_atr_multiplier_gold if "XAU" in symbol else STRATEGY.stop_atr_multiplier
        stop_atr = float(atr_m5) * multiplier
        stop_structural = 0.0
        swing_level = None

        if STRATEGY.stop_use_structural and len(df_m5) > 0:
            lookback = max(1, int(STRATEGY.stop_swing_lookback_gold))
            window = df_m5.tail(lookback)
            margin_price = STRATEGY.stop_swing_margin_pips_gold / max(pip_factor, 1e-9)
            if direction.lower() == "buy":
                swing_low = float(window["low"].min())
                swing_level = swing_low - margin_price
                stop_structural = max(0.0, entry_price - swing_level)
            else:
                swing_high = float(window["high"].max())
                swing_level = swing_high + margin_price
                stop_structural = max(0.0, swing_level - entry_price)

        stop_final = max(stop_atr, stop_structural)
        if stop_structural >= stop_atr and stop_structural > 0:
            justification = "structure_swing_m5"
        elif stop_atr > 0:
            justification = "atr_m5"
        else:
            justification = "fallback"
        details = {
            "stop_atr": stop_atr,
            "stop_structural": stop_structural,
            "stop_final": stop_final,
            "stop_atr_pips": self.to_pips(symbol, stop_atr),
            "stop_structural_pips": self.to_pips(symbol, stop_structural),
            "stop_final_pips": self.to_pips(symbol, stop_final),
            "swing_level": swing_level,
            "stop_justification": justification,
        }
        log_debug(
            "StopLoss",
            f"{symbol} {direction} stop_atr={stop_atr:.5f} stop_structural={stop_structural:.5f} "
            f"stop_final={stop_final:.5f} swing_level={swing_level}",
        )
        return stop_final, details

    def compute_h1_bias(self, connexion, symbol: str, config=STRATEGY) -> dict:
        now_hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        cached = self._h1_bias_cache.get(symbol)
        if cached and cached[0] == now_hour:
            return cached[1]

        df = connexion.get_rates(symbol, 60, max(config.h1_bias_candles, config.h1_bias_ema_period + 5))
        if df is None or len(df) < config.h1_bias_ema_period:
            bias = {
                "bias": "NEUTRAL",
                "h1_close": 0.0,
                "price": 0.0,
                "ema": 0.0,
                "distance_pips": 0.0,
                "reason": "donnees_h1_insuffisantes",
            }
            self._h1_bias_cache[symbol] = (now_hour, bias)
            return bias

        symbol_info = connexion.symbol_info(symbol)
        close = df["close"]
        ema = close.ewm(span=config.h1_bias_ema_period, adjust=False).mean()
        h1_close = float(close.iloc[-1])
        ema_value = float(ema.iloc[-1])
        distance_price = h1_close - ema_value
        distance_pips = distance_price * self.pip_factor(symbol, symbol_info=symbol_info)
        buffer_pips = float(config.h1_bias_buffer_pips or 0.0)
        if abs(distance_pips) <= buffer_pips:
            label = "NEUTRAL"
        elif distance_price > 0:
            label = "BUY"
        else:
            label = "SELL"
        bias = {
            "bias": label,
            "h1_close": h1_close,
            "price": h1_close,
            "ema": ema_value,
            "distance_pips": round(distance_pips, 2),
            "reason": f"h1_close={h1_close:.5f} ema_h1={ema_value:.5f} distance_pips={distance_pips:.2f}",
        }
        log_debug(
            "H1Bias",
            f"{symbol} bias={label} h1_close={h1_close:.5f} "
            f"ema={ema_value:.5f} distance_pips={distance_pips:.2f}",
        )
        self._h1_bias_cache[symbol] = (now_hour, bias)
        return bias

    def analyse_scalping(self, connexion, symbol: str) -> Optional[SignalTechnique]:
        self._set_setup_state(symbol, "N/A", "evaluating")
        trend_df_raw = connexion.get_rates(symbol, STRATEGY.scalp_timeframe_trend, 160)
        confirm_df_raw = connexion.get_rates(symbol, STRATEGY.scalp_timeframe_confirm, 160)
        entry_df_raw = connexion.get_rates(symbol, STRATEGY.scalp_timeframe_entry, 160)
        stop_timeframe = STRATEGY.stop_atr_timeframe_gold if "XAU" in symbol else STRATEGY.scalp_timeframe_confirm
        stop_df_raw = confirm_df_raw if stop_timeframe == STRATEGY.scalp_timeframe_confirm else connexion.get_rates(symbol, stop_timeframe, 160)
        tick = connexion.get_tick(symbol)
        symbol_info = connexion.symbol_info(symbol)
        if tick is not None:
            self._log_tick(symbol, tick)
        if trend_df_raw is None or confirm_df_raw is None or entry_df_raw is None or stop_df_raw is None or tick is None or symbol_info is None:
            self._reject_setup(symbol, "setup", "donnees", "données setup indisponibles")
            return None

        trend_df = self.enrich(trend_df_raw)
        confirm_df = self.enrich(confirm_df_raw)
        entry_df = self.enrich(entry_df_raw)
        stop_df = self.enrich(stop_df_raw)
        if len(trend_df) < 3 or len(confirm_df) < 3 or len(entry_df) < 4 or len(stop_df) < 3:
            self._reject_setup(symbol, "setup", "donnees", "données setup insuffisantes après enrichissement")
            return None

        last_trend = trend_df.iloc[-1]
        last_confirm = confirm_df.iloc[-1]
        last_entry = entry_df.iloc[-1]
        last_stop = stop_df.iloc[-1]
        prev_entry = entry_df.iloc[-2]
        spread_pips = tick["spread_pips"]
        is_gold = "XAU" in symbol
        max_spread = STRATEGY.max_spread_pips_gold if is_gold else STRATEGY.max_spread_pips_fx
        min_atr = STRATEGY.min_atr_pips_gold if is_gold else STRATEGY.min_atr_pips_fx
        min_pullback_pips = STRATEGY.min_pullback_pips_gold if is_gold else STRATEGY.min_pullback_pips_fx
        max_rejection_wick_atr = self._symbol_value(
            symbol,
            STRATEGY.max_rejection_wick_atr_fx,
            STRATEGY.max_rejection_wick_atr_gold,
        )
        trend_gap = self.to_pips(symbol, last_trend["ema_fast"] - last_trend["ema_slow"])
        atr_pips = self.to_pips(symbol, last_entry["atr"])
        trend_slope_pips = self.to_pips(
            symbol,
            last_trend["ema_fast"] - trend_df.iloc[-3]["ema_fast"],
        ) / 2.0
        entry_body_pips = self.to_pips(symbol, last_entry["close"] - last_entry["open"])
        entry_extension_atr = abs(last_entry["close"] - last_entry["ema_fast"]) / last_entry["atr"] if last_entry["atr"] else 0.0
        spread_atr_ratio = (spread_pips / atr_pips) if atr_pips > 0 else 999.0
        buy_pullback_depth_pips = self.to_pips(symbol, prev_entry["ema_fast"] - prev_entry["close"])
        sell_pullback_depth_pips = self.to_pips(symbol, prev_entry["close"] - prev_entry["ema_fast"])
        session_quality, session_label = self._session_profile(symbol, last_entry["time"])
        upper_wick = max(0.0, float(last_entry["high"] - max(last_entry["open"], last_entry["close"])))
        lower_wick = max(0.0, float(min(last_entry["open"], last_entry["close"]) - last_entry["low"]))
        upper_wick_atr = (upper_wick / last_entry["atr"]) if last_entry["atr"] else 0.0
        lower_wick_atr = (lower_wick / last_entry["atr"]) if last_entry["atr"] else 0.0

        trend_up = last_trend["ema_fast"] > last_trend["ema_slow"]
        trend_down = last_trend["ema_fast"] < last_trend["ema_slow"]
        confirm_up = last_confirm["ema_fast"] > last_confirm["ema_slow"]
        confirm_down = last_confirm["ema_fast"] < last_confirm["ema_slow"]
        pullback_buy = prev_entry["close"] <= prev_entry["ema_fast"] and last_entry["close"] > last_entry["ema_fast"]
        pullback_sell = prev_entry["close"] >= prev_entry["ema_fast"] and last_entry["close"] < last_entry["ema_fast"]

        if trend_up and confirm_up:
            direction = "buy"
            pullback_depth_pips = buy_pullback_depth_pips
            pullback_ok = pullback_buy
            wick_atr = upper_wick_atr
            rsi_min = 43.0
            rsi_max = 70.0
            entry_price = tick["ask"]
            signal_reason = f"trend_up pullback RSI={last_entry['rsi']:.1f}"
        elif trend_down and confirm_down:
            direction = "sell"
            pullback_depth_pips = sell_pullback_depth_pips
            pullback_ok = pullback_sell
            wick_atr = lower_wick_atr
            rsi_min = 30.0
            rsi_max = 57.0
            entry_price = tick["bid"]
            signal_reason = f"trend_down pullback RSI={last_entry['rsi']:.1f}"
        else:
            self._reject_no_trend(
                symbol,
                float(last_trend["ema_fast"]),
                float(last_trend["ema_slow"]),
                float(last_confirm["ema_fast"]),
                float(last_confirm["ema_slow"]),
            )
            return None

        if spread_pips > max_spread:
            self._reject_setup(
                symbol,
                direction,
                "spread",
                f"spread trop élevé (spread={spread_pips:.1f} > max={max_spread:.1f})",
            )
            return None
        if atr_pips < min_atr:
            self._reject_setup(
                symbol,
                direction,
                "atr",
                f"ATR trop faible (atr={atr_pips:.1f} < min={min_atr:.1f})",
            )
            return None
        if spread_atr_ratio > STRATEGY.max_spread_atr_ratio:
            self._reject_setup(
                symbol,
                direction,
                "spread_atr",
                f"spread/ATR trop élevé (ratio={spread_atr_ratio:.2f} > max={STRATEGY.max_spread_atr_ratio:.2f})",
            )
            return None
        if entry_extension_atr > STRATEGY.max_entry_extension_atr:
            self._reject_setup(
                symbol,
                direction,
                "extension",
                f"extension ATR (extension={entry_extension_atr:.2f} > max={STRATEGY.max_entry_extension_atr:.2f})",
            )
            return None
        if is_gold:
            min_vol = float(getattr(STRATEGY, "min_volatility_atr_gold", 60.0))
            max_vol = float(getattr(STRATEGY, "max_volatility_atr_gold", 300.0))
            if atr_pips < min_vol:
                self._reject_setup(
                    symbol,
                    direction,
                    "atr",
                    f"ATR trop faible (atr={atr_pips:.1f} < min={min_vol:.1f})",
                )
                return None
            if atr_pips > max_vol:
                self._reject_setup(
                    symbol,
                    direction,
                    "atr",
                    f"ATR trop élevé (atr={atr_pips:.1f} > max={max_vol:.1f})",
                )
                return None
        if trend_gap < STRATEGY.min_trend_gap_pips:
            self._reject_setup(
                symbol,
                direction,
                "ema",
                f"écart EMA_M15 insuffisant (gap={trend_gap:.1f} pips < min={STRATEGY.min_trend_gap_pips:.1f})",
            )
            return None
        if not pullback_ok or pullback_depth_pips < min_pullback_pips:
            self._reject_setup(
                symbol,
                direction,
                "pullback",
                f"pullback M1 insuffisant (depth={pullback_depth_pips:.1f} pips < min={min_pullback_pips:.1f})",
            )
            return None
        rsi_value = float(last_entry["rsi"])
        if not (rsi_min <= rsi_value <= rsi_max):
            self._reject_setup(
                symbol,
                direction,
                "rsi",
                f"RSI hors fenêtre (rsi={rsi_value:.1f}, attendu {rsi_min:.0f}-{rsi_max:.0f})",
            )
            return None
        if wick_atr > max_rejection_wick_atr:
            self._reject_setup(
                symbol,
                direction,
                "wick",
                f"wick rejection (wick={wick_atr:.2f} > max={max_rejection_wick_atr:.2f} ATR)",
            )
            return None

        stop_distance, stop_details = self.compute_stop_distance(direction, entry_price, stop_df, symbol_info, float(last_stop["atr"]))
        if direction == "buy":
            stop_loss = entry_price - stop_distance
            take_profit = entry_price + (stop_distance * STRATEGY.take_profit_rr)
        else:
            stop_loss = entry_price + stop_distance
            take_profit = entry_price - (stop_distance * STRATEGY.take_profit_rr)

        score, score_details = self._score_signal(
            direction=direction,
            rsi_value=rsi_value,
            trend_gap=trend_gap,
            atr_pips=atr_pips,
            spread_pips=spread_pips,
            trend_slope_pips=trend_slope_pips,
            entry_extension_atr=float(entry_extension_atr),
            pullback_depth_pips=pullback_depth_pips,
            entry_body_pips=entry_body_pips,
            session_quality=session_quality,
        )
        self._set_setup_state(symbol, "OK", "setup", score)
        return SignalTechnique(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            atr_value=float(last_entry["atr"]),
            atr_pips=atr_pips,
            spread_pips=spread_pips,
            reason=signal_reason,
            timeframe=f"M{STRATEGY.scalp_timeframe_entry}/M{STRATEGY.scalp_timeframe_confirm}/M{STRATEGY.scalp_timeframe_trend}",
            score=score,
            entry_body_pips=entry_body_pips,
            pullback_depth_pips=pullback_depth_pips,
            spread_atr_ratio=spread_atr_ratio,
            session_label=f"{session_label}:M{STRATEGY.scalp_timeframe_entry}/M{STRATEGY.scalp_timeframe_confirm}/M{STRATEGY.scalp_timeframe_trend}",
            score_v1=score_details["score_v1"],
            score_v2=score_details["score_v2"],
            score_detail_trend=score_details["trend"],
            score_detail_slope=score_details["slope"],
            score_detail_pullback=score_details["pullback"],
            score_detail_body=score_details["body"],
            score_detail_rsi=score_details["rsi"],
            score_detail_spread=score_details["spread"],
            score_detail_extension=score_details["extension"],
            score_detail_session=score_details["session"],
            stop_atr_pips=stop_details["stop_atr_pips"],
            stop_structural_pips=stop_details["stop_structural_pips"],
            stop_final_pips=stop_details["stop_final_pips"],
            stop_justification=stop_details.get("stop_justification", ""),
        )

    def _score_signal(
        self,
        direction: str,
        rsi_value: float,
        trend_gap: float,
        atr_pips: float,
        spread_pips: float,
        trend_slope_pips: float,
        entry_extension_atr: float,
        pullback_depth_pips: float,
        entry_body_pips: float,
        session_quality: float,
    ) -> tuple[float, dict]:
        ideal_rsi = 56.0 if direction == "buy" else 44.0
        rsi_score = max(0.0, 1.0 - (abs(rsi_value - ideal_rsi) / 18.0))
        spread_score = max(0.0, 1.0 - (spread_pips / max(atr_pips, 1e-9)))
        trend_score = min(2.0, trend_gap / max(STRATEGY.min_trend_gap_pips, 0.1))
        slope_score = min(2.0, trend_slope_pips / max(STRATEGY.min_trend_slope_pips, 0.1))
        extension_score = max(0.0, 1.0 - (entry_extension_atr / max(STRATEGY.max_entry_extension_atr, 0.1)))
        pullback_score = min(1.5, pullback_depth_pips / max(atr_pips * 0.35, 0.1))
        body_score = min(1.2, entry_body_pips / max(atr_pips * STRATEGY.min_entry_body_atr_ratio, 0.1))
        score_v1 = (
            trend_score * 34.0
            + slope_score * 14.0
            + rsi_score * 16.0
            + spread_score * 12.0
            + extension_score * 8.0
            + pullback_score * 10.0
            + body_score * 6.0
            + session_quality * 10.0
        )
        score_v2 = (
            trend_score * 20.0
            + slope_score * 10.0
            + rsi_score * 18.0
            + spread_score * 12.0
            + extension_score * 6.0
            + pullback_score * 20.0
            + body_score * 14.0
            + session_quality * 10.0
        )
        score = score_v2 if STRATEGY.score_version == 2 else score_v1
        details = {
            "score_v1": score_v1,
            "score_v2": score_v2,
            "trend": trend_score,
            "slope": slope_score,
            "rsi": rsi_score,
            "spread": spread_score,
            "extension": extension_score,
            "pullback": pullback_score,
            "body": body_score,
            "session": session_quality,
        }
        log_debug(
            "Score",
            f"{direction} v1={score_v1:.2f} v2={score_v2:.2f} selected={score:.2f} details={details}",
        )
        return score, details


indicateurs = AnalyseTechnique()
