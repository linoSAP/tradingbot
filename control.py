#!/usr/bin/env python3

from journal import journal


def main():
    summary = journal.summary_today()
    print("Ce projet est maintenant pilote via `python3 main.py` et les commandes Telegram.")
    print(f"Trades du jour: {summary['count']} | PnL: {summary['profit']:.2f}")
    print("Commandes Telegram: /start /stop /status /positions /profit /trades /symbols /closeall /help")


if __name__ == "__main__":
    main()
