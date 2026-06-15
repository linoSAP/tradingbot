from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import pandas as pd

from config import MT5
from etat import PositionSnapshot, etat
from logger import log_error, log_info, log_trade
from market_specs import get_pip_factor


class ConnexionMT5:
    def __init__(self):
        self.module = None
        self.api = None
        self.initialized = False

    def _resolve_api(self):
        if self.api is not None:
            return self.api
        self.module = importlib.import_module(MT5.module)
        if hasattr(self.module, "MetaTrader5"):
            self.api = self.module.MetaTrader5()
        else:
            self.api = self.module
        return self.api

    def _call(self, name: str, *args, **kwargs):
        api = self._resolve_api()
        return getattr(api, name)(*args, **kwargs)

    def _to_native(self, value):
        if isinstance(value, dict):
            return {key: self._to_native(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._to_native(item) for item in value]
        if hasattr(value, "item"):
            try:
                return value.item()
            except Exception:
                pass
        if isinstance(value, bool):
            return bool(value)
        if isinstance(value, int):
            return int(value)
        if isinstance(value, float):
            return float(value)
        return value

    def initialize(self) -> bool:
        try:
            self._resolve_api()
            connected = self._call(
                "initialize",
                login=MT5.login,
                password=MT5.password,
                server=MT5.server,
            )
            if not connected:
                error = f"initialisation MT5 refusee via {MT5.module}"
                etat.set_mt5_connected(False, error)
                log_error("Connexion", error)
                return False
            account = self.account_info()
            if account is None:
                error = "account_info indisponible apres connexion"
                etat.set_mt5_connected(False, error)
                log_error("Connexion", error)
                return False
            self.initialized = True
            etat.set_mt5_connected(True)
            etat.update_account(account.balance, account.equity)
            log_info("Connexion", f"Connexion MT5 OK server={MT5.server} balance={account.balance:.2f}")
            for symbol in self.default_symbols():
                self.ensure_symbol(symbol)
            return True
        except Exception as exc:
            error = f"Echec connexion MT5: {exc}"
            etat.set_mt5_connected(False, error)
            log_error("Connexion", error)
            return False

    def shutdown(self):
        if not self.initialized:
            return
        try:
            self._call("shutdown")
        except Exception as exc:
            log_error("Connexion", f"Erreur shutdown MT5: {exc}")
        finally:
            self.initialized = False
            etat.set_mt5_connected(False)

    def reconnect(self) -> bool:
        self.shutdown()
        return self.initialize()

    def default_symbols(self) -> list[str]:
        from config import STRATEGY

        return STRATEGY.symbols

    def ensure_symbol(self, symbol: str) -> bool:
        try:
            self._call("symbol_select", symbol, True)
            return True
        except Exception:
            return False

    def account_info(self):
        try:
            return self._call("account_info")
        except Exception:
            return None

    def symbol_info(self, symbol: str):
        try:
            return self._call("symbol_info", symbol)
        except Exception:
            return None

    def get_tick(self, symbol: str) -> Optional[dict]:
        if not self.initialized:
            return None
        try:
            self.ensure_symbol(symbol)
            tick = self._call("symbol_info_tick", symbol)
            if tick is None:
                return None
            symbol_info = self.symbol_info(symbol)
            digits = getattr(symbol_info, "digits", 5) or 5
            spread = abs(tick.ask - tick.bid)
            spread_pips = spread * get_pip_factor(symbol, symbol_info=symbol_info)
            etat.set_spread(symbol, spread_pips)
            return {
                "bid": float(tick.bid),
                "ask": float(tick.ask),
                "time": getattr(tick, "time", None),
                "digits": digits,
                "spread_pips": float(spread_pips),
            }
        except Exception as exc:
            log_error("Connexion", f"Erreur tick {symbol}: {exc}")
            return None

    def get_rates(self, symbol: str, timeframe: int, count: int) -> Optional[pd.DataFrame]:
        if not self.initialized:
            return None
        try:
            api = self._resolve_api()
            timeframe_aliases = {
                60: "TIMEFRAME_H1",
                240: "TIMEFRAME_H4",
                1440: "TIMEFRAME_D1",
            }
            timeframe_name = timeframe_aliases.get(timeframe, f"TIMEFRAME_M{timeframe}")
            mt5_timeframe = getattr(api, timeframe_name, timeframe)
            rates = self._call("copy_rates_from_pos", symbol, mt5_timeframe, 0, count)
            if rates is None or len(rates) == 0:
                return None
            df = pd.DataFrame(rates)
            if "time" in df.columns:
                df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
            return df
        except Exception as exc:
            log_error("Connexion", f"Erreur historique {symbol}: {exc}")
            return None

    def positions_get(self, symbol: Optional[str] = None):
        if not self.initialized:
            return []
        try:
            if symbol:
                return list(self._call("positions_get", symbol=symbol) or [])
            return list(self._call("positions_get") or [])
        except Exception as exc:
            log_error("Connexion", f"Erreur positions_get: {exc}")
            return []

    def history_deals_for_position(self, position_ticket: int, lookback_hours: int = 24):
        if not self.initialized:
            return []
        try:
            date_to = datetime.now(timezone.utc)
            date_from = date_to - timedelta(hours=lookback_hours)
            deals = self._call("history_deals_get", date_from, date_to) or []
            return [deal for deal in deals if getattr(deal, "position_id", None) == position_ticket]
        except Exception as exc:
            log_error("Connexion", f"Erreur history_deals_get ticket={position_ticket}: {exc}")
            return []

    def recent_closed_trades(self, lookback_hours: int = 24) -> list[dict]:
        if not self.initialized:
            return []
        try:
            date_to = datetime.now(timezone.utc)
            date_from = date_to - timedelta(hours=lookback_hours)
            deals = list(self._call("history_deals_get", date_from, date_to) or [])
        except Exception as exc:
            log_error("Connexion", f"Erreur history_deals_get recent: {exc}")
            return []

        deals_by_position = {}
        for deal in deals:
            position_id = getattr(deal, "position_id", None)
            if not position_id:
                continue
            deals_by_position.setdefault(int(position_id), []).append(deal)

        closed_trades = []
        for position_ticket, position_deals in deals_by_position.items():
            trade_data = self._build_closed_trade_from_deals(position_ticket, position_deals, "history_reconcile")
            if trade_data is not None:
                closed_trades.append(trade_data)
        closed_trades.sort(key=lambda trade: trade.get("closed_at_utc", ""))
        return closed_trades

    def build_closed_trade_from_history(self, position_ticket: int, reason: str = "broker_close") -> Optional[dict]:
        deals = self.history_deals_for_position(position_ticket)
        return self._build_closed_trade_from_deals(position_ticket, deals, reason)

    def _build_closed_trade_from_deals(self, position_ticket: int, deals, reason: str) -> Optional[dict]:
        if not deals:
            return None
        entry_deal = next((deal for deal in deals if getattr(deal, "entry", None) == 0), deals[0])
        exit_candidates = [deal for deal in deals if getattr(deal, "entry", None) in (1, 2)]
        if not exit_candidates:
            return None
        exit_deal = max(exit_candidates, key=lambda deal: getattr(deal, "time", 0) or 0)
        direction = "buy" if getattr(entry_deal, "type", 0) == 0 else "sell"
        closed_at_ts = getattr(exit_deal, "time", None)
        closed_at = (
            datetime.fromtimestamp(closed_at_ts, tz=timezone.utc).isoformat()
            if closed_at_ts
            else datetime.now(timezone.utc).isoformat()
        )
        return {
            "ticket": int(position_ticket),
            "symbol": getattr(exit_deal, "symbol", getattr(entry_deal, "symbol", "")),
            "direction": direction,
            "volume": float(getattr(entry_deal, "volume", 0.0)),
            "entry_price": float(getattr(entry_deal, "price", 0.0)),
            "exit_price": float(getattr(exit_deal, "price", 0.0)),
            "stop_loss": 0.0,
            "take_profit": 0.0,
            "profit": float(getattr(exit_deal, "profit", 0.0)),
            "reason": reason,
            "closed_at_utc": closed_at,
        }

    def sync_state_positions(self):
        positions = []
        for position in self.positions_get():
            direction = "buy" if position.type == 0 else "sell"
            opened_at = datetime.fromtimestamp(position.time, tz=timezone.utc) if getattr(position, "time", None) else None
            positions.append(
                PositionSnapshot(
                    ticket=int(position.ticket),
                    symbol=position.symbol,
                    direction=direction,
                    volume=float(position.volume),
                    price_open=float(position.price_open),
                    sl=float(position.sl),
                    tp=float(position.tp),
                    profit=float(position.profit),
                    opened_at=opened_at,
                )
            )
        etat.set_positions(positions)
        account = self.account_info()
        if account is not None:
            etat.update_account(float(account.balance), float(account.equity))

    def _send_order(self, request: dict):
        return self._call("order_send", self._to_native(request))

    def _retcode_done(self, result: Any) -> bool:
        api = self._resolve_api()
        expected = getattr(api, "TRADE_RETCODE_DONE", None)
        return expected is not None and getattr(result, "retcode", None) == expected

    def _price_epsilon(self, symbol: str) -> float:
        symbol_info = self.symbol_info(symbol)
        digits = getattr(symbol_info, "digits", 5) if symbol_info is not None else 5
        return 10 ** (-digits)

    def open_trade(self, symbol: str, direction: str, volume: float, stop_loss: float, take_profit: float, comment: str):
        tick = self.get_tick(symbol)
        if tick is None:
            return None
        api = self._resolve_api()
        order_type = getattr(api, "ORDER_TYPE_BUY", 0) if direction == "buy" else getattr(api, "ORDER_TYPE_SELL", 1)
        price = tick["ask"] if direction == "buy" else tick["bid"]
        request = {
            "action": getattr(api, "TRADE_ACTION_DEAL"),
            "symbol": symbol,
            "volume": float(volume),
            "type": order_type,
            "price": float(price),
            "sl": float(stop_loss),
            "tp": float(take_profit),
            "deviation": int(MT5.deviation),
            "magic": int(MT5.magic),
            "comment": str(comment),
            "type_time": getattr(api, "ORDER_TIME_GTC"),
            "type_filling": getattr(api, "ORDER_FILLING_IOC", getattr(api, "ORDER_FILLING_FOK")),
        }
        try:
            result = self._send_order(request)
            if not self._retcode_done(result):
                log_error("Connexion", f"Ouverture refusee retcode={getattr(result, 'retcode', '?')} comment={getattr(result, 'comment', '')}")
                return None
            order_ticket = int(getattr(result, "order", 0) or getattr(result, "deal", 0))
            log_trade("OPEN", f"{direction} {symbol} vol={volume} ticket={order_ticket}")
            self.sync_state_positions()
            return order_ticket
        except Exception as exc:
            log_error("Connexion", f"Erreur open_trade: {exc}")
            return None

    def close_trade(self, position, reason: str = "") -> Optional[dict]:
        return self.close_partial_trade(position, float(position.volume), reason=reason)

    def close_partial_trade(self, position, volume: float, reason: str = "") -> Optional[dict]:
        api = self._resolve_api()
        direction = "buy" if position.type == 0 else "sell"
        opposite_type = getattr(api, "ORDER_TYPE_SELL", 1) if direction == "buy" else getattr(api, "ORDER_TYPE_BUY", 0)
        tick = self.get_tick(position.symbol)
        if tick is None:
            return None
        symbol_info = self.symbol_info(position.symbol)
        volume_to_close = self._normalize_close_volume(symbol_info, float(volume), float(position.volume))
        if volume_to_close <= 0:
            log_info("Connexion", f"Cloture partielle ignoree ticket={position.ticket} volume trop faible")
            return None
        price = tick["bid"] if direction == "buy" else tick["ask"]
        request = {
            "action": getattr(api, "TRADE_ACTION_DEAL"),
            "symbol": position.symbol,
            "volume": float(volume_to_close),
            "type": opposite_type,
            "position": int(position.ticket),
            "price": float(price),
            "deviation": int(MT5.deviation),
            "magic": int(MT5.magic),
            "comment": f"close:{reason}"[:31],
            "type_time": getattr(api, "ORDER_TIME_GTC"),
            "type_filling": getattr(api, "ORDER_FILLING_IOC", getattr(api, "ORDER_FILLING_FOK")),
        }
        try:
            result = self._send_order(request)
            if not self._retcode_done(result):
                log_error("Connexion", f"Cloture refusee ticket={position.ticket} retcode={getattr(result, 'retcode', '?')}")
                return None
            trade_data = {
                "ticket": int(position.ticket),
                "symbol": position.symbol,
                "direction": direction,
                "volume": float(volume_to_close),
                "entry_price": float(position.price_open),
                "exit_price": float(price),
                "stop_loss": float(position.sl),
                "take_profit": float(position.tp),
                "profit": float(position.profit) * (float(volume_to_close) / max(float(position.volume), 1e-9)),
                "reason": reason,
            }
            action = "CLOSE" if volume_to_close >= float(position.volume) else "PARTIAL"
            log_trade(action, f"ticket={position.ticket} vol={volume_to_close:.2f} {reason} profit~={trade_data['profit']:.2f}")
            self.sync_state_positions()
            return trade_data
        except Exception as exc:
            log_error("Connexion", f"Erreur close_trade {position.ticket}: {exc}")
            return None

    def _normalize_close_volume(self, symbol_info, requested: float, position_volume: float) -> float:
        step = getattr(symbol_info, "volume_step", 0.01) if symbol_info is not None else 0.01
        minimum = getattr(symbol_info, "volume_min", 0.01) if symbol_info is not None else 0.01
        step = step or 0.01
        minimum = minimum or 0.01
        requested = min(max(0.0, requested), position_volume)
        normalized = round(round(requested / step) * step, 2)
        if normalized < minimum:
            return 0.0
        remaining = round(position_volume - normalized, 2)
        if 0 < remaining < minimum:
            normalized = position_volume
        return min(position_volume, normalized)

    def modify_position_sl_tp(self, position, stop_loss: Optional[float] = None, take_profit: Optional[float] = None) -> bool:
        api = self._resolve_api()
        target_sl = float(stop_loss if stop_loss is not None else position.sl)
        target_tp = float(take_profit if take_profit is not None else position.tp)
        epsilon = self._price_epsilon(position.symbol)

        # Evite les requetes inutiles quand le stop/tp voulu est deja applique.
        if abs(float(position.sl) - target_sl) <= epsilon and abs(float(position.tp) - target_tp) <= epsilon:
            return True

        request = {
            "action": getattr(api, "TRADE_ACTION_SLTP"),
            "position": int(position.ticket),
            "symbol": position.symbol,
            "sl": target_sl,
            "tp": target_tp,
        }
        try:
            result = self._send_order(request)
            if not self._retcode_done(result):
                retcode = getattr(result, "retcode", None)
                if retcode == 10025:
                    log_info("Connexion", f"SL/TP deja a jour ticket={position.ticket}")
                    self.sync_state_positions()
                    return True
                if retcode == 10036:
                    log_info("Connexion", f"Position non modifiable ou deja fermee ticket={position.ticket}")
                    self.sync_state_positions()
                    return False
                log_error("Connexion", f"Modification SL/TP refusee ticket={position.ticket} retcode={retcode}")
                return False
            self.sync_state_positions()
            return True
        except Exception as exc:
            log_error("Connexion", f"Erreur modify_position_sl_tp {position.ticket}: {exc}")
            return False

    def compute_trailing_stop(self, position, direction: str, trail_atr_multiplier: float) -> Optional[float]:
        df = self.get_rates(position.symbol, 1, 50)
        if df is None or len(df) < 20:
            return None
        atr_series = pd.concat(
            [
                df["high"] - df["low"],
                (df["high"] - df["close"].shift()).abs(),
                (df["low"] - df["close"].shift()).abs(),
            ],
            axis=1,
        ).max(axis=1).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        atr_value = atr_series.dropna().iloc[-1] if not atr_series.dropna().empty else None
        tick = self.get_tick(position.symbol)
        if atr_value is None or tick is None:
            return None
        current_price = tick["bid"] if direction == "buy" else tick["ask"]
        trailing_distance = float(atr_value) * trail_atr_multiplier
        if direction == "buy":
            candidate = current_price - trailing_distance
            return candidate if candidate > position.sl else None
        candidate = current_price + trailing_distance
        return candidate if candidate < position.sl else None


connexion = ConnexionMT5()
