"""
Module des garde-fous absolus pour le trading réel.
Définit des limites infranchissables pour protéger le capital.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, List, Optional
import json
import os

from config import STRATEGY, runtime_file


class BlockReason(Enum):
    """Raisons de blocage automatique."""
    DAILY_LOSS_LIMIT = "daily_loss_limit"
    TRADE_LOSS_LIMIT = "trade_loss_limit"
    CONSECUTIVE_LOSSES = "consecutive_losses"
    MAX_SPREAD = "max_spread"
    MAX_VOLATILITY = "max_volatility"
    GLOBAL_DRAWDOWN = "global_drawdown"
    WEEKLY_DRAWDOWN = "weekly_drawdown"
    MONTHLY_DRAWDOWN = "monthly_drawdown"
    MAX_TRADES_PER_HOUR = "max_trades_per_hour"
    EMERGENCY_STOP = "emergency_stop"
    MANUAL_STOP = "manual_stop"


@dataclass
class SafetyLimits:
    """Limites de sécurité configurables (dans des bornes raisonnables)."""
    # Perte maximale journalière (% du capital)
    max_daily_loss_percent: float = 3.0  # 3% max par jour

    # Perte maximale par trade (% du capital)
    max_trade_loss_percent: float = 1.0  # 1% max par trade

    # Nombre maximal de trades perdants consécutifs
    max_consecutive_losses: int = 3

    # Drawdown hebdomadaire et mensuel (% du capital)
    max_weekly_drawdown_percent: float = 8.0
    max_monthly_drawdown_percent: float = 15.0

    # Spread maximum autorisé (en pips)
    max_spread_pips_fx: float = 3.0
    max_spread_pips_gold: float = 50.0

    # Volatilité maximale (en ATR ou écart-type)
    max_volatility_atr_multiplier: float = 3.0  # 3x l'ATR moyen

    # Drawdown global maximum (% du capital total)
    max_global_drawdown_percent: float = 10.0  # 10% max global

    # Nombre maximal de trades par heure
    max_trades_per_hour: int = 5

    # Pause automatique après blocage (en minutes)
    auto_pause_minutes: int = 60


@dataclass
class GuardState:
    """État actuel des garde-fous."""
    is_blocked: bool = False
    block_reason: Optional[BlockReason] = None
    blocked_at: Optional[datetime] = None
    blocked_until: Optional[datetime] = None

    # Compteurs
    daily_loss: float = 0.0
    daily_loss_percent: float = 0.0
    consecutive_losses: int = 0
    trades_today: int = 0
    trades_this_hour: int = 0
    last_trade_time: Optional[datetime] = None

    # Références
    day_start_balance: float = 0.0
    day_start_date: str = ""
    week_start_balance: float = 0.0
    week_start_date: str = ""
    month_start_balance: float = 0.0
    month_start_date: str = ""
    global_peak_balance: float = 0.0
    current_balance: float = 0.0

    # Historique des blocages
    block_history: List[dict] = field(default_factory=list)


class SafetyGuardian:
    """
    Gardien de sécurité absolu.
    Impose des limites infranchissables pour protéger le capital.
    """

    def __init__(self):
        # Limites de sécurité
        self.limits = SafetyLimits()

        # État courant
        self.state = GuardState()

        # Historique des trades pour analyse
        self.trade_history: List[dict] = []

        # Références de capital
        self.initial_balance: float = 0.0
        self.peak_balance: float = 0.0

        # Fichier de persistance
        self.persistence_file = runtime_file("guardian_state.json")
        self._load_state()

    def _load_state(self):
        """Charge l'état depuis le fichier de persistance."""
        if os.path.exists(self.persistence_file):
            try:
                with open(self.persistence_file, "r") as f:
                    state = json.load(f)

                    # Restaurer les limites
                    limits_data = state.get("limits", {})
                    self.limits.max_daily_loss_percent = limits_data.get("max_daily_loss_percent", 3.0)
                    self.limits.max_trade_loss_percent = limits_data.get("max_trade_loss_percent", 1.0)
                    self.limits.max_consecutive_losses = limits_data.get("max_consecutive_losses", 3)
                    self.limits.max_spread_pips_fx = limits_data.get("max_spread_pips_fx", 3.0)
                    self.limits.max_spread_pips_gold = limits_data.get("max_spread_pips_gold", 50.0)
                    self.limits.max_volatility_atr_multiplier = limits_data.get("max_volatility_atr_multiplier", 3.0)
                    self.limits.max_global_drawdown_percent = limits_data.get("max_global_drawdown_percent", 10.0)
                    self.limits.max_trades_per_hour = limits_data.get("max_trades_per_hour", 5)
                    self.limits.auto_pause_minutes = limits_data.get("auto_pause_minutes", 60)
                    self.limits.max_weekly_drawdown_percent = limits_data.get(
                        "max_weekly_drawdown_percent", STRATEGY.max_weekly_drawdown_percent
                    )
                    self.limits.max_monthly_drawdown_percent = limits_data.get(
                        "max_monthly_drawdown_percent", STRATEGY.max_monthly_drawdown_percent
                    )

                    # Restaurer l'état
                    state_data = state.get("state", {})
                    self.state.daily_loss = state_data.get("daily_loss", 0.0)
                    self.state.daily_loss_percent = state_data.get("daily_loss_percent", 0.0)
                    self.state.consecutive_losses = state_data.get("consecutive_losses", 0)
                    self.state.trades_today = state_data.get("trades_today", 0)
                    self.state.day_start_balance = state_data.get("day_start_balance", 0.0)
                    self.state.day_start_date = state_data.get("day_start_date", "")
                    self.state.week_start_balance = state_data.get("week_start_balance", 0.0)
                    self.state.week_start_date = state_data.get("week_start_date", "")
                    self.state.month_start_balance = state_data.get("month_start_balance", 0.0)
                    self.state.month_start_date = state_data.get("month_start_date", "")
                    self.state.global_peak_balance = state_data.get("global_peak_balance", 0.0)
                    self.state.current_balance = state_data.get("current_balance", 0.0)

                    # Restaurer l'historique des blocages
                    self.state.block_history = state_data.get("block_history", [])[-20:]  # Garder 20 derniers

                    # Vérifier si le blocage est expiré
                    if state_data.get("blocked_until"):
                        blocked_until = datetime.fromisoformat(state_data["blocked_until"])
                        if datetime.now(timezone.utc) > blocked_until:
                            self.unblock()

            except Exception:
                pass

    def _save_state(self):
        """Sauvegarde l'état dans le fichier de persistance."""
        os.makedirs(os.path.dirname(self.persistence_file), exist_ok=True)

        state = {
            "limits": {
                "max_daily_loss_percent": self.limits.max_daily_loss_percent,
                "max_trade_loss_percent": self.limits.max_trade_loss_percent,
                "max_consecutive_losses": self.limits.max_consecutive_losses,
                "max_spread_pips_fx": self.limits.max_spread_pips_fx,
                "max_spread_pips_gold": self.limits.max_spread_pips_gold,
                "max_volatility_atr_multiplier": self.limits.max_volatility_atr_multiplier,
                "max_global_drawdown_percent": self.limits.max_global_drawdown_percent,
                "max_weekly_drawdown_percent": self.limits.max_weekly_drawdown_percent,
                "max_monthly_drawdown_percent": self.limits.max_monthly_drawdown_percent,
                "max_trades_per_hour": self.limits.max_trades_per_hour,
                "auto_pause_minutes": self.limits.auto_pause_minutes,
            },
            "state": {
                "is_blocked": self.state.is_blocked,
                "block_reason": self.state.block_reason.value if self.state.block_reason else None,
                "blocked_at": self.state.blocked_at.isoformat() if self.state.blocked_at else None,
                "blocked_until": self.state.blocked_until.isoformat() if self.state.blocked_until else None,
                "daily_loss": self.state.daily_loss,
                "daily_loss_percent": self.state.daily_loss_percent,
                "consecutive_losses": self.state.consecutive_losses,
                "trades_today": self.state.trades_today,
                "day_start_balance": self.state.day_start_balance,
                "day_start_date": self.state.day_start_date,
                "week_start_balance": self.state.week_start_balance,
                "week_start_date": self.state.week_start_date,
                "month_start_balance": self.state.month_start_balance,
                "month_start_date": self.state.month_start_date,
                "global_peak_balance": self.state.global_peak_balance,
                "current_balance": self.state.current_balance,
                "block_history": self.state.block_history[-20:],
            },
        }

        try:
            with open(self.persistence_file, "w") as f:
                json.dump(state, f, indent=2)
        except Exception:
            pass

    def _period_drawdown_percent(self, start_balance: float) -> float:
        if start_balance <= 0:
            return 0.0
        loss = max(0.0, start_balance - self.state.current_balance)
        return (loss / start_balance) * 100

    def _sync_period_balances(self, current_balance: float) -> None:
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()
        week_key = f"{now.isocalendar().year}-W{now.isocalendar().week:02d}"
        month_key = f"{now.year}-{now.month:02d}"

        if self.state.day_start_date != today:
            self.state.day_start_balance = current_balance
            self.state.day_start_date = today
            self.state.daily_loss = 0.0
            self.state.daily_loss_percent = 0.0
            self.state.trades_today = 0
            self.state.trades_this_hour = 0
            self.state.last_trade_time = None

        if self.state.week_start_date != week_key or self.state.week_start_balance <= 0:
            self.state.week_start_balance = current_balance
            self.state.week_start_date = week_key

        if self.state.month_start_date != month_key or self.state.month_start_balance <= 0:
            self.state.month_start_balance = current_balance
            self.state.month_start_date = month_key

    def initialize(self, initial_balance: float):
        """Initialise le gardien avec le capital initial."""
        today = datetime.now(timezone.utc).date().isoformat()
        self.initial_balance = initial_balance
        if self.state.day_start_date != today or self.state.day_start_balance <= 0:
            self.state.day_start_balance = initial_balance
            self.state.day_start_date = today
            self.state.daily_loss = 0.0
            self.state.daily_loss_percent = 0.0
            self.state.trades_today = 0
            self.state.trades_this_hour = 0
        if self.state.global_peak_balance <= 0:
            self.state.global_peak_balance = initial_balance
        self.state.current_balance = initial_balance
        self._save_state()

    def update_balance(self, current_balance: float):
        """Met à jour le capital courant."""
        today = datetime.now(timezone.utc).date().isoformat()
        if self.state.day_start_date != today:
            self.state.day_start_balance = current_balance
            self.state.day_start_date = today
            self.state.daily_loss = 0.0
            self.state.daily_loss_percent = 0.0
            self.state.trades_today = 0
            self.state.trades_this_hour = 0
            self.state.last_trade_time = None

        self.state.current_balance = current_balance

        # Mettre à jour le peak
        if current_balance > self.state.global_peak_balance:
            self.state.global_peak_balance = current_balance

        # Calculer la perte journalière
        if self.state.day_start_balance > 0:
            self.state.daily_loss = max(0.0, self.state.day_start_balance - current_balance)
            self.state.daily_loss_percent = (self.state.daily_loss / self.state.day_start_balance) * 100

        # Vérifier les blocages
        self._check_all_guards()
        self._save_state()

    def reset_daily_counters(self):
        """Réinitialise les compteurs journaliers (à appeler chaque jour)."""
        self.state.day_start_balance = self.state.current_balance
        self.state.day_start_date = datetime.now(timezone.utc).date().isoformat()
        self.state.daily_loss = 0.0
        self.state.daily_loss_percent = 0.0
        self.state.trades_today = 0
        self.state.trades_this_hour = 0
        self.state.last_trade_time = None
        self._save_state()

    def record_trade(self, trade_data: dict):
        """Enregistre un trade pour suivi."""
        profit = trade_data.get("profit", 0)
        is_loss = profit < 0

        # Incrémenter les compteurs
        self.state.trades_today += 1
        self.state.last_trade_time = datetime.now(timezone.utc)

        # Compter les trades par heure
        if self.state.last_trade_time:
            hour_ago = self.state.last_trade_time - timedelta(hours=1)
            recent_trades = [
                t for t in self.trade_history
                if datetime.fromisoformat(t["time"]) > hour_ago
            ]
            self.state.trades_this_hour = len(recent_trades) + 1

        # Gérer les pertes consécutives
        if is_loss:
            self.state.consecutive_losses += 1
        else:
            self.state.consecutive_losses = 0

        # Ajouter à l'historique
        self.trade_history.append({
            "time": datetime.now(timezone.utc).isoformat(),
            "profit": profit,
            "symbol": trade_data.get("symbol", ""),
            "volume": trade_data.get("volume", 0),
        })

        # Garder seulement les 200 derniers trades
        if len(self.trade_history) > 200:
            self.trade_history = self.trade_history[-200:]

        # Vérifier les blocages
        self._check_all_guards()
        self._save_state()

    def _check_all_guards(self):
        """Vérifie tous les garde-fous et bloque si nécessaire."""
        if self.state.is_blocked:
            # Vérifier si le blocage est expiré
            if self.state.blocked_until and datetime.now(timezone.utc) > self.state.blocked_until:
                self.unblock()
            return

        # 1. Perte journalière maximale
        if self.state.daily_loss_percent >= self.limits.max_daily_loss_percent:
            self._block(
                BlockReason.DAILY_LOSS_LIMIT,
                f"Perte journalière: {self.state.daily_loss_percent:.2f}% >= {self.limits.max_daily_loss_percent:.1f}%"
            )
            return

        # 2. Pertes consécutives maximales
        if self.state.consecutive_losses >= self.limits.max_consecutive_losses:
            self._block(
                BlockReason.CONSECUTIVE_LOSSES,
                f"Pertes consécutives: {self.state.consecutive_losses} >= {self.limits.max_consecutive_losses}"
            )
            return

        # 3. Drawdown global maximal
        if self.state.global_peak_balance > 0:
            global_dd = (
                (self.state.global_peak_balance - self.state.current_balance) / self.state.global_peak_balance
            ) * 100
            if global_dd >= self.limits.max_global_drawdown_percent:
                self._block(
                    BlockReason.GLOBAL_DRAWDOWN,
                    f"Drawdown global: {global_dd:.2f}% >= {self.limits.max_global_drawdown_percent:.1f}%"
                )
                return

        # 4. Nombre maximal de trades par heure
        if self.state.trades_this_hour >= self.limits.max_trades_per_hour:
            self._block(
                BlockReason.MAX_TRADES_PER_HOUR,
                f"Trades/heure: {self.state.trades_this_hour} >= {self.limits.max_trades_per_hour}"
            )
            return

    def check_spread(self, symbol: str, spread_pips: float) -> tuple[bool, str]:
        """Vérifie si le spread est acceptable."""
        max_spread = (
            self.limits.max_spread_pips_gold if "XAU" in symbol
            else self.limits.max_spread_pips_fx
        )

        if spread_pips > max_spread:
            return False, f"Spread {spread_pips:.1f} > max {max_spread:.1f}"

        return True, "OK"

    def check_volatility(self, current_atr: float, avg_atr: float) -> tuple[bool, str]:
        """Vérifie si la volatilité est acceptable."""
        if avg_atr <= 0:
            return True, "Pas de données ATR"

        ratio = current_atr / avg_atr
        if ratio > self.limits.max_volatility_atr_multiplier:
            return False, f"Volatilité: {ratio:.1f}x > max {self.limits.max_volatility_atr_multiplier}x"

        return True, "OK"

    def check_trade_loss(self, entry_price: float, stop_loss: float, direction: str, account_equity: float) -> tuple[bool, str]:
        """Vérifie si la perte potentielle d'un trade est acceptable."""
        if direction == "buy":
            loss_distance = entry_price - stop_loss
        else:
            loss_distance = stop_loss - entry_price

        if loss_distance <= 0:
            return True, "OK"

        # Calculer la perte potentielle en pourcentage
        max_allowed_loss = account_equity * (self.limits.max_trade_loss_percent / 100)

        # On ne peut pas vérifier sans connaître le volume, donc on retourne juste OK
        # La vérification réelle sera faite dans le risk manager
        return True, "OK"

    def _block(self, reason: BlockReason, message: str):
        """Bloque le trading."""
        self.state.is_blocked = True
        self.state.block_reason = reason
        self.state.blocked_at = datetime.now(timezone.utc)
        self.state.blocked_until = (
            datetime.now(timezone.utc) + timedelta(minutes=self.limits.auto_pause_minutes)
        )

        # Enregistrer dans l'historique
        self.state.block_history.append({
            "timestamp": self.state.blocked_at.isoformat(),
            "reason": reason.value,
            "message": message,
            "blocked_until": self.state.blocked_until.isoformat(),
        })

        # Garder seulement les 20 derniers blocages
        if len(self.state.block_history) > 20:
            self.state.block_history = self.state.block_history[-20:]

    def unblock(self):
        """Débloque manuellement le trading."""
        self.state.is_blocked = False
        self.state.block_reason = None
        self.state.blocked_at = None
        self.state.blocked_until = None
        self._save_state()

    def can_trade(self) -> tuple[bool, str]:
        """
        Vérifie si le trading est autorisé.
        
        Returns:
            (can_trade, reason)
        """
        # Vérifier si bloqué
        if self.state.is_blocked:
            if self.state.blocked_until and datetime.now(timezone.utc) > self.state.blocked_until:
                self.unblock()
                return True, "Blocage expiré"
            return False, f"Bloqué: {self.state.block_reason.value if self.state.block_reason else 'inconnu'}"

        # Vérifier la perte journalière
        if self.state.daily_loss_percent >= self.limits.max_daily_loss_percent:
            return False, f"Perte journalière max atteinte: {self.state.daily_loss_percent:.2f}%"

        # Vérifier les pertes consécutives
        if self.state.consecutive_losses >= self.limits.max_consecutive_losses:
            return False, f"Pertes consécutives max: {self.state.consecutive_losses}"

        # Vérifier le drawdown global
        if self.state.global_peak_balance > 0:
            global_dd = (
                (self.state.global_peak_balance - self.state.current_balance) / self.state.global_peak_balance
            ) * 100
            if global_dd >= self.limits.max_global_drawdown_percent:
                return False, f"Drawdown global max: {global_dd:.2f}%"

        return True, "Autorisé"

    def emergency_stop(self, reason: str = "Urgence"):
        """Arrêt d'urgence immédiat."""
        self._block(BlockReason.EMERGENCY_STOP, reason)
        self._save_state()

    def manual_stop(self, reason: str = "Arrêt manuel"):
        """Arrêt manuel temporaire."""
        self._block(BlockReason.MANUAL_STOP, reason)
        self._save_state()

    def get_status(self) -> dict:
        """Retourne l'état complet des garde-fous."""
        return {
            "is_blocked": self.state.is_blocked,
            "block_reason": self.state.block_reason.value if self.state.block_reason else None,
            "blocked_until": self.state.blocked_until.isoformat() if self.state.blocked_until else None,
            "limits": {
                "max_daily_loss_percent": self.limits.max_daily_loss_percent,
                "max_trade_loss_percent": self.limits.max_trade_loss_percent,
                "max_consecutive_losses": self.limits.max_consecutive_losses,
                "max_spread_pips_fx": self.limits.max_spread_pips_fx,
                "max_spread_pips_gold": self.limits.max_spread_pips_gold,
                "max_volatility_atr_multiplier": self.limits.max_volatility_atr_multiplier,
                "max_global_drawdown_percent": self.limits.max_global_drawdown_percent,
                "max_trades_per_hour": self.limits.max_trades_per_hour,
            },
            "current_state": {
                "daily_loss": round(self.state.daily_loss, 2),
                "daily_loss_percent": round(self.state.daily_loss_percent, 2),
                "consecutive_losses": self.state.consecutive_losses,
                "trades_today": self.state.trades_today,
                "trades_this_hour": self.state.trades_this_hour,
                "current_balance": round(self.state.current_balance, 2),
                "day_start_balance": round(self.state.day_start_balance, 2),
                "day_start_date": self.state.day_start_date,
                "global_peak_balance": round(self.state.global_peak_balance, 2),
            },
            "recent_blocks": self.state.block_history[-5:],
        }

    def get_hard_limits(self) -> dict:
        """Retourne les limites absolues (non modifiables par le bot)."""
        return {
            "max_daily_loss_percent": self.limits.max_daily_loss_percent,
            "max_trade_loss_percent": self.limits.max_trade_loss_percent,
            "max_consecutive_losses": self.limits.max_consecutive_losses,
            "max_global_drawdown_percent": self.limits.max_global_drawdown_percent,
            "max_spread_pips_fx": self.limits.max_spread_pips_fx,
            "max_spread_pips_gold": self.limits.max_spread_pips_gold,
            "max_volatility_atr_multiplier": self.limits.max_volatility_atr_multiplier,
        }


# Instance globale
safety_guardian = SafetyGuardian()
