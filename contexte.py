"""Anti-répétition de contexte et de setup (section 7)."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional

from config import STRATEGY, runtime_file
from logger import log_debug, log_info


@dataclass
class MarketSnapshot:
    symbol: str
    direction: str
    setup_type: str
    structure_hash: str
    setup_fingerprint: str
    signal_fingerprint: str
    swing_high: float
    swing_low: float
    bos: bool
    choch: bool
    recorded_at: str


class ContextTracker:
    """Empêche la ré-exploitation d'un même contexte/setup/structure."""

    def __init__(self):
        self.state_file = runtime_file("context_state.json")
        self._state: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as handle:
                self._state = json.load(handle)
        except Exception:
            self._state = {}

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        with open(self.state_file, "w", encoding="utf-8") as handle:
            json.dump(self._state, handle, indent=2)

    @staticmethod
    def _bucket(value: float, step: float) -> int:
        if step <= 0:
            return int(value)
        return int(round(value / step))

    def build_structure_hash(
        self,
        swing_high: float,
        swing_low: float,
        bos: bool,
        choch: bool,
        trend_direction: str,
    ) -> str:
        payload = (
            f"{self._bucket(swing_high, 0.5)}|"
            f"{self._bucket(swing_low, 0.5)}|"
            f"{int(bos)}|{int(choch)}|{trend_direction}"
        )
        return hashlib.sha1(payload.encode()).hexdigest()[:12]

    def build_setup_fingerprint(
        self,
        symbol: str,
        direction: str,
        setup_type: str,
        pullback_depth_pips: float,
        structure_hash: str,
    ) -> str:
        depth_bucket = self._bucket(pullback_depth_pips, 3.0)
        payload = f"{symbol}|{direction}|{setup_type}|{depth_bucket}|{structure_hash}"
        return hashlib.sha1(payload.encode()).hexdigest()[:16]

    def build_signal_fingerprint(
        self,
        symbol: str,
        direction: str,
        setup_fingerprint: str,
        entry_price: float,
    ) -> str:
        price_bucket = self._bucket(entry_price, 0.2)
        payload = f"{symbol}|{direction}|{setup_fingerprint}|{price_bucket}"
        return hashlib.sha1(payload.encode()).hexdigest()[:16]

    def record_trade_context(self, snapshot: MarketSnapshot) -> None:
        symbol = snapshot.symbol.upper()
        self._state[symbol] = {
            **asdict(snapshot),
            "invalidated_setups": self._state.get(symbol, {}).get("invalidated_setups", []),
        }
        self._save()
        log_info(
            "Contexte",
            f"{symbol} contexte enregistré setup={snapshot.setup_fingerprint[:8]} "
            f"structure={snapshot.structure_hash}",
        )

    def invalidate_setup(self, symbol: str, setup_fingerprint: str, reason: str) -> None:
        symbol = symbol.upper()
        data = self._state.setdefault(symbol, {"invalidated_setups": []})
        invalidated = data.setdefault("invalidated_setups", [])
        entry = {"fingerprint": setup_fingerprint, "reason": reason, "at": datetime.now(timezone.utc).isoformat()}
        if not any(item.get("fingerprint") == setup_fingerprint for item in invalidated):
            invalidated.append(entry)
            invalidated[:] = invalidated[-50:]
            self._save()
            log_info("Contexte", f"{symbol} setup invalidé {setup_fingerprint[:8]} — {reason}")

    def validate_entry(
        self,
        symbol: str,
        signal_fingerprint: str,
        setup_fingerprint: str,
        structure_hash: str,
    ) -> tuple[bool, str]:
        if not STRATEGY.enable_context_guard:
            return True, "ok"

        symbol = symbol.upper()
        previous = self._state.get(symbol)
        if not previous:
            return True, "ok"

        invalidated = previous.get("invalidated_setups", [])
        if any(item.get("fingerprint") == setup_fingerprint for item in invalidated):
            return False, "setup_invalide"

        if previous.get("signal_fingerprint") == signal_fingerprint:
            return False, "signal_duplique"

        if previous.get("setup_fingerprint") == setup_fingerprint:
            return False, "setup_repete"

        if previous.get("structure_hash") == structure_hash:
            return False, "structure_inchangee"

        log_debug(
            "Contexte",
            f"{symbol} nouvelle structure validée "
            f"{previous.get('structure_hash', 'N/A')} -> {structure_hash}",
        )
        return True, "ok"

    def get_last_snapshot(self, symbol: str) -> Optional[dict]:
        return self._state.get(symbol.upper())


context_tracker = ContextTracker()
