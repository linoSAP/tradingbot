import csv
import os
from datetime import datetime, timezone
from typing import Iterable

from etat import etat
from logger import log_error, log_info
from config import ACCOUNT_KEY, journal_file


class TradeJournal:
    FIELDNAMES_V1 = [
        "closed_at_utc",
        "ticket",
        "symbol",
        "direction",
        "volume",
        "entry_price",
        "exit_price",
        "stop_loss",
        "take_profit",
        "profit",
        "reason",
    ]
    FIELDNAMES_V2 = FIELDNAMES_V1 + [
        "setup_score",
        "atr_pips_entry",
        "spread_pips_entry",
        "spread_atr_ratio_entry",
        "pullback_depth_pips",
        "entry_body_pips",
        "timeframe",
        "session_label",
        "duration_minutes",
    ]
    FIELDNAMES = FIELDNAMES_V2 + [
        "score_v1",
        "score_v2",
        "score_detail_trend",
        "score_detail_slope",
        "score_detail_pullback",
        "score_detail_body",
        "score_detail_rsi",
        "score_detail_spread",
        "score_detail_extension",
        "stop_atr_pips",
        "stop_structural_pips",
        "stop_final_pips",
        "regime_label",
        "h1_bias",
        "h1_ema",
        "trade_context",
        "is_real_order",
        "exit_mode",
    ]
    FIELDNAMES_V3 = FIELDNAMES + [
        "mode",
        "setup_type",
        "pro_score",
        "pro_score_trend",
        "pro_score_structure",
        "pro_score_volatility",
        "pro_score_liquidity",
        "pro_score_momentum",
        "pro_score_volume",
        "pro_score_mtf",
        "pro_score_smc",
        "pro_score_stats",
        "structure_hash",
        "setup_fingerprint",
        "signal_fingerprint",
        "smc_summary",
        "smc_bos",
        "smc_choch",
        "smc_fvg_count",
        "smc_order_block",
        "liquidity_target",
        "relative_volume",
        "stop_justification",
        "target_rr",
        "risk_percent_estimated",
    ]
    FIELDNAMES = FIELDNAMES_V3
    LEGACY_FIELDNAMES = [
        "date",
        "heure",
        "symbole",
        "direction",
        "prix_entree",
        "prix_sortie",
        "lot",
        "profit",
        "mode",
        "indicateurs",
        "commentaire",
    ]

    def __init__(self):
        self.directory = "journal"
        self.filepath = journal_file()
        self.current_alias = os.path.join(self.directory, "trades.csv")
        os.makedirs(self.directory, exist_ok=True)
        self._ensure_file()
        self._sync_current_alias()

    def _ensure_file(self):
        if not os.path.exists(self.filepath):
            self._write_header()
            return
        with open(self.filepath, "r", newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            rows = list(reader)
        header = rows[0] if rows else []
        if header == self.FIELDNAMES:
            return
        if header in (self.FIELDNAMES_V1, self.FIELDNAMES_V2) or (
            header and header[: len(self.FIELDNAMES_V2)] == self.FIELDNAMES_V2
        ):
            self._migrate_v1_rows(rows[1:])
            return
        if header == self.LEGACY_FIELDNAMES:
            self._migrate_legacy_rows(rows[1:])
            return
        if not rows:
            self._write_header()
            return
        log_error("Journal", "Format de journal inconnu, conservation du fichier existant")

    def _write_header(self):
        with open(self.filepath, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(self.FIELDNAMES)

    def _sync_current_alias(self):
        if os.path.abspath(self.filepath) == os.path.abspath(self.current_alias):
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as source:
                content = source.read()
            with open(self.current_alias, "w", encoding="utf-8") as target:
                target.write(content)
        except Exception as exc:
            log_error("Journal", f"Erreur synchro journal courant: {exc}")

    def _migrate_v1_rows(self, rows_v1: list[list[str]]):
        migrated_rows = []
        for row in rows_v1:
            if not row:
                continue
            migrated_rows.append(row + [""] * (len(self.FIELDNAMES) - len(row)))
        with open(self.filepath, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(self.FIELDNAMES)
            writer.writerows(migrated_rows)
        log_info("Journal", f"Migration journal v1 terminee ({len(migrated_rows)} lignes)")

    def _migrate_legacy_rows(self, legacy_rows: list[list[str]]):
        migrated_rows = []
        for row in legacy_rows:
            if not row:
                continue
            data = dict(zip(self.LEGACY_FIELDNAMES, row))
            closed_at = self._legacy_closed_at(data)
            migrated = [
                closed_at,
                "",
                data.get("symbole", ""),
                data.get("direction", ""),
                data.get("lot", ""),
                data.get("prix_entree", ""),
                data.get("prix_sortie", ""),
                "",
                "",
                data.get("profit", ""),
                data.get("commentaire", "") or data.get("mode", ""),
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ]
            migrated_rows.append(migrated + [""] * (len(self.FIELDNAMES) - len(migrated)))
        with open(self.filepath, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(self.FIELDNAMES)
            writer.writerows(migrated_rows)
        log_info("Journal", f"Migration journal legacy terminee ({len(migrated_rows)} lignes)")

    def _legacy_closed_at(self, data: dict) -> str:
        date_value = (data.get("date") or "").strip()
        time_value = (data.get("heure") or "").strip() or "00:00:00"
        if not date_value:
            return datetime.now(timezone.utc).isoformat()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(f"{date_value} {time_value}", fmt).replace(tzinfo=timezone.utc).isoformat()
            except ValueError:
                continue
        return datetime.now(timezone.utc).isoformat()

    def record_closed_trade(self, trade_data: dict):
        closed_at = trade_data.get("closed_at_utc") or datetime.now(timezone.utc).isoformat()
        try:
            with open(self.filepath, "a", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                row = [
                    closed_at,
                    trade_data.get("ticket"),
                    trade_data.get("symbol"),
                    trade_data.get("direction"),
                    trade_data.get("volume"),
                    trade_data.get("entry_price"),
                    trade_data.get("exit_price"),
                    trade_data.get("stop_loss"),
                    trade_data.get("take_profit"),
                    trade_data.get("profit"),
                    trade_data.get("reason", ""),
                    trade_data.get("setup_score", ""),
                    trade_data.get("atr_pips_entry", ""),
                    trade_data.get("spread_pips_entry", ""),
                    trade_data.get("spread_atr_ratio_entry", ""),
                    trade_data.get("pullback_depth_pips", ""),
                    trade_data.get("entry_body_pips", ""),
                    trade_data.get("timeframe", ""),
                    trade_data.get("session_label", ""),
                    trade_data.get("duration_minutes", ""),
                    trade_data.get("score_v1", ""),
                    trade_data.get("score_v2", ""),
                    trade_data.get("score_detail_trend", ""),
                    trade_data.get("score_detail_slope", ""),
                    trade_data.get("score_detail_pullback", ""),
                    trade_data.get("score_detail_body", ""),
                    trade_data.get("score_detail_rsi", ""),
                    trade_data.get("score_detail_spread", ""),
                    trade_data.get("score_detail_extension", ""),
                    trade_data.get("stop_atr_pips", ""),
                    trade_data.get("stop_structural_pips", ""),
                    trade_data.get("stop_final_pips", ""),
                    trade_data.get("regime_label", ""),
                    trade_data.get("h1_bias", ""),
                    trade_data.get("h1_ema", ""),
                    trade_data.get("trade_context", ""),
                    trade_data.get("is_real_order", ""),
                    trade_data.get("exit_mode", ""),
                    trade_data.get("mode", ""),
                    trade_data.get("setup_type", ""),
                    trade_data.get("pro_score", ""),
                    trade_data.get("pro_score_trend", ""),
                    trade_data.get("pro_score_structure", ""),
                    trade_data.get("pro_score_volatility", ""),
                    trade_data.get("pro_score_liquidity", ""),
                    trade_data.get("pro_score_momentum", ""),
                    trade_data.get("pro_score_volume", ""),
                    trade_data.get("pro_score_mtf", ""),
                    trade_data.get("pro_score_smc", ""),
                    trade_data.get("pro_score_stats", ""),
                    trade_data.get("structure_hash", ""),
                    trade_data.get("setup_fingerprint", ""),
                    trade_data.get("signal_fingerprint", ""),
                    trade_data.get("smc_summary", ""),
                    trade_data.get("smc_bos", ""),
                    trade_data.get("smc_choch", ""),
                    trade_data.get("smc_fvg_count", ""),
                    trade_data.get("smc_order_block", ""),
                    trade_data.get("liquidity_target", ""),
                    trade_data.get("relative_volume", ""),
                    trade_data.get("stop_justification", ""),
                    trade_data.get("target_rr", ""),
                    trade_data.get("risk_percent_estimated", ""),
                ]
                writer.writerow(row)
            if os.path.abspath(self.filepath) != os.path.abspath(self.current_alias):
                with open(self.current_alias, "a", newline="", encoding="utf-8") as handle:
                    csv.writer(handle).writerow(row)
            etat.add_realized_profit(float(trade_data.get("profit", 0.0)))
            try:
                etat.mark_position_closed(
                    str(trade_data.get("symbol", "")),
                    datetime.fromisoformat(closed_at),
                )
            except Exception:
                etat.mark_position_closed(str(trade_data.get("symbol", "")))
            log_info("Journal", f"Trade clos enregistre ticket={trade_data.get('ticket')} account={ACCOUNT_KEY}")
        except Exception as exc:
            log_error("Journal", f"Erreur ecriture journal: {exc}")

    def _read_rows(self) -> Iterable[dict]:
        if not os.path.exists(self.filepath):
            return []
        with open(self.filepath, "r", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def summary_today(self) -> dict:
        today = datetime.now(timezone.utc).date()
        rows = self._read_rows()
        profit = 0.0
        count = 0
        wins = 0
        for row in rows:
            try:
                closed_at = datetime.fromisoformat(row["closed_at_utc"])
                if closed_at.date() != today:
                    continue
                pnl = float(row["profit"])
            except Exception:
                continue
            profit += pnl
            count += 1
            if pnl > 0:
                wins += 1
        return {
            "count": count,
            "profit": profit,
            "wins": wins,
            "losses": max(0, count - wins),
        }

    def latest_trades(self, limit: int = 5) -> list[dict]:
        rows = list(self._read_rows())
        return rows[-limit:]

    def recorded_tickets(self) -> set[int]:
        tickets = set()
        for row in self._read_rows():
            try:
                ticket = int(str(row.get("ticket", "")).strip())
            except Exception:
                continue
            tickets.add(ticket)
        return tickets


journal = TradeJournal()
