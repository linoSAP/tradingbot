from datetime import datetime, timezone
from typing import Optional

from config import STRATEGY
from etat import etat
from indicateurs import SignalTechnique, indicateurs
from pipeline_pro import pipeline_pro
from logger import log_debug, log_info
from news import filtre_news
from regime import regime_detector
from risque import gestion_risque
from telegram_bot import telegram_bot


class StrategieScalping:
    def __init__(self):
        self._last_regime_label_by_symbol: dict[str, str] = {}

    @staticmethod
    def _float_value(value, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _log_regime(self, symbol: str, regime: dict) -> None:
        label = regime.get("label", "UNKNOWN")
        adx = self._float_value(regime.get("adx"))
        atr_ratio = self._float_value(regime.get("atr_ratio"))
        is_tradeable = bool(regime.get("is_tradeable", False))
        reason = regime.get("reason", "")
        log_info(
            "Regime",
            f'{symbol} label={label} adx={adx:.1f} atr_ratio={atr_ratio:.2f} '
            f'is_tradeable={is_tradeable} reason="{reason}"',
        )

    def _log_h1_bias(self, symbol: str, h1_bias: Optional[dict]) -> None:
        if h1_bias is None:
            log_info("H1Bias", f"{symbol} bias=DISABLED ema=0.00000 h1_close=0.00000 distance_pips=0.0")
            return
        bias = h1_bias.get("bias", "UNKNOWN")
        ema = self._float_value(h1_bias.get("ema"))
        h1_close = self._float_value(h1_bias.get("h1_close", h1_bias.get("price")))
        distance_pips = self._float_value(h1_bias.get("distance_pips"))
        reason = h1_bias.get("reason", "")
        log_info(
            "H1Bias",
            f'{symbol} bias={bias} ema={ema:.5f} h1_close={h1_close:.5f} '
            f'distance_pips={distance_pips:.1f} reason="{reason}"',
        )

    def _format_setup_state(self, setup_state: Optional[dict]) -> str:
        if not setup_state:
            return "N/A"
        status = str(setup_state.get("status", "N/A"))
        reason = str(setup_state.get("reason", "") or "")
        if status == "OK":
            return "OK"
        if status == "REJETÉ":
            return f"REJETE({reason})" if reason else "REJETE"
        return status

    def _record_scan_summary(
        self,
        summaries: dict[str, dict],
        symbol: str,
        regime: Optional[dict],
        h1_bias: Optional[dict],
        setup: str,
        score: Optional[float] = None,
        decision: Optional[str] = None,
    ) -> None:
        summaries[symbol] = {
            "regime": regime.get("label", "N/A") if regime else "N/A",
            "bias": h1_bias.get("bias", "N/A") if h1_bias else "N/A",
            "setup": setup,
            "score": score,
            "decision": decision,
        }

    def _log_scan_summaries(self, summaries: dict[str, dict]) -> None:
        for symbol in STRATEGY.symbols:
            summary = summaries.get(symbol)
            if not summary:
                continue
            score = summary.get("score")
            score_text = f"{score:.1f}" if isinstance(score, (int, float)) else "N/A"
            message = (
                f"{symbol} regime={summary['regime']} bias={summary['bias']} "
                f"setup={summary['setup']} score={score_text}"
            )
            if summary.get("decision"):
                message = f"{message} decision={summary['decision']}"
            log_debug("Scan", message)

    def _blocked_by_window(self) -> bool:
        now = datetime.now(timezone.utc)
        current_minutes = now.hour * 60 + now.minute
        for window in STRATEGY.blocked_utc_windows:
            try:
                start_raw, end_raw = window.split("-", 1)
                start_h, start_m = [int(part) for part in start_raw.split(":", 1)]
                end_h, end_m = [int(part) for part in end_raw.split(":", 1)]
            except Exception:
                continue
            start_minutes = start_h * 60 + start_m
            end_minutes = end_h * 60 + end_m
            if start_minutes <= current_minutes <= end_minutes:
                return True
        return False

    def _min_signal_score(self, symbol: str) -> float:
        return STRATEGY.min_signal_score_gold if "XAU" in symbol else STRATEGY.min_signal_score_fx

    def _in_trading_window(self) -> bool:
        now = datetime.now(timezone.utc)
        return STRATEGY.trading_start_hour_utc <= now.hour < STRATEGY.trading_end_hour_utc

    def analyser(self, connexion) -> Optional[SignalTechnique]:
        if STRATEGY.enable_pro_pipeline:
            return pipeline_pro.analyse(connexion)

        state = etat.snapshot()
        if not state.bot_active or not state.mt5_connected:
            return None
        if not self._in_trading_window():
            return None
        if self._blocked_by_window():
            return None
        if not filtre_news.peut_trader():
            for symbol in STRATEGY.symbols:
                etat.set_signal(symbol, f"blocked:news:{filtre_news.last_block_reason}")
            return None
        if state.latency_ms is not None and STRATEGY.enable_latency_guard and state.latency_ms > STRATEGY.max_latency_ms:
            return None

        candidates: list[SignalTechnique] = []
        scan_summaries: dict[str, dict] = {}
        for symbol in STRATEGY.symbols:
            regime = self._detect_regime(connexion, symbol)
            if regime is not None:
                etat.set_regime(symbol, regime)
                self._log_regime(symbol, regime)
                previous_label = self._last_regime_label_by_symbol.get(symbol)
                current_label = regime.get("label", "UNKNOWN")
                if previous_label and previous_label != current_label:
                    telegram_bot.notify(f"REGIME {symbol}: {previous_label} -> {current_label} ({regime.get('reason', '')})")
                self._last_regime_label_by_symbol[symbol] = current_label

            h1_bias = self._compute_h1_bias(connexion, symbol)
            if h1_bias is not None:
                etat.set_h1_bias(symbol, h1_bias)
            self._log_h1_bias(symbol, h1_bias)

            if regime is not None and STRATEGY.enable_regime_filter and not regime.get("is_tradeable", False):
                reason = regime.get("reason", "")
                current_label = regime.get("label", "UNKNOWN")
                log_info("Strategie", f'Signal bloque {symbol} - regime={current_label} reason="{reason}"')
                etat.set_signal(symbol, f"blocked:regime:{current_label}")
                self._record_scan_summary(
                    scan_summaries,
                    symbol,
                    regime,
                    h1_bias,
                    "N/A",
                    decision="BLOQUE(regime)",
                )
                continue

            allowed, reason = gestion_risque.can_open_new_position(symbol)
            if not allowed:
                etat.set_signal(symbol, f"blocked:{reason}")
                self._record_scan_summary(
                    scan_summaries,
                    symbol,
                    regime,
                    h1_bias,
                    "N/A",
                    decision=f"BLOQUE({reason})",
                )
                continue
            signal = indicateurs.analyse_scalping(connexion, symbol)
            setup_state = indicateurs.last_setup_state(symbol)
            setup_summary = self._format_setup_state(setup_state)
            if signal is None:
                etat.set_signal(symbol, "no_signal")
                self._record_scan_summary(
                    scan_summaries,
                    symbol,
                    regime,
                    h1_bias,
                    setup_summary,
                )
                continue
            if h1_bias is not None:
                signal.h1_bias = h1_bias.get("bias", "")
                signal.h1_ema = float(h1_bias.get("ema", 0.0) or 0.0)
                if STRATEGY.enable_h1_bias_filter and not self._h1_allows_signal(h1_bias, signal.direction):
                    bias = h1_bias.get("bias", "UNKNOWN")
                    log_info(
                        "Strategie",
                        f"Signal bloque {symbol} - biais H1={bias} incompatible avec direction={signal.direction}",
                    )
                    etat.set_signal(symbol, f"blocked:h1_bias:{bias}")
                    self._record_scan_summary(
                        scan_summaries,
                        symbol,
                        regime,
                        h1_bias,
                        setup_summary,
                        score=signal.score,
                        decision="BLOQUE(biais_H1)",
                    )
                    continue
            if regime is not None:
                signal.regime_label = regime.get("label", "")
            etat.set_signal(symbol, f"{signal.direction}:{signal.reason}:score={signal.score:.1f}")
            self._record_scan_summary(
                scan_summaries,
                symbol,
                regime,
                h1_bias,
                setup_summary,
                score=signal.score,
                decision="CANDIDAT",
            )
            candidates.append(signal)

        if not candidates:
            self._log_scan_summaries(scan_summaries)
            return None

        best_signal = max(candidates, key=lambda candidate: candidate.score)
        min_score = self._min_signal_score(best_signal.symbol)
        if best_signal.score < min_score:
            etat.set_signal(best_signal.symbol, f"blocked:low_score:{best_signal.score:.1f}")
            existing = scan_summaries.get(best_signal.symbol, {})
            existing["decision"] = f"REJETE(score<{min_score:.1f})"
            scan_summaries[best_signal.symbol] = existing
            self._log_scan_summaries(scan_summaries)
            return None
        existing = scan_summaries.get(best_signal.symbol, {})
        existing["decision"] = "OK"
        scan_summaries[best_signal.symbol] = existing
        log_info(
            "Strategie",
            f"Signal {best_signal.direction} {best_signal.symbol} {best_signal.reason} "
            f"score={best_signal.score:.1f} v1={best_signal.score_v1:.1f} v2={best_signal.score_v2:.1f}",
        )
        self._log_scan_summaries(scan_summaries)
        return best_signal

    def _detect_regime(self, connexion, symbol: str) -> Optional[dict]:
        count = max(STRATEGY.regime_atr_baseline_period + STRATEGY.regime_adx_period * 3, 120)
        df = connexion.get_rates(symbol, STRATEGY.regime_timeframe, count)
        if df is None:
            return {
                "label": "UNKNOWN",
                "adx": 0.0,
                "atr_current": 0.0,
                "atr_baseline": 0.0,
                "atr_ratio": 0.0,
                "is_tradeable": False,
                "reason": "donnees_regime_indisponibles",
            }
        return regime_detector.detect(df)

    def _compute_h1_bias(self, connexion, symbol: str) -> Optional[dict]:
        if not STRATEGY.enable_h1_bias_filter:
            return None
        return indicateurs.compute_h1_bias(connexion, symbol)

    def _h1_allows_signal(self, h1_bias: dict, direction: str) -> bool:
        bias = str(h1_bias.get("bias", "NEUTRAL")).upper()
        if bias == "NEUTRAL":
            return False
        return bias == direction.upper()


strategie = StrategieScalping()
