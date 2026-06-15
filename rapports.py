import threading
import time
from datetime import datetime, timezone
from typing import Optional

from config import STRATEGY, TELEGRAM
from etat import etat
from journal import journal
from logger import log_error, log_info
from telegram_bot import telegram_bot


class RapportService:
    """Service de rapports périodiques pour transparence totale sur le canal"""

    def __init__(self):
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.last_report_date = None
        self.report_times = {
            "08:00": self._rapport_nuit,
            "12:00": self._rapport_midi,
            "18:00": self._rapport_apres_midi,
            "20:00": self._rapport_cloture,
        }

    def _format_positions(self, positions: list) -> str:
        """Formate la liste des positions ouvertes"""
        if not positions:
            return "Aucune position ouverte"
        
        lines = []
        total_pnl = 0.0
        for pos in positions[:5]:  # Limite à 5 positions
            emoji = "🥇" if "XAU" in pos.symbol else "💱"
            direction = "🟢 ACHAT" if pos.direction == "buy" else "🔴 VENTE"
            lines.append(f"{emoji} {pos.symbol} {direction}")
            lines.append(f"   Vol: {pos.volume:.2f} | Entry: {pos.price_open:.5f}")
            lines.append(f"   PnL: {pos.profit:.2f}€")
            total_pnl += pos.profit
        
        if len(positions) > 5:
            lines.append(f"... et {len(positions) - 5} autres positions")
        
        lines.append(f"\n💰 PnL total: {total_pnl:.2f}€")
        return "\n".join(lines)

    def _get_stats_period(self, start_hour: int, end_hour: int) -> dict:
        """Récupère les stats pour une période donnée"""
        today = datetime.now(timezone.utc).date()
        rows = journal._read_rows()
        
        profit = 0.0
        count = 0
        wins = 0
        losses = 0
        
        for row in rows:
            try:
                closed_at = datetime.fromisoformat(row["closed_at_utc"])
                if closed_at.date() != today:
                    continue
                hour = closed_at.hour
                if start_hour <= hour < end_hour:
                    pnl = float(row["profit"])
                    profit += pnl
                    count += 1
                    if pnl > 0:
                        wins += 1
                    else:
                        losses += 1
            except Exception:
                continue
        
        return {
            "count": count,
            "profit": profit,
            "wins": wins,
            "losses": losses,
            "win_rate": (wins / max(count, 1)) * 100
        }

    def _rapport_nuit(self) -> str:
        """Rapport de 08h00 - Résumé de la nuit"""
        state = etat.snapshot()
        stats = self._get_stats_period(0, 8)  # De minuit à 8h
        
        lines = [
            "🌅 📊 RÉSUMÉ NUIT (00h-08h)",
            f"📅 {datetime.now(timezone.utc).strftime('%d/%m/%Y')}",
            "",
            f"📈 Trades: {stats['count']}",
            f"💰 PnL: {stats['profit']:.2f}€",
            f"✅ Gagnants: {stats['wins']}",
            f"❌ Perdants: {stats['losses']}",
            f"🎯 Win Rate: {stats['win_rate']:.1f}%",
            "",
            f"📉 Drawdown jour: {etat.daily_drawdown_percent():.2f}%",
            f"💼 Balance: {state.account_balance:.2f}€",
            f"📊 Equity: {state.account_equity:.2f}€",
        ]
        
        if state.open_positions:
            lines.append("")
            lines.append(self._format_positions(state.open_positions))
        
        return "\n".join(lines)

    def _rapport_midi(self) -> str:
        """Rapport de 12h00 - Checkpoint midi"""
        state = etat.snapshot()
        stats = self._get_stats_period(0, 12)  # De minuit à 12h
        
        lines = [
            "☀️ 📈 CHECKPOINT MIDI (00h-12h)",
            f"🕛 {datetime.now(timezone.utc).strftime('%H:%M')} UTC",
            "",
            f"📊 Performance matinale:",
            f"📈 Trades: {stats['count']}",
            f"💰 PnL: {stats['profit']:.2f}€",
            f"🎯 Win Rate: {stats['win_rate']:.1f}%",
            "",
            f"📋 Positions ouvertes: {len(state.open_positions)}",
        ]
        
        if state.open_positions:
            lines.append("")
            lines.append(self._format_positions(state.open_positions))
        else:
            lines.append("💤 Aucune position en cours")
        
        lines.append("")
        lines.append(f"🔔 Prochain rapport: 18h00")
        
        return "\n".join(lines)

    def _rapport_apres_midi(self) -> str:
        """Rapport de 18h00 - Synthèse après-midi"""
        state = etat.snapshot()
        stats = self._get_stats_period(0, 18)  # De minuit à 18h
        stats_apres_midi = self._get_stats_period(12, 18)  # 12h-18h
        
        lines = [
            "🌤️ 🔄 SYNTHÈSE APRÈS-MIDI (12h-18h)",
            f"🕕 {datetime.now(timezone.utc).strftime('%H:%M')} UTC",
            "",
            f"📊 Performance après-midi:",
            f"📈 Trades: {stats_apres_midi['count']}",
            f"💰 PnL: {stats_apres_midi['profit']:.2f}€",
            f"🎯 Win Rate: {stats_apres_midi['win_rate']:.1f}%",
            "",
            f"📊 Cumul journée:",
            f"📈 Trades: {stats['count']}",
            f"💰 PnL: {stats['profit']:.2f}€",
            f"🎯 Win Rate: {stats['win_rate']:.1f}%",
            "",
            f"⚠️ Drawdown: {etat.daily_drawdown_percent():.2f}%",
        ]
        
        if state.open_positions:
            lines.append("")
            lines.append(f"🔓 Positions ouvertes: {len(state.open_positions)}")
            total_pnl = sum(pos.profit for pos in state.open_positions)
            lines.append(f"💰 PnL flottant: {total_pnl:.2f}€")
        
        lines.append("")
        lines.append(f"🔔 Clôture: 20h00")
        
        return "\n".join(lines)

    def _rapport_cloture(self) -> str:
        """Rapport de 20h00 - Bilan journalier complet"""
        state = etat.snapshot()
        stats = journal.summary_today()
        win_rate = (stats['wins'] / max(stats['count'], 1)) * 100
        
        # Calcul performance XAUUSD
        xau_wins = 0
        xau_count = 0
        xau_profit = 0.0
        try:
            rows = journal._read_rows()
            today = datetime.now(timezone.utc).date()
            for row in rows:
                if row.get('symbol', '').upper() == 'XAUUSD':
                    closed_at = datetime.fromisoformat(row["closed_at_utc"])
                    if closed_at.date() == today:
                        pnl = float(row["profit"])
                        xau_count += 1
                        xau_profit += pnl
                        if pnl > 0:
                            xau_wins += 1
        except:
            pass
        
        daily_dd = etat.daily_drawdown_percent()
        equity_change = state.account_equity - state.day_start_balance if state.day_start_balance > 0 else 0
        
        # Détermination de l'emoji de performance
        if stats['profit'] > 0:
            perf_emoji = "✅"
            perf_text = "POSITIVE"
        elif stats['profit'] < 0:
            perf_emoji = "❌"
            perf_text = "NÉGATIVE"
        else:
            perf_emoji = "➡️"
            perf_text = "NEUTRE"
        
        lines = [
            f"🌙 📋 BILAN JOURNALIER COMPLET",
            f"📅 {datetime.now(timezone.utc).strftime('%d/%m/%Y')}",
            f"{'='*40}",
            "",
            f"{perf_emoji} Performance: {perf_text}",
            "",
            f"📊 STATISTIQUES GLOBALES:",
            f"📈 Trades totaux: {stats['count']}",
            f"💰 PnL net: {stats['profit']:.2f}€",
            f"✅ Gagnants: {stats['wins']}",
            f"❌ Perdants: {stats['losses']}",
            f"🎯 Win Rate: {win_rate:.1f}%",
            f"📉 Drawdown max: {daily_dd:.2f}%",
            f"📈 Variation equity: {equity_change:.2f}€",
            "",
            f"🥇 PERFORMANCE XAU/USD:",
            f"📈 Trades: {xau_count}",
            f"💰 PnL: {xau_profit:.2f}€",
            f"🎯 Win Rate: {(xau_wins/max(xau_count,1))*100:.1f}%",
            "",
            f"💼 COMPTE:",
            f"Balance: {state.account_balance:.2f}€",
            f"Equity: {state.account_equity:.2f}€",
            f"Positions overnight: {len(state.open_positions)}",
            "",
            f"🔔 Prochain rapport: demain 08h00",
            f"{'='*40}",
            f"🤖 Bot Scalping XAU/USD - Transparence totale"
        ]
        
        return "\n".join(lines)

    def _check_and_send_reports(self):
        """Vérifie et envoie les rapports selon l'horaire"""
        now = datetime.now(timezone.utc)
        current_date = now.date()
        current_time = now.strftime("%H:%M")
        
        # Reset si nouveau jour
        if self.last_report_date != current_date:
            self.last_report_date = current_date
        
        # Vérifie si c'est l'heure d'un rapport
        if current_time in self.report_times:
            # Évite les doublons en vérifiant si déjà envoyé cette minute
            report_func = self.report_times[current_time]
            try:
                message = report_func()
                telegram_bot.notify(message)
                log_info("Rapports", f"Rapport {current_time} envoyé")
                # Attendre 2 minutes pour éviter les doublons
                time.sleep(120)
            except Exception as exc:
                log_error("Rapports", f"Erreur envoi rapport {current_time}: {exc}")

    def _run(self):
        """Boucle principale du service de rapports"""
        log_info("Rapports", "Service de rapports périodiques démarré")
        while not self.stop_event.is_set():
            try:
                self._check_and_send_reports()
                time.sleep(30)  # Vérifie toutes les 30 secondes
            except Exception as exc:
                log_error("Rapports", f"Erreur boucle rapports: {exc}")
                time.sleep(60)
        log_info("Rapports", "Service de rapports arrêté")

    def start(self):
        """Démarre le service de rapports"""
        if not TELEGRAM.channel_id:
            log_info("Rapports", "Pas de canal configuré, rapports désactivés")
            return False
        
        if self.thread and self.thread.is_alive():
            return True
        
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="rapports-service", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        """Arrête le service de rapports"""
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)


rapports = RapportService()