from datetime import datetime, timedelta, timezone
from typing import Optional

from config import NEWS
from logger import log_error, log_info


class FiltreNews:
    """Filtre simple pour bloquer XAUUSD autour des annonces majeures."""

    def __init__(self):
        self.evenements_high_impact = []
        self.derniere_maj: Optional[datetime] = None
        self.last_block_reason = ""

    def _parse_event(self, raw: str) -> Optional[dict]:
        try:
            name, hour_raw = raw.split("@", 1)
            name = name.strip() or "High impact"
            hour_raw = hour_raw.strip()
            if len(hour_raw) == 5 and hour_raw[2] == ":":
                log_error(
                    "News",
                    f"Evenement news ignore sans date: {raw}. Format attendu: {name}@YYYY-MM-DDTHH:MM",
                )
                return None

            event_dt = datetime.fromisoformat(hour_raw.replace("Z", "+00:00"))
            if event_dt.tzinfo is None:
                event_dt = event_dt.replace(tzinfo=timezone.utc)
            else:
                event_dt = event_dt.astimezone(timezone.utc)
            return {"date": event_dt, "impact": "high", "nom": name.strip() or "High impact"}
        except Exception:
            log_error("News", f"Evenement news invalide: {raw}")
            return None

    def charger_calendrier(self) -> bool:
        """Charge le calendrier high-impact depuis la configuration locale."""
        if not NEWS.enabled:
            self.evenements_high_impact = []
            self.derniere_maj = datetime.now(timezone.utc)
            return True

        try:
            events = []
            for raw in NEWS.high_impact_events_utc:
                event = self._parse_event(raw)
                if event is not None:
                    events.append(event)

            self.evenements_high_impact = sorted(events, key=lambda item: item["date"])
            self.derniere_maj = datetime.now(timezone.utc)
            log_info("News", f"{len(self.evenements_high_impact)} fenetres high-impact chargees")
            return True
        except Exception as exc:
            log_error("News", f"Erreur chargement calendrier: {exc}")
            return False

    def verifier_pause_news(self) -> tuple[bool, Optional[str]]:
        """Retourne True si une annonce bloque le trading maintenant."""
        if not NEWS.enabled:
            self.last_block_reason = ""
            return False, None

        now = datetime.now(timezone.utc)
        if self.derniere_maj is None or (now - self.derniere_maj).total_seconds() > 21600:
            self.charger_calendrier()

        for event in self.evenements_high_impact:
            start = event["date"] - timedelta(minutes=NEWS.pause_before_minutes)
            end = event["date"] + timedelta(minutes=NEWS.pause_after_minutes)
            if start <= now <= end:
                self.last_block_reason = (
                    f"{event['nom']} {start.strftime('%H:%M')}-{end.strftime('%H:%M')} UTC"
                )
                log_info("News", f"Trading bloque: {self.last_block_reason}")
                return True, event["nom"]

        self.last_block_reason = ""
        return False, None

    def peut_trader(self) -> bool:
        blocked, _ = self.verifier_pause_news()
        return not blocked

    def status(self) -> dict:
        if self.derniere_maj is None:
            self.charger_calendrier()
        blocked, event_name = self.verifier_pause_news()
        upcoming = []
        now = datetime.now(timezone.utc)
        for event in self.evenements_high_impact:
            if event["date"] >= now:
                upcoming.append({
                    "name": event["nom"],
                    "time_utc": event["date"].isoformat(),
                })
            if len(upcoming) >= 5:
                break
        return {
            "enabled": NEWS.enabled,
            "blocked": blocked,
            "event": event_name,
            "reason": self.last_block_reason,
            "pause_before_minutes": NEWS.pause_before_minutes,
            "pause_after_minutes": NEWS.pause_after_minutes,
            "upcoming": upcoming,
        }


filtre_news = FiltreNews()
