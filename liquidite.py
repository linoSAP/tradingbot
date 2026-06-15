"""Cartographie dynamique de liquidité (section 19)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from smc import LiquidityPool, SMCAnalysis


@dataclass
class LiquidityZone:
    label: str
    level: float
    kind: str
    strength: float
    source: str


@dataclass
class LiquidityMap:
    symbol: str
    internal: list[LiquidityZone] = field(default_factory=list)
    external: list[LiquidityZone] = field(default_factory=list)
    psychological: list[LiquidityZone] = field(default_factory=list)
    targets: list[LiquidityZone] = field(default_factory=list)
    nearest_target: LiquidityZone | None = None


class LiquidityMapper:
    """Construit une carte de liquidité à partir des swings, niveaux psychologiques et SMC."""

    def _round_levels(self, price: float, step: float = 10.0, count: int = 3) -> list[float]:
        base = round(price / step) * step
        return [base + step * offset for offset in range(-count, count + 1)]

    def build(self, symbol: str, df: pd.DataFrame, smc: SMCAnalysis, current_price: float) -> LiquidityMap:
        internal: list[LiquidityZone] = []
        external: list[LiquidityZone] = []
        psychological: list[LiquidityZone] = []

        if df is not None and len(df) >= 20:
            recent = df.tail(40)
            internal.append(
                LiquidityZone("recent_high", float(recent["high"].max()), "internal", 0.7, "recent_range")
            )
            internal.append(
                LiquidityZone("recent_low", float(recent["low"].min()), "internal", 0.7, "recent_range")
            )

        for pool in smc.liquidity_pools:
            zone = LiquidityZone(pool.kind, pool.level, "internal", pool.strength, "smc")
            internal.append(zone)

        if df is not None and len(df) >= 60:
            external.append(
                LiquidityZone("session_high", float(df["high"].tail(60).max()), "external", 0.85, "session")
            )
            external.append(
                LiquidityZone("session_low", float(df["low"].tail(60).min()), "external", 0.85, "session")
            )

        for level in self._round_levels(current_price):
            psychological.append(
                LiquidityZone("psychological", level, "psychological", 0.5, "round_number")
            )

        targets: list[LiquidityZone] = []
        for zone in internal + external + psychological:
            distance = abs(zone.level - current_price)
            if distance <= 0:
                continue
            targets.append(zone)
        targets.sort(key=lambda item: abs(item.level - current_price))

        direction_up = smc.trend == "bullish"
        filtered_targets = [
            zone for zone in targets if (zone.level > current_price if direction_up else zone.level < current_price)
        ]
        nearest = filtered_targets[0] if filtered_targets else (targets[0] if targets else None)

        return LiquidityMap(
            symbol=symbol,
            internal=internal,
            external=external,
            psychological=psychological,
            targets=filtered_targets[:5],
            nearest_target=nearest,
        )


liquidity_mapper = LiquidityMapper()
