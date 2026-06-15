from __future__ import annotations

import importlib
import time
from dataclasses import dataclass
from typing import Any, Optional

from config import MT5, STRATEGY
from logger import log_critical, log_debug, log_info


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    tick_value: float
    tick_size: float
    contract_size: float
    digits: int
    point: float
    pip_size: float
    pip_factor: float
    pip_value_per_lot: float
    loaded_at: float


_CACHE_TTL_SECONDS = 3600
_spec_cache: dict[str, SymbolSpec] = {}


def _resolve_api():
    module = importlib.import_module(MT5.module)
    if hasattr(module, "MetaTrader5"):
        return module.MetaTrader5()
    return module


def _direct_symbol_info(symbol: str):
    api = _resolve_api()
    try:
        if hasattr(api, "symbol_select"):
            api.symbol_select(symbol, True)
    except Exception:
        pass
    return api.symbol_info(symbol)


def _read_float(symbol_info: Any, *names: str, default: float = 0.0) -> float:
    for name in names:
        value = getattr(symbol_info, name, None)
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return default


def _build_spec(symbol: str, symbol_info: Any) -> SymbolSpec:
    if symbol_info is None:
        raise RuntimeError(f"symbol_info({symbol}) indisponible: impossible de calculer la valeur pip dynamique")

    tick_value = _read_float(symbol_info, "trade_tick_value", "trade_tick_value_profit", "trade_tick_value_loss")
    tick_size = _read_float(symbol_info, "trade_tick_size", "point")
    contract_size = _read_float(symbol_info, "trade_contract_size")
    point = _read_float(symbol_info, "point", default=tick_size)
    digits = int(getattr(symbol_info, "digits", 0) or 0)

    if tick_value <= 0:
        raise RuntimeError(f"{symbol}: trade_tick_value invalide ({tick_value})")
    if tick_size <= 0:
        raise RuntimeError(f"{symbol}: trade_tick_size invalide ({tick_size})")

    pip_size = tick_size
    pip_factor = 1.0 / pip_size
    pip_value_per_lot = (pip_size / tick_size) * tick_value

    expected_point = 10 ** (-digits) if digits > 0 else 0.0
    if expected_point and abs(point - expected_point) > max(expected_point, point) * 0.01:
        log_debug(
            "SymbolSpec",
            f"{symbol} point/digits atypique: point={point} expected_from_digits={expected_point} digits={digits}",
        )

    spec = SymbolSpec(
        symbol=symbol,
        tick_value=tick_value,
        tick_size=tick_size,
        contract_size=contract_size,
        digits=digits,
        point=point,
        pip_size=pip_size,
        pip_factor=pip_factor,
        pip_value_per_lot=pip_value_per_lot,
        loaded_at=time.time(),
    )
    log_info(
        "SymbolSpec",
        f"{symbol} tick_value={tick_value} tick_size={tick_size} contract_size={contract_size} "
        f"digits={digits} pip_size={pip_size} pip_factor={pip_factor} pip_value_per_lot={pip_value_per_lot}",
    )
    return spec


def get_symbol_spec(symbol: str, symbol_info: Optional[Any] = None, force_refresh: bool = False) -> SymbolSpec:
    key = symbol.upper()
    now = time.time()
    cached = _spec_cache.get(key)
    if not force_refresh and cached is not None and now - cached.loaded_at < _CACHE_TTL_SECONDS:
        log_debug("SymbolSpec", f"cache hit : {key} pip_value_per_lot={cached.pip_value_per_lot}")
        return cached

    info = symbol_info if symbol_info is not None else _direct_symbol_info(symbol)
    spec = _build_spec(symbol, info)
    _spec_cache[key] = spec
    return spec


def get_pip_value_per_lot(symbol: str) -> float:
    return get_symbol_spec(symbol).pip_value_per_lot


def get_pip_factor(symbol: str, symbol_info: Optional[Any] = None) -> float:
    return get_symbol_spec(symbol, symbol_info=symbol_info).pip_factor


def validate_expected_pip_values(symbols: list[str], symbol_info_provider=None) -> tuple[bool, str]:
    expected_xau = float(STRATEGY.expected_pip_value_xauusd or 0.0)
    if expected_xau <= 0:
        return True, "verification_pip_value_desactivee"

    for symbol in symbols:
        if "XAU" not in symbol.upper():
            continue
        symbol_info = symbol_info_provider(symbol) if symbol_info_provider else None
        actual = get_symbol_spec(symbol, symbol_info=symbol_info, force_refresh=True).pip_value_per_lot
        diff_ratio = abs(actual - expected_xau) / expected_xau
        if diff_ratio > 0.10:
            message = (
                f"{symbol}: pip_value_per_lot calcule={actual:.6f}, attendu={expected_xau:.6f}, "
                f"ecart={diff_ratio:.1%}"
            )
            if STRATEGY.allow_pip_value_mismatch:
                log_critical("SymbolSpec", f"ALERTE non bloquante: {message}")
                return True, message
            log_critical("SymbolSpec", f"Demarrage bloque: {message}")
            return False, message
    return True, "pip_value_ok"
