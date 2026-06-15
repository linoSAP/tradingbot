"""
Module de validation progressive.
Gère la phase de transition démo -> réel avec validation contrôlée.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, List, Optional
import json
import os

from config import runtime_file

class ValidationPhase(Enum):
    """Phases de validation progressive."""
    SHADOW = "shadow"  # Semaine 1: décisions calculées mais non exécutées
    MICRO = "micro"  # Semaine 2: trades réels avec taille minimale
    RAMP_UP = "ramp_up"  # Semaine 3+: augmentation progressive
    FULL = "full"  # Trading normal


@dataclass
class PhaseConfig:
    """Configuration d'une phase de validation."""
    phase: ValidationPhase
    description: str
    min_duration_days: int
    max_position_size_multiplier: float
    allow_real_trades: bool
    min_trades_required: int
    performance_threshold: float  # Performance min vs démo (0.0-1.0)


@dataclass
class PerformanceComparison:
    """Comparaison des performances entre différents modes."""
    demo_profit_factor: float = 0.0
    shadow_profit_factor: float = 0.0
    real_profit_factor: float = 0.0
    demo_win_rate: float = 0.0
    shadow_win_rate: float = 0.0
    real_win_rate: float = 0.0
    deviation_demo_shadow: float = 0.0  # Écart entre démo et shadow
    deviation_demo_real: float = 0.0  # Écart entre démo et réel
    is_acceptable: bool = True
    warnings: List[str] = field(default_factory=list)


class ValidationManager:
    """
    Gestionnaire de la validation progressive.
    Permet une transition contrôlée du trading démo au trading réel.
    """

    # Configurations des phases
    PHASE_CONFIGS: Dict[ValidationPhase, PhaseConfig] = {
        ValidationPhase.SHADOW: PhaseConfig(
            phase=ValidationPhase.SHADOW,
            description="Mode ombre: décisions calculées mais non exécutées",
            min_duration_days=7,
            max_position_size_multiplier=0.0,  # Pas de trades réels
            allow_real_trades=False,
            min_trades_required=20,
            performance_threshold=0.7,  # Shadow doit être à 70% de la démo
        ),
        ValidationPhase.MICRO: PhaseConfig(
            phase=ValidationPhase.MICRO,
            description="Micro trades: taille minimale (0.01 lots)",
            min_duration_days=7,
            max_position_size_multiplier=0.1,  # Maximum 0.01 lots
            allow_real_trades=True,
            min_trades_required=15,
            performance_threshold=0.6,  # Réel doit être à 60% de la démo
        ),
        ValidationPhase.RAMP_UP: PhaseConfig(
            phase=ValidationPhase.RAMP_UP,
            description="Augmentation progressive de la taille",
            min_duration_days=7,
            max_position_size_multiplier=0.5,  # Maximum 50% de la taille normale
            allow_real_trades=True,
            min_trades_required=10,
            performance_threshold=0.5,  # Réel doit être à 50% de la démo
        ),
        ValidationPhase.FULL: PhaseConfig(
            phase=ValidationPhase.FULL,
            description="Trading normal",
            min_duration_days=0,
            max_position_size_multiplier=1.0,
            allow_real_trades=True,
            min_trades_required=0,
            performance_threshold=0.0,
        ),
    }

    def __init__(self):
        self.current_phase = ValidationPhase.SHADOW
        self.phase_start_date: Optional[datetime] = None
        self.last_evaluation_date: Optional[datetime] = None

        # Performance tracking
        self.demo_trades: List[dict] = []
        self.shadow_trades: List[dict] = []
        self.real_trades: List[dict] = []
        self.shadow_decisions: List[dict] = []

        # Configuration
        self.alert_threshold = 0.3  # Alerter si écart > 30%
        self.auto_advance = False  # Avancement automatique des phases
        self.require_manual_approval = True  # Nécessite approbation manuelle

        # Fichier de persistance
        self.persistence_file = runtime_file("validation_state.json")
        self._load_state()

    def _load_state(self):
        """Charge l'état depuis le fichier de persistance."""
        if os.path.exists(self.persistence_file):
            try:
                with open(self.persistence_file, "r") as f:
                    state = json.load(f)
                    self.current_phase = ValidationPhase(state.get("current_phase", "shadow"))
                    if state.get("phase_start_date"):
                        self.phase_start_date = datetime.fromisoformat(state["phase_start_date"])
                    self.demo_trades = state.get("demo_trades", [])
                    self.shadow_trades = state.get("shadow_trades", [])
                    self.real_trades = state.get("real_trades", [])
                    self.shadow_decisions = state.get("shadow_decisions", [])
            except Exception:
                pass

    def _save_state(self):
        """Sauvegarde l'état dans le fichier de persistance."""
        os.makedirs(os.path.dirname(self.persistence_file), exist_ok=True)
        state = {
            "current_phase": self.current_phase.value,
            "phase_start_date": self.phase_start_date.isoformat() if self.phase_start_date else None,
            "demo_trades": self.demo_trades[-100:],  # Garder les 100 derniers
            "shadow_trades": self.shadow_trades[-100:],
            "real_trades": self.real_trades[-100:],
            "shadow_decisions": self.shadow_decisions[-200:],
        }
        try:
            with open(self.persistence_file, "w") as f:
                json.dump(state, f, indent=2)
        except Exception:
            pass

    def start_phase(self, phase: ValidationPhase) -> bool:
        """
        Démarre une nouvelle phase de validation.
        
        Returns:
            True si la phase a été démarrée, False sinon
        """
        # Vérifier si on peut passer à cette phase
        if not self.can_transition_to(phase):
            return False

        self.current_phase = phase
        self.phase_start_date = datetime.now(timezone.utc)
        self.last_evaluation_date = None

        self._save_state()
        return True

    def force_start_phase(self, phase: ValidationPhase, reason: str = "") -> bool:
        """Démarre une phase sans appliquer les verrous de transition."""
        if phase == self.current_phase:
            return False
        self.current_phase = phase
        self.phase_start_date = datetime.now(timezone.utc)
        self.last_evaluation_date = None
        self.shadow_decisions.append({
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "symbol": "",
            "direction": "phase_override",
            "score": 0.0,
            "reason": reason or "override manuel",
            "mode": phase.value,
        })
        self.shadow_decisions = self.shadow_decisions[-200:]
        self._save_state()
        return True

    def can_transition_to(self, target_phase: ValidationPhase) -> bool:
        """Vérifie si on peut passer à la phase cible."""
        phase_order = [
            ValidationPhase.SHADOW,
            ValidationPhase.MICRO,
            ValidationPhase.RAMP_UP,
            ValidationPhase.FULL,
        ]

        current_idx = phase_order.index(self.current_phase)
        target_idx = phase_order.index(target_phase)

        # On ne peut que monter dans l'ordre
        if target_idx <= current_idx:
            return False

        # Vérifier la durée minimum
        config = self.PHASE_CONFIGS[self.current_phase]
        if self.phase_start_date:
            elapsed = (datetime.now(timezone.utc) - self.phase_start_date).days
            if elapsed < config.min_duration_days:
                return False

        # Vérifier le nombre minimum de trades
        trades = self._get_trades_for_phase(self.current_phase)
        if len(trades) < config.min_trades_required:
            return False

        # Vérifier la performance
        comparison = self.compare_performances()
        if not comparison.is_acceptable:
            return False

        return True

    def _get_trades_for_phase(self, phase: ValidationPhase) -> List[dict]:
        """Retourne les trades pour une phase donnée."""
        if phase == ValidationPhase.SHADOW:
            return self.shadow_trades
        elif phase in (ValidationPhase.MICRO, ValidationPhase.RAMP_UP, ValidationPhase.FULL):
            return self.real_trades
        return []

    def record_trade(self, trade_data: dict, trade_type: str):
        """
        Enregistre un trade dans l'historique approprié.
        
        Args:
            trade_data: Données du trade
            trade_type: "demo", "shadow", ou "real"
        """
        trade_data["recorded_at"] = datetime.now(timezone.utc).isoformat()

        if trade_type == "demo":
            self.demo_trades.append(trade_data)
        elif trade_type == "shadow":
            self.shadow_trades.append(trade_data)
        elif trade_type == "real":
            self.real_trades.append(trade_data)

        # Garder seulement les 200 derniers trades par type
        if trade_type == "demo" and len(self.demo_trades) > 200:
            self.demo_trades = self.demo_trades[-200:]
        elif trade_type == "shadow" and len(self.shadow_trades) > 200:
            self.shadow_trades = self.shadow_trades[-200:]
        elif trade_type == "real" and len(self.real_trades) > 200:
            self.real_trades = self.real_trades[-200:]

        self._save_state()

    def record_shadow_decision(self, signal_data, mode: str, reason: str = "shadow_no_execution"):
        """Trace une décision calculée en SHADOW sans ordre réel."""
        decision = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "symbol": getattr(signal_data, "symbol", ""),
            "direction": getattr(signal_data, "direction", ""),
            "score": round(float(getattr(signal_data, "score", 0.0)), 2),
            "score_v1": round(float(getattr(signal_data, "score_v1", 0.0)), 2),
            "score_v2": round(float(getattr(signal_data, "score_v2", 0.0)), 2),
            "entry_price": round(float(getattr(signal_data, "entry_price", 0.0)), 5),
            "stop_loss": round(float(getattr(signal_data, "stop_loss", 0.0)), 5),
            "take_profit": round(float(getattr(signal_data, "take_profit", 0.0)), 5),
            "single_take_profit": self._single_tp_for_shadow(signal_data),
            "single_be_price": self._single_be_for_shadow(signal_data),
            "spread_pips": round(float(getattr(signal_data, "spread_pips", 0.0)), 2),
            "atr_pips": round(float(getattr(signal_data, "atr_pips", 0.0)), 2),
            "regime_label": getattr(signal_data, "regime_label", ""),
            "h1_bias": getattr(signal_data, "h1_bias", ""),
            "setup_reason": getattr(signal_data, "reason", ""),
            "reason": reason,
            "mode": mode,
            "trade_context": "shadow",
            "is_real_order": False,
            "session_label": getattr(signal_data, "session_label", ""),
        }
        self.shadow_decisions.append(decision)
        self.shadow_decisions = self.shadow_decisions[-200:]
        self._save_state()

    def _single_tp_for_shadow(self, signal_data) -> float:
        from config import STRATEGY

        entry = float(getattr(signal_data, "entry_price", 0.0) or 0.0)
        stop = float(getattr(signal_data, "stop_loss", 0.0) or 0.0)
        distance = abs(entry - stop)
        if getattr(signal_data, "direction", "") == "buy":
            return round(entry + distance * STRATEGY.single_tp_rr, 5)
        return round(entry - distance * STRATEGY.single_tp_rr, 5)

    def _single_be_for_shadow(self, signal_data) -> float:
        entry = float(getattr(signal_data, "entry_price", 0.0) or 0.0)
        return round(entry, 5)

    def _calculate_profit_factor(self, trades: List[dict]) -> float:
        """Calcule le profit factor (gains/pertes)."""
        if not trades:
            return 0.0

        gains = sum(t["profit"] for t in trades if t["profit"] > 0)
        losses = abs(sum(t["profit"] for t in trades if t["profit"] < 0))

        if losses == 0:
            return gains if gains > 0 else 0.0

        return gains / losses

    def _calculate_win_rate(self, trades: List[dict]) -> float:
        """Calcule le taux de réussite."""
        if not trades:
            return 0.0

        wins = sum(1 for t in trades if t["profit"] > 0)
        return wins / len(trades)

    def compare_performances(self) -> PerformanceComparison:
        """Compare les performances entre démo, shadow et réel."""
        demo_pf = self._calculate_profit_factor(self.demo_trades)
        shadow_pf = self._calculate_profit_factor(self.shadow_trades)
        real_pf = self._calculate_profit_factor(self.real_trades)

        demo_wr = self._calculate_win_rate(self.demo_trades)
        shadow_wr = self._calculate_win_rate(self.shadow_trades)
        real_wr = self._calculate_win_rate(self.real_trades)

        # Calcul des écarts
        deviation_demo_shadow = 0.0
        if demo_pf > 0:
            deviation_demo_shadow = abs(demo_pf - shadow_pf) / demo_pf

        deviation_demo_real = 0.0
        if demo_pf > 0:
            deviation_demo_real = abs(demo_pf - real_pf) / demo_pf

        # Déterminer si acceptable
        is_acceptable = True
        warnings = []

        config = self.PHASE_CONFIGS[self.current_phase]

        # Vérifier l'écart shadow vs démo
        if len(self.shadow_trades) >= 10 and deviation_demo_shadow > self.alert_threshold:
            is_acceptable = False
            warnings.append(f"Écart Demo/Shadow: {deviation_demo_shadow:.1%} > {self.alert_threshold:.1%}")

        # Vérifier l'écart réel vs démo
        if len(self.real_trades) >= 5 and deviation_demo_real > self.alert_threshold * 1.5:
            is_acceptable = False
            warnings.append(f"Écart Demo/Réel: {deviation_demo_real:.1%} > {self.alert_threshold * 1.5:.1%}")

        # Vérifier le profit factor minimum
        if self.current_phase != ValidationPhase.SHADOW and len(self.real_trades) >= 10:
            if real_pf < 0.8:
                warnings.append(f"Profit factor réel trop bas: {real_pf:.2f}")

        return PerformanceComparison(
            demo_profit_factor=demo_pf,
            shadow_profit_factor=shadow_pf,
            real_profit_factor=real_pf,
            demo_win_rate=demo_wr,
            shadow_win_rate=shadow_wr,
            real_win_rate=real_wr,
            deviation_demo_shadow=deviation_demo_shadow,
            deviation_demo_real=deviation_demo_real,
            is_acceptable=is_acceptable,
            warnings=warnings,
        )

    def should_allow_trade(self) -> tuple[bool, str]:
        """
        Détermine si un trade réel doit être autorisé.
        
        Returns:
            (allowed, reason)
        """
        config = self.PHASE_CONFIGS[self.current_phase]

        if not config.allow_real_trades:
            return False, f"Phase {self.current_phase.value}: pas de trades réels"

        # Vérifier les performances
        comparison = self.compare_performances()
        if not comparison.is_acceptable:
            return False, f"Performances inacceptables: {', '.join(comparison.warnings)}"

        return True, f"Phase {self.current_phase.value}: autorisé"

    def get_position_size_multiplier(self) -> float:
        """Retourne le multiplicateur de taille de position pour la phase courante."""
        return self.PHASE_CONFIGS[self.current_phase].max_position_size_multiplier

    def get_phase_info(self) -> dict:
        """Retourne les informations sur la phase courante."""
        config = self.PHASE_CONFIGS[self.current_phase]

        days_elapsed = 0
        if self.phase_start_date:
            days_elapsed = (datetime.now(timezone.utc) - self.phase_start_date).days

        days_remaining = max(0, config.min_duration_days - days_elapsed)

        trades = self._get_trades_for_phase(self.current_phase)
        trades_remaining = max(0, config.min_trades_required - len(trades))

        return {
            "phase": self.current_phase.value,
            "description": config.description,
            "days_elapsed": days_elapsed,
            "days_remaining": days_remaining,
            "min_duration_days": config.min_duration_days,
            "trades_count": len(trades),
            "trades_remaining": trades_remaining,
            "min_trades_required": config.min_trades_required,
            "max_position_size_multiplier": config.max_position_size_multiplier,
            "allow_real_trades": config.allow_real_trades,
            "can_advance": self.can_transition_to(self._get_next_phase()),
            "next_phase": self._get_next_phase().value,
        }

    def _get_next_phase(self) -> ValidationPhase:
        """Retourne la prochaine phase."""
        phase_order = list(ValidationPhase)
        current_idx = phase_order.index(self.current_phase)
        if current_idx < len(phase_order) - 1:
            return phase_order[current_idx + 1]
        return self.current_phase

    def get_validation_summary(self) -> dict:
        """Retourne un résumé complet de la validation."""
        phase_info = self.get_phase_info()
        comparison = self.compare_performances()

        return {
            "phase": phase_info,
            "performances": {
                "demo_profit_factor": comparison.demo_profit_factor,
                "shadow_profit_factor": comparison.shadow_profit_factor,
                "real_profit_factor": comparison.real_profit_factor,
                "demo_win_rate": comparison.demo_win_rate,
                "shadow_win_rate": comparison.shadow_win_rate,
                "real_win_rate": comparison.real_win_rate,
                "deviation_demo_shadow": comparison.deviation_demo_shadow,
                "deviation_demo_real": comparison.deviation_demo_real,
            },
            "is_acceptable": comparison.is_acceptable,
            "warnings": comparison.warnings,
            "trade_counts": {
                "demo": len(self.demo_trades),
                "shadow": len(self.shadow_trades),
                "real": len(self.real_trades),
            },
            "shadow_activity": {
                "decisions_count": len(self.shadow_decisions),
                "last_decision": self.shadow_decisions[-1] if self.shadow_decisions else None,
                "recent_decisions": self.shadow_decisions[-12:],
            },
        }

    def check_anomaly_alert(self) -> Optional[str]:
        """
        Vérifie s'il y a une anomalie significative à signaler.
        Retourne un message d'alerte ou None.
        """
        comparison = self.compare_performances()

        alerts = []

        # Alerter si écart anormal
        if comparison.deviation_demo_real > 0.3:
            alerts.append(
                f"ALERTE: Écart Demo/Réel de {comparison.deviation_demo_real:.1%} "
                f"(facteur profit démo={comparison.demo_profit_factor:.2f}, "
                f"réel={comparison.real_profit_factor:.2f})"
            )

        if comparison.deviation_demo_shadow > 0.3:
            alerts.append(
                f"ALERTE: Écart Demo/Shadow de {comparison.deviation_demo_shadow:.1%}"
            )

        # Alerter si performance réelle très mauvaise
        if len(self.real_trades) >= 10 and comparison.real_profit_factor < 0.5:
            alerts.append(
                f"ALERTE: Profit factor réel très bas ({comparison.real_profit_factor:.2f})"
            )

        return "\n".join(alerts) if alerts else None


# Instance globale
validation_manager = ValidationManager()
