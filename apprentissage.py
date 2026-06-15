"""
Module d'apprentissage automatique simple.
Ajuste certains paramètres en fonction des performances réelles sans ML complexe.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
import json
import os

from config import ACCOUNT_KIND, STRATEGY, runtime_file


@dataclass
class DailyStats:
    """Statistiques quotidiennes."""
    date: str
    trades_count: int = 0
    wins: int = 0
    losses: int = 0
    total_profit: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    max_drawdown: float = 0.0
    avg_trade_duration_minutes: float = 0.0


@dataclass
class AdjustedParams:
    """Paramètres ajustés par le système."""
    min_signal_score: float = 118.0  # Seuil de confiance minimal
    risk_reward_ratio: float = 1.4  # Ratio risque/récompense cible
    max_trade_duration_minutes: int = 30  # Durée de vie maximale
    max_trades_per_hour: int = 5  # Nombre maximal de trades par heure

    # Paramètres internes
    entry_confidence_threshold: float = 0.6
    position_size_multiplier: float = 1.0

    # Historique des ajustements
    last_adjustment_date: Optional[str] = None
    adjustment_reason: str = ""


class LearningManager:
    """
    Gestionnaire d'apprentissage automatique simple.
    Ajuste les paramètres chaque soir en fonction des trades de la journée.
    """

    def __init__(self):
        # Paramètres actuels
        self.params = AdjustedParams()

        # Historique des statistiques quotidiennes
        self.daily_stats: Dict[str, DailyStats] = {}

        # Trades de la journée en cours
        self.today_trades: List[dict] = []
        self.today_date = datetime.now(timezone.utc).date().isoformat()

        # Statistiques par type de setup (section 20-21)
        self.setup_stats: Dict[str, dict] = {}

        # Configuration des règles d'ajustement
        self.adjustment_rules = {
            # Si win_rate < 40%, augmenter le seuil de score
            "low_win_rate_score_boost": {"threshold": 0.40, "adjustment": 5.0},
            # Si win_rate > 60%, on peut réduire le seuil
            "high_win_rate_score_reduction": {"threshold": 0.60, "adjustment": -3.0},
            # Si profit_factor < 1.0, réduire la taille des positions
            "low_pf_size_reduction": {"threshold": 1.0, "adjustment": -0.1},
            # Si profit_factor > 2.0, augmenter la taille
            "high_pf_size_increase": {"threshold": 2.0, "adjustment": 0.05},
            # Si trop de trades, réduire la fréquence
            "too_many_trades": {"threshold": 20, "adjustment": -1},
            # Si pas assez de trades, augmenter la fréquence
            "too_few_trades": {"threshold": 5, "adjustment": 1},
        }

        # Limites des ajustements
        self.param_limits = {
            "min_signal_score": (90.0, 150.0),
            "risk_reward_ratio": (1.0, 3.0),
            "max_trade_duration_minutes": (10, 120),
            "max_trades_per_hour": (1, 20),
            "entry_confidence_threshold": (0.3, 0.9),
            "position_size_multiplier": (0.1, 2.0),
        }

        # Fichier de persistance
        self.persistence_file = runtime_file("learning_state.json")
        self._load_state()

    def _load_state(self):
        """Charge l'état depuis le fichier de persistance."""
        if os.path.exists(self.persistence_file):
            try:
                with open(self.persistence_file, "r") as f:
                    state = json.load(f)

                    # Charger les paramètres
                    params_data = state.get("params", {})
                    self.params.min_signal_score = params_data.get("min_signal_score", 118.0)
                    self.params.risk_reward_ratio = params_data.get("risk_reward_ratio", 1.4)
                    self.params.max_trade_duration_minutes = params_data.get("max_trade_duration_minutes", 30)
                    self.params.max_trades_per_hour = params_data.get("max_trades_per_hour", 5)
                    self.params.entry_confidence_threshold = params_data.get("entry_confidence_threshold", 0.6)
                    self.params.position_size_multiplier = params_data.get("position_size_multiplier", 1.0)
                    self.params.last_adjustment_date = params_data.get("last_adjustment_date")
                    self.params.adjustment_reason = params_data.get("adjustment_reason", "")

                    # Charger les stats quotidiennes
                    stats_data = state.get("daily_stats", {})
                    for date_str, stats in stats_data.items():
                        self.daily_stats[date_str] = DailyStats(**stats)

                    self.setup_stats = state.get("setup_stats", {})

            except Exception:
                pass

    def _save_state(self):
        """Sauvegarde l'état dans le fichier de persistance."""
        os.makedirs(os.path.dirname(self.persistence_file), exist_ok=True)

        state = {
            "params": {
                "min_signal_score": self.params.min_signal_score,
                "risk_reward_ratio": self.params.risk_reward_ratio,
                "max_trade_duration_minutes": self.params.max_trade_duration_minutes,
                "max_trades_per_hour": self.params.max_trades_per_hour,
                "entry_confidence_threshold": self.params.entry_confidence_threshold,
                "position_size_multiplier": self.params.position_size_multiplier,
                "last_adjustment_date": self.params.last_adjustment_date,
                "adjustment_reason": self.params.adjustment_reason,
            },
            "daily_stats": {
                date_str: {
                    "date": stats.date,
                    "trades_count": stats.trades_count,
                    "wins": stats.wins,
                    "losses": stats.losses,
                    "total_profit": stats.total_profit,
                    "avg_win": stats.avg_win,
                    "avg_loss": stats.avg_loss,
                    "win_rate": stats.win_rate,
                    "profit_factor": stats.profit_factor,
                    "max_drawdown": stats.max_drawdown,
                    "avg_trade_duration_minutes": stats.avg_trade_duration_minutes,
                }
                for date_str, stats in list(self.daily_stats.items())[-30:]  # Garder 30 jours
            },
            "setup_stats": self.setup_stats,
        }

        try:
            with open(self.persistence_file, "w") as f:
                json.dump(state, f, indent=2)
        except Exception:
            pass

    def record_trade(self, trade_data: dict):
        """Enregistre un trade pour analyse."""
        if not self._trade_allowed_for_learning(trade_data):
            return
        # Vérifier si on est toujours le même jour
        current_date = datetime.now(timezone.utc).date().isoformat()
        if current_date != self.today_date:
            # Nouveau jour, sauvegarder les stats du jour précédent
            self._finalize_day()
            self.today_date = current_date
            self.today_trades = []

        self.today_trades.append(trade_data)
        self._update_setup_stats(trade_data)

    def _setup_type_from_trade(self, trade_data: dict) -> str:
        return str(trade_data.get("setup_type") or trade_data.get("mode") or "ema_pullback")

    def _update_setup_stats(self, trade_data: dict) -> None:
        setup_type = self._setup_type_from_trade(trade_data)
        profit = float(trade_data.get("profit", 0.0) or 0.0)
        stats = self.setup_stats.setdefault(
            setup_type,
            {
                "setup_type": setup_type,
                "trades": 0,
                "wins": 0,
                "losses": 0,
                "total_profit": 0.0,
                "gross_profit": 0.0,
                "gross_loss": 0.0,
                "avg_rr": 0.0,
                "rr_samples": 0,
            },
        )
        stats["trades"] += 1
        stats["total_profit"] = round(stats["total_profit"] + profit, 2)
        if profit > 0:
            stats["wins"] += 1
            stats["gross_profit"] = round(stats["gross_profit"] + profit, 2)
        elif profit < 0:
            stats["losses"] += 1
            stats["gross_loss"] = round(stats["gross_loss"] + abs(profit), 2)

        entry = float(trade_data.get("entry_price", 0.0) or 0.0)
        exit_price = float(trade_data.get("exit_price", 0.0) or 0.0)
        stop = float(trade_data.get("stop_loss", 0.0) or 0.0)
        if entry and exit_price and stop:
            risk = abs(entry - stop)
            reward = abs(exit_price - entry)
            if risk > 0:
                rr = reward / risk
                samples = int(stats.get("rr_samples", 0) or 0) + 1
                stats["rr_samples"] = samples
                stats["avg_rr"] = round(
                    ((stats.get("avg_rr", 0.0) or 0.0) * (samples - 1) + rr) / samples,
                    3,
                )

        trades = max(1, int(stats["trades"]))
        stats["win_rate"] = round(stats["wins"] / trades, 4)
        gross_loss = stats.get("gross_loss", 0.0) or 0.0
        gross_profit = stats.get("gross_profit", 0.0) or 0.0
        stats["profit_factor"] = round(gross_profit / gross_loss, 3) if gross_loss > 0 else round(gross_profit, 3)
        stats["expectancy"] = round(stats["total_profit"] / trades, 3)
        self._save_state()

    def get_setup_stats(self, setup_type: str) -> Optional[dict]:
        stats = self.setup_stats.get(setup_type)
        if not stats or int(stats.get("trades", 0) or 0) < 3:
            return None
        return stats

    def _trade_allowed_for_learning(self, trade_data: dict) -> bool:
        context = str(trade_data.get("trade_context", "")).lower()
        is_real_order = bool(trade_data.get("is_real_order", True))
        if ACCOUNT_KIND == "demo" and not STRATEGY.learning_use_demo_account:
            return False
        if context == "shadow" and not STRATEGY.learning_use_shadow:
            return False
        if context == "micro" and not STRATEGY.learning_use_micro:
            return False
        if not is_real_order and context != "shadow":
            return False
        return True

    def _finalize_day(self):
        """Finalise les statistiques du jour."""
        if not self.today_trades:
            return

        # Calculer les statistiques
        trades = self.today_trades
        wins = [t for t in trades if t.get("profit", 0) > 0]
        losses = [t for t in trades if t.get("profit", 0) < 0]

        total_profit = sum(t.get("profit", 0) for t in trades)
        avg_win = sum(t.get("profit", 0) for t in wins) / len(wins) if wins else 0
        avg_loss = abs(sum(t.get("profit", 0) for t in losses) / len(losses)) if losses else 0

        win_rate = len(wins) / len(trades) if trades else 0
        profit_factor = (avg_win * len(wins)) / (avg_loss * len(losses)) if losses and avg_loss > 0 else (
            len(wins) if wins else 0
        )

        # Calculer la durée moyenne
        durations = [t.get("duration_minutes", 0) for t in trades if t.get("duration_minutes")]
        avg_duration = sum(durations) / len(durations) if durations else 0

        # Calculer le drawdown maximum (simplifié)
        running_total = 0
        peak = 0
        max_dd = 0
        for t in trades:
            running_total += t.get("profit", 0)
            if running_total > peak:
                peak = running_total
            dd = peak - running_total
            if dd > max_dd:
                max_dd = dd

        stats = DailyStats(
            date=self.today_date,
            trades_count=len(trades),
            wins=len(wins),
            losses=len(losses),
            total_profit=total_profit,
            avg_win=round(avg_win, 2),
            avg_loss=round(avg_loss, 2),
            win_rate=round(win_rate, 4),
            profit_factor=round(profit_factor, 2),
            max_drawdown=round(max_dd, 2),
            avg_trade_duration_minutes=round(avg_duration, 1),
        )

        self.daily_stats[self.today_date] = stats
        self._save_state()

    def adjust_parameters(self) -> List[str]:
        """
        Ajuste les paramètres en fonction des performances.
        À appeler chaque soir.
        
        Returns:
            Liste des ajustements effectués
        """
        # Finaliser le jour en cours
        self._finalize_day()

        if ACCOUNT_KIND == "demo" and not STRATEGY.learning_use_demo_account:
            return []

        # Obtenir les stats récentes (7 derniers jours)
        recent_stats = self._get_recent_stats(days=7)
        if not recent_stats:
            return []

        # Calculer les métriques agrégées
        total_trades = sum(s.trades_count for s in recent_stats)
        total_wins = sum(s.wins for s in recent_stats)
        total_losses = sum(s.losses for s in recent_stats)
        total_profit = sum(s.total_profit for s in recent_stats)

        overall_win_rate = total_wins / total_trades if total_trades > 0 else 0
        total_gains = sum(s.avg_win * s.wins for s in recent_stats)
        total_loss_amount = sum(s.avg_loss * s.losses for s in recent_stats)
        overall_pf = total_gains / total_loss_amount if total_loss_amount > 0 else (
            total_gains if total_gains > 0 else 0
        )

        adjustments = []

        # Règle 1: Ajuster le seuil de score selon le win rate
        if total_trades >= 10:
            if overall_win_rate < self.adjustment_rules["low_win_rate_score_boost"]["threshold"]:
                old_value = self.params.min_signal_score
                adjustment = self.adjustment_rules["low_win_rate_score_boost"]["adjustment"]
                new_value = self._clamp("min_signal_score", old_value + adjustment)
                if new_value != old_value:
                    adjustments.append(
                        f"min_signal_score: {old_value:.0f} -> {new_value:.0f} "
                        f"(win_rate={overall_win_rate:.1%} < 40%)"
                    )
                    self.params.min_signal_score = new_value

            elif overall_win_rate > self.adjustment_rules["high_win_rate_score_reduction"]["threshold"]:
                old_value = self.params.min_signal_score
                adjustment = self.adjustment_rules["high_win_rate_score_reduction"]["adjustment"]
                new_value = self._clamp("min_signal_score", old_value + adjustment)
                if new_value != old_value:
                    adjustments.append(
                        f"min_signal_score: {old_value:.0f} -> {new_value:.0f} "
                        f"(win_rate={overall_win_rate:.1%} > 60%)"
                    )
                    self.params.min_signal_score = new_value

        # Règle 2: Ajuster la taille des positions selon le profit factor
        if total_trades >= max(15, STRATEGY.learning_min_trades) and STRATEGY.learning_affect_sizing:
            if overall_pf < self.adjustment_rules["low_pf_size_reduction"]["threshold"]:
                old_value = self.params.position_size_multiplier
                adjustment = self.adjustment_rules["low_pf_size_reduction"]["adjustment"]
                new_value = self._clamp("position_size_multiplier", old_value + adjustment)
                if new_value != old_value:
                    adjustments.append(
                        f"position_size_multiplier: {old_value:.2f} -> {new_value:.2f} "
                        f"(PF={overall_pf:.2f} < 1.0)"
                    )
                    self.params.position_size_multiplier = new_value

            elif overall_pf > self.adjustment_rules["high_pf_size_increase"]["threshold"]:
                old_value = self.params.position_size_multiplier
                adjustment = self.adjustment_rules["high_pf_size_increase"]["adjustment"]
                new_value = self._clamp("position_size_multiplier", old_value + adjustment)
                if new_value != old_value:
                    adjustments.append(
                        f"position_size_multiplier: {old_value:.2f} -> {new_value:.2f} "
                        f"(PF={overall_pf:.2f} > 2.0)"
                    )
                    self.params.position_size_multiplier = new_value

        # Règle 3: Ajuster la fréquence selon le nombre de trades
        avg_trades_per_day = total_trades / 7
        if avg_trades_per_day > self.adjustment_rules["too_many_trades"]["threshold"]:
            old_value = self.params.max_trades_per_hour
            adjustment = self.adjustment_rules["too_many_trades"]["adjustment"]
            new_value = self._clamp("max_trades_per_hour", old_value + adjustment)
            if new_value != old_value:
                adjustments.append(
                    f"max_trades_per_hour: {old_value} -> {new_value} "
                    f"(avg_trades/jour={avg_trades_per_day:.1f} > 20)"
                )
                self.params.max_trades_per_hour = new_value

        elif avg_trades_per_day < self.adjustment_rules["too_few_trades"]["threshold"]:
            old_value = self.params.max_trades_per_hour
            adjustment = self.adjustment_rules["too_few_trades"]["adjustment"]
            new_value = self._clamp("max_trades_per_hour", old_value + adjustment)
            if new_value != old_value:
                adjustments.append(
                    f"max_trades_per_hour: {old_value} -> {new_value} "
                    f"(avg_trades/jour={avg_trades_per_day:.1f} < 5)"
                )
                self.params.max_trades_per_hour = new_value

        # Règle 4: Ajuster la durée maximale selon la durée moyenne
        if total_trades >= 10:
            avg_duration = sum(s.avg_trade_duration_minutes for s in recent_stats) / len(recent_stats)
            profitable_duration = sum(
                s.avg_trade_duration_minutes * s.total_profit
                for s in recent_stats
                if s.total_profit > 0
            )
            unprofitable_duration = sum(
                s.avg_trade_duration_minutes * abs(s.total_profit)
                for s in recent_stats
                if s.total_profit < 0
            )

            # Si les trades longs sont plus souvent perdants, réduire la durée
            if unprofitable_duration > profitable_duration * 1.2:
                old_value = self.params.max_trade_duration_minutes
                new_value = max(10, old_value - 5)
                if new_value != old_value:
                    adjustments.append(
                        f"max_trade_duration_minutes: {old_value} -> {new_value} "
                        f"(trades longs peu profitables)"
                    )
                    self.params.max_trade_duration_minutes = new_value

        # Enregistrer l'ajustement
        if adjustments:
            self.params.last_adjustment_date = datetime.now(timezone.utc).date().isoformat()
            self.params.adjustment_reason = "; ".join(adjustments)

        self._apply_safety_clamps()
        self._save_state()
        return adjustments

    def _apply_safety_clamps(self):
        self.params.position_size_multiplier = max(
            STRATEGY.learning_min_size_mult,
            min(STRATEGY.learning_max_size_mult, self.params.position_size_multiplier),
        )
        self.params.risk_reward_ratio = max(
            STRATEGY.learning_min_rr,
            min(STRATEGY.learning_max_rr, self.params.risk_reward_ratio),
        )

    def _eligible_trades_count(self) -> int:
        if ACCOUNT_KIND == "demo" and not STRATEGY.learning_use_demo_account:
            return 0
        return sum(stats.trades_count for stats in self.daily_stats.values()) + len(self.today_trades)

    def get_effective_position_size_multiplier(self) -> float:
        if not STRATEGY.learning_affect_sizing:
            return 1.0
        if self._eligible_trades_count() < STRATEGY.learning_min_trades:
            return 1.0
        return max(
            STRATEGY.learning_min_size_mult,
            min(STRATEGY.learning_max_size_mult, self.params.position_size_multiplier),
        )

    def _clamp(self, param_name: str, value: float) -> float:
        """Limite une valeur aux bornes définies."""
        min_val, max_val = self.param_limits.get(param_name, (0, float("inf")))
        return max(min_val, min(max_val, value))

    def _get_recent_stats(self, days: int = 7) -> List[DailyStats]:
        """Retourne les statistiques des N derniers jours."""
        from datetime import date

        cutoff = date.today() - timedelta(days=days)
        return [
            stats for stats in self.daily_stats.values()
            if datetime.fromisoformat(stats.date).date() >= cutoff
        ]

    def get_learning_summary(self) -> dict:
        """Retourne un résumé de l'apprentissage."""
        recent_stats = self._get_recent_stats(days=7)
        controls = {
            "learning_affect_sizing": STRATEGY.learning_affect_sizing,
            "learning_affect_rr": STRATEGY.learning_affect_rr,
            "learning_affect_score": STRATEGY.learning_affect_score,
            "learning_min_trades": STRATEGY.learning_min_trades,
            "eligible_trades": self._eligible_trades_count(),
            "effective_position_size_multiplier": self.get_effective_position_size_multiplier(),
            "effective_risk_reward_ratio": self.get_effective_rr_ratio(STRATEGY.take_profit_rr),
            "use_shadow": STRATEGY.learning_use_shadow,
            "use_micro": STRATEGY.learning_use_micro,
            "use_demo_account": STRATEGY.learning_use_demo_account,
        }

        if not recent_stats:
            return {
                "params": self._params_to_dict(),
                "controls": controls,
                "recent_performance": None,
                "adjustments": "Pas assez de données",
            }

        # Calculer les métriques récentes
        total_trades = sum(s.trades_count for s in recent_stats)
        total_wins = sum(s.wins for s in recent_stats)
        total_profit = sum(s.total_profit for s in recent_stats)

        return {
            "params": self._params_to_dict(),
            "controls": controls,
            "recent_performance": {
                "days_analyzed": len(recent_stats),
                "total_trades": total_trades,
                "win_rate": round(total_wins / total_trades, 4) if total_trades > 0 else 0,
                "total_profit": round(total_profit, 2),
                "avg_trades_per_day": round(total_trades / len(recent_stats), 1),
            },
            "last_adjustment": {
                "date": self.params.last_adjustment_date,
                "reason": self.params.adjustment_reason,
            },
        }

    def _params_to_dict(self) -> dict:
        """Convertit les paramètres en dictionnaire."""
        return {
            "min_signal_score": self.params.min_signal_score,
            "risk_reward_ratio": self.params.risk_reward_ratio,
            "max_trade_duration_minutes": self.params.max_trade_duration_minutes,
            "max_trades_per_hour": self.params.max_trades_per_hour,
            "entry_confidence_threshold": self.params.entry_confidence_threshold,
            "position_size_multiplier": self.params.position_size_multiplier,
        }

    def get_effective_min_signal_score(self, base_score: float) -> float:
        """Retourne le seuil de score effectif à appliquer."""
        if not STRATEGY.learning_affect_score:
            return base_score
        return max(base_score, self.params.min_signal_score)

    def get_effective_rr_ratio(self, base_rr: float) -> float:
        """Retourne le ratio risque/récompense effectif."""
        if not STRATEGY.learning_affect_rr:
            return base_rr
        if self._eligible_trades_count() < STRATEGY.learning_min_trades:
            return base_rr
        return max(STRATEGY.learning_min_rr, min(STRATEGY.learning_max_rr, self.params.risk_reward_ratio))

    def get_effective_max_duration(self, base_duration: int) -> int:
        """Retourne la durée maximale effective."""
        return min(self.params.max_trade_duration_minutes, base_duration) if base_duration > 0 else self.params.max_trade_duration_minutes

    def get_effective_max_trades_per_hour(self, base_max: int) -> int:
        """Retourne le nombre maximal de trades par heure effectif."""
        return min(self.params.max_trades_per_hour, base_max) if base_max > 0 else self.params.max_trades_per_hour


# Instance globale
learning_manager = LearningManager()
