#!/usr/bin/env python3

import fcntl
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from typing import Optional

from config import ACCOUNT_KEY, ACCOUNT_KIND, MT5, STRATEGY, runtime_file, validate_environment
from connexion import connexion
from etat import etat
from journal import journal
from logger import log_error, log_info
from market_specs import get_pip_factor, validate_expected_pip_values
from rapports import rapports
from risque import gestion_risque
from strategie import strategie
from telegram_bot import telegram_bot
from pipeline_pro import pipeline_pro

from modes import mode_manager
from friction import friction_manager
from validation import validation_manager, ValidationPhase
from guardians import safety_guardian
from apprentissage import learning_manager
from web_server import web_server


class SingleInstanceLock:
    def __init__(self, path: str):
        self.path = path
        self.handle = None

    def acquire(self) -> bool:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.handle = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.handle.seek(0)
            owner_pid = self.handle.read().strip() or "inconnu"
            log_error("Main", f"Une autre instance du bot semble deja active (pid={owner_pid})")
            self.handle.close()
            self.handle = None
            return False
        self.handle.seek(0)
        self.handle.truncate()
        self.handle.write(str(os.getpid()))
        self.handle.flush()
        return True

    def release(self):
        if self.handle is None:
            return
        try:
            self.handle.seek(0)
            self.handle.truncate()
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None


class TradingBotApp:
    def __init__(self):
        self.running = True
        self.last_scan_ts = 0.0
        self.last_sync_ts = 0.0
        self.known_open_tickets = set()
        self.recorded_closed_tickets = set()
        self.open_trade_contexts = {}
        self.instance_lock = SingleInstanceLock("runtime/trading-bot.lock")
        self.session_start_at = self._load_session_start_at()

    def _load_session_start_at(self) -> Optional[datetime]:
        try:
            with open(runtime_file("trading_session.json"), "r", encoding="utf-8") as handle:
                session = json.load(handle)
            started_at = session.get("started_at_utc")
            return datetime.fromisoformat(started_at) if started_at else None
        except Exception:
            return None

    def validate_config(self) -> bool:
        missing = validate_environment()
        if missing:
            log_error("Main", f"Variables .env manquantes: {', '.join(missing)}")
            return False
        return True

    def initialize(self) -> bool:
        if not self.instance_lock.acquire():
            return False
        if not self.validate_config():
            self.instance_lock.release()
            return False
        if not connexion.initialize():
            self.instance_lock.release()
            return False
        pip_ok, pip_reason = validate_expected_pip_values(STRATEGY.symbols, symbol_info_provider=connexion.symbol_info)
        if not pip_ok:
            log_error("Main", f"Verification pip value echouee: {pip_reason}")
            self.instance_lock.release()
            return False

        # Initialiser les garde-fous avec le capital actuel
        state = etat.snapshot()
        self._ensure_trading_session(state.account_balance, state.account_equity)
        safety_guardian.initialize(state.account_balance)

        # Démarrer le serveur web
        web_server.attach_engine(self)
        web_server.start()

        etat.mark_started()
        telegram_bot.attach_engine(self)
        telegram_bot.start()
        rapports.start()  # Démarre les rapports périodiques
        self.recorded_closed_tickets = journal.recorded_tickets()
        connexion.sync_state_positions()
        self.known_open_tickets = {position.ticket for position in etat.snapshot().open_positions}
        self.reconcile_closed_trades(reason="startup_reconcile", notify=False, max_new=1)
        symbols_str = ", ".join(STRATEGY.symbols)

        pipeline_mode = "pro" if STRATEGY.enable_pro_pipeline else "legacy"
        mode_info = f"Mode: {pipeline_mode}"
        validation_info = f"Validation: {validation_manager.current_phase.value}"
        learning_summary = learning_manager.get_learning_summary().get("controls", {})
        telegram_bot.notify(
            f"Bot de scalping XAU/USD demarre. Symboles: {symbols_str}\n"
            f"Compte: {ACCOUNT_KIND} {MT5.login} ({MT5.server})\n"
            f"{mode_info} | {validation_info}\n"
            f"Learning: sizing={learning_summary.get('learning_affect_sizing')} "
            f"rr={learning_summary.get('learning_affect_rr')} "
            f"trades={learning_summary.get('eligible_trades')}"
        )
        log_info("Main", f"Application initialisee - {mode_info}, Validation: {validation_manager.current_phase.value}")
        return True

    def _ensure_trading_session(self, balance: float, equity: float):
        path = runtime_file("trading_session.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            self.session_start_at = self._load_session_start_at()
            return
        now = datetime.now(timezone.utc)
        session = {
            "account_key": ACCOUNT_KEY,
            "account_kind": ACCOUNT_KIND,
            "login": MT5.login,
            "server": MT5.server,
            "started_at_utc": now.isoformat(),
            "initial_balance": round(float(balance or 0.0), 2),
            "initial_equity": round(float(equity or balance or 0.0), 2),
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(session, handle, indent=2)
        self.session_start_at = now

    def shutdown(self):
        self.running = False
        etat.mark_stopped()
        try:
            self.reconcile_closed_trades(reason="shutdown_reconcile", notify=True, max_new=1)
        except Exception as exc:
            log_error("Main", f"Erreur reconciliation fermeture: {exc}")
        try:
            telegram_bot.notify("Arret du bot en cours.")
        except Exception:
            pass
        telegram_bot.stop()
        rapports.stop()  # Arrête les rapports périodiques
        connexion.shutdown()
        self.instance_lock.release()
        log_info("Main", "Arret propre termine")

    def handle_signal(self, signum, frame):
        log_info("Main", f"Signal recu {signum}, extinction")
        self.running = False

    def update_latency_if_enabled(self):
        if not STRATEGY.enable_latency_guard:
            return
        try:
            result = subprocess.run(
                ["ping", "-c", "1", "-W", "2", STRATEGY.latency_target_host],
                capture_output=True,
                text=True,
                timeout=4,
            )
            latency_ms: Optional[float] = None
            for token in result.stdout.split():
                if token.startswith("time="):
                    latency_ms = float(token.split("=")[1])
                    break
            etat.set_latency(latency_ms)
        except Exception:
            etat.set_latency(None)

    def _trade_mode_label(self) -> str:
        return "pro" if STRATEGY.enable_pro_pipeline else "legacy"

    def _effective_min_score(self, symbol: str) -> float:
        if STRATEGY.enable_pro_pipeline:
            return STRATEGY.pro_min_score
        base = STRATEGY.min_signal_score_gold if "XAU" in symbol else STRATEGY.min_signal_score_fx
        return learning_manager.get_effective_min_signal_score(base)

    def _build_trade_context(self, signal_data, volume: float, target_rr: float, estimated_risk: float) -> dict:
        mode = self._trade_mode_label()
        context = {
            "setup_score": round(signal_data.score, 2),
            "atr_pips_entry": round(signal_data.atr_pips, 2),
            "spread_pips_entry": round(signal_data.spread_pips, 2),
            "spread_atr_ratio_entry": round(signal_data.spread_atr_ratio, 4),
            "pullback_depth_pips": round(signal_data.pullback_depth_pips, 2),
            "entry_body_pips": round(signal_data.entry_body_pips, 2),
            "score_detail_trend": round(signal_data.score_detail_trend, 4),
            "score_detail_slope": round(signal_data.score_detail_slope, 4),
            "score_detail_pullback": round(signal_data.score_detail_pullback, 4),
            "score_detail_body": round(signal_data.score_detail_body, 4),
            "score_detail_rsi": round(signal_data.score_detail_rsi, 4),
            "score_detail_spread": round(signal_data.score_detail_spread, 4),
            "score_detail_extension": round(signal_data.score_detail_extension, 4),
            "score_v1": round(signal_data.score_v1, 2),
            "score_v2": round(signal_data.score_v2, 2),
            "stop_atr_pips": round(signal_data.stop_atr_pips, 2),
            "stop_structural_pips": round(signal_data.stop_structural_pips, 2),
            "stop_final_pips": round(signal_data.stop_final_pips, 2),
            "stop_justification": getattr(signal_data, "stop_justification", ""),
            "regime_label": signal_data.regime_label,
            "h1_bias": signal_data.h1_bias,
            "h1_ema": round(signal_data.h1_ema, 5),
            "timeframe": signal_data.timeframe,
            "session_label": signal_data.session_label,
            "mode": mode,
            "setup_type": "ema_pullback",
            "trade_context": validation_manager.current_phase.value,
            "is_real_order": True,
            "exit_mode": STRATEGY.exit_mode,
            "target_rr": round(target_rr, 3),
            "risk_percent_estimated": round(estimated_risk, 3),
            "opened_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        pro_meta = getattr(signal_data, "pro_metadata", None) or {}
        if pro_meta:
            breakdown = pro_meta.get("pro_score_breakdown")
            context.update(
                {
                    "pro_score": round(signal_data.score, 2),
                    "structure_hash": pro_meta.get("structure_hash", ""),
                    "setup_fingerprint": pro_meta.get("setup_fingerprint", ""),
                    "signal_fingerprint": pro_meta.get("signal_fingerprint", ""),
                    "liquidity_target": pro_meta.get("liquidity_target", ""),
                    "smc_summary": pro_meta.get("smc_summary", ""),
                }
            )
            if breakdown is not None:
                context.update(
                    {
                        "pro_score_trend": breakdown.trend,
                        "pro_score_structure": breakdown.structure,
                        "pro_score_volatility": breakdown.volatility,
                        "pro_score_liquidity": breakdown.liquidity,
                        "pro_score_momentum": breakdown.momentum,
                        "pro_score_volume": breakdown.volume,
                        "pro_score_mtf": breakdown.mtf_alignment,
                        "pro_score_smc": breakdown.smc_context,
                        "pro_score_stats": breakdown.statistical_quality,
                    }
                )
            smc_summary = str(pro_meta.get("smc_summary", ""))
            context["smc_bos"] = "bos=True" in smc_summary
            context["smc_choch"] = "choch=True" in smc_summary
            context["smc_fvg_count"] = self._extract_smc_count(smc_summary, "fvg=")
            context["smc_order_block"] = self._extract_smc_count(smc_summary, "ob=")
            context["relative_volume"] = pro_meta.get("relative_volume", "")
        return context

    @staticmethod
    def _extract_smc_count(summary: str, prefix: str) -> int:
        try:
            fragment = summary.split(prefix, 1)[1]
            return int(fragment.split()[0])
        except Exception:
            return 0

    def open_signal_trade(self, signal_data) -> bool:
        """Ouvre un trade après vérification de tous les garde-fous et conditions."""
        symbol_info = connexion.symbol_info(signal_data.symbol)
        if symbol_info is None:
            return False

        state = etat.snapshot()
        capital_profile = gestion_risque.capital_profile(state.account_equity)

        max_positions_total = min(STRATEGY.max_positions_total, capital_profile.max_positions_total)
        max_positions_per_symbol = min(STRATEGY.max_positions_per_symbol, capital_profile.max_positions_per_symbol)

        if len(state.open_positions) >= max_positions_total:
            log_info("Main", "Trade refusé: max positions total")
            return False
        symbol_positions = [position for position in state.open_positions if position.symbol == signal_data.symbol]
        if len(symbol_positions) >= max_positions_per_symbol:
            log_info("Main", "Trade refusé: max positions symbole")
            return False

        # 1. Vérifier les garde-fous absolus
        can_trade, reason = safety_guardian.can_trade()
        if not can_trade:
            log_info("Main", f"Trade refusé par garde-fous: {reason}")
            return False

        # 2. Vérifier le spread avec les garde-fous
        spread_ok, spread_reason = safety_guardian.check_spread(
            signal_data.symbol, signal_data.spread_pips
        )
        if not spread_ok:
            log_info("Main", f"Trade refusé: {spread_reason}")
            return False
        base_max_spread = STRATEGY.max_spread_pips_gold if "XAU" in signal_data.symbol else STRATEGY.max_spread_pips_fx
        if signal_data.spread_pips > base_max_spread:
            log_info("Main", f"Trade refusé: spread {signal_data.spread_pips:.1f} > {base_max_spread:.1f}")
            return False

        # 3. Vérifier la validation progressive
        validation_ok, validation_reason = validation_manager.should_allow_trade()
        if not validation_ok:
            if validation_manager.current_phase == ValidationPhase.SHADOW:
                validation_manager.record_shadow_decision(
                    signal_data,
                    "legacy",
                    validation_reason,
                )
                log_info(
                    "Validation",
                    f"SHADOW {signal_data.symbol} {signal_data.direction} "
                    f"score={signal_data.score:.1f} v1={signal_data.score_v1:.1f} v2={signal_data.score_v2:.1f} "
                    f"{signal_data.reason}",
                )
            log_info("Main", f"Trade refusé par validation: {validation_reason}")
            return False

        # 4. Vérifier les frictions
        expected_profit_pips = abs(signal_data.take_profit - signal_data.entry_price) * get_pip_factor(signal_data.symbol, symbol_info=symbol_info)

        friction_ok, friction_reason = friction_manager.should_allow_entry(
            signal_data.symbol,
            signal_data.spread_pips,
            expected_profit_pips,
            signal_data.atr_pips,
        )
        if not friction_ok:
            log_info("Main", f"Trade refusé par frictions: {friction_reason}")
            return False

        # 5. Vérifier le score minimum
        effective_min_score = self._effective_min_score(signal_data.symbol)
        if signal_data.score < effective_min_score:
            log_info("Main", f"Score insuffisant: {signal_data.score:.1f} < {effective_min_score:.1f}")
            return False

        # 6. Ajuster le volume selon la validation réelle et l'apprentissage, sans mode dynamique
        base_volume = gestion_risque.compute_volume(
            signal_data.symbol,
            symbol_info,
            state.account_equity,
            abs(signal_data.entry_price - signal_data.stop_loss),
        )
        volume = base_volume

        # Ajuster selon la phase de validation
        volume *= validation_manager.get_position_size_multiplier()

        # Ajuster selon l'apprentissage
        volume *= learning_manager.get_effective_position_size_multiplier()
        max_volume = gestion_risque.effective_max_volume(capital_profile)
        volume = gestion_risque.normalize_volume(symbol_info, volume, max_volume=max_volume)

        stop_distance = abs(signal_data.entry_price - signal_data.stop_loss)
        base_rr = STRATEGY.single_tp_rr if STRATEGY.exit_mode == "SINGLE" else learning_manager.get_effective_rr_ratio(STRATEGY.take_profit_rr)
        pro_meta = getattr(signal_data, "pro_metadata", None) or {}
        breakdown = pro_meta.get("pro_score_breakdown")
        momentum_score = (breakdown.momentum / 10.0) if breakdown is not None else (signal_data.score_detail_rsi or 0.0)
        target_rr, tp_reason = gestion_risque.compute_adaptive_tp_rr(
            signal_data.entry_price,
            stop_distance,
            base_rr,
            liquidity_target=pro_meta.get("liquidity_target"),
            atr_pips=signal_data.atr_pips,
            momentum_score=momentum_score,
        )
        if signal_data.direction == "buy":
            stop_loss = signal_data.entry_price - stop_distance
            take_profit = signal_data.entry_price + (stop_distance * target_rr)
        else:
            stop_loss = signal_data.entry_price + stop_distance
            take_profit = signal_data.entry_price - (stop_distance * target_rr)

        effective_risk_percent = min(STRATEGY.risk_per_trade_percent, capital_profile.risk_percent)
        estimated_risk = gestion_risque.estimate_trade_risk_percent(
            signal_data.symbol,
            volume,
            state.account_equity,
            stop_distance,
            symbol_info=symbol_info,
        )
        hard_trade_risk_percent = min(effective_risk_percent, safety_guardian.limits.max_trade_loss_percent)
        broker_min_volume = getattr(symbol_info, "volume_min", 0.01) or 0.01
        is_broker_minimum = abs(float(volume) - float(broker_min_volume)) < 1e-9
        allow_minimum_overrisk = (
            STRATEGY.allow_min_volume_risk_overrun
            and is_broker_minimum
            and estimated_risk <= STRATEGY.max_min_volume_risk_percent
        )
        if estimated_risk > hard_trade_risk_percent and not allow_minimum_overrisk:
            log_info(
                "Main",
                f"Trade refusé par capital profile {capital_profile.name}: risque estime {estimated_risk:.2f}% > {hard_trade_risk_percent:.2f}%",
            )
            return False
        if estimated_risk > hard_trade_risk_percent and allow_minimum_overrisk:
            log_info(
                "Main",
                f"Trade autorise au volume minimum broker: risque estime {estimated_risk:.2f}% > {hard_trade_risk_percent:.2f}% "
                f"mais <= plafond min-volume {STRATEGY.max_min_volume_risk_percent:.2f}%",
            )

        ticket = connexion.open_trade(
            symbol=signal_data.symbol,
            direction=signal_data.direction,
            volume=volume,
            stop_loss=stop_loss,
            take_profit=take_profit,
            comment=f"scalp:{signal_data.timeframe}:{self._trade_mode_label()}",
        )
        if ticket is None:
            return False

        trade_context = self._build_trade_context(signal_data, volume, target_rr, estimated_risk)
        trade_context["tp_reason"] = tp_reason
        if pro_meta:
            pro_meta["relative_volume"] = pro_meta.get("relative_volume", "")
        self.open_trade_contexts[int(ticket)] = trade_context

        if STRATEGY.enable_pro_pipeline:
            pipeline_pro.record_opened_trade(signal_data)

        telegram_bot.notify(
            f"OPEN {signal_data.symbol} {signal_data.direction} vol={volume:.2f}\n"
            f"entry={signal_data.entry_price:.5f} sl={stop_loss:.5f} tp={take_profit:.5f}\n"
            f"{signal_data.reason} score={signal_data.score:.1f} rr={target_rr:.2f} session={signal_data.session_label}\n"
            f"Mode: {self._trade_mode_label()} | Validation: {validation_manager.current_phase.value}"
        )
        return True

    def manage_open_positions(self):
        positions = connexion.positions_get()
        for position in positions:
            decision = gestion_risque.inspect_open_position(connexion, position)
            if decision.partial_close_fraction > 0:
                volume = float(position.volume) * decision.partial_close_fraction
                partial_data = connexion.close_partial_trade(position, volume, reason=decision.partial_close_reason)
                if partial_data:
                    telegram_bot.notify(
                        f"PARTIAL {partial_data['symbol']} ticket={partial_data['ticket']} "
                        f"vol={partial_data['volume']:.2f} pnl~={partial_data['profit']:.2f} reason={partial_data['reason']}"
                    )
                    position = next(
                        (item for item in connexion.positions_get() if int(item.ticket) == int(partial_data["ticket"])),
                        position,
                    )
            if decision.new_stop_loss is not None:
                connexion.modify_position_sl_tp(position, stop_loss=decision.new_stop_loss)
            if not decision.should_close:
                continue
            trade_data = connexion.close_trade(position, reason=decision.reason)
            if trade_data:
                self.record_closed_trade_event(trade_data, notify=True)

    def sync_and_detect_closed_positions(self):
        previous = set(self.known_open_tickets)
        connexion.sync_state_positions()
        current = {position.ticket for position in etat.snapshot().open_positions}
        closed = previous - current
        for ticket in closed:
            if ticket in self.recorded_closed_tickets:
                continue
            trade_data = connexion.build_closed_trade_from_history(ticket, reason="broker_tp_sl_or_manual")
            if trade_data:
                self.record_closed_trade_event(trade_data, notify=True)
        self.known_open_tickets = current

    def record_closed_trade_event(self, trade_data: dict, notify: bool = True) -> bool:
        ticket = trade_data.get("ticket")
        if ticket is None:
            return False
        try:
            ticket = int(ticket)
        except Exception:
            return False
        if ticket in self.recorded_closed_tickets:
            return False
        trade_data.setdefault("closed_at_utc", datetime.now(timezone.utc).isoformat())
        trade_data.setdefault("trade_context", validation_manager.current_phase.value)
        trade_data.setdefault("is_real_order", True)
        if self.session_start_at is not None:
            try:
                closed_at = datetime.fromisoformat(str(trade_data["closed_at_utc"]))
                if closed_at < self.session_start_at:
                    self.recorded_closed_tickets.add(ticket)
                    log_info("Main", f"Trade ignore hors session test ticket={ticket}")
                    return False
            except Exception:
                pass
        context = self.open_trade_contexts.pop(ticket, None)
        if context:
            trade_data.update({key: value for key, value in context.items() if key != "opened_at_utc"})
            closed_at_raw = trade_data.get("closed_at_utc")
            opened_at_raw = context.get("opened_at_utc")
            if closed_at_raw and opened_at_raw:
                try:
                    closed_at = datetime.fromisoformat(closed_at_raw)
                    opened_at = datetime.fromisoformat(opened_at_raw)
                    trade_data["duration_minutes"] = round((closed_at - opened_at).total_seconds() / 60, 2)
                except Exception:
                    pass
        if STRATEGY.enable_pro_pipeline:
            pipeline_pro.record_closed_trade(trade_data)
        journal.record_closed_trade(trade_data)
        self.recorded_closed_tickets.add(ticket)
        try:
            cooldown = gestion_risque.record_closed_trade(trade_data)
            if cooldown and notify:
                telegram_bot.notify(
                    f"COOLDOWN {cooldown['symbol']}: {cooldown['minutes']} min apres "
                    f"{cooldown['consecutive_sl_count']} SL consecutif(s)"
                )
            safety_guardian.record_trade(trade_data)
            validation_manager.record_trade(trade_data.copy(), "real")
            learning_manager.record_trade(trade_data.copy())
            mode_manager.record_trade_result(
                trade_data.get("mode", mode_manager.current_mode.value),
                float(trade_data.get("profit", 0.0)),
                float(trade_data.get("profit", 0.0)) > 0,
            )
        except Exception as exc:
            log_error("Main", f"Erreur telemetry trade ferme: {exc}")
        if notify:
            telegram_bot.notify(
                f"CLOSE {trade_data['symbol']} ticket={ticket} pnl={trade_data['profit']:.2f} reason={trade_data['reason']}"
            )
        return True

    def reconcile_closed_trades(self, reason: str = "history_reconcile", notify: bool = True, max_new: int | None = 1) -> int:
        recovered = 0
        for trade_data in connexion.recent_closed_trades(lookback_hours=24):
            trade_data["reason"] = reason
            if self.record_closed_trade_event(trade_data, notify=notify):
                recovered += 1
                if max_new is not None and recovered >= max_new:
                    break
        if recovered:
            log_info("Main", f"Reconciliation trades terminee: {recovered} cloture(s) recuperee(s)")
        return recovered

    def close_all_positions(self, reason: str = "manual_close") -> int:
        count = 0
        for position in connexion.positions_get():
            trade_data = connexion.close_trade(position, reason=reason)
            if trade_data:
                count += 1
                self.record_closed_trade_event(trade_data, notify=False)
        return count

    def run_loop(self):
        last_diagnostic_ts = 0.0
        last_learning_ts = 0.0
        last_balance_update_ts = 0.0
        diagnostic_interval = 60  # Diagnostic toutes les 60 secondes
        learning_interval = 3600  # Apprentissage toutes les heures
        balance_update_interval = 30  # Mise à jour balance toutes les 30 secondes

        while self.running:
            try:
                etat.reset_day_if_needed()
                if not etat.snapshot().mt5_connected:
                    connexion.reconnect()
                now = time.time()

                # Mise à jour périodique de la balance pour les garde-fous
                if now - last_balance_update_ts >= balance_update_interval:
                    state = etat.snapshot()
                    safety_guardian.update_balance(state.account_equity)
                    last_balance_update_ts = now

                self.update_latency_if_enabled()
                self.manage_open_positions()

                # Synchronisation et détection des positions fermées
                if now - self.last_sync_ts >= STRATEGY.status_interval_seconds:
                    self.sync_and_detect_closed_positions()
                    self.reconcile_closed_trades(reason="history_reconcile", notify=True, max_new=1)
                    self.last_sync_ts = now

                # Diagnostic périodique des conditions de marché
                if now - last_diagnostic_ts >= diagnostic_interval:
                    for symbol in STRATEGY.symbols:
                        tick = connexion.get_tick(symbol)
                        if tick:
                            spread_pips = tick.get("spread_pips", 0)
                            friction_manager.record_spread(symbol, spread_pips)
                    last_diagnostic_ts = now

                # Ajustement automatique des paramètres (apprentissage)
                if now - last_learning_ts >= learning_interval:
                    adjustments = learning_manager.adjust_parameters()
                    if adjustments:
                        log_info("Main", f"Ajustements paramètres: {'; '.join(adjustments)}")
                        telegram_bot.notify(f"Ajustements auto:\n" + "\n".join(adjustments))
                    last_learning_ts = now

                # Scan pour nouveaux signaux
                if now - self.last_scan_ts >= STRATEGY.scan_interval_seconds:
                    etat.set_last_scan()

                    # Vérifier les anomalies de validation
                    anomaly_alert = validation_manager.check_anomaly_alert()
                    if anomaly_alert:
                        log_error("Main", anomaly_alert)
                        telegram_bot.notify(f"ALERTE VALIDATION:\n{anomaly_alert}")

                    signal_data = strategie.analyser(connexion)
                    if signal_data is not None:
                        self.open_signal_trade(signal_data)
                    self.last_scan_ts = now

                time.sleep(STRATEGY.execution_sleep_seconds)
            except KeyboardInterrupt:
                self.running = False
            except Exception as exc:
                error = f"Boucle principale en erreur: {exc}"
                etat.set_last_error(error)
                log_error("Main", error)
                time.sleep(3)

    def run(self):
        signal.signal(signal.SIGINT, self.handle_signal)
        signal.signal(signal.SIGTERM, self.handle_signal)
        if not self.initialize():
            return 1
        try:
            self.run_loop()
            return 0
        finally:
            self.shutdown()


if __name__ == "__main__":
    raise SystemExit(TradingBotApp().run())
