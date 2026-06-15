"""Couche Smart Money Concepts — BOS, CHOCH, FVG, OB, liquidité (section 18)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from logger import log_debug


@dataclass
class FairValueGap:
    direction: str
    top: float
    bottom: float
    bar_index: int
    filled: bool = False


@dataclass
class OrderBlock:
    direction: str
    high: float
    low: float
    bar_index: int
    quality: float


@dataclass
class LiquidityPool:
    kind: str
    level: float
    strength: float
    bar_indices: list[int] = field(default_factory=list)


@dataclass
class SMCAnalysis:
    trend: str
    bos: bool
    choch: bool
    bos_direction: str
    equal_highs: list[float]
    equal_lows: list[float]
    liquidity_pools: list[LiquidityPool]
    liquidity_sweep: bool
    sweep_direction: str
    inducement: bool
    fvgs: list[FairValueGap]
    order_blocks: list[OrderBlock]
    score: float
    summary: str


class SMCAnalyzer:
    """Lecture institutionnelle simplifiée sur données OHLC."""

    def __init__(self, swing_lookback: int = 5, equal_tolerance_pct: float = 0.0008):
        self.swing_lookback = swing_lookback
        self.equal_tolerance_pct = equal_tolerance_pct

    def _swing_points(self, df: pd.DataFrame) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
        highs: list[tuple[int, float]] = []
        lows: list[tuple[int, float]] = []
        lookback = self.swing_lookback
        for idx in range(lookback, len(df) - lookback):
            window_high = df["high"].iloc[idx - lookback : idx + lookback + 1]
            window_low = df["low"].iloc[idx - lookback : idx + lookback + 1]
            price_high = float(df["high"].iloc[idx])
            price_low = float(df["low"].iloc[idx])
            if price_high >= window_high.max():
                highs.append((idx, price_high))
            if price_low <= window_low.min():
                lows.append((idx, price_low))
        return highs, lows

    def _find_equal_levels(self, levels: list[float]) -> list[float]:
        if not levels:
            return []
        groups: list[list[float]] = []
        for level in sorted(levels, reverse=True):
            placed = False
            for group in groups:
                ref = group[0]
                if ref and abs(level - ref) / max(ref, 1e-9) <= self.equal_tolerance_pct:
                    group.append(level)
                    placed = True
                    break
            if not placed:
                groups.append([level])
        return [sum(group) / len(group) for group in groups if len(group) >= 2]

    def _detect_fvgs(self, df: pd.DataFrame) -> list[FairValueGap]:
        fvgs: list[FairValueGap] = []
        for idx in range(2, len(df)):
            c0_high = float(df["high"].iloc[idx - 2])
            c0_low = float(df["low"].iloc[idx - 2])
            c2_high = float(df["high"].iloc[idx])
            c2_low = float(df["low"].iloc[idx])
            if c2_low > c0_high:
                fvgs.append(FairValueGap("buy", c2_low, c0_high, idx))
            elif c2_high < c0_low:
                fvgs.append(FairValueGap("sell", c0_low, c2_high, idx))
        return fvgs[-8:]

    def _detect_order_blocks(self, df: pd.DataFrame, swing_highs, swing_lows) -> list[OrderBlock]:
        blocks: list[OrderBlock] = []
        if len(df) < 6:
            return blocks

        for idx in range(3, len(df) - 1):
            body = abs(float(df["close"].iloc[idx]) - float(df["open"].iloc[idx]))
            prev_body = abs(float(df["close"].iloc[idx - 1]) - float(df["open"].iloc[idx - 1]))
            if body <= prev_body * 1.8:
                continue
            prev = df.iloc[idx - 1]
            if float(df["close"].iloc[idx]) > float(df["open"].iloc[idx]) and float(prev["close"]) < float(prev["open"]):
                quality = min(1.0, body / max(float(df["atr"].iloc[idx]) if "atr" in df.columns else body, 1e-9))
                blocks.append(
                    OrderBlock("buy", float(prev["high"]), float(prev["low"]), idx - 1, round(quality, 3))
                )
            elif float(df["close"].iloc[idx]) < float(df["open"].iloc[idx]) and float(prev["close"]) > float(prev["open"]):
                quality = min(1.0, body / max(float(df["atr"].iloc[idx]) if "atr" in df.columns else body, 1e-9))
                blocks.append(
                    OrderBlock("sell", float(prev["high"]), float(prev["low"]), idx - 1, round(quality, 3))
                )
        if swing_highs and swing_lows:
            blocks = blocks[-6:]
        return blocks

    def _detect_structure(self, swing_highs, swing_lows) -> tuple[str, bool, bool, str]:
        if len(swing_highs) < 2 or len(swing_lows) < 2:
            return "neutral", False, False, ""

        last_high = swing_highs[-1][1]
        prev_high = swing_highs[-2][1]
        last_low = swing_lows[-1][1]
        prev_low = swing_lows[-2][1]

        bullish = last_high > prev_high and last_low > prev_low
        bearish = last_high < prev_high and last_low < prev_low
        bos = False
        choch = False
        direction = ""

        if bullish:
            trend = "bullish"
            bos = last_high > prev_high
            direction = "buy"
            if prev_low < swing_lows[-3][1] if len(swing_lows) >= 3 else False:
                choch = True
        elif bearish:
            trend = "bearish"
            bos = last_low < prev_low
            direction = "sell"
            if prev_high > swing_highs[-3][1] if len(swing_highs) >= 3 else False:
                choch = True
        else:
            trend = "neutral"
        return trend, bos, choch, direction

    def _detect_sweep(self, df: pd.DataFrame, equal_highs, equal_lows) -> tuple[bool, str, bool]:
        if df.empty:
            return False, "", False
        last = df.iloc[-1]
        high = float(last["high"])
        low = float(last["low"])
        close = float(last["close"])
        open_ = float(last["open"])

        sweep = False
        direction = ""
        inducement = False

        for level in equal_highs[-3:]:
            if high > level and close < level:
                sweep = True
                direction = "sell"
                inducement = open_ < level < close
                break
        if not sweep:
            for level in equal_lows[-3:]:
                if low < level and close > level:
                    sweep = True
                    direction = "buy"
                    inducement = close < level < open_
                    break
        return sweep, direction, inducement

    def analyze(self, df: pd.DataFrame, direction: str = "") -> SMCAnalysis:
        if df is None or len(df) < 30:
            return SMCAnalysis(
                trend="neutral",
                bos=False,
                choch=False,
                bos_direction="",
                equal_highs=[],
                equal_lows=[],
                liquidity_pools=[],
                liquidity_sweep=False,
                sweep_direction="",
                inducement=False,
                fvgs=[],
                order_blocks=[],
                score=0.0,
                summary="donnees_insuffisantes",
            )

        swing_highs, swing_lows = self._swing_points(df)
        equal_highs = self._find_equal_levels([level for _, level in swing_highs[-8:]])
        equal_lows = self._find_equal_levels([level for _, level in swing_lows[-8:]])
        trend, bos, choch, bos_direction = self._detect_structure(swing_highs, swing_lows)
        fvgs = self._detect_fvgs(df)
        order_blocks = self._detect_order_blocks(df, swing_highs, swing_lows)
        sweep, sweep_direction, inducement = self._detect_sweep(df, equal_highs, equal_lows)

        pools: list[LiquidityPool] = []
        for level in equal_highs:
            pools.append(LiquidityPool("equal_highs", level, 0.8))
        for level in equal_lows:
            pools.append(LiquidityPool("equal_lows", level, 0.8))
        if swing_highs:
            pools.append(LiquidityPool("swing_high", swing_highs[-1][1], 0.6))
        if swing_lows:
            pools.append(LiquidityPool("swing_low", swing_lows[-1][1], 0.6))

        score = 0.0
        if direction and trend == ("bullish" if direction == "buy" else "bearish" if direction == "sell" else trend):
            score += 0.25
        if bos and bos_direction == direction:
            score += 0.25
        if sweep and sweep_direction == direction:
            score += 0.20
        if any(ob.direction == direction for ob in order_blocks[-3:]):
            score += 0.15
        if any(fvg.direction == direction and not fvg.filled for fvg in fvgs[-3:]):
            score += 0.10
        if choch:
            score -= 0.10
        if inducement:
            score -= 0.15
        score = max(0.0, min(1.0, score))

        summary = (
            f"trend={trend} bos={bos} choch={choch} sweep={sweep} "
            f"eqH={len(equal_highs)} eqL={len(equal_lows)} fvg={len(fvgs)} ob={len(order_blocks)}"
        )
        log_debug("SMC", summary)
        return SMCAnalysis(
            trend=trend,
            bos=bos,
            choch=choch,
            bos_direction=bos_direction,
            equal_highs=equal_highs,
            equal_lows=equal_lows,
            liquidity_pools=pools,
            liquidity_sweep=sweep,
            sweep_direction=sweep_direction,
            inducement=inducement,
            fvgs=fvgs,
            order_blocks=order_blocks,
            score=round(score, 3),
            summary=summary,
        )


smc_analyzer = SMCAnalyzer()
