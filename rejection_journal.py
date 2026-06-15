"""Journalisation des refus de trade (section 23)."""

from __future__ import annotations

import csv
import os
from datetime import datetime, timezone

from config import journal_file
from logger import log_info


class RejectionJournal:
    FIELDNAMES = [
        "timestamp_utc",
        "symbol",
        "stage",
        "filter_name",
        "reason",
        "score",
        "pro_score",
        "regime",
        "session",
        "direction",
    ]

    def __init__(self):
        self.directory = "journal"
        base = journal_file()
        stem = os.path.splitext(os.path.basename(base))[0]
        self.filepath = os.path.join(self.directory, f"{stem}_rejections.csv")
        os.makedirs(self.directory, exist_ok=True)
        self._ensure_file()

    def _ensure_file(self) -> None:
        if os.path.exists(self.filepath):
            return
        with open(self.filepath, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=self.FIELDNAMES)
            writer.writeheader()

    def record(
        self,
        symbol: str,
        stage: str,
        filter_name: str,
        reason: str,
        score: float | None = None,
        pro_score: float | None = None,
        regime: str = "",
        session: str = "",
        direction: str = "",
    ) -> None:
        row = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "symbol": symbol,
            "stage": stage,
            "filter_name": filter_name,
            "reason": reason,
            "score": "" if score is None else f"{score:.2f}",
            "pro_score": "" if pro_score is None else f"{pro_score:.2f}",
            "regime": regime,
            "session": session,
            "direction": direction,
        }
        with open(self.filepath, "a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=self.FIELDNAMES)
            writer.writerow(row)
        log_info("Rejet", f"{symbol} [{stage}] {filter_name}: {reason}")


rejection_journal = RejectionJournal()
