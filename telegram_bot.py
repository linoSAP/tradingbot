import asyncio
import threading
import time
from typing import Optional

from telegram import Update
from telegram.error import Conflict, NetworkError, TelegramError, TimedOut
from telegram.ext import Application, CommandHandler, ContextTypes

from config import TELEGRAM
from etat import etat
from journal import journal
from logger import log_error, log_info


class TelegramBotService:
    def __init__(self):
        self.application: Optional[Application] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.engine = None
        self.polling_enabled = True
        self.last_polling_error = ""
        self.last_polling_error_ts = 0.0

    def attach_engine(self, engine):
        self.engine = engine

    def _disable_polling(self, reason: str):
        if not self.polling_enabled:
            return
        self.polling_enabled = False
        etat.set_last_error(reason)
        log_error("Telegram", reason)

    def _handle_polling_error(self, exc: TelegramError):
        if isinstance(exc, Conflict):
            self._disable_polling(
                "Conflit Telegram: une autre instance utilise deja ce bot. Polling desactive pour cette instance."
            )
            self.stop_event.set()
            if self.loop and self.application and self.application.updater.running:
                self.loop.create_task(self.application.updater.stop())
            return
        message = f"Erreur polling Telegram: {exc}"
        now = time.time()
        if message != self.last_polling_error or (now - self.last_polling_error_ts) >= 60:
            log_error("Telegram", message)
            self.last_polling_error = message
            self.last_polling_error_ts = now

    async def _safe_reply(self, update: Update, message: str):
        if not update.effective_message:
            return
        try:
            await update.effective_message.reply_text(message)
        except (TimedOut, NetworkError) as exc:
            etat.set_last_error(f"Telegram reply indisponible: {exc}")
            log_error("Telegram", f"Reponse Telegram echouee: {exc}")
        except TelegramError as exc:
            etat.set_last_error(f"Telegram reply erreur: {exc}")
            log_error("Telegram", f"Reponse Telegram erreur: {exc}")

    async def _on_application_error(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        error = context.error
        if isinstance(error, (TimedOut, NetworkError)):
            etat.set_last_error(f"Telegram reseau indisponible: {error}")
            log_error("Telegram", f"Erreur reseau handler Telegram: {error}")
            return
        log_error("Telegram", f"Erreur handler Telegram: {error}")

    def _authorized(self, update: Update) -> bool:
        allowed = TELEGRAM.allowed_chat_id
        if not allowed:
            return True
        chat_id = str(update.effective_chat.id) if update.effective_chat else ""
        return chat_id == allowed

    async def _guard(self, update: Update) -> bool:
        if self._authorized(update):
            return True
        if update.effective_message:
            await self._safe_reply(update, "Acces refuse pour ce chat.")
        return False

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        etat.set_bot_active(True)
        await self._safe_reply(update, "Bot active. Les analyses et executions reprennent.")

    async def cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        etat.set_bot_active(False)
        await self._safe_reply(update, "Bot en pause. Aucune nouvelle position ne sera ouverte.")

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        state = etat.snapshot()
        today = journal.summary_today()
        from config import STRATEGY
        
        # Calcul des statistiques pour XAUUSD si disponible
        xau_wins = 0
        xau_count = 0
        xau_profit = 0.0
        try:
            rows = journal._read_rows()
            for row in rows:
                if row.get('symbol', '').upper() == 'XAUUSD':
                    xau_count += 1
                    pnl = float(row.get('profit', 0))
                    xau_profit += pnl
                    if pnl > 0:
                        xau_wins += 1
        except:
            pass
        
        lines = [
            f"🤖 Bot Scalping XAU/USD",
            f"Actif: {'oui' if state.bot_active else 'non'}",
            f"MT5: {'connecte' if state.mt5_connected else 'deconnecte'}",
            f"Balance: {state.account_balance:.2f}",
            f"Equity: {state.account_equity:.2f}",
            f"Drawdown jour: {etat.daily_drawdown_percent():.2f}%",
            f"Positions ouvertes: {len(state.open_positions)}",
            f"",
            f"📊 Stats Aujourd'hui:",
            f"PnL: {today['profit']:.2f} ({today['count']} trades)",
            f"",
            f"🥇 Stats XAU/USD (global):",
            f"Trades: {xau_count} | Taux: {xau_wins/max(xau_count,1)*100:.1f}%",
            f"Profit: {xau_profit:.2f}",
        ]
        if state.spread_by_symbol:
            spreads = ", ".join(f"{symbol}={spread:.1f}" for symbol, spread in state.spread_by_symbol.items())
            lines.append(f"Spread actuel: {spreads} pips")
        if state.last_error:
            lines.append(f"⚠️ Erreur: {state.last_error}")
        await self._safe_reply(update, "\n".join(lines))

    async def cmd_positions(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        state = etat.snapshot()
        if not state.open_positions:
            await self._safe_reply(update, "💤 Aucune position ouverte.")
            return
        lines = ["📊 Positions ouvertes :"]
        total_pnl = 0.0
        for position in state.open_positions:
            lines.append(
                f"{'🥇' if 'XAU' in position.symbol else '💱'} {position.ticket} {position.symbol} {position.direction}\n"
                f"   Vol: {position.volume:.2f} | Entry: {position.price_open:.5f}\n"
                f"   PnL: {position.profit:.2f}"
            )
            total_pnl += position.profit
        lines.append(f"\n💰 PnL total: {total_pnl:.2f}")
        await self._safe_reply(update, "\n".join(lines[:20]))

    async def cmd_profit(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        summary = journal.summary_today()
        win_rate = (summary['wins'] / max(summary['count'], 1)) * 100
        await self._safe_reply(
            update,
            f"💰 Performance du jour :\n"
            f"PnL: {summary['profit']:.2f}\n"
            f"Trades: {summary['count']}\n"
            f"Gagnants: {summary['wins']}\n"
            f"Perdants: {summary['losses']}\n"
            f"Win Rate: {win_rate:.1f}%"
        )

    async def cmd_trades(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        trades = journal.latest_trades(5)
        if not trades:
            await self._safe_reply(update, "📭 Aucun trade journalise pour le moment.")
            return
        lines = ["📜 Derniers trades :"]
        for trade in trades:
            symbol = trade.get('symbol', '')
            pnl = float(trade.get('profit', 0))
            emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "➡️"
            lines.append(
                f"{emoji} {trade['ticket']} {symbol} {trade['direction']}\n"
                f"   PnL: {pnl:.2f} | Reason: {trade.get('reason', 'N/A')}"
            )
        await self._safe_reply(update, "\n".join(lines))

    async def cmd_symbols(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        from config import STRATEGY
        
        symbols = STRATEGY.symbols
        is_gold_only = all('XAU' in s for s in symbols)
        
        if is_gold_only:
            msg = f"🥇 Bot specialise XAU/USD (Or)\nSymbole: {', '.join(symbols)}"
        else:
            msg = f"💱 Symboles surveilles :\n" + "\n".join([
                f"{'🥇' if 'XAU' in s else '💱'} {s}" for s in symbols
            ])
        await self._safe_reply(update, msg)

    async def cmd_closeall(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        if self.engine is None:
            await self._safe_reply(update, "⚠️ Moteur indisponible.")
            return
        closed = self.engine.close_all_positions(reason="telegram_closeall")
        await self._safe_reply(update, f"🔒 Positions fermees: {closed}")

    async def cmd_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        await self._safe_reply(
            update,
            "Mode actuel: legacy\nLes modes dynamiques sont désactivés: le moteur trade avec le profil simple.",
        )

    async def cmd_unblock(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        from guardians import safety_guardian

        safety_guardian.unblock()
        await self._safe_reply(update, "Garde-fous debloques manuellement.")

    async def cmd_emergency(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        from guardians import safety_guardian

        reason = " ".join(context.args) if context.args else "Arret urgence Telegram"
        etat.set_bot_active(False)
        safety_guardian.emergency_stop(reason)
        closed = self.engine.close_all_positions(reason="telegram_emergency") if self.engine else 0
        await self._safe_reply(update, f"Arret d'urgence actif. Positions fermees: {closed}\nRaison: {reason}")

    async def cmd_logs(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        from config import LOGS

        try:
            limit = int(context.args[0]) if context.args else 12
        except ValueError:
            limit = 12
        limit = max(3, min(limit, 30))
        try:
            with open(LOGS.file, "r", encoding="utf-8", errors="replace") as file:
                rows = file.read().splitlines()[-limit:]
        except FileNotFoundError:
            rows = ["Journal introuvable."]
        message = "\n".join(rows)
        await self._safe_reply(update, message[-3500:] if message else "Journal vide.")

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        await self._safe_reply(
            update,
            "🤖 Bot Scalping XAU/USD\n\n"
            "Commandes disponibles :\n"
            "/start - Activer le bot\n"
            "/stop - Mettre en pause\n"
            "/status - Voir l'etat du bot\n"
            "/positions - Positions ouvertes\n"
            "/profit - Performance du jour\n"
            "/trades - Derniers trades\n"
            "/symbols - Symboles surveilles\n"
            "/mode <nom> - Changer de mode\n"
            "/unblock - Debloquer les garde-fous\n"
            "/logs [n] - Dernieres lignes du journal\n"
            "/emergency [raison] - Stop + fermeture positions\n"
            "/closeall - Fermer tout\n"
            "/help - Cette aide"
        )

    async def _run(self):
        self.polling_enabled = True
        self.last_polling_error = ""
        self.last_polling_error_ts = 0.0
        self.application = Application.builder().token(TELEGRAM.token).build()
        self.application.add_handler(CommandHandler("start", self.cmd_start))
        self.application.add_handler(CommandHandler("stop", self.cmd_stop))
        self.application.add_handler(CommandHandler("status", self.cmd_status))
        self.application.add_handler(CommandHandler("positions", self.cmd_positions))
        self.application.add_handler(CommandHandler("profit", self.cmd_profit))
        self.application.add_handler(CommandHandler("trades", self.cmd_trades))
        self.application.add_handler(CommandHandler("symbols", self.cmd_symbols))
        self.application.add_handler(CommandHandler("closeall", self.cmd_closeall))
        self.application.add_handler(CommandHandler("mode", self.cmd_mode))
        self.application.add_handler(CommandHandler("unblock", self.cmd_unblock))
        self.application.add_handler(CommandHandler("logs", self.cmd_logs))
        self.application.add_handler(CommandHandler("emergency", self.cmd_emergency))
        self.application.add_handler(CommandHandler("help", self.cmd_help))
        self.application.add_error_handler(self._on_application_error)

        await self.application.initialize()
        await self.application.start()
        await self.application.updater.start_polling(error_callback=self._handle_polling_error)
        log_info("Telegram", "Polling Telegram actif")
        try:
            while not self.stop_event.is_set():
                await asyncio.sleep(1)
        finally:
            if self.application.updater.running:
                await self.application.updater.stop()
            if self.application.running:
                await self.application.stop()
            await self.application.shutdown()

    def start(self) -> bool:
        if not TELEGRAM.token:
            log_error("Telegram", "TOKEN Telegram manquant")
            return False
        if self.thread and self.thread.is_alive():
            return True

        def runner():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            try:
                self.loop.run_until_complete(self._run())
            except Exception as exc:
                log_error("Telegram", f"Erreur runtime Telegram: {exc}")
            finally:
                self.loop.close()

        self.stop_event.clear()
        self.thread = threading.Thread(target=runner, name="telegram-bot", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_event.set()
        if self.loop and self.loop.is_running():
            future = asyncio.run_coroutine_threadsafe(asyncio.sleep(0), self.loop)
            future.result(timeout=2)
        if self.thread:
            self.thread.join(timeout=5)

    async def _send(self, message: str, chat_id: str):
        if self.application is None:
            return
        try:
            await self.application.bot.send_message(chat_id=chat_id, text=message)
        except (TimedOut, NetworkError) as exc:
            etat.set_last_error(f"Notification Telegram indisponible: {exc}")
            log_error("Telegram", f"Notification Telegram echouee: {exc}")
        except TelegramError as exc:
            etat.set_last_error(f"Notification Telegram erreur: {exc}")
            log_error("Telegram", f"Notification Telegram erreur: {exc}")

    def notify(self, message: str):
        """Envoie une notification au chat prive et au canal (si configure)"""
        if self.loop is None or not self.loop.is_running():
            return
        
        # Notification au chat prive
        if TELEGRAM.chat_id:
            asyncio.run_coroutine_threadsafe(self._send(message, TELEGRAM.chat_id), self.loop)
        
        # Notification au canal public
        if TELEGRAM.channel_id:
            asyncio.run_coroutine_threadsafe(self._send(message, TELEGRAM.channel_id), self.loop)


telegram_bot = TelegramBotService()
