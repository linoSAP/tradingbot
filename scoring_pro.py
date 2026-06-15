"""Scoring multicritère professionnel 0-100 (section 9)."""

from __future__ import annotations

from dataclasses import dataclass

from config import STRATEGY
from indicateurs import SignalTechnique
from liquidite import LiquidityMap
from logger import log_debug
from sessions import SessionProfile
from smc import SMCAnalysis
from volume_validation import VolumeValidation


@dataclass
class ProScoreBreakdown:
    total: float
    trend: float
    structure: float
    volatility: float
    liquidity: float
    momentum: float
    volume: float
    mtf_alignment: float
    smc_context: float
    statistical_quality: float
    is_tradeable: bool
    reason: str


class ProfessionalScorer:
    """Score normalisé sur 100 avec seuil minimal configurable."""

    WEIGHTS = {
        "trend": 12.0,
        "structure": 12.0,
        "volatility": 10.0,
        "liquidity": 10.0,
        "momentum": 10.0,
        "volume": 10.0,
        "mtf_alignment": 12.0,
        "smc_context": 14.0,
        "statistical_quality": 10.0,
    }

    def score(
        self,
        signal: SignalTechnique,
        smc: SMCAnalysis,
        liquidity: LiquidityMap,
        volume: VolumeValidation,
        session: SessionProfile,
        regime_label: str,
        h1_bias: str,
        setup_win_rate: float | None = None,
    ) -> ProScoreBreakdown:
        direction = signal.direction.lower()

        trend = min(1.0, signal.score_detail_trend / 2.0) * self.WEIGHTS["trend"]
        structure = min(1.0, (signal.stop_structural_pips / max(signal.stop_final_pips, 1e-9))) * self.WEIGHTS["structure"]
        volatility = self._volatility_score(signal.atr_pips) * self.WEIGHTS["volatility"]
        liquidity_score = self._liquidity_score(signal.spread_pips, signal.spread_atr_ratio) * self.WEIGHTS["liquidity"]
        momentum = min(1.0, signal.score_detail_rsi) * self.WEIGHTS["momentum"]
        volume_score = volume.score * self.WEIGHTS["volume"]
        mtf = self._mtf_score(direction, h1_bias, regime_label) * self.WEIGHTS["mtf_alignment"]
        smc_score = smc.score * self.WEIGHTS["smc_context"]
        stats = self._stat_score(setup_win_rate, session.activity_score) * self.WEIGHTS["statistical_quality"]

        total = round(trend + structure + volatility + liquidity_score + momentum + volume_score + mtf + smc_score + stats, 2)
        minimum = STRATEGY.pro_min_score
        is_tradeable = total >= minimum
        reason = f"total={total:.1f} min={minimum:.1f}"

        breakdown = ProScoreBreakdown(
            total=total,
            trend=round(trend, 2),
            structure=round(structure, 2),
            volatility=round(volatility, 2),
            liquidity=round(liquidity_score, 2),
            momentum=round(momentum, 2),
            volume=round(volume_score, 2),
            mtf_alignment=round(mtf, 2),
            smc_context=round(smc_score, 2),
            statistical_quality=round(stats, 2),
            is_tradeable=is_tradeable,
            reason=reason,
        )
        log_debug("ProScore", str(breakdown))
        return breakdown

    def _volatility_score(self, atr_pips: float) -> float:
        min_vol = STRATEGY.min_volatility_atr_gold
        max_vol = STRATEGY.max_volatility_atr_gold
        if atr_pips < min_vol or atr_pips > max_vol:
            return 0.2
        mid = (min_vol + max_vol) / 2.0
        return max(0.0, 1.0 - abs(atr_pips - mid) / max(mid, 1e-9))

    def _liquidity_score(self, spread_pips: float, spread_atr_ratio: float) -> float:
        spread_component = max(0.0, 1.0 - spread_pips / max(STRATEGY.max_spread_pips_gold, 1e-9))
        ratio_component = max(0.0, 1.0 - spread_atr_ratio / max(STRATEGY.max_spread_atr_ratio, 1e-9))
        return (spread_component + ratio_component) / 2.0

    def _mtf_score(self, direction: str, h1_bias: str, regime_label: str) -> float:
        score = 0.5
        if h1_bias.lower() == direction:
            score += 0.25
        if regime_label == "TREND_NORMAL":
            score += 0.25
        elif regime_label in ("RANGE", "EXTREME_VOL", "TREND_HIGH_VOL"):
            score -= 0.35
        return max(0.0, min(1.0, score))

    def _stat_score(self, setup_win_rate: float | None, session_activity: float) -> float:
        base = 0.5 * session_activity
        if setup_win_rate is None:
            return max(0.2, min(1.0, base + 0.3))
        return max(0.0, min(1.0, setup_win_rate * 0.7 + session_activity * 0.3))


pro_scorer = ProfessionalScorer()
