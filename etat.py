import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional


@dataclass
class PositionSnapshot:
    ticket: int
    symbol: str
    direction: str
    volume: float
    price_open: float
    sl: float
    tp: float
    profit: float
    opened_at: Optional[datetime] = None


@dataclass
class RuntimeState:
    running: bool = False
    bot_active: bool = False
    mt5_connected: bool = False
    started_at: Optional[datetime] = None
    last_scan_at: Optional[datetime] = None
    last_status_at: Optional[datetime] = None
    last_error: str = ""
    account_balance: float = 0.0
    account_equity: float = 0.0
    day_start_balance: float = 0.0
    open_positions: List[PositionSnapshot] = field(default_factory=list)
    spread_by_symbol: Dict[str, float] = field(default_factory=dict)
    last_signal_by_symbol: Dict[str, str] = field(default_factory=dict)
    regime_by_symbol: Dict[str, dict] = field(default_factory=dict)
    h1_bias_by_symbol: Dict[str, dict] = field(default_factory=dict)
    last_closed_at_by_symbol: Dict[str, Optional[datetime]] = field(default_factory=dict)
    daily_realized_profit: float = 0.0
    latency_ms: Optional[float] = None


class SharedState:
    def __init__(self):
        self._lock = threading.RLock()
        self._state = RuntimeState()

    def mark_started(self):
        with self._lock:
            now = datetime.now(timezone.utc)
            self._state.running = True
            self._state.bot_active = True
            self._state.started_at = now
            self._state.last_status_at = now

    def mark_stopped(self):
        with self._lock:
            self._state.running = False
            self._state.bot_active = False

    def set_bot_active(self, active: bool):
        with self._lock:
            self._state.bot_active = active

    def set_mt5_connected(self, connected: bool, error: str = ""):
        with self._lock:
            self._state.mt5_connected = connected
            if error:
                self._state.last_error = error

    def update_account(self, balance: float, equity: float):
        with self._lock:
            if self._state.day_start_balance == 0:
                self._state.day_start_balance = balance
            self._state.account_balance = balance
            self._state.account_equity = equity

    def reset_day_if_needed(self):
        with self._lock:
            now = datetime.now(timezone.utc)
            if self._state.last_status_at and self._state.last_status_at.date() != now.date():
                self._state.day_start_balance = self._state.account_balance
                self._state.daily_realized_profit = 0.0
            self._state.last_status_at = now

    def set_spread(self, symbol: str, spread_pips: float):
        with self._lock:
            self._state.spread_by_symbol[symbol] = spread_pips

    def set_signal(self, symbol: str, signal: str):
        with self._lock:
            self._state.last_signal_by_symbol[symbol] = signal

    def set_regime(self, symbol: str, regime: dict):
        with self._lock:
            self._state.regime_by_symbol[symbol] = dict(regime)

    def set_h1_bias(self, symbol: str, bias: dict):
        with self._lock:
            self._state.h1_bias_by_symbol[symbol] = dict(bias)

    def set_positions(self, positions: List[PositionSnapshot]):
        with self._lock:
            self._state.open_positions = positions

    def add_realized_profit(self, profit: float):
        with self._lock:
            self._state.daily_realized_profit += profit

    def mark_position_closed(self, symbol: str, closed_at: Optional[datetime] = None):
        with self._lock:
            self._state.last_closed_at_by_symbol[symbol] = closed_at or datetime.now(timezone.utc)

    def set_last_scan(self):
        with self._lock:
            self._state.last_scan_at = datetime.now(timezone.utc)

    def set_last_error(self, error: str):
        with self._lock:
            self._state.last_error = error

    def set_latency(self, latency_ms: Optional[float]):
        with self._lock:
            self._state.latency_ms = latency_ms

    def snapshot(self) -> RuntimeState:
        with self._lock:
            state = RuntimeState(**asdict(self._state))
            state.open_positions = [
                PositionSnapshot(**position) if isinstance(position, dict) else position
                for position in state.open_positions
            ]
            return state

    def has_open_position_for(self, symbol: str) -> bool:
        with self._lock:
            return any(position.symbol == symbol for position in self._state.open_positions)

    def open_positions_count(self) -> int:
        with self._lock:
            return len(self._state.open_positions)

    def daily_drawdown_percent(self) -> float:
        with self._lock:
            if self._state.day_start_balance <= 0:
                return 0.0
            loss = self._state.day_start_balance - self._state.account_equity
            return max(0.0, (loss / self._state.day_start_balance) * 100)

    def last_closed_at(self, symbol: str) -> Optional[datetime]:
        with self._lock:
            return self._state.last_closed_at_by_symbol.get(symbol)


etat = SharedState()
