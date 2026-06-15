from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from typing import Optional

from config import STRATEGY, runtime_file
from etat import etat
from indicateurs import indicateurs
from logger import log_debug, log_info
from market_specs import get_pip_factor, get_symbol_spec


@dataclass
class PositionDecision:
    should_close: bool
    reason: str = ""
    new_stop_loss: Optional[float] = None
    partial_close_fraction: float = 0.0
    partial_close_reason: str = ""


@dataclass(frozen=True)
class CapitalProfile:
    name: str
    min_equity: float
    max_equity: Optional[float]
    risk_percent: float
    max_positions_total: int
    max_positions_per_symbol: int
    max_volume: float
    daily_drawdown_percent: float
    description: str


class RiskManager:
    CAPITAL_PROFILES = [
        CapitalProfile(
            name="micro",
            min_equity=0.0,
            max_equity=100.0,
            risk_percent=0.20,
            max_positions_total=1,
            max_positions_per_symbol=1,
            max_volume=0.01,
            daily_drawdown_percent=1.5,
            description="Protection maximale: le lot minimum broker peut deja etre agressif.",
        ),
        CapitalProfile(
            name="starter",
            min_equity=100.0,
            max_equity=500.0,
            risk_percent=0.35,
            max_positions_total=1,
            max_positions_per_symbol=1,
            max_volume=0.03,
            daily_drawdown_percent=2.0,
            description="Croissance prudente avec une seule exposition XAUUSD.",
        ),
        CapitalProfile(
            name="standard",
            min_equity=500.0,
            max_equity=2_000.0,
            risk_percent=0.50,
            max_positions_total=2,
            max_positions_per_symbol=1,
            max_volume=0.10,
            daily_drawdown_percent=2.5,
            description="Risque normalise pour compte intermediaire.",
        ),
        CapitalProfile(
            name="growth",
            min_equity=2_000.0,
            max_equity=10_000.0,
            risk_percent=0.60,
            max_positions_total=2,
            max_positions_per_symbol=1,
            max_volume=0.50,
            daily_drawdown_percent=3.0,
            description="Gestion proportionnelle complete avec limites de concentration.",
        ),
        CapitalProfile(
            name="capital",
            min_equity=10_000.0,
            max_equity=None,
            risk_percent=0.40,
            max_positions_total=3,
            max_positions_per_symbol=1,
            max_volume=1.00,
            daily_drawdown_percent=2.0,
            description="Protection du capital: risque unitaire reduit malgre plus de marge.",
        ),
    ]

    def __init__(self):
        self._partial_exits_done: set[tuple[int, str]] = set()
        self.cooldown_state_file = runtime_file("cooldown_state.json")
        self.symbol_cooldown_state: dict[str, dict] = {}
        self._load_cooldown_state()

    def _symbol_value(self, symbol: str, fx_value, gold_value):
        return gold_value if "XAU" in symbol else fx_value

    def _load_cooldown_state(self):
        if not os.path.exists(self.cooldown_state_file):
            return
        try:
            with open(self.cooldown_state_file, "r", encoding="utf-8") as handle:
                self.symbol_cooldown_state = json.load(handle)
        except Exception:
            self.symbol_cooldown_state = {}

    def _save_cooldown_state(self):
        os.makedirs(os.path.dirname(self.cooldown_state_file), exist_ok=True)
        with open(self.cooldown_state_file, "w", encoding="utf-8") as handle:
            json.dump(self.symbol_cooldown_state, handle, indent=2)

    def pip_value_per_lot(self, symbol: str, symbol_info=None) -> float:
        return get_symbol_spec(symbol, symbol_info=symbol_info).pip_value_per_lot

    def capital_profile(self, equity: float) -> CapitalProfile:
        equity = max(0.0, float(equity or 0.0))
        for profile in self.CAPITAL_PROFILES:
            if equity >= profile.min_equity and (profile.max_equity is None or equity < profile.max_equity):
                return profile
        return self.CAPITAL_PROFILES[0]

    def capital_profile_summary(self, equity: float) -> dict:
        profile = self.capital_profile(equity)
        data = asdict(profile)
        data["configured_risk_percent"] = STRATEGY.risk_per_trade_percent
        data["effective_risk_percent"] = min(STRATEGY.risk_per_trade_percent, profile.risk_percent)
        data["effective_max_volume"] = self.effective_max_volume(profile)
        data["equity"] = round(float(equity or 0.0), 2)
        return data

    def effective_max_volume(self, profile: CapitalProfile) -> float:
        configured_max = float(STRATEGY.max_auto_lot or 1.0)
        if not STRATEGY.allow_lot_above_one:
            configured_max = min(configured_max, 1.0)
        return min(profile.max_volume, configured_max)

    def normalize_volume(self, symbol_info, volume: float, max_volume: Optional[float] = None) -> float:
        step = getattr(symbol_info, "volume_step", 0.01) or 0.01
        minimum = getattr(symbol_info, "volume_min", 0.01) or 0.01
        maximum = getattr(symbol_info, "volume_max", 100.0) or 100.0
        if max_volume is not None:
            maximum = min(maximum, max_volume)
        normalized = round(round(volume / step) * step, 2)
        return max(minimum, min(maximum, normalized))

    def compute_volume(self, symbol: str, symbol_info, equity: float, stop_loss_price_distance: float) -> float:
        profile = self.capital_profile(equity)
        risk_percent = min(STRATEGY.risk_per_trade_percent, profile.risk_percent)
        risk_amount = max(0.0, equity) * (risk_percent / 100)
        stop_pips = indicateurs.to_pips(symbol, stop_loss_price_distance, symbol_info=symbol_info)
        if stop_pips <= 0:
            return getattr(symbol_info, "volume_min", 0.01) or 0.01
        pip_value = self.pip_value_per_lot(symbol, symbol_info=symbol_info)
        raw_volume = risk_amount / (stop_pips * pip_value)
        log_debug(
            "Risk",
            f"compute_volume {symbol}: equity={equity:.2f} risk_percent={risk_percent:.2f} "
            f"risk_amount={risk_amount:.2f} stop_pips={stop_pips:.2f} pip_value={pip_value:.6f} raw_volume={raw_volume:.4f}",
        )
        return self.normalize_volume(symbol_info, raw_volume, max_volume=self.effective_max_volume(profile))

    def estimate_trade_risk_percent(self, symbol: str, volume: float, equity: float, stop_loss_price_distance: float, symbol_info=None) -> float:
        if equity <= 0:
            return 0.0
        stop_pips = indicateurs.to_pips(symbol, stop_loss_price_distance, symbol_info=symbol_info)
        pip_value = self.pip_value_per_lot(symbol, symbol_info=symbol_info)
        risk_money = stop_pips * pip_value * volume
        log_debug(
            "Risk",
            f"estimate_risk {symbol}: volume={volume:.2f} equity={equity:.2f} "
            f"stop_pips={stop_pips:.2f} pip_value={pip_value:.6f} risk_money={risk_money:.2f}",
        )
        return (risk_money / equity) * 100

    def _state_for_symbol(self, symbol: str) -> dict:
        return self.symbol_cooldown_state.setdefault(
            symbol,
            {
                "consecutive_sl_count": 0,
                "last_sl_timestamp": None,
                "cooldown_until": None,
            },
        )

    def _parse_timestamp(self, value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            return None

    def cooldown_remaining(self, symbol: str) -> Optional[timedelta]:
        data = self._state_for_symbol(symbol)
        cooldown_until = self._parse_timestamp(data.get("cooldown_until"))
        if cooldown_until is None:
            return None
        remaining = cooldown_until - datetime.now(timezone.utc)
        return remaining if remaining.total_seconds() > 0 else None

    def get_cooldown_status(self) -> dict:
        status = {}
        for symbol, data in self.symbol_cooldown_state.items():
            remaining = self.cooldown_remaining(symbol)
            status[symbol] = {
                **data,
                "remaining_seconds": int(remaining.total_seconds()) if remaining else 0,
            }
        return status

    def _cooldown_minutes_for_count(self, count: int) -> int:
        if count >= 3:
            return STRATEGY.cooldown_after_3sl_minutes
        if count == 2:
            return STRATEGY.cooldown_after_2sl_minutes
        return STRATEGY.cooldown_after_sl_minutes

    def _compute_intelligent_cooldown_minutes(self, trade_data: dict, consecutive_sl_count: int) -> int:
        profit = float(trade_data.get("profit", 0.0) or 0.0)
        score = float(trade_data.get("setup_score", 0.0) or trade_data.get("pro_score", 0.0) or 0.0)
        atr_pips = float(trade_data.get("atr_pips_entry", 0.0) or 0.0)
        atr_ratio = 1.0
        if atr_pips > 0:
            baseline = float(STRATEGY.min_volatility_atr_gold if "XAU" in str(trade_data.get("symbol", "")) else STRATEGY.min_atr_pips_fx)
            atr_ratio = atr_pips / max(baseline, 1e-9)

        if self._is_stop_loss_close(trade_data):
            base = self._cooldown_minutes_for_count(consecutive_sl_count)
        elif profit >= 0:
            base = STRATEGY.cooldown_after_win_minutes
        else:
            base = STRATEGY.cooldown_after_loss_minutes

        if atr_ratio > 1.5:
            base = int(base * 1.25)
        elif atr_ratio < 0.85:
            base = int(base * 0.85)

        if score >= 90:
            base = int(base * 0.75)
        elif 0 < score < 70:
            base = int(base * 1.15)

        regime = str(trade_data.get("regime_label", "")).upper()
        if regime in ("EXTREME_VOL", "TREND_HIGH_VOL", "RANGE"):
            base = int(base * 1.2)

        return max(STRATEGY.cooldown_min_minutes, min(STRATEGY.cooldown_max_minutes, base))

    def _is_stop_loss_close(self, trade_data: dict) -> bool:
        profit = float(trade_data.get("profit", 0.0) or 0.0)
        if profit >= 0:
            return False
        reason = str(trade_data.get("reason", "")).lower()
        if reason == "broker_tp_sl_or_manual":
            return True
        explicit_sl = any(token in reason for token in ("stop_loss", "sl", "broker_tp_sl_or_manual"))
        excluded = any(token in reason for token in ("stagnation", "timeout", "manual", "web_close_all"))
        return explicit_sl and not excluded

    def record_closed_trade(self, trade_data: dict) -> Optional[dict]:
        symbol = str(trade_data.get("symbol", "")).upper()
        if not symbol:
            return None
        data = self._state_for_symbol(symbol)
        profit = float(trade_data.get("profit", 0.0) or 0.0)
        now = datetime.now(timezone.utc)
        cooldown_info = None

        if self._is_stop_loss_close(trade_data):
            data["consecutive_sl_count"] = int(data.get("consecutive_sl_count", 0) or 0) + 1
        elif profit >= 0 and STRATEGY.cooldown_consecutive_sl_reset:
            data["consecutive_sl_count"] = 0

        if STRATEGY.enable_intelligent_cooldown or self._is_stop_loss_close(trade_data):
            minutes = self._compute_intelligent_cooldown_minutes(trade_data, int(data.get("consecutive_sl_count", 0) or 0))
            cooldown_until = now + timedelta(minutes=minutes)
            data["last_close_timestamp"] = now.isoformat()
            data["last_close_profit"] = profit
            if self._is_stop_loss_close(trade_data):
                data["last_sl_timestamp"] = now.isoformat()
            data["cooldown_until"] = cooldown_until.isoformat()
            self._save_cooldown_state()
            log_info(
                "Risk",
                f"{symbol} cooldown intelligent {minutes} min "
                f"(profit={profit:.2f} sl_count={data.get('consecutive_sl_count', 0)})",
            )
            cooldown_info = {
                "symbol": symbol,
                "minutes": minutes,
                "consecutive_sl_count": data.get("consecutive_sl_count", 0),
                "cooldown_until": data["cooldown_until"],
            }
        elif profit >= 0 and STRATEGY.cooldown_consecutive_sl_reset:
            data["cooldown_until"] = None
            self._save_cooldown_state()

        return cooldown_info

    def can_open_new_position(self, symbol: str) -> tuple[bool, str]:
        state = etat.snapshot()
        profile = self.capital_profile(state.account_equity)
        if not state.bot_active:
            return False, "bot_inactive"
        effective_daily_dd = min(STRATEGY.max_daily_drawdown_percent, profile.daily_drawdown_percent)
        if etat.daily_drawdown_percent() >= effective_daily_dd:
            return False, "daily_drawdown_limit"
        if etat.open_positions_count() >= min(STRATEGY.max_positions_total, profile.max_positions_total):
            return False, "max_positions_total"
        symbol_positions = [position for position in state.open_positions if position.symbol == symbol]
        if len(symbol_positions) >= min(STRATEGY.max_positions_per_symbol, profile.max_positions_per_symbol):
            return False, "position_already_open"
        remaining = self.cooldown_remaining(symbol)
        if remaining is not None:
            minutes = remaining.total_seconds() / 60
            log_info("Risk", f"{symbol} bloque par cooldown encore {minutes:.1f} min")
            return False, "cooldown_active"
        last_closed_at = etat.last_closed_at(symbol)
        if last_closed_at is not None:
            cooldown_until = last_closed_at + timedelta(minutes=STRATEGY.reentry_cooldown_minutes)
            if datetime.now(timezone.utc) < cooldown_until:
                return False, "cooldown_after_close"
        return True, "ok"

    def compute_adaptive_tp_rr(
        self,
        entry_price: float,
        stop_distance: float,
        base_rr: float,
        liquidity_target: float | None = None,
        atr_pips: float = 0.0,
        momentum_score: float = 0.0,
    ) -> tuple[float, str]:
        """Take profit adaptatif — RR min 1.5, préférence 2-4 (section 13)."""
        target_rr = max(STRATEGY.min_take_profit_rr, base_rr)
        reason = f"base_rr={base_rr:.2f}"

        if liquidity_target is not None and stop_distance > 0:
            liq_distance = abs(liquidity_target - entry_price)
            liq_rr = liq_distance / stop_distance
            if liq_rr >= STRATEGY.min_take_profit_rr:
                capped = min(STRATEGY.preferred_tp_rr_max, max(STRATEGY.preferred_tp_rr_min, liq_rr * 0.92))
                target_rr = capped
                reason = f"liquidity_rr={liq_rr:.2f}"

        if momentum_score >= 0.75 and target_rr < STRATEGY.preferred_tp_rr_max:
            target_rr = min(STRATEGY.preferred_tp_rr_max, target_rr + 0.3)
            reason = f"{reason}+momentum"

        if atr_pips > STRATEGY.max_volatility_atr_gold * 0.85:
            target_rr = max(STRATEGY.min_take_profit_rr, target_rr * 0.9)
            reason = f"{reason}+high_vol"

        target_rr = max(STRATEGY.min_take_profit_rr, min(STRATEGY.preferred_tp_rr_max, target_rr))
        log_debug("Risk", f"adaptive_tp_rr={target_rr:.2f} ({reason})")
        return round(target_rr, 3), reason

    def inspect_open_position(self, connexion, position) -> PositionDecision:
        now = datetime.now(timezone.utc)
        opened_at = datetime.fromtimestamp(position.time, tz=timezone.utc) if getattr(position, "time", None) else now
        minutes_open = (now - opened_at).total_seconds() / 60
        direction = "buy" if position.type == 0 else "sell"
        tick = connexion.get_tick(position.symbol)
        if tick is None:
            return PositionDecision(False)

        current_price = tick["bid"] if direction == "buy" else tick["ask"]
        risk_distance = abs(position.price_open - position.sl) if position.sl else 0.0
        current_gain = (current_price - position.price_open) if direction == "buy" else (position.price_open - current_price)
        break_even_rr = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.break_even_rr_fx, gold_value=STRATEGY.break_even_rr_gold)
        trail_activation_rr = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.trail_activation_rr_fx, gold_value=STRATEGY.trail_activation_rr_gold)
        trail_multiplier = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.trail_atr_multiplier_fx, gold_value=STRATEGY.trail_atr_multiplier_gold)
        time_exit_profit_minutes = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.time_exit_profit_minutes_fx, gold_value=STRATEGY.time_exit_profit_minutes_gold)
        time_exit_hard_minutes = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.time_exit_hard_minutes_fx, gold_value=STRATEGY.time_exit_hard_minutes_gold)
        stagnation_minutes = self._symbol_value(symbol=position.symbol, fx_value=STRATEGY.stagnation_exit_minutes_fx, gold_value=STRATEGY.stagnation_exit_minutes_gold)

        exit_mode = STRATEGY.exit_mode.upper()

        if risk_distance > 0 and STRATEGY.enable_partial_take_profit and exit_mode == "PARTIAL":
            ticket = int(position.ticket)
            tp1_key = (ticket, "tp1")
            tp2_key = (ticket, "tp2")
            if current_gain >= risk_distance * STRATEGY.partial_tp1_rr and tp1_key not in self._partial_exits_done:
                self._partial_exits_done.add(tp1_key)
                breakeven_sl = position.price_open
                return PositionDecision(
                    False,
                    new_stop_loss=breakeven_sl,
                    partial_close_fraction=STRATEGY.partial_tp1_fraction,
                    partial_close_reason="tp1_partial",
                )
            if current_gain >= risk_distance * STRATEGY.partial_tp2_rr and tp2_key not in self._partial_exits_done:
                self._partial_exits_done.add(tp2_key)
                return PositionDecision(
                    False,
                    partial_close_fraction=STRATEGY.partial_tp2_fraction,
                    partial_close_reason="tp2_partial",
                )

        if minutes_open >= time_exit_profit_minutes and position.profit > 0:
            return PositionDecision(True, "time_exit_profit")
        if minutes_open >= time_exit_hard_minutes:
            return PositionDecision(True, "time_exit_timeout")
        if (
            risk_distance > 0
            and minutes_open >= stagnation_minutes
            and current_gain < risk_distance * STRATEGY.stagnation_rr_threshold
            and position.profit <= 0
        ):
            return PositionDecision(True, "time_exit_stagnation")

        if exit_mode == "SINGLE":
            pip_factor = get_pip_factor(position.symbol)
            be_buffer = STRATEGY.single_be_buffer_pips / max(pip_factor, 1e-9)
            break_even_rr = STRATEGY.single_be_rr
        else:
            be_buffer = 0.0

        if risk_distance > 0 and current_gain >= risk_distance * break_even_rr:
            if direction == "buy":
                breakeven_sl = max(position.sl, position.price_open + be_buffer)
            else:
                target_be = position.price_open - be_buffer
                breakeven_sl = min(position.sl, target_be) if position.sl else target_be
            if not position.sl or abs(breakeven_sl - position.sl) > 1e-9:
                return PositionDecision(False, new_stop_loss=breakeven_sl)

        if risk_distance > 0 and current_gain >= risk_distance * trail_activation_rr:
            trail = connexion.compute_trailing_stop(position, direction, trail_multiplier)
            if trail is not None:
                return PositionDecision(False, new_stop_loss=trail)

        return PositionDecision(False)


gestion_risque = RiskManager()


def get_pip_value_per_lot(symbol: str) -> float:
    return gestion_risque.pip_value_per_lot(symbol)
