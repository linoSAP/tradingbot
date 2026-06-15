"""
Module de gestion des frictions réelles (spread, slippage, liquidité).
Anticipe et mesure les différences entre démo et réel.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from config import STRATEGY


@dataclass
class FrictionMetrics:
    """Métriques de friction en temps réel."""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    symbol: str = ""

    # Spread
    current_spread_pips: float = 0.0
    avg_spread_pips: float = 0.0
    max_spread_pips: float = 0.0

    # Slippage
    avg_slippage_pips: float = 0.0
    max_slippage_pips: float = 0.0
    slippage_samples: int = 0

    # Exécution
    avg_execution_time_ms: float = 0.0
    max_execution_time_ms: float = 0.0
    execution_samples: int = 0

    # Coût total estimé
    estimated_total_cost_pips: float = 0.0

    # Indicateurs de qualité
    is_acceptable: bool = True
    warnings: List[str] = field(default_factory=list)


class FrictionManager:
    """
    Gestionnaire des frictions de marché.
    Mesure en permanence le spread réel, le slippage moyen observé,
    et le temps d'exécution pour ajuster les décisions.
    """

    def __init__(self):
        # Historique des métriques par symbole
        self.spread_history: Dict[str, List[float]] = {}
        self.slippage_history: Dict[str, List[float]] = {}
        self.execution_time_history: Dict[str, List[float]] = {}

        # Métriques courantes par symbole
        self.current_metrics: Dict[str, FrictionMetrics] = {}

        # Seuils d'alerte
        self.spread_warning_ratio = 1.5  # Spread > 1.5x la moyenne
        self.slippage_warning_threshold_pips = 2.0  # Slippage > 2 pips
        self.execution_warning_ms = 500  # Exécution > 500ms

        # Mode réel vs démo
        self.is_live_trading = False
        self.live_multiplier = 1.0  # Multiplicateur pour passage démo -> réel

    def set_trading_mode(self, is_live: bool):
        """Définit si on est en trading réel ou démo."""
        self.is_live_trading = is_live
        # En réel, on s'attend à plus de friction
        self.live_multiplier = 1.5 if is_live else 1.0

    def record_spread(self, symbol: str, spread_pips: float):
        """Enregistre un spread observé."""
        if symbol not in self.spread_history:
            self.spread_history[symbol] = []
        self.spread_history[symbol].append(spread_pips)

        # Garder les 200 dernières mesures
        if len(self.spread_history[symbol]) > 200:
            self.spread_history[symbol] = self.spread_history[symbol][-200:]

    def record_slippage(self, symbol: str, expected_price: float, actual_price: float, direction: str):
        """Enregistre un slippage observé."""
        slippage_pips = abs(actual_price - expected_price)
        if "XAU" in symbol:
            slippage_pips *= 100
        else:
            slippage_pips *= 10000

        if symbol not in self.slippage_history:
            self.slippage_history[symbol] = []
        self.slippage_history[symbol].append(slippage_pips)

        # Garder les 100 dernières mesures
        if len(self.slippage_history[symbol]) > 100:
            self.slippage_history[symbol] = self.slippage_history[symbol][-100:]

    def record_execution_time(self, symbol: str, execution_time_ms: float):
        """Enregistre un temps d'exécution."""
        if symbol not in self.execution_time_history:
            self.execution_time_history[symbol] = []
        self.execution_time_history[symbol].append(execution_time_ms)

        # Garder les 100 dernières mesures
        if len(self.execution_time_history[symbol]) > 100:
            self.execution_time_history[symbol] = self.execution_time_history[symbol][-100:]

    def _calculate_stats(self, values: List[float]) -> dict:
        """Calcule des statistiques de base."""
        if not values:
            return {"avg": 0.0, "max": 0.0, "min": 0.0, "std": 0.0}

        avg = sum(values) / len(values)
        max_val = max(values)
        min_val = min(values)
        variance = sum((v - avg) ** 2 for v in values) / len(values)
        std = variance ** 0.5

        return {
            "avg": round(avg, 4),
            "max": round(max_val, 4),
            "min": round(min_val, 4),
            "std": round(std, 4),
        }

    def get_friction_metrics(self, symbol: str, current_spread_pips: float) -> FrictionMetrics:
        """
        Obtient les métriques de friction complètes pour un symbole.
        """
        # Stats spread
        spread_stats = self._calculate_stats(self.spread_history.get(symbol, []))
        if not spread_stats["avg"]:
            spread_stats["avg"] = current_spread_pips

        # Stats slippage
        slippage_stats = self._calculate_stats(self.slippage_history.get(symbol, []))

        # Stats exécution
        exec_stats = self._calculate_stats(self.execution_time_history.get(symbol, []))

        # Coût total estimé (spread + slippage moyen)
        estimated_cost = current_spread_pips + slippage_stats["avg"]

        # Appliquer multiplicateur réel si nécessaire
        if self.is_live_trading:
            estimated_cost *= self.live_multiplier

        # Déterminer si acceptable
        is_acceptable = True
        warnings = []

        # Vérifier spread
        max_allowed_spread = STRATEGY.max_spread_pips_gold if "XAU" in symbol else STRATEGY.max_spread_pips_fx
        if current_spread_pips > max_allowed_spread:
            is_acceptable = False
            warnings.append(f"Spread {current_spread_pips:.1f} > max {max_allowed_spread:.1f}")

        if spread_stats["avg"] > 0 and current_spread_pips > spread_stats["avg"] * self.spread_warning_ratio:
            warnings.append(f"Spread anormalement élevé (x{current_spread_pips / spread_stats['avg']:.1f})")

        # Vérifier slippage
        if slippage_stats["avg"] > self.slippage_warning_threshold_pips:
            warnings.append(f"Slippage moyen élevé: {slippage_stats['avg']:.1f} pips")

        # Vérifier exécution
        if exec_stats["avg"] > self.execution_warning_ms:
            warnings.append(f"Temps d'exécution moyen élevé: {exec_stats['avg']:.0f}ms")

        if not is_acceptable or warnings:
            is_acceptable = len(warnings) < 2  # Tolérer 1 avertissement

        metrics = FrictionMetrics(
            symbol=symbol,
            current_spread_pips=current_spread_pips,
            avg_spread_pips=spread_stats["avg"],
            max_spread_pips=spread_stats["max"],
            avg_slippage_pips=slippage_stats["avg"],
            max_slippage_pips=slippage_stats["max"],
            slippage_samples=len(self.slippage_history.get(symbol, [])),
            avg_execution_time_ms=exec_stats["avg"],
            max_execution_time_ms=exec_stats["max"],
            execution_samples=len(self.execution_time_history.get(symbol, [])),
            estimated_total_cost_pips=round(estimated_cost, 2),
            is_acceptable=is_acceptable,
            warnings=warnings,
        )

        self.current_metrics[symbol] = metrics
        return metrics

    def should_allow_entry(
        self,
        symbol: str,
        spread_pips: float,
        expected_profit_pips: float,
        atr_pips: float,
    ) -> tuple[bool, str]:
        """
        Détermine si une entrée doit être autorisée en fonction des frictions.

        Args:
            symbol: Le symbole
            spread_pips: Spread actuel
            expected_profit_pips: Profit attendu en pips
            atr_pips: ATR actuel en pips

        Returns:
            (allowed, reason)
        """
        metrics = self.get_friction_metrics(symbol, spread_pips)

        # Enregistrer le spread
        self.record_spread(symbol, spread_pips)

        # Si frictions non acceptables, refuser
        if not metrics.is_acceptable:
            return False, f"Frictions inacceptables: {', '.join(metrics.warnings)}"

        # Calculer le ratio coût/profit
        if expected_profit_pips > 0:
            cost_ratio = metrics.estimated_total_cost_pips / expected_profit_pips
            if cost_ratio > 0.3:  # Si les frais > 30% du profit attendu
                return False, f"Coût total ({metrics.estimated_total_cost_pips:.1f} pips) trop élevé vs profit attendu ({expected_profit_pips:.1f} pips)"

        # Vérifier spread vs ATR
        max_spread_atr_ratio = STRATEGY.max_spread_atr_ratio
        if atr_pips > 0:
            spread_atr_ratio = spread_pips / atr_pips
            if spread_atr_ratio > max_spread_atr_ratio:
                return False, f"Spread/ATR ratio ({spread_atr_ratio:.2f}) > max ({max_spread_atr_ratio:.2f})"

        return True, "OK"

    def adjust_stop_loss(self, symbol: str, original_sl_pips: float) -> float:
        """
        Ajuste le stop loss pour tenir compte des frictions.
        En réel, on élargit légèrement le SL pour éviter les stop hunts.
        """
        if not self.is_live_trading:
            return original_sl_pips

        slippage_buffer = self._calculate_stats(self.slippage_history.get(symbol, [])).get("avg", 0)

        # Ajouter une marge de sécurité
        adjusted = original_sl_pips + slippage_buffer * 0.5

        return round(adjusted, 2)

    def adjust_take_profit(self, symbol: str, original_tp_pips: float) -> float:
        """
        Ajuste le take profit pour tenir compte des frictions.
        En réel, on réduit légèrement le TP pour augmenter le taux de réussite.
        """
        if not self.is_live_trading:
            return original_tp_pips

        slippage_buffer = self._calculate_stats(self.slippage_history.get(symbol, [])).get("avg", 0)

        # Réduire légèrement le TP
        adjusted = original_tp_pips - slippage_buffer * 0.3

        return max(round(adjusted, 2), original_tp_pips * 0.8)  # Pas moins de 80% de l'original

    def get_friction_summary(self, symbol: str = None) -> dict:
        """Retourne un résumé des frictions."""
        if symbol:
            metrics = self.current_metrics.get(symbol)
            if metrics:
                return {
                    "symbol": symbol,
                    "is_live": self.is_live_trading,
                    "live_multiplier": self.live_multiplier,
                    "current_spread_pips": metrics.current_spread_pips,
                    "avg_spread_pips": metrics.avg_spread_pips,
                    "avg_slippage_pips": metrics.avg_slippage_pips,
                    "avg_execution_time_ms": metrics.avg_execution_time_ms,
                    "estimated_total_cost_pips": metrics.estimated_total_cost_pips,
                    "is_acceptable": metrics.is_acceptable,
                    "warnings": metrics.warnings,
                }

        # Résumé global
        summary = {
            "is_live": self.is_live_trading,
            "live_multiplier": self.live_multiplier,
            "symbols": {},
        }

        for sym in self.current_metrics:
            m = self.current_metrics[sym]
            summary["symbols"][sym] = {
                "current_spread_pips": m.current_spread_pips,
                "avg_spread_pips": m.avg_spread_pips,
                "avg_slippage_pips": m.avg_slippage_pips,
                "estimated_total_cost_pips": m.estimated_total_cost_pips,
                "is_acceptable": m.is_acceptable,
            }

        return summary

    def limit_trade_frequency(self, symbol: str, last_trade_time: datetime, min_interval_seconds: int) -> bool:
        """
        Limite la fréquence des trades en période de forte friction.
        """
        if not self.is_live_trading:
            return True

        metrics = self.current_metrics.get(symbol)
        if not metrics or metrics.is_acceptable:
            return True

        # Si frictions élevées, augmenter l'intervalle minimum
        if last_trade_time:
            elapsed = (datetime.now(timezone.utc) - last_trade_time).total_seconds()
            # Doubler l'intervalle en cas de frictions élevées
            required_interval = min_interval_seconds * 2
            return elapsed >= required_interval

        return True


# Instance globale
friction_manager = FrictionManager()