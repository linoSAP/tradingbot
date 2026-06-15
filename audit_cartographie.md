# Audit cartographie - trading-bot

Date de cartographie: 2026-05-10

## Perimetre et references

Cette cartographie correspond a la tache 0 du prompt `prompt_codex_trading_bot.md`.
Aucune modification de code applicatif n'a ete effectuee pour cette tache.

Notes de perimetre:

- `risk_manager.py` n'existe pas dans ce depot. Le module equivalent est `risque.py`.
- Aucun fichier `runtime/accounts/*/learning_params.json` n'a ete trouve. Les fichiers equivalents lus sont les `learning_state.json`.
- Le repertoire courant n'est pas detecte comme depot Git par `git status`.

References MT5 consultees:

- MetaQuotes Python `symbol_info()`: https://www.mql5.com/en/docs/python_metatrader5/mt5symbolinfo_py
- MetaQuotes Python integration index: https://www.mql5.com/en/docs/python_metatrader5
- MetaQuotes Python `copy_rates_from_pos()`: https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesfrompos_py
- MetaQuotes Python `order_send()`: https://www.mql5.com/en/docs/python_metatrader5/mt5ordersend_py

Points utiles confirmes par la documentation officielle:

- `symbol_info(symbol)` retourne une structure de donnees du symbole ou `None` en cas d'erreur. L'exemple officiel expose notamment `digits`, `point`, `trade_tick_value`, `trade_tick_size` et `trade_contract_size`.
- `copy_rates_from_pos(symbol, timeframe, start_pos, count)` charge des bougies MT5 depuis une position d'index.
- `order_send(request)` envoie une requete de trading contenant notamment `symbol`, `volume`, `type`, `price`, `sl`, `tp`, `deviation`, `magic`, `comment`, `position`.

## Responsabilites par fichier

### `main.py`

Orchestrateur principal du bot. Il gere le lock mono-instance, la validation de config, l'initialisation MT5, le serveur web, Telegram, les rapports, la boucle principale, l'ouverture de trades, la gestion des positions ouvertes, la reconciliation des positions fermees et la diffusion des resultats vers journal, garde-fous, validation, apprentissage et modes.

Points structurants:

- Lock fichier `runtime/trading-bot.lock`: `SingleInstanceLock`.
- Initialisation: `connexion.initialize()`, `safety_guardian.initialize()`, `web_server.start()`, `telegram_bot.start()`, `rapports.start()`.
- Ouverture: `open_signal_trade()`.
- Gestion: `manage_open_positions()`, `sync_and_detect_closed_positions()`, `record_closed_trade_event()`.
- Boucle: `run_loop()` appelle periodiquement diagnostic spread, apprentissage, scan strategie et gestion positions.

### `strategie.py`

Filtre haut niveau avant signal technique. Il verifie l'etat runtime, la fenetre horaire, les fenetres bloquees, le filtre news, la latence, les limites de risque, puis appelle `indicateurs.analyse_scalping()` pour chaque symbole. Il choisit le meilleur signal et applique le score minimum par symbole.

### `indicateurs.py`

Calcule les indicateurs techniques et produit `SignalTechnique`.

Responsabilites:

- Conversion prix -> pips via `pip_factor()`.
- EMA, RSI, ATR.
- Chargement des donnees multi-timeframe via `connexion.get_rates()`.
- Filtres spread, ATR minimum, ratio spread/ATR, extension d'entree, volatilite XAUUSD.
- Detection setup EMA pullback BUY/SELL.
- Calcul initial SL/TP a partir de `ATR(entry) * STOP_ATR_MULTIPLIER`.
- Calcul du score technique.

### `risque.py`

Module risk manager effectif. Il gere les profils de capital, le sizing, l'estimation du risque, les limites d'ouverture, le cooldown apres cloture, et les decisions de gestion des positions ouvertes.

Responsabilites:

- Profils `micro`, `starter`, `standard`, `growth`, `capital`.
- `pip_value_per_lot()` avec valeurs hardcodees.
- `compute_volume()` et `estimate_trade_risk_percent()`.
- `can_open_new_position()` avec limites positions et cooldown apres cloture.
- `inspect_open_position()` avec TP partiels, break-even, trailing stop ATR, sorties temps/stagnation.

### `guardians.py`

Garde-fous absolus persistants. Le module maintient limites et etat dans `runtime/accounts/<account>/guardian_state.json`.

Responsabilites:

- Limites perte journaliere, perte par trade, pertes consecutives, spread, volatilite, drawdown global, trades par heure.
- Blocage automatique temporaire et deblocage.
- Enregistrement des trades pour compteurs de pertes et trades/heure.
- Statut web/API via `get_status()`.

### `apprentissage.py`

Apprentissage simple base sur les resultats de trading. Il persiste les parametres et statistiques quotidiennes dans `runtime/accounts/<account>/learning_state.json`.

Responsabilites:

- Parametres ajustes: `min_signal_score`, `risk_reward_ratio`, `max_trade_duration_minutes`, `max_trades_per_hour`, `entry_confidence_threshold`, `position_size_multiplier`.
- Finalisation de stats quotidiennes.
- Ajustement horaire via `adjust_parameters()`.
- Exposition des parametres effectifs: score minimum, RR, duree max, trades/heure.

### `config.py`

Configuration centralisee chargee depuis `.env`, plus chemins runtime par compte.

Responsabilites:

- Dataclasses `MT5Config`, `TelegramConfig`, `StrategyConfig`, `NewsConfig`, `LogsConfig`, `WebConfig`.
- Chargement `.env` via `load_dotenv()`.
- Valeurs par defaut strategie.
- `ACCOUNT_KEY`, `ACCOUNT_RUNTIME_DIR`, `runtime_file()`, `journal_file()`.
- Validation minimale des variables obligatoires.
- Overrides runtime limites a certains champs strategie.

### `connexion.py`

Wrapper MT5. Il supporte `mt5linux` ou `MetaTrader5`, centralise les appels MT5 et convertit les resultats en structures internes.

Responsabilites:

- Connexion/deconnexion/reconnexion MT5.
- Selection symboles.
- `symbol_info()`, ticks, spread en pips, historiques OHLC.
- Ouverture, cloture totale/partielle, modification SL/TP.
- Reconciliation via historique deals.
- Synchronisation positions dans `etat`.
- Trailing stop ATR M1.

### `modes.py`

Gestionnaire de modes de trading. Il definit des profils `normal`, `prudent`, `offensif`, `passif`, `micro`, `adaptatif`, enregistre les performances par mode et calcule des parametres adaptatifs.

Observation: dans le flux actuel de `main.py`, les trades sont etiquetes `legacy` et les multiplicateurs de `modes.py` ne semblent pas appliques directement a l'ouverture.

## Parametres critiques identifies

| Parametre | Valeur actuelle/effective | Source | Utilisation |
|---|---:|---|---|
| `pip_factor` XAUUSD | `100.0` | `indicateurs.py:33-37` | Conversion distance prix -> pips dans `to_pips()`. Une variation XAUUSD de `1.00` vaut donc `100` pips dans ce code. |
| `pip_factor` XAUUSD spread | `100.0` | `connexion.py:132-135` | Conversion du spread MT5 en pips dans `get_tick()`. |
| `pip_value_per_lot` XAUUSD | `1.0` | `risque.py:97-99` | Sizing et estimation du risque. |
| `pip_value_per_lot` Forex | `10.0` | `risque.py:97-99` | Sizing et estimation du risque hors XAU. |
| `STOP_ATR_MULTIPLIER` | `.env=1.5`, defaut `config.py=1.5`, `.env.example=1.2` | `.env:65`, `config.py:66` | `indicateurs.py:169`, `indicateurs.py:212` calculent le SL initial via ATR du timeframe d'entree. |
| `TAKE_PROFIT_RR` | `.env=2.0`, defaut `config.py=2.0`, `.env.example=1.4` | `.env:66`, `config.py:67` | `indicateurs.py:171`, `indicateurs.py:214` calculent le TP theorique du signal. |
| RR effectif a l'ouverture | `learning_manager.params.risk_reward_ratio`, actuellement souvent `1.4` | `main.py:288-295`, `apprentissage.py:421-423` | Le TP envoye a MT5 est recalcule avec le RR appris, pas forcement avec `TAKE_PROFIT_RR`. |
| `ENABLE_PARTIAL_TAKE_PROFIT` | `.env=1`, defaut `config.py=1` | `.env:71`, `config.py:109` | Active les sorties partielles dans `risque.py:187`. |
| `PARTIAL_TP1_RR` | `.env=1.0`, defaut `config.py=1.0` | `.env:72`, `config.py:110` | Declenche TP1 partiel dans `risque.py:191`. |
| `PARTIAL_TP1_FRACTION` | `.env=0.50`, defaut `config.py=0.50` | `.env:73`, `config.py:111` | Fraction fermee a TP1 dans `risque.py:197`. |
| `PARTIAL_TP2_RR` | `.env=1.5`, defaut `config.py=1.5` | `.env:74`, `config.py:112` | Declenche TP2 partiel dans `risque.py:200`. |
| `PARTIAL_TP2_FRACTION` | `.env=0.25`, defaut `config.py=0.25` | `.env:75`, `config.py:113` | Fraction fermee a TP2 dans `risque.py:204`. |
| Cooldown apres cloture | `REENTRY_COOLDOWN_MINUTES`, defaut `3`; pas de valeur trouvee dans `.env` | `config.py:71`, `risque.py:161-165` | Bloque une nouvelle entree jusqu'a `last_closed_at + 3 min`. |
| Source du timestamp de cooldown | `etat.last_closed_at_by_symbol` | `etat.py:35`, `etat.py:99-101`, `journal.py:187-194` | Mis a jour quand un trade ferme est journalise. |

## Valeurs d'apprentissage runtime

Aucun `learning_params.json` n'existe sous `runtime/accounts`. Les equivalents actuels sont:

| Fichier | `min_signal_score` | `risk_reward_ratio` | `max_trade_duration_minutes` | `max_trades_per_hour` | `position_size_multiplier` | Dernier ajustement |
|---|---:|---:|---:|---:|---:|---|
| `runtime/accounts/demo_metaquotes-demo_10010619935/learning_state.json` | `118.0` | `1.4` | `30` | `7` | `1.0` | `2026-05-07`: `max_trades_per_hour: 6 -> 7` |
| `runtime/accounts/demo_metaquotes-demo_106753054/learning_state.json` | `118.0` | `1.4` | `30` | `19` | `1.0` | `2026-05-10`: `max_trades_per_hour: 18 -> 19` |
| `runtime/learning_state.json` legacy/global | `90.0` | `1.4` | `30` | `8` | `1.8500000000000008` | `2026-05-06`: `position_size_multiplier: 1.80 -> 1.85` |
| `archives/pre_real_10usd_20260505_131248/runtime/learning_state.json` archive | `90.0` | `1.4` | `30` | `8` | `1.5000000000000004` | `2026-05-05`: score et sizing augmentes |

Stats notables:

- Compte `demo_metaquotes-demo_10010619935`: stats du `2026-05-06`, `2` trades, win rate `0.5`, PnL total `-14.0`, profit factor `0.69`.
- Compte `demo_metaquotes-demo_106753054`: stats du `2026-05-07`, `9` trades, win rate `0.1111`, PnL total `-13.04`, profit factor `0.31`. `wins + losses = 8`, donc un trade est probablement flat/non classe par le calcul actuel.
- Etat legacy/global: stats du `2026-05-04`, `49` trades gagnants sur `49`, PnL `5138.0`, ce qui a pousse `position_size_multiplier` a `1.85`.

## Chaine de decision actuelle

1. `TradingBotApp.initialize()` valide `.env`, prend le lock, initialise MT5, demarre web/Telegram/rapports, synchronise les positions et reconcilie les clotures recentes.
2. `run_loop()` maintient l'etat: reset journalier, reconnexion MT5, update balance garde-fous, latence, gestion positions ouvertes, reconciliation historique, diagnostic spread, apprentissage horaire.
3. A chaque scan, `strategie.analyser(connexion)` verifie etat bot/MT5, horaires, fenetres bloquees, news, latence, puis appelle `gestion_risque.can_open_new_position(symbol)`.
4. `indicateurs.analyse_scalping(connexion, symbol)` charge les timeframes configures, calcule EMA/RSI/ATR, applique les filtres spread/ATR/extension/volatilite, detecte un pullback EMA et retourne un `SignalTechnique`.
5. `strategie.py` garde le meilleur signal et bloque si le score est sous le seuil par symbole.
6. `main.open_signal_trade()` refait les controles positions, garde-fous, spread, validation progressive, frictions, score minimum appris, puis calcule volume, applique multiplicateur validation et multiplicateur apprentissage.
7. `main.open_signal_trade()` recalcule ensuite SL/TP a partir de la distance du signal et du RR appris, puis appelle `connexion.open_trade()`.
8. `connexion.open_trade()` construit une requete MT5 `TRADE_ACTION_DEAL` avec `volume`, `price`, `sl`, `tp`, `deviation`, `magic`, `comment`, puis synchronise l'etat positions.
9. `main.manage_open_positions()` appelle `gestion_risque.inspect_open_position()` pour TP partiels, break-even, trailing ATR et sorties temps/stagnation.
10. A la cloture, `record_closed_trade_event()` journalise le trade, met a jour `guardians`, `validation`, `learning` et `modes`, puis notifie Telegram.

## Dependances entre modules

```text
main.py
  -> config.py
  -> connexion.py
       -> config.py, etat.py, logger.py, MT5 API
  -> strategie.py
       -> config.py, etat.py, indicateurs.py, news.py, risque.py, logger.py
  -> risque.py
       -> config.py, etat.py, indicateurs.py
  -> guardians.py
       -> config.runtime_file()
  -> apprentissage.py
       -> config.runtime_file()
  -> validation.py, friction.py, modes.py, journal.py, telegram_bot.py, web_server.py, rapports.py

indicateurs.py
  -> config.py
  <- recoit connexion depuis strategie.py pour les donnees MT5

journal.py
  -> etat.py
  -> met a jour last_closed_at_by_symbol utilise par risque.py pour le cooldown
```

## Observations pour les taches suivantes

- La valeur pip XAUUSD est doublement hardcodee: `100.0` pour conversion pips et `1.0` pour valeur pip par lot.
- Le calcul de spread en pips dans `connexion.py` duplique le `pip_factor` de `indicateurs.py`.
- Le TP theorique du signal utilise `TAKE_PROFIT_RR`, mais le TP effectivement envoye a MT5 est remplace par `learning_manager.get_effective_rr_ratio()`.
- Les sorties partielles sont actives par defaut et declenchent un passage au break-even a TP1.
- Le cooldown existant est uniquement un cooldown post-cloture general, base sur `last_closed_at`, sans distinction SL/TP/manual.
- Les raisons de cloture reconciliees via historique sont souvent generiques (`broker_tp_sl_or_manual`, `history_reconcile`), ce qui compliquera la detection stricte d'un SL pour la tache cooldown post-SL.
- Le mode manager existe, mais le flux d'ouverture actuel est etiquete `legacy`; les multiplicateurs de mode ne semblent pas participer directement au sizing ou aux filtres actifs.
- Les timeframes effectifs `.env` sont `M1/M5/M15` (`SCALP_TIMEFRAME_ENTRY=1`, `CONFIRM=5`, `TREND=15`), meme si `config.py` a `scalp_timeframe_entry` par defaut a `5`.
