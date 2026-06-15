"""Validation par volume — breakout et participation (section 10)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from logger import log_debug


@dataclass
class VolumeValidation:
    is_valid: bool
    relative_volume: float
    acceleration: float
    participation: float
    confirmation: float
    score: float
    reason: str


class VolumeValidator:
    """Refuse les breakouts sans engagement réel du volume."""

    def validate(
        self,
        df: pd.DataFrame,
        direction: str,
        breakout_level: float | None = None,
        min_relative: float = 1.1,
    ) -> VolumeValidation:
        if df is None or len(df) < 30 or "tick_volume" not in df.columns:
            return VolumeValidation(
                is_valid=True,
                relative_volume=1.0,
                acceleration=1.0,
                participation=0.5,
                confirmation=0.5,
                score=0.5,
                reason="volume_indisponible",
            )

        volumes = df["tick_volume"].astype(float)
        current = float(volumes.iloc[-1])
        avg_20 = float(volumes.tail(20).mean()) or 1.0
        avg_5 = float(volumes.tail(5).mean()) or 1.0
        relative = current / avg_20
        acceleration = avg_5 / avg_20

        last = df.iloc[-1]
        body = abs(float(last["close"]) - float(last["open"]))
        range_ = float(last["high"] - last["low"]) or 1e-9
        participation = min(1.0, body / range_)

        confirmation = 0.0
        if breakout_level is not None:
            if direction == "buy" and float(last["close"]) > breakout_level:
                confirmation = 1.0 if relative >= min_relative else 0.3
            elif direction == "sell" and float(last["close"]) < breakout_level:
                confirmation = 1.0 if relative >= min_relative else 0.3
            else:
                confirmation = 0.5
        else:
            confirmation = min(1.0, relative / max(min_relative, 1e-9))

        score = (
            min(1.0, relative / 2.0) * 0.35
            + min(1.0, acceleration / 1.5) * 0.25
            + participation * 0.20
            + confirmation * 0.20
        )
        is_valid = relative >= min_relative and score >= 0.45
        reason = (
            f"relative={relative:.2f} accel={acceleration:.2f} "
            f"participation={participation:.2f} confirmation={confirmation:.2f}"
        )
        log_debug("Volume", f"{direction} valid={is_valid} {reason}")
        return VolumeValidation(
            is_valid=is_valid,
            relative_volume=round(relative, 3),
            acceleration=round(acceleration, 3),
            participation=round(participation, 3),
            confirmation=round(confirmation, 3),
            score=round(score, 3),
            reason=reason,
        )


volume_validator = VolumeValidator()
