# Architecture du bot de scalping XAUUSD

Date de mise a jour: 2026-06-15

## Modes d'execution

- `ENABLE_PRO_PIPELINE=0` : chaine legacy (regime, biais H1, EMA pullback, score v1/v2).
- `ENABLE_PRO_PIPELINE=1` : pipeline professionnel avec machine a etats stricte (sections 7-23).

## Chaine de decision — mode pro

Machine a etats obligatoire (aucun saut autorise) :

```text
WAITING -> MARKET_ANALYSIS -> MARKET_REGIME_DETECTION -> SMC_ANALYSIS
-> CONTEXT_VALIDATION -> SETUP_DETECTION -> SIGNAL_SCORING -> ENTRY_CONFIRMATION
-> ORDER_EXECUTION -> POSITION_MANAGEMENT -> EXIT -> COOLDOWN -> WAITING
```

Etapes et filtres :

1. **MARKET_ANALYSIS** : bot actif, MT5, session (Asie/Londres/NY/overlap), news, latence.
2. **MARKET_REGIME_DETECTION** : ADX + ATR relatif sur M15 (`TREND_NORMAL` seulement si filtre actif).
3. **SMC_ANALYSIS** : BOS, CHOCH, FVG, order blocks, sweeps, inducement + cartographie liquidite.
4. **CONTEXT_VALIDATION** : hash structurel (anti-repetition de contexte).
5. **SETUP_DETECTION** : cooldown, biais H1, setup EMA pullback, anti-duplication signal/setup.
6. **SIGNAL_SCORING** : validation volume + score pro 0-100 (seuil `PRO_MIN_SCORE`, defaut 80).
7. **ENTRY_CONFIRMATION** : bundle final avec cible de liquidite pour TP adaptatif.
8. **ORDER_EXECUTION** : garde-fous, friction broker, sizing dynamique, SL structurel/ATR.
9. **POSITION_MANAGEMENT** : break-even intelligent, trailing, sorties temporelles.
10. **EXIT / COOLDOWN** : cooldown intelligent (gain/perte/volatilite/qualite signal).

## Scoring pro (0-100)

Criteres ponderes : tendance, structure, volatilite, liquidite, momentum, volume, alignement MTF, contexte SMC, qualite statistique.

Entree autorisee uniquement si `total >= PRO_MIN_SCORE` (defaut 80). Tous les sous-scores sont journalises.

## Gestion du risque

- Sizing : `risk_amount / (stop_pips * pip_value_per_lot)` avec pip value dynamique MT5.
- Risque par trade : 0.25 % a 1 % selon profil de capital.
- SL : `max(ATR M5 * multiplicateur, distance swing M5)` — jamais de distance arbitraire fixe.
- TP adaptatif : RR min 1.5, preference 2-4, ajuste selon liquidite, momentum et ATR.
- Protection : pertes consecutives, drawdown journalier/hebdomadaire/mensuel (guardians).

## Journalisation

- Trades : `journal/trades_<account>.csv` avec colonnes legacy + pro (SMC, fingerprints, scores).
- Refus : `journal/trades_<account>_rejections.csv` (etape, filtre, raison, scores).
- Apprentissage : stats par type de setup (win rate, profit factor, expectancy).

## Parametres cles (.env)

```dotenv
ENABLE_PRO_PIPELINE=1
PRO_MIN_SCORE=80
ENABLE_CONTEXT_GUARD=1
ENABLE_SESSION_FILTER=1
MIN_SESSION_ACTIVITY=0.35
ENABLE_VOLUME_FILTER=1
MIN_RELATIVE_VOLUME=1.1
ENABLE_INTELLIGENT_COOLDOWN=1
MIN_TAKE_PROFIT_RR=1.5
PREFERRED_TP_RR_MIN=2.0
PREFERRED_TP_RR_MAX=4.0
MAX_WEEKLY_DRAWDOWN_PERCENT=8.0
MAX_MONTHLY_DRAWDOWN_PERCENT=15.0
```

## Formules

Pip value dynamique :

```text
pip_value_per_lot = (pip_size / trade_tick_size) * trade_tick_value
```

Stop XAUUSD :

```text
stop_final = max(ATR(M5) * multiplier, distance_swing_M5)
```

Take profit adaptatif :

```text
target_rr = clamp(liquidity_rr * 0.92, 1.5, 4.0)  # si cible liquidite valide
sinon base_rr avec ajustements momentum/volatilite
```

## Exploitation shadow

```bash
python scripts/shadow_report.py --journal journal/trades.csv --validation runtime/accounts/<account>/validation_state.json
```

Checklist avant production :

- Pip value dynamique validee dans MT5.
- Au moins 50 decisions shadow avec pipeline pro.
- Win rate shadow > 45 %.
- `LEARNING_AFFECT_SIZING=0` et `LEARNING_AFFECT_RR=0`.
- Regime, SMC et sessions valides visuellement.
