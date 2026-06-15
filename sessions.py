"""Détection automatique des sessions de trading (section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


class TradingSession(Enum):
    ASIA = "asia"
    LONDON = "london"
    LONDON_NY_OVERLAP = "london_ny_overlap"
    NEW_YORK = "new_york"
    OFF_HOURS = "off_hours"


@dataclass(frozen=True)
class SessionProfile:
    session: TradingSession
    label: str
    activity_score: float
    is_preferred: bool
    reason: str


class SessionDetector:
    """Identifie la session courante en UTC et son niveau d'activité."""

    ASIA_START = 0
    ASIA_END = 8
    LONDON_START = 7
    LONDON_END = 16
    NY_START = 12
    NY_END = 21
    OVERLAP_START = 12
    OVERLAP_END = 16

    def detect(self, ts: datetime | None = None) -> SessionProfile:
        now = ts or datetime.now(timezone.utc)
        hour = now.hour

        if self.OVERLAP_START <= hour < self.OVERLAP_END:
            return SessionProfile(
                session=TradingSession.LONDON_NY_OVERLAP,
                label="london_ny_overlap",
                activity_score=1.0,
                is_preferred=True,
                reason="chevauchement Londres/New York — priorité maximale",
            )
        if self.LONDON_START <= hour < self.LONDON_END:
            return SessionProfile(
                session=TradingSession.LONDON,
                label="london",
                activity_score=0.85,
                is_preferred=True,
                reason="session Londres — activité forte",
            )
        if self.NY_START <= hour < self.NY_END:
            return SessionProfile(
                session=TradingSession.NEW_YORK,
                label="new_york",
                activity_score=0.75,
                is_preferred=True,
                reason="session New York — activité élevée",
            )
        if self.ASIA_START <= hour < self.ASIA_END:
            return SessionProfile(
                session=TradingSession.ASIA,
                label="asia",
                activity_score=0.35,
                is_preferred=False,
                reason="session Asie — activité réduite",
            )
        return SessionProfile(
            session=TradingSession.OFF_HOURS,
            label="off_hours",
            activity_score=0.15,
            is_preferred=False,
            reason="hors horaires rentables",
        )

    def allows_trading(self, profile: SessionProfile, min_activity: float) -> bool:
        return profile.activity_score >= min_activity


session_detector = SessionDetector()
