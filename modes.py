"""
Module des modes de trading multiples.
Définit les différents comportements que le bot peut adopter.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, List, Optional

from config import STRATEGY


class TradingMode(Enum):
    """Les différents modes de trading disponibles."""
    NORMAL = "normal"
    PRUDENT = "prudent"
    OFFENSIF = "offensif"
    PASSIF = "passif"
    MICRO = "micro"
    ADAPTATIF = "adaptatif"


@dataclass
class ModeConfig:
    """Configuration d'un mode de trading."""
    name: str
    description: str

    # Paramètres d'entrée
    min_signal_score_multiplier: float = 1.0  # Multiplicateur du score minimum
    entry_confidence_threshold: float = 0.0  # Seuil de confiance minimum

    # Gestion des positions
    position_size_multiplier: float = 1.0  # Multiplicateur de taille de position
    max_positions_total: int = 2  # Nombre max de positions simultanées
    max_positions_per_symbol: int = 1

    # Stop Loss / Take Profit
    stop_loss_multiplier: float = 1.0  # Multiplicateur de distance du SL
    take_profit_multiplier: float = 1.0  # Multiplicateur de distance du TP
    break_even_rr_multiplier: float = 1.0  # Multiplicateur pour passage à BE
    trail_activation_rr_multiplier: float = 1.0  # Multiplicateur pour trailing

    # Gestion du temps
    max_trade_duration_minutes: int = 30  # Durée max d'un trade
    time_exit_profit_minutes_multiplier: float = 1.0
    time_exit_hard_minutes_multiplier: float = 1.0
    stagnation_exit_minutes_multiplier: float = 1.0

    # Fréquence
    min_trade_interval_seconds: int = 10  # Intervalle minimum entre trades
    reentry_cooldown_minutes_multiplier: float = 1.0

    # Tolérance au slippage/spread
    max_spread_multiplier: float = 1.0  # Multiplicateur du spread max autorisé
    max_slippage_pips: float = 0.0  # Slippage max toléré (0 = pas de limite)

    # Critères techniques
    min_atr_pips_multiplier: float = 1.0  # Volatilité minimum requise
    min_trend_strength: float = 0.0  # Force de tendance minimum


class ModeManager:
    """Gestionnaire des modes de trading."""

    # Configurations prédéfinies des modes
    MODE_CONFIGS: Dict[TradingMode, ModeConfig] = {
        TradingMode.NORMAL: ModeConfig(
            name="Normal",
            description="Mode standard, équilibré",
            min_signal_score_multiplier=1.0,
            position_size_multiplier=1.0,
            max_positions_total=2,
            stop_loss_multiplier=1.0,
            take_profit_multiplier=1.0,
        ),

        TradingMode.PRUDENT: ModeConfig(
            name="Prudent",
            description="Réduction des risques, entrées sélectives",
            min_signal_score_multiplier=1.3,  # Score 30% plus élevé requis
            entry_confidence_threshold=0.7,
            position_size_multiplier=0.5,  # Positions 50% plus petites
            max_positions_total=1,
            max_positions_per_symbol=1,
            stop_loss_multiplier=0.8,  # SL plus serré
            take_profit_multiplier=0.8,  # TP plus rapide
            break_even_rr_multiplier=0.6,  # Passage à BE plus tôt
            max_trade_duration_minutes=20,  # Trades plus courts
            max_spread_multiplier=0.7,  # Spread max réduit
            min_atr_pips_multiplier=1.2,  # Volatilité minimum plus élevée
            min_trend_strength=0.3,
        ),

        TradingMode.OFFENSIF: ModeConfig(
            name="Offensif",
            description="Positions plus grandes, objectifs plus larges",
            min_signal_score_multiplier=0.85,  # Score légèrement inférieur accepté
            position_size_multiplier=1.5,  # Positions 50% plus grandes
            max_positions_total=3,
            max_positions_per_symbol=2,
            stop_loss_multiplier=1.2,  # SL plus large
            take_profit_multiplier=1.3,  # TP plus large
            trail_activation_rr_multiplier=0.8,  # Trailing activé plus tôt
            max_trade_duration_minutes=45,  # Trades plus longs
            max_spread_multiplier=1.2,  # Spread max augmenté
            min_trade_interval_seconds=5,  # Trades plus fréquents
            min_atr_pips_multiplier=0.8,  # Volatilité minimum réduite
        ),

        TradingMode.PASSIF: ModeConfig(
            name="Passif",
            description="Seulement les signaux très forts",
            min_signal_score_multiplier=1.5,  # Score 50% plus élevé
            entry_confidence_threshold=0.85,
            position_size_multiplier=0.8,
            max_positions_total=1,
            max_positions_per_symbol=1,
            stop_loss_multiplier=1.0,
            take_profit_multiplier=1.2,  # Attendre plus de profit
            max_trade_duration_minutes=60,  # Trades plus longs
            min_trade_interval_seconds=60,  # Très peu fréquent
            min_atr_pips_multiplier=1.5,  # Seulement forte volatilité
            min_trend_strength=0.5,  # Seulement tendance forte
        ),

        TradingMode.MICRO: ModeConfig(
            name="Micro",
            description="Très petites positions, très court terme",
            min_signal_score_multiplier=1.1,
            position_size_multiplier=0.2,  # Positions 80% plus petites
            max_positions_total=3,
            max_positions_per_symbol=1,
            stop_loss_multiplier=0.6,  # SL très serré
            take_profit_multiplier=0.6,  # TP très rapide
            break_even_rr_multiplier=0.4,  # BE très rapide
            max_trade_duration_minutes=10,  # Très court terme
            time_exit_profit_minutes_multiplier=0.5,
            time_exit_hard_minutes_multiplier=0.5,
            min_trade_interval_seconds=3,  # Très fréquent
            reentry_cooldown_minutes_multiplier=0.5,
            max_spread_multiplier=0.5,  # Spread max très réduit
            min_atr_pips_multiplier=0.6,
        ),

        TradingMode.ADAPTATIF: ModeConfig(
            name="Adaptatif",
            description="Ajustement continu selon la volatilité",
            min_signal_score_multiplier=1.0,
            position_size_multiplier=1.0,  # Sera ajusté dynamiquement
            max_positions_total=2,
            stop_loss_multiplier=1.0,  # Sera ajusté dynamiquement
            take_profit_multiplier=1.0,  # Sera ajusté dynamiquement
            max_trade_duration_minutes=30,
            # Les paramètres sont ajustés en fonction de la volatilité
        ),
    }

    def __init__(self):
        self.current_mode = TradingMode.NORMAL
        self.mode_history: List[dict] = []
        self.last_mode_change = None
        self.mode_performance: Dict[str, dict] = {}
        self.adaptive_params: Dict[str, float] = {}

        # Initialiser les performances pour chaque mode
        for mode in TradingMode:
            self.mode_performance[mode.value] = {
                "trades": 0,
                "wins": 0,
                "losses": 0,
                "total_pnl": 0.0,
                "avg_win": 0.0,
                "avg_loss": 0.0,
            }

    def get_mode_config(self, mode: TradingMode = None) -> ModeConfig:
        """Obtient la configuration d'un mode."""
        if mode is None:
            mode = self.current_mode
        return self.MODE_CONFIGS.get(mode, self.MODE_CONFIGS[TradingMode.NORMAL])

    def set_mode(self, mode: TradingMode, reason: str = "") -> bool:
        """
        Change le mode courant.
        
        Returns:
            True si le mode a changé, False sinon
        """
        if mode == self.current_mode:
            return False

        previous_mode = self.current_mode
        self.current_mode = mode
        self.last_mode_change = datetime.now(timezone.utc)

        # Enregistrer dans l'historique
        self.mode_history.append({
            "timestamp": self.last_mode_change.isoformat(),
            "previous_mode": previous_mode.value,
            "new_mode": mode.value,
            "reason": reason,
        })

        # Garder seulement les 100 derniers changements
        if len(self.mode_history) > 100:
            self.mode_history = self.mode_history[-100:]

        return True

    def record_trade_result(self, mode: str, profit: float, is_win: bool):
        """Enregistre le résultat d'un trade pour un mode donné."""
        perf = self.mode_performance.get(mode)
        if perf is None:
            return

        perf["trades"] += 1
        perf["total_pnl"] += profit

        if is_win:
            perf["wins"] += 1
            # Mise à jour moyenne gagnante
            total_wins = perf["wins"]
            perf["avg_win"] = ((perf["avg_win"] * (total_wins - 1)) + profit) / total_wins
        else:
            perf["losses"] += 1
            # Mise à jour moyenne perdante
            total_losses = perf["losses"]
            perf["avg_loss"] = ((perf["avg_loss"] * (total_losses - 1)) + abs(profit)) / total_losses

    def get_mode_performance(self, mode: str = None) -> dict:
        """Obtient les performances d'un mode."""
        if mode is None:
            mode = self.current_mode.value
        return self.mode_performance.get(mode, {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "total_pnl": 0.0,
        })

    def get_best_performing_mode(self, min_trades: int = 5) -> str:
        """Retourne le mode avec la meilleure performance (si assez de trades)."""
        best_mode = None
        best_score = -float("inf")

        for mode, perf in self.mode_performance.items():
            if perf["trades"] < min_trades:
                continue

            # Score basé sur le profit total et le win rate
            win_rate = perf["wins"] / perf["trades"] if perf["trades"] > 0 else 0
            score = perf["total_pnl"] * win_rate

            if score > best_score:
                best_score = score
                best_mode = mode

        return best_mode or "normal"

    def calculate_adaptive_params(self, volatility_level: str, atr_pips: float, quality_score: float):
        """
        Calcule les paramètres adaptatifs basés sur les conditions de marché.
        Pour le mode ADAPTATIF uniquement.
        """
        # Facteur basé sur la volatilité
        vol_factor = 1.0
        if volatility_level == "extreme":
            vol_factor = 0.3
        elif volatility_level == "very_high":
            vol_factor = 0.5
        elif volatility_level == "high":
            vol_factor = 0.7
        elif volatility_level == "low":
            vol_factor = 0.8
        elif volatility_level == "very_low":
            vol_factor = 0.6

        # Facteur basé sur la qualité
        quality_factor = min(1.5, max(0.5, quality_score / 50.0))

        # Paramètres adaptatifs
        self.adaptive_params = {
            "position_size_multiplier": round(vol_factor * quality_factor, 2),
            "stop_loss_multiplier": round(1.0 / vol_factor, 2) if vol_factor > 0 else 2.0,
            "take_profit_multiplier": round(vol_factor, 2),
            "max_trade_duration_minutes": max(10, int(30 * vol_factor)),
        }

        return self.adaptive_params

    def get_effective_config(self, diagnostics=None) -> ModeConfig:
        """
        Obtient la configuration effective à appliquer, en tenant compte
        du mode courant et des paramètres adaptatifs si nécessaire.
        """
        config = self.get_mode_config()

        # Si mode adaptatif, appliquer les paramètres dynamiques
        if self.current_mode == TradingMode.ADAPTATIF and diagnostics:
            adaptive = self.calculate_adaptive_params(
                diagnostics.volatility_level.value,
                diagnostics.atr_pips,
                diagnostics.quality_score,
            )

            # Créer une copie modifiée
            config = ModeConfig(
                name=config.name,
                description=config.description,
                min_signal_score_multiplier=config.min_signal_score_multiplier,
                position_size_multiplier=adaptive.get("position_size_multiplier", 1.0),
                max_positions_total=config.max_positions_total,
                max_positions_per_symbol=config.max_positions_per_symbol,
                stop_loss_multiplier=adaptive.get("stop_loss_multiplier", 1.0),
                take_profit_multiplier=adaptive.get("take_profit_multiplier", 1.0),
                break_even_rr_multiplier=config.break_even_rr_multiplier,
                trail_activation_rr_multiplier=config.trail_activation_rr_multiplier,
                max_trade_duration_minutes=adaptive.get("max_trade_duration_minutes", 30),
                time_exit_profit_minutes_multiplier=config.time_exit_profit_minutes_multiplier,
                time_exit_hard_minutes_multiplier=config.time_exit_hard_minutes_multiplier,
                stagnation_exit_minutes_multiplier=config.stagnation_exit_minutes_multiplier,
                min_trade_interval_seconds=config.min_trade_interval_seconds,
                reentry_cooldown_minutes_multiplier=config.reentry_cooldown_minutes_multiplier,
                max_spread_multiplier=config.max_spread_multiplier,
                max_slippage_pips=config.max_slippage_pips,
                min_atr_pips_multiplier=config.min_atr_pips_multiplier,
                min_trend_strength=config.min_trend_strength,
            )

        return config

    def should_change_mode(
        self,
        recommended_mode: str,
        min_interval_minutes: int = 30,
        performance_threshold: float = 0.3,
    ) -> tuple[bool, str]:
        """
        Détermine s'il faut changer de mode.
        
        Args:
            recommended_mode: Mode recommandé par le diagnostic
            min_interval_minutes: Intervalle minimum entre changements
            performance_threshold: Seuil de performance pour forcer changement
            
        Returns:
            (should_change, reason)
        """
        # Vérifier l'intervalle minimum
        if self.last_mode_change:
            elapsed = (datetime.now(timezone.utc) - self.last_mode_change).total_seconds() / 60
            if elapsed < min_interval_minutes:
                return False, f"Changement trop récent ({elapsed:.0f}min < {min_interval_minutes}min)"

        # Si même mode recommandé, pas de changement
        if recommended_mode == self.current_mode.value:
            return False, "Même mode"

        # Vérifier les performances du mode courant
        current_perf = self.get_mode_performance(self.current_mode.value)
        if current_perf["trades"] >= 10:
            win_rate = current_perf["wins"] / current_perf["trades"]
            if win_rate < performance_threshold:
                return True, f"Performance insuffisante (win_rate={win_rate:.1%})"

        # Si le mode recommandé est différent et que l'intervalle est respecté
        if recommended_mode != self.current_mode.value:
            return True, f"Diagnostic recommande {recommended_mode}"

        return False, "Aucune raison de changer"

    def get_mode_summary(self) -> dict:
        """Retourne un résumé de l'état des modes."""
        return {
            "current_mode": self.current_mode.value,
            "last_change": self.last_mode_change.isoformat() if self.last_mode_change else None,
            "mode_history_count": len(self.mode_history),
            "performances": dict(self.mode_performance),
            "adaptive_params": dict(self.adaptive_params) if self.adaptive_params else None,
        }


# Instance globale
mode_manager = ModeManager()