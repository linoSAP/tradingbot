"""Machine à états obligatoire pour la chaîne de décision (section 17)."""

from __future__ import annotations

from enum import Enum
from typing import Callable, Optional

from logger import log_debug


class TradingState(Enum):
    WAITING = "WAITING"
    MARKET_ANALYSIS = "MARKET_ANALYSIS"
    MARKET_REGIME_DETECTION = "MARKET_REGIME_DETECTION"
    SMC_ANALYSIS = "SMC_ANALYSIS"
    CONTEXT_VALIDATION = "CONTEXT_VALIDATION"
    SETUP_DETECTION = "SETUP_DETECTION"
    SIGNAL_SCORING = "SIGNAL_SCORING"
    ENTRY_CONFIRMATION = "ENTRY_CONFIRMATION"
    ORDER_EXECUTION = "ORDER_EXECUTION"
    POSITION_MANAGEMENT = "POSITION_MANAGEMENT"
    EXIT = "EXIT"
    COOLDOWN = "COOLDOWN"


TRANSITIONS: list[tuple[TradingState, TradingState]] = [
    (TradingState.WAITING, TradingState.MARKET_ANALYSIS),
    (TradingState.MARKET_ANALYSIS, TradingState.MARKET_REGIME_DETECTION),
    (TradingState.MARKET_REGIME_DETECTION, TradingState.SMC_ANALYSIS),
    (TradingState.SMC_ANALYSIS, TradingState.CONTEXT_VALIDATION),
    (TradingState.CONTEXT_VALIDATION, TradingState.SETUP_DETECTION),
    (TradingState.SETUP_DETECTION, TradingState.SIGNAL_SCORING),
    (TradingState.SIGNAL_SCORING, TradingState.ENTRY_CONFIRMATION),
    (TradingState.ENTRY_CONFIRMATION, TradingState.ORDER_EXECUTION),
    (TradingState.ORDER_EXECUTION, TradingState.POSITION_MANAGEMENT),
    (TradingState.POSITION_MANAGEMENT, TradingState.EXIT),
    (TradingState.EXIT, TradingState.COOLDOWN),
    (TradingState.COOLDOWN, TradingState.WAITING),
]


class StateMachineError(Exception):
    pass


class TradingStateMachine:
    """Impose l'ordre strict des étapes — aucun saut autorisé."""

    def __init__(self):
        self.current = TradingState.WAITING
        self._handlers: dict[TradingState, Callable] = {}
        self.last_rejection: Optional[tuple[str, str]] = None

    def register(self, state: TradingState, handler: Callable) -> None:
        self._handlers[state] = handler

    def reset(self) -> None:
        self.current = TradingState.WAITING
        self.last_rejection = None

    def _validate_transition(self, target: TradingState) -> None:
        allowed = {dst for src, dst in TRANSITIONS if src == self.current}
        if target not in allowed and target != self.current:
            raise StateMachineError(f"Transition interdite: {self.current.value} -> {target.value}")

    def advance(self, target: TradingState) -> None:
        self._validate_transition(target)
        log_debug("StateMachine", f"{self.current.value} -> {target.value}")
        self.current = target

    def reject(self, stage: str, reason: str) -> None:
        self.last_rejection = (stage, reason)
        self.reset()

    def run_pipeline(self) -> object | None:
        self.reset()
        sequence = [
            TradingState.MARKET_ANALYSIS,
            TradingState.MARKET_REGIME_DETECTION,
            TradingState.SMC_ANALYSIS,
            TradingState.CONTEXT_VALIDATION,
            TradingState.SETUP_DETECTION,
            TradingState.SIGNAL_SCORING,
            TradingState.ENTRY_CONFIRMATION,
        ]
        context: dict = {}
        for state in sequence:
            self.advance(state)
            handler = self._handlers.get(state)
            if handler is None:
                self.reject(state.value, "handler_manquant")
                return None
            result = handler(context)
            if result is None:
                return None
            if isinstance(result, dict):
                context.update(result)
            else:
                context["result"] = result
        return context.get("result")


state_machine = TradingStateMachine()
