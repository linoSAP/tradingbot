from __future__ import annotations

import pandas as pd

from config import STRATEGY
from logger import log_debug


class RegimeDetector:
    def __init__(self, config=STRATEGY):
        self.config = config

    def _true_range(self, df: pd.DataFrame) -> pd.Series:
        high = df["high"]
        low = df["low"]
        close = df["close"]
        return pd.concat(
            [
                high - low,
                (high - close.shift()).abs(),
                (low - close.shift()).abs(),
            ],
            axis=1,
        ).max(axis=1)

    def _atr(self, df: pd.DataFrame, period: int) -> pd.Series:
        tr = self._true_range(df)
        return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    def _adx(self, df: pd.DataFrame, period: int) -> pd.Series:
        high = df["high"]
        low = df["low"]

        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)

        atr = self._atr(df, period)
        plus_di = 100 * plus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / atr
        minus_di = 100 * minus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / atr
        dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, pd.NA)
        return dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    def detect(self, df_m15: pd.DataFrame) -> dict:
        cfg = self.config
        min_bars = max(cfg.regime_atr_baseline_period, cfg.regime_adx_period * 3, cfg.regime_atr_period * 3)
        if df_m15 is None or len(df_m15) < min_bars:
            return {
                "label": "UNKNOWN",
                "adx": 0.0,
                "atr_current": 0.0,
                "atr_baseline": 0.0,
                "atr_ratio": 0.0,
                "is_tradeable": False,
                "reason": f"donnees_insuffisantes:{0 if df_m15 is None else len(df_m15)}<{min_bars}",
            }

        adx_series = self._adx(df_m15, cfg.regime_adx_period).dropna()
        atr_series = self._atr(df_m15, cfg.regime_atr_period).dropna()
        if adx_series.empty or len(atr_series) < cfg.regime_atr_baseline_period:
            return {
                "label": "UNKNOWN",
                "adx": 0.0,
                "atr_current": 0.0,
                "atr_baseline": 0.0,
                "atr_ratio": 0.0,
                "is_tradeable": False,
                "reason": "indicateurs_regime_indisponibles",
            }

        adx = float(adx_series.iloc[-1])
        atr_current = float(atr_series.iloc[-1])
        atr_baseline = float(atr_series.tail(cfg.regime_atr_baseline_period).mean())
        atr_ratio = atr_current / atr_baseline if atr_baseline > 0 else 0.0

        if atr_ratio > cfg.regime_atr_extreme_ratio:
            label = "EXTREME_VOL"
            tradeable = False
            reason = f"atr_ratio={atr_ratio:.2f}>{cfg.regime_atr_extreme_ratio:.2f}"
        elif adx < cfg.regime_adx_range_max:
            label = "RANGE"
            tradeable = False
            reason = f"adx={adx:.2f}<{cfg.regime_adx_range_max:.2f}"
        elif adx >= cfg.regime_adx_trend_min and atr_ratio <= cfg.regime_atr_high_ratio:
            label = "TREND_NORMAL"
            tradeable = True
            reason = f"adx={adx:.2f} atr_ratio={atr_ratio:.2f}"
        elif adx >= cfg.regime_adx_trend_min and atr_ratio > cfg.regime_atr_high_ratio:
            label = "TREND_HIGH_VOL"
            tradeable = False
            reason = f"adx={adx:.2f} atr_ratio={atr_ratio:.2f}>{cfg.regime_atr_high_ratio:.2f}"
        else:
            label = "UNKNOWN"
            tradeable = False
            reason = f"adx={adx:.2f} atr_ratio={atr_ratio:.2f}"

        result = {
            "label": label,
            "adx": round(adx, 2),
            "atr_current": round(atr_current, 6),
            "atr_baseline": round(atr_baseline, 6),
            "atr_ratio": round(atr_ratio, 4),
            "is_tradeable": tradeable,
            "reason": reason,
        }
        log_debug("Regime", str(result))
        return result


regime_detector = RegimeDetector()
