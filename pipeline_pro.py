"""Pipeline professionnel intégré — sections 7 à 23."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from apprentissage import learning_manager
from config import STRATEGY
from contexte import MarketSnapshot, context_tracker
from etat import etat
from indicateurs import SignalTechnique, indicateurs
from liquidite import liquidity_mapper
from logger import log_info
from machine_etats import TradingState, state_machine
from news import filtre_news
from regime import regime_detector
from rejection_journal import rejection_journal
from risque import gestion_risque
from scoring_pro import ProScoreBreakdown, pro_scorer
from sessions import session_detector
from smc import smc_analyzer
from volume_validation import volume_validator


@dataclass
class ProSignalBundle:
    signal: SignalTechnique
    pro_score: ProScoreBreakdown
    session_label: str
    regime_label: str
    smc_summary: str
    structure_hash: str
    setup_fingerprint: str
    signal_fingerprint: str
    liquidity_target: float | None
    swing_high: float = 0.0
    swing_low: float = 0.0
    relative_volume: float | None = None


class ProfessionalPipeline:
    """Orchestre la machine à états et les filtres professionnels."""

    def __init__(self):
        self._register_handlers()

    @staticmethod
    def _blocked_by_window() -> bool:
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

    def _register_handlers(self) -> None:
        state_machine.register(TradingState.MARKET_ANALYSIS, self._stage_market_analysis)
        state_machine.register(TradingState.MARKET_REGIME_DETECTION, self._stage_regime)
        state_machine.register(TradingState.SMC_ANALYSIS, self._stage_smc)
        state_machine.register(TradingState.CONTEXT_VALIDATION, self._stage_context)
        state_machine.register(TradingState.SETUP_DETECTION, self._stage_setup)
        state_machine.register(TradingState.SIGNAL_SCORING, self._stage_scoring)
        state_machine.register(TradingState.ENTRY_CONFIRMATION, self._stage_confirmation)

    def _reject(self, ctx: dict, stage: str, filter_name: str, reason: str, symbol: str = "XAUUSD") -> None:
        rejection_journal.record(
            symbol=symbol,
            stage=stage,
            filter_name=filter_name,
            reason=reason,
            score=ctx.get("legacy_score"),
            pro_score=ctx.get("pro_score_total"),
            regime=ctx.get("regime_label", ""),
            session=ctx.get("session_label", ""),
            direction=ctx.get("direction", ""),
        )
        state_machine.reject(stage, reason)

    def _stage_market_analysis(self, ctx: dict) -> dict | None:
        state = etat.snapshot()
        if not state.bot_active or not state.mt5_connected:
            return None
        session = session_detector.detect()
        ctx["session"] = session
        ctx["session_label"] = session.label
        if STRATEGY.enable_session_filter and not session_detector.allows_trading(session, STRATEGY.min_session_activity):
            self._reject(ctx, "MARKET_ANALYSIS", "session", session.reason)
            return None
        if not filtre_news.peut_trader():
            self._reject(ctx, "MARKET_ANALYSIS", "news", filtre_news.last_block_reason)
            return None
        if state.latency_ms is not None and STRATEGY.enable_latency_guard and state.latency_ms > STRATEGY.max_latency_ms:
            self._reject(ctx, "MARKET_ANALYSIS", "latency", f"{state.latency_ms:.0f}ms")
            return None
        return ctx

    def _stage_regime(self, ctx: dict) -> dict | None:
        connexion = ctx["connexion"]
        symbol = ctx["symbol"]
        count = max(STRATEGY.regime_atr_baseline_period + STRATEGY.regime_adx_period * 3, 120)
        df = connexion.get_rates(symbol, STRATEGY.regime_timeframe, count)
        regime = regime_detector.detect(df) if df is not None else {"label": "UNKNOWN", "is_tradeable": False, "reason": "no_data"}
        ctx["regime"] = regime
        ctx["regime_label"] = regime.get("label", "UNKNOWN")
        etat.set_regime(symbol, regime)
        if STRATEGY.enable_regime_filter and not regime.get("is_tradeable", False):
            self._reject(ctx, "MARKET_REGIME_DETECTION", "regime", regime.get("reason", ""), symbol=symbol)
            return None
        return ctx

    def _stage_smc(self, ctx: dict) -> dict | None:
        connexion = ctx["connexion"]
        symbol = ctx["symbol"]
        df = connexion.get_rates(symbol, STRATEGY.scalp_timeframe_confirm, 120)
        smc = smc_analyzer.analyze(df if df is not None else None)
        tick = connexion.get_tick(symbol)
        current_price = float(tick["bid"]) if tick else 0.0
        liquidity = liquidity_mapper.build(symbol, df, smc, current_price)
        ctx["smc"] = smc
        ctx["liquidity"] = liquidity
        ctx["smc_df"] = df
        return ctx

    def _stage_context(self, ctx: dict) -> dict | None:
        symbol = ctx["symbol"]
        smc = ctx["smc"]
        df = ctx.get("smc_df")
        swing_high = float(df["high"].tail(20).max()) if df is not None and len(df) else 0.0
        swing_low = float(df["low"].tail(20).min()) if df is not None and len(df) else 0.0
        structure_hash = context_tracker.build_structure_hash(
            swing_high,
            swing_low,
            smc.bos,
            smc.choch,
            smc.trend,
        )
        ctx["structure_hash"] = structure_hash
        ctx["swing_high"] = swing_high
        ctx["swing_low"] = swing_low
        return ctx

    def _stage_setup(self, ctx: dict) -> dict | None:
        connexion = ctx["connexion"]
        symbol = ctx["symbol"]
        allowed, reason = gestion_risque.can_open_new_position(symbol)
        if not allowed:
            self._reject(ctx, "SETUP_DETECTION", reason, reason, symbol=symbol)
            return None

        h1_bias = indicateurs.compute_h1_bias(connexion, symbol)
        ctx["h1_bias"] = h1_bias
        if h1_bias is not None:
            etat.set_h1_bias(symbol, h1_bias)

        signal = indicateurs.analyse_scalping(connexion, symbol)
        if signal is None:
            setup_state = indicateurs.last_setup_state(symbol)
            self._reject(ctx, "SETUP_DETECTION", "setup", setup_state.get("reason", "no_signal"), symbol=symbol)
            return None

        if h1_bias is not None and STRATEGY.enable_h1_bias_filter:
            bias = str(h1_bias.get("bias", "NEUTRAL")).upper()
            if bias != "NEUTRAL" and bias != signal.direction.upper():
                self._reject(ctx, "SETUP_DETECTION", "h1_bias", f"bias={bias}", symbol=symbol)
                return None

        setup_fingerprint = context_tracker.build_setup_fingerprint(
            symbol,
            signal.direction,
            "ema_pullback",
            signal.pullback_depth_pips,
            ctx["structure_hash"],
        )
        signal_fingerprint = context_tracker.build_signal_fingerprint(
            symbol,
            signal.direction,
            setup_fingerprint,
            signal.entry_price,
        )
        ok, block_reason = context_tracker.validate_entry(symbol, signal_fingerprint, setup_fingerprint, ctx["structure_hash"])
        if not ok:
            self._reject(ctx, "CONTEXT_VALIDATION", block_reason, block_reason, symbol=symbol)
            return None

        ctx["signal"] = signal
        ctx["direction"] = signal.direction
        ctx["legacy_score"] = signal.score
        ctx["setup_fingerprint"] = setup_fingerprint
        ctx["signal_fingerprint"] = signal_fingerprint
        signal.regime_label = ctx.get("regime_label", "")
        return ctx

    def _stage_scoring(self, ctx: dict) -> dict | None:
        signal: SignalTechnique = ctx["signal"]
        symbol = ctx["symbol"]
        smc = ctx["smc"]
        liquidity = ctx["liquidity"]
        session = ctx["session"]
        h1_bias = str((ctx.get("h1_bias") or {}).get("bias", ""))

        df = ctx.get("smc_df")
        breakout = float(df["high"].iloc[-2]) if signal.direction == "buy" and df is not None and len(df) > 2 else None
        if signal.direction == "sell" and df is not None and len(df) > 2:
            breakout = float(df["low"].iloc[-2])
        volume = volume_validator.validate(df, signal.direction, breakout_level=breakout, min_relative=STRATEGY.min_relative_volume)
        if STRATEGY.enable_volume_filter and not volume.is_valid:
            self._reject(ctx, "SIGNAL_SCORING", "volume", volume.reason, symbol=symbol)
            return None

        setup_stats = learning_manager.get_setup_stats("ema_pullback")
        win_rate = setup_stats.get("win_rate") if setup_stats else None
        pro_score = pro_scorer.score(
            signal,
            smc,
            liquidity,
            volume,
            session,
            ctx.get("regime_label", ""),
            h1_bias,
            setup_win_rate=win_rate,
        )
        ctx["pro_score"] = pro_score
        ctx["pro_score_total"] = pro_score.total
        ctx["volume_validation"] = volume
        signal.volume_validation = volume
        signal.relative_volume = volume.relative_volume
        signal.score = pro_score.total
        if not pro_score.is_tradeable:
            self._reject(
                ctx,
                "SIGNAL_SCORING",
                "pro_score",
                f"{pro_score.total:.1f}<{STRATEGY.pro_min_score:.1f}",
                symbol=symbol,
            )
            return None
        return ctx

    def _stage_confirmation(self, ctx: dict) -> ProSignalBundle | None:
        signal: SignalTechnique = ctx["signal"]
        pro_score: ProScoreBreakdown = ctx["pro_score"]
        liquidity = ctx["liquidity"]
        target = liquidity.nearest_target.level if liquidity.nearest_target else None
        bundle = ProSignalBundle(
            signal=signal,
            pro_score=pro_score,
            session_label=ctx["session_label"],
            regime_label=ctx.get("regime_label", ""),
            smc_summary=ctx["smc"].summary,
            structure_hash=ctx["structure_hash"],
            setup_fingerprint=ctx["setup_fingerprint"],
            signal_fingerprint=ctx["signal_fingerprint"],
            liquidity_target=target,
            swing_high=float(ctx.get("swing_high", 0.0) or 0.0),
            swing_low=float(ctx.get("swing_low", 0.0) or 0.0),
            relative_volume=getattr(signal, "relative_volume", None),
        )
        ctx["result"] = bundle
        return bundle

    def analyse_symbol(self, connexion, symbol: str) -> ProSignalBundle | None:
        ctx = {"connexion": connexion, "symbol": symbol}
        for stage in [
            TradingState.MARKET_ANALYSIS,
            TradingState.MARKET_REGIME_DETECTION,
            TradingState.SMC_ANALYSIS,
            TradingState.CONTEXT_VALIDATION,
            TradingState.SETUP_DETECTION,
            TradingState.SIGNAL_SCORING,
            TradingState.ENTRY_CONFIRMATION,
        ]:
            state_machine.advance(stage)
            handler = state_machine._handlers.get(stage)
            if handler is None:
                return None
            result = handler(ctx)
            if result is None:
                return None
            if isinstance(result, ProSignalBundle):
                return result
        return ctx.get("result")

    def analyse(self, connexion) -> Optional[SignalTechnique]:
        now = datetime.now(timezone.utc)
        if not (STRATEGY.trading_start_hour_utc <= now.hour < STRATEGY.trading_end_hour_utc):
            return None
        if self._blocked_by_window():
            return None

        candidates: list[ProSignalBundle] = []
        for symbol in STRATEGY.symbols:
            state_machine.reset()
            bundle = self.analyse_symbol(connexion, symbol)
            if bundle is None:
                etat.set_signal(symbol, f"blocked:pro:{state_machine.last_rejection}")
                continue
            candidates.append(bundle)
            etat.set_signal(symbol, f"{bundle.signal.direction}:pro:score={bundle.pro_score.total:.1f}")

        if not candidates:
            return None

        best = max(candidates, key=lambda item: item.pro_score.total)
        signal = best.signal
        signal.session_label = best.session_label
        signal.regime_label = best.regime_label
        signal.score = best.pro_score.total
        log_info(
            "PipelinePro",
            f"Signal {signal.direction} {signal.symbol} pro_score={best.pro_score.total:.1f} "
            f"smc={best.smc_summary}",
        )
        signal.pro_metadata = {
            "pro_score_breakdown": best.pro_score,
            "structure_hash": best.structure_hash,
            "setup_fingerprint": best.setup_fingerprint,
            "signal_fingerprint": best.signal_fingerprint,
            "liquidity_target": best.liquidity_target,
            "smc_summary": best.smc_summary,
            "swing_high": best.swing_high,
            "swing_low": best.swing_low,
            "relative_volume": best.relative_volume,
        }
        return signal

    def record_opened_trade(self, signal: SignalTechnique) -> None:
        meta = getattr(signal, "pro_metadata", {}) or {}
        snapshot = MarketSnapshot(
            symbol=signal.symbol,
            direction=signal.direction,
            setup_type="ema_pullback",
            structure_hash=meta.get("structure_hash", ""),
            setup_fingerprint=meta.get("setup_fingerprint", ""),
            signal_fingerprint=meta.get("signal_fingerprint", ""),
            swing_high=float(meta.get("swing_high", 0.0) or 0.0),
            swing_low=float(meta.get("swing_low", 0.0) or 0.0),
            bos="bos=True" in str(meta.get("smc_summary", "")),
            choch="choch=True" in str(meta.get("smc_summary", "")),
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )
        context_tracker.record_trade_context(snapshot)

    def record_closed_trade(self, trade_data: dict) -> None:
        symbol = trade_data.get("symbol", "")
        profit = float(trade_data.get("profit", 0.0) or 0.0)
        if profit < 0:
            setup_fp = trade_data.get("setup_fingerprint", "")
            if setup_fp:
                context_tracker.invalidate_setup(symbol, setup_fp, trade_data.get("reason", "loss"))


pipeline_pro = ProfessionalPipeline()
