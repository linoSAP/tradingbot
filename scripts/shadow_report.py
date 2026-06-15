#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean


def _float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_shadow_decisions(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data.get("shadow_decisions", [])


def bucket_block_reason(decision: dict) -> str:
    reason = f"{decision.get('reason', '')} {decision.get('setup_reason', '')}".lower()
    if "regime" in reason:
        return "regime"
    if "h1" in reason or "bias" in reason:
        return "h1_bias"
    if "cooldown" in reason:
        return "cooldown"
    if "score" in reason or "low_score" in reason:
        return "score"
    if "shadow" in reason:
        return "shadow_no_execution"
    return "other"


def summarize_scores(rows: list[dict], field: str) -> dict:
    values = [_float(row.get(field)) for row in rows if str(row.get(field, "")).strip()]
    if not values:
        return {"count": 0, "avg": 0.0, "min": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "avg": round(mean(values), 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Rapport shadow du bot de trading")
    parser.add_argument("--journal", default="journal/trades.csv", help="CSV du journal de trades")
    parser.add_argument("--validation", default="runtime/validation_state.json", help="Etat validation ou fichier account validation_state.json")
    args = parser.parse_args()

    journal_rows = load_csv(Path(args.journal))
    shadow_decisions = load_shadow_decisions(Path(args.validation))

    blocked_counts = Counter(bucket_block_reason(decision) for decision in shadow_decisions)
    real_or_simulated = [
        row for row in journal_rows
        if row.get("trade_context", "").lower() in {"shadow", "micro", "ramp_up", "full", ""}
    ]
    profits = [_float(row.get("profit")) for row in real_or_simulated if str(row.get("profit", "")).strip()]
    wins = [p for p in profits if p > 0]
    losses = [p for p in profits if p < 0]
    expectancy = mean(profits) if profits else 0.0

    report = {
        "shadow_decisions": len(shadow_decisions),
        "blocked_by_filter": dict(blocked_counts),
        "scores_shadow": summarize_scores(shadow_decisions, "score"),
        "scores_shadow_v1": summarize_scores(shadow_decisions, "score_v1"),
        "scores_shadow_v2": summarize_scores(shadow_decisions, "score_v2"),
        "journal_trades": len(real_or_simulated),
        "win_rate": round(len(wins) / len(profits), 4) if profits else 0.0,
        "avg_gain": round(mean(wins), 2) if wins else 0.0,
        "avg_loss": round(mean(losses), 2) if losses else 0.0,
        "expectancy_money_per_trade": round(expectancy, 2),
        "notes": [
            "Le win rate et l'esperance utilisent les trades journalises avec PnL disponible.",
            "Les decisions shadow sans PnL servent a mesurer le filtrage et la distribution des scores.",
        ],
    }

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
