"""
Module de diagnostic des conditions de marché.
Évalue l'état du marché avant chaque prise de décision.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from config import STRATEGY


class VolatilityLevel(Enum):
    VERY_LOW = "very_low"
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    VERY_HIGH = "very_high"
    EXTREME = "extreme"


class MarketPhase(Enum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    TRANSITION = "transition"


class SessionType(Enum):
    ASIA = "asia"
    LONDON = "london"
    NEW_YORK = "new_york"
    OVERLAP_LONDON_NY = "london_ny_overlap"
    OVERLAP_AZIA_LONDON = "asia_london_overlap"
    CLOSE = "close"
    UNKNOWN = "unknown"


class LiquidityLevel(Enum):
    VERY_LOW = "very_low"
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


@dataclass
class SpreadAnalysis:
    current_spread_pips: float = 0.0
    avg_spread_pips: float = 0.0
    std_spread_pips: float = 0.0
    is_abnormal: bool = False
    spread_ratio: float = 0.0  # current / avg


@dataclass
class MarketDiagnostics:
    """Diagnostics complets des conditions de marché."""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    symbol: str = ""

    # Volatilité
    volatility_level: VolatilityLevel = VolatilityLevel.NORMAL
    atr_pips: float = 0.0
    atr_percentile: float = 0.0  # Position dans l'historique (0-100)

    # Spread
    spread_analysis: SpreadAnalysis = field(default_factory=SpreadAnalysis)

    # Liquidité
    liquidity_level: LiquidityLevel = LiquidityLevel.NORMAL
    execution_speed_score: float = 1.0  # 0-1, 1 = excellent

    # Phase de marché
    market_phase: MarketPhase = MarketPhase.RANGING
    trend_strength: float = 0.0  # 0-1

    # Session
    session_type: SessionType = SessionType.UNKNOWN
    is_peak_hours: bool = False

    # Score global de qualité (0-100)
    quality_score: float = 50.0

    # Recommandations
    should_trade: bool = True
    recommended_mode: str = "normal"
    risk_modifier: float = 1.0  # Multiplicateur de risque
    warnings: List[str] = field(default_factory=list)


class MarketDiagnosticEngine:
    """Moteur de diagnostic des conditions de marché."""

    def __init__(self):
        # Historique des spreads pour analyse statistique
        self.spread_history: Dict[str, List[float]] = {}
        # Historique des ATR pour percentiles
        self.atr_history: Dict[str, List[float]] = {}
        # Configuration des seuils
        self.volatility_thresholds = {
            "very_low": 0.15,
            "low": 0.30,
            "normal_low": 0.40,
            "normal_high": 0.60,
            "high": 0.80,
            "very_high": 0.90,
        }

    def _get_session_type(self, hour_utc: int) -> SessionType:
        """Détermine le type de session en fonction de l'heure UTC."""
        # Sessions typiques (heures UTC)
        # Asie: 00:00 - 09:00
        # Londres: 07:00 - 16:00
        # New York: 12:00 - 21:00

        if 0 <= hour_utc < 7:
            return SessionType.ASIA
        elif 7 <= hour_utc < 9:
            return SessionType.OVERLAP_AZIA_LONDON
        elif 9 <= hour_utc < 12:
            return SessionType.LONDON
        elif 12 <= hour_utc < 16:
            return SessionType.OVERLAP_LONDON_NY
        elif 16 <= hour_utc < 20:
            return SessionType.NEW_YORK
        elif 20 <= hour_utc < 22:
            return SessionType.CLOSE
        else:
            return SessionType.UNKNOWN

    def _classify_volatility(self, percentile: float) -> VolatilityLevel:
        """Classe la volatilité selon le percentile."""
        if percentile < self.volatility_thresholds["very_low"]:
            return VolatilityLevel.VERY_LOW
        elif percentile < self.volatility_thresholds["low"]:
            return VolatilityLevel.LOW
        elif percentile < self.volatility_thresholds["normal_high"]:
            return VolatilityLevel.NORMAL
        elif percentile < self.volatility_thresholds["high"]:
            return VolatilityLevel.HIGH
        elif percentile < self.volatility_thresholds["very_high"]:
            return VolatilityLevel.VERY_HIGH
        else:
            return VolatilityLevel.EXTREME

    def _analyze_spread(self, symbol: str, current_spread_pips: float) -> SpreadAnalysis:
        """Analyse le spread actuel par rapport à l'historique."""
        history = self.spread_history.get(symbol, [])

        if not history or len(history) < 10:
            # Pas assez de données, on accepte si dans les limites config
            max_allowed = STRATEGY.max_spread_pips_gold if "XAU" in symbol else STRATEGY.max_spread_pips_fx
            return SpreadAnalysis(
                current_spread_pips=current_spread_pips,
                avg_spread_pips=current_spread_pips,
                is_abnormal=current_spread_pips > max_allowed,
                spread_ratio=1.0,
            )

        avg = sum(history) / len(history)
        variance = sum((s - avg) ** 2 for s in history) / len(history)
        std = variance ** 0.5

        ratio = current_spread_pips / avg if avg > 0 else 1.0
        is_abnormal = ratio > 2.0 or current_spread_pips > avg + 2 * std

        return SpreadAnalysis(
            current_spread_pips=current_spread_pips,
            avg_spread_pips=round(avg, 4),
            std_spread_pips=round(std, 4),
            is_abnormal=is_abnormal,
            spread_ratio=round(ratio, 2),
        )

    def _add_spread_to_history(self, symbol: str, spread_pips: float):
        """Ajoute un spread à l'historique (garde les 100 dernières valeurs)."""
        if symbol not in self.spread_history:
            self.spread_history[symbol] = []
        self.spread_history[symbol].append(spread_pips)
        if len(self.spread_history[symbol]) > 100:
            self.spread_history[symbol] = self.spread_history[symbol][-100:]

    def _add_atr_to_history(self, symbol: str, atr_pips: float):
        """Ajoute un ATR à l'historique pour calcul des percentiles."""
        if symbol not in self.atr_history:
            self.atr_history[symbol] = []
        self.atr_history[symbol].append(atr_pips)
        if len(self.atr_history[symbol]) > 200:
            self.atr_history[symbol] = self.atr_history[symbol][-200:]

    def _calculate_atr_percentile(self, symbol: str, current_atr: float) -> float:
        """Calcule le percentile de l'ATR actuel."""
        history = self.atr_history.get(symbol, [])
        if not history:
            return 50.0

        count_below = sum(1 for a in history if a <= current_atr)
        return (count_below / len(history)) * 100

    def _determine_market_phase(self, df_trend, symbol: str) -> tuple[MarketPhase, float]:
        """Détermine la phase de marché (tendance ou range)."""
        if df_trend is None or len(df_trend) < 20:
            return MarketPhase.TRANSITION, 0.0

        try:
            # Calcul simple de tendance basé sur les EMA
            last = df_trend.iloc[-1]
            prev = df_trend.iloc[-5] if len(df_trend) >= 5 else df_trend.iloc[0]

            ema_fast = last.get("ema_fast", 0)
            ema_slow = last.get("ema_slow", 0)
            price = last.get("close", 0)

            # Force de la tendance
            ema_gap = abs(ema_fast - ema_slow) / ema_slow if ema_slow > 0 else 0
            trend_strength = min(1.0, ema_gap * 100)

            # Direction
            if ema_fast > ema_slow * 1.001:
                # Vérifier si c'est un range (faible force)
                if trend_strength < 0.2:
                    return MarketPhase.RANGING, trend_strength
                return MarketPhase.TRENDING_UP, trend_strength
            elif ema_fast < ema_slow * 0.999:
                if trend_strength < 0.2:
                    return MarketPhase.RANGING, trend_strength
                return MarketPhase.TRENDING_DOWN, trend_strength
            else:
                return MarketPhase.RANGING, trend_strength
        except Exception:
            return MarketPhase.TRANSITION, 0.0

    def _assess_liquidity(self, symbol: str, spread_pips: float, atr_pips: float) -> LiquidityLevel:
        """Évalue la liquidité implicite."""
        spread_atr_ratio = spread_pips / atr_pips if atr_pips > 0 else 1.0

        if spread_atr_ratio < 0.1:
            return LiquidityLevel.HIGH
        elif spread_atr_ratio < 0.2:
            return LiquidityLevel.NORMAL
        elif spread_atr_ratio < 0.35:
            return LiquidityLevel.LOW
        else:
            return LiquidityLevel.VERY_LOW

    def _calculate_quality_score(self, diagnostics: MarketDiagnostics) -> float:
        """Calcule un score de qualité global (0-100)."""
        score = 50.0

        # Volatilité normale = meilleur score
        if diagnostics.volatility_level == VolatilityLevel.NORMAL:
            score += 15
        elif diagnostics.volatility_level in (VolatilityLevel.LOW, VolatilityLevel.HIGH):
            score += 5
        elif diagnostics.volatility_level == VolatilityLevel.VERY_LOW:
            score -= 10
        elif diagnostics.volatility_level in (VolatilityLevel.VERY_HIGH, VolatilityLevel.EXTREME):
            score -= 15

        # Spread normal
        if not diagnostics.spread_analysis.is_abnormal:
            score += 10
        else:
            score -= 20

        # Liquidité
        if diagnostics.liquidity_level == LiquidityLevel.HIGH:
            score += 10
        elif diagnostics.liquidity_level == LiquidityLevel.NORMAL:
            score += 5
        elif diagnostics.liquidity_level == LiquidityLevel.LOW:
            score -= 5
        else:
            score -= 15

        # Session
        if diagnostics.session_type in (SessionType.OVERLAP_LONDON_NY, SessionType.LONDON, SessionType.NEW_YORK):
            score += 10
        elif diagnostics.session_type == SessionType.ASIA:
            score -= 5

        # Phase de marché (tendance claire préférée)
        if diagnostics.market_phase in (MarketPhase.TRENDING_UP, MarketPhase.TRENDING_DOWN):
            score += diagnostics.trend_strength * 10

        return max(0, min(100, score))

    def _determine_recommended_mode(self, diagnostics: MarketDiagnostics) -> str:
        """Détermine le mode de trading recommandé."""
        # Conditions extrêmes -> mode prudent
        if diagnostics.volatility_level in (VolatilityLevel.EXTREME, VolatilityLevel.VERY_HIGH):
            return "prudent"
        if diagnostics.spread_analysis.is_abnormal:
            return "prudent"
        if diagnostics.liquidity_level == LiquidityLevel.VERY_LOW:
            return "prudent"

        # Conditions idéales -> mode offensif
        if (
            diagnostics.volatility_level == VolatilityLevel.NORMAL
            and not diagnostics.spread_analysis.is_abnormal
            and diagnostics.liquidity_level in (LiquidityLevel.NORMAL, LiquidityLevel.HIGH)
            and diagnostics.market_phase in (MarketPhase.TRENDING_UP, MarketPhase.TRENDING_DOWN)
            and diagnostics.trend_strength > 0.4
        ):
            return "offensif"

        # Conditions calmes -> mode passif
        if diagnostics.volatility_level in (VolatilityLevel.VERY_LOW, VolatilityLevel.LOW):
            return "passif"

        # Conditions de range -> mode micro
        if diagnostics.market_phase == MarketPhase.RANGING and diagnostics.trend_strength < 0.2:
            return "micro"

        # Défaut -> mode adaptatif
        return "adaptatif"

    def _calculate_risk_modifier(self, diagnostics: MarketDiagnostics) -> float:
        """Calcule un multiplicateur de risque basé sur les conditions."""
        modifier = 1.0

        # Réduction pour volatilité extrême
        if diagnostics.volatility_level == VolatilityLevel.EXTREME:
            modifier *= 0.3
        elif diagnostics.volatility_level == VolatilityLevel.VERY_HIGH:
            modifier *= 0.5
        elif diagnostics.volatility_level == VolatilityLevel.HIGH:
            modifier *= 0.7
        elif diagnostics.volatility_level == VolatilityLevel.VERY_LOW:
            modifier *= 0.5

        # Réduction pour spread anormal
        if diagnostics.spread_analysis.is_abnormal:
            modifier *= 0.5

        # Réduction pour faible liquidité
        if diagnostics.liquidity_level == LiquidityLevel.VERY_LOW:
            modifier *= 0.4
        elif diagnostics.liquidity_level == LiquidityLevel.LOW:
            modifier *= 0.7

        return round(max(0.1, min(1.5, modifier)), 2)

    def diagnose(
        self,
        symbol: str,
        spread_pips: float,
        atr_pips: float,
        df_trend=None,
    ) -> MarketDiagnostics:
        """
        Effectue un diagnostic complet des conditions de marché.

        Args:
            symbol: Le symbole à analyser
            spread_pips: Spread actuel en pips
            atr_pips: ATR actuel en pips
            df_trend: DataFrame avec les indicateurs de tendance (optionnel)

        Returns:
            MarketDiagnostics: Le diagnostic complet
        """
        now = datetime.now(timezone.utc)

        # Mise à jour des historiques
        self._add_spread_to_history(symbol, spread_pips)
        self._add_atr_to_history(symbol, atr_pips)

        # Analyse du spread
        spread_analysis = self._analyze_spread(symbol, spread_pips)

        # Percentile de volatilité
        atr_percentile = self._calculate_atr_percentile(symbol, atr_pips)
        volatility_level = self._classify_volatility(atr_percentile)

        # Session
        session_type = self._get_session_type(now.hour)
        is_peak = session_type in (SessionType.OVERLAP_LONDON_NY,)

        # Phase de marché
        market_phase, trend_strength = self._determine_market_phase(df_trend, symbol)

        # Liquidité
        liquidity_level = self._assess_liquidity(symbol, spread_pips, atr_pips)

        # Création du diagnostic
        diagnostics = MarketDiagnostics(
            timestamp=now,
            symbol=symbol,
            volatility_level=volatility_level,
            atr_pips=atr_pips,
            atr_percentile=atr_percentile,
            spread_analysis=spread_analysis,
            liquidity_level=liquidity_level,
            market_phase=market_phase,
            trend_strength=trend_strength,
            session_type=session_type,
            is_peak_hours=is_peak,
        )

        # Calcul du score de qualité
        diagnostics.quality_score = self._calculate_quality_score(diagnostics)

        # Mode recommandé
        diagnostics.recommended_mode = self._determine_recommended_mode(diagnostics)

        # Modificateur de risque
        diagnostics.risk_modifier = self._calculate_risk_modifier(diagnostics)

        # Détermination si on doit trader
        should_trade = True
        warnings = []

        if spread_analysis.is_abnormal:
            should_trade = False
            warnings.append("Spread anormalement large")

        if volatility_level == VolatilityLevel.EXTREME:
            should_trade = False
            warnings.append("Volatilité extrême")

        if liquidity_level == LiquidityLevel.VERY_LOW:
            should_trade = False
            warnings.append("Liquidité très faible")

        diagnostics.should_trade = should_trade
        diagnostics.warnings = warnings

        return diagnostics

    def get_diagnostics_summary(self, symbol: str) -> dict:
        """Retourne un résumé des diagnostics pour un symbole."""
        spread_history = self.spread_history.get(symbol, [])
        atr_history = self.atr_history.get(symbol, [])

        return {
            "symbol": symbol,
            "spread_samples": len(spread_history),
            "avg_spread": round(sum(spread_history) / len(spread_history), 4) if spread_history else 0,
            "atr_samples": len(atr_history),
            "avg_atr": round(sum(atr_history) / len(atr_history), 4) if atr_history else 0,
        }


# Instance globale
diagnostic_engine = MarketDiagnosticEngine()