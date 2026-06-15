# Description detaillee du bot de trading

Ce document decrit le fonctionnement actuel du bot dans le depot `trading-bot`. Il est redige pour servir de base d'audit externe et de demande d'amelioration. Les secrets `.env` comme login, mot de passe MT5 et token Telegram ne sont pas recopies ici.

## 1. Objectif general

1. Le bot est un bot de scalping specialise XAUUSD.
2. Il se connecte a MetaTrader 5 via le module configure par `MT5_PYTHON_MODULE`, actuellement `mt5linux`.
3. Il scanne les marches en continu, cherche un setup de tendance + pullback, ouvre un ordre si les filtres sont valides, puis gere la position avec sorties partielles, break-even, trailing stop et sorties temporelles.
4. Le moteur de trading est actuellement en mode unique `legacy`.
5. Les anciens modes dynamiques (`normal`, `prudent`, `offensif`, `passif`, `micro`, `adaptatif`) ne modifient plus le trading.
6. Les protections ajoutees pour le trading reel restent actives: validation progressive, garde-fous de pertes, profil de capital, filtre news, controle spread/frictions, journalisation et reconciliation historique MT5.

## 2. Configuration actuelle principale

1. Symboles trades: `TRADING_SYMBOLS=XAUUSD`.
2. Timeframes scalping:
   - entree: `SCALP_TIMEFRAME_ENTRY=1`, donc M1.
   - confirmation: `SCALP_TIMEFRAME_CONFIRM=5`, donc M5.
   - tendance: `SCALP_TIMEFRAME_TREND=15`, donc M15.
3. Indicateurs:
   - `ATR_PERIOD=14`.
   - `RSI_PERIOD=14`.
   - `EMA_FAST=9`.
   - `EMA_SLOW=21`.
4. Seuils XAUUSD actuels:
   - `MIN_ATR_PIPS_GOLD=80.0`.
   - `MIN_PULLBACK_PIPS_GOLD=14.0`.
   - `MAX_SPREAD_PIPS_GOLD=35.0`.
   - `MIN_SIGNAL_SCORE_GOLD=110.0`.
   - `MAX_REJECTION_WICK_ATR_GOLD=0.60`.
5. Fenetre generale de trading:
   - `TRADING_START_HOUR_UTC=6`.
   - `TRADING_END_HOUR_UTC=20`.
6. Fenetre preferee pour l'or:
   - `GOLD_PREFERRED_START_HOUR_UTC=11`.
   - `GOLD_PREFERRED_END_HOUR_UTC=20`.
   - Hors de cette fenetre, le signal n'est pas interdit, mais son score recoit un bonus de session plus faible.
7. Risque:
   - `RISK_PER_TRADE_PERCENT=0.6`.
   - `MAX_POSITIONS_TOTAL=2`.
   - `MAX_POSITIONS_PER_SYMBOL=1`.
   - `MAX_DAILY_DRAWDOWN_PERCENT=3.0`.
   - `MAX_AUTO_LOT=1.0`.
   - `ALLOW_LOT_ABOVE_1=0`.
   - `ALLOW_MIN_VOLUME_RISK_OVERRUN=1`.
   - `MAX_MIN_VOLUME_RISK_PERCENT=10.0`.
8. Sorties:
   - `STOP_ATR_MULTIPLIER=1.5`.
   - `TAKE_PROFIT_RR=2.0`, mais attention: l'apprentissage peut remplacer le RR effectif.
   - `ENABLE_PARTIAL_TAKE_PROFIT=1`.
   - TP partiel 1: `PARTIAL_TP1_RR=1.0`, `PARTIAL_TP1_FRACTION=0.50`.
   - TP partiel 2: `PARTIAL_TP2_RR=1.5`, `PARTIAL_TP2_FRACTION=0.25`.
   - `MAX_TRADE_DURATION_MINUTES=30`, mais la logique de sortie utilise surtout les parametres symboliques `TIME_EXIT_*` de `config.py`.
9. News:
   - `ENABLE_NEWS_GUARD=1`.
   - pause avant news: 30 minutes.
   - pause apres news: 30 minutes.
   - `NEWS_HIGH_IMPACT_EVENTS_UTC=` est actuellement vide.
   - Les evenements news doivent etre dates, par exemple `NFP@2026-06-05T12:30`. Les formats flottants comme `NFP@12:30` sont ignores.

## 3. Demarrage du bot

1. Le point d'entree est `main.py`.
2. Au demarrage, le bot prend un lock fichier `runtime/trading-bot.lock`.
3. Si une autre instance tient deja le lock, le bot refuse de demarrer.
4. Il valide les variables requises dans `.env`.
5. Si le serveur MT5 ne contient pas le mot `demo`, il faut `ALLOW_LIVE_TRADING=1`; sinon la validation refuse l'environnement reel.
6. Il se connecte a MT5 avec `connexion.initialize()`.
7. Il lit le compte MT5 et met a jour l'etat global: balance, equity, connexion.
8. Il selectionne les symboles configures dans MT5.
9. Il cree ou relit une session de trading dans `runtime/accounts/<account_key>/trading_session.json`.
10. Il initialise les garde-fous avec la balance courante.
11. Il demarre le serveur web.
12. Il demarre Telegram.
13. Il demarre le service de rapports.
14. Il synchronise les positions ouvertes deja presentes dans MT5.
15. Il tente une reconciliation des trades fermes recents.
16. Il notifie Telegram avec `Mode: legacy` et la phase de validation courante.

## 4. Boucle principale

La boucle principale tourne tant que `self.running` est vrai.

1. Elle reset l'etat journalier si la date UTC a change.
2. Si MT5 n'est pas connecte, elle tente une reconnexion.
3. Toutes les 30 secondes, elle met a jour la balance dans les garde-fous.
4. Si le garde de latence est active, elle ping la cible configuree et stocke la latence.
5. Elle gere toutes les positions ouvertes.
6. Toutes les `STATUS_INTERVAL_SECONDS`, elle synchronise les positions MT5 et detecte les positions fermees.
7. Elle reconcilie aussi les trades fermes dans l'historique MT5.
8. Toutes les 60 secondes, elle enregistre les spreads observes dans le gestionnaire de frictions.
9. Toutes les heures, elle appelle l'apprentissage automatique simple.
10. Toutes les `SCAN_INTERVAL_SECONDS`, par defaut 10 secondes, elle cherche un nouveau signal.
11. Si un signal existe, elle appelle `open_signal_trade`.

## 5. Generation du signal

Le signal est produit par `strategie.py` et `indicateurs.py`.

### 5.1 Conditions generales avant analyse technique

1. Le bot doit etre actif.
2. MT5 doit etre connecte.
3. L'heure UTC doit etre entre `TRADING_START_HOUR_UTC` inclus et `TRADING_END_HOUR_UTC` exclu.
4. Aucune fenetre bloquee de `BLOCKED_UTC_WINDOWS` ne doit etre active.
5. Le filtre news ne doit pas bloquer.
6. Si le garde de latence est active, la latence doit etre inferieure a `MAX_LATENCY_MS`.
7. Le risk manager doit autoriser une nouvelle position:
   - bot actif;
   - drawdown journalier sous limite;
   - nombre de positions total sous limite;
   - pas deja une position ouverte sur le symbole;
   - cooldown apres cloture respecte.

### 5.2 Donnees de marche chargees

Pour chaque symbole, le bot charge:

1. 160 bougies sur le timeframe tendance, actuellement M15.
2. 160 bougies sur le timeframe confirmation, actuellement M5.
3. 160 bougies sur le timeframe entree, actuellement M1.
4. Le tick courant, avec bid, ask et spread.

Les DataFrames sont enrichis avec:

1. EMA rapide.
2. EMA lente.
3. RSI.
4. ATR.

### 5.3 Conversion en pips

1. Pour XAUUSD, le facteur pips est `100.0`.
2. Pour les autres symboles, le facteur est `10000.0`.
3. Exemple XAUUSD: une variation de prix de `1.00` vaut `100 pips` dans ce code.

### 5.4 Filtres avant setup

Le signal est refuse immediatement si:

1. Le spread depasse `MAX_SPREAD_PIPS_GOLD`.
2. L'ATR est sous `MIN_ATR_PIPS_GOLD`.
3. Le ratio `spread_pips / atr_pips` depasse `MAX_SPREAD_ATR_RATIO`, par defaut 0.25.
4. L'extension du prix par rapport a l'EMA rapide depasse `MAX_ENTRY_EXTENSION_ATR`, par defaut 0.65 ATR.
5. Pour XAUUSD, l'ATR n'est pas entre `MIN_VOLATILITY_ATR_GOLD` et `MAX_VOLATILITY_ATR_GOLD`, valeurs par defaut 60 et 300.

### 5.5 Setup buy

Un signal buy est cree si toutes les conditions suivantes sont vraies:

1. Sur M15, EMA rapide > EMA lente.
2. Sur M5, EMA rapide > EMA lente.
3. L'ecart EMA rapide/lente M15 en pips est >= `MIN_TREND_GAP_PIPS`, par defaut 2.
4. Pullback M1:
   - la bougie precedente cloture sous ou sur EMA rapide;
   - la derniere bougie cloture au-dessus de l'EMA rapide.
5. Profondeur du pullback buy >= `MIN_PULLBACK_PIPS_GOLD`.
6. Meche haute de la bougie d'entree <= `MAX_REJECTION_WICK_ATR_GOLD` ATR.
7. RSI de la bougie d'entree entre 43 et 70.
8. Prix d'entree theorique: ask courant.
9. Stop loss theorique: entree - `ATR * STOP_ATR_MULTIPLIER`.
10. Take profit theorique: entree + distance_stop * `TAKE_PROFIT_RR`.

### 5.6 Setup sell

Un signal sell est cree si toutes les conditions suivantes sont vraies:

1. Sur M15, EMA rapide < EMA lente.
2. Sur M5, EMA rapide < EMA lente.
3. L'ecart EMA rapide/lente M15 en pips est >= `MIN_TREND_GAP_PIPS`.
4. Pullback M1:
   - la bougie precedente cloture au-dessus ou sur EMA rapide;
   - la derniere bougie cloture sous l'EMA rapide.
5. Profondeur du pullback sell >= `MIN_PULLBACK_PIPS_GOLD`.
6. Meche basse de la bougie d'entree <= `MAX_REJECTION_WICK_ATR_GOLD` ATR.
7. RSI de la bougie d'entree entre 30 et 57.
8. Prix d'entree theorique: bid courant.
9. Stop loss theorique: entree + `ATR * STOP_ATR_MULTIPLIER`.
10. Take profit theorique: entree - distance_stop * `TAKE_PROFIT_RR`.

### 5.7 Score du signal

Le score est une somme ponderee:

1. `trend_score * 34`.
2. `slope_score * 14`.
3. `rsi_score * 16`.
4. `spread_score * 12`.
5. `extension_score * 8`.
6. `pullback_score * 10`.
7. `body_score * 6`.
8. `session_quality * 10`.

Details:

1. RSI ideal buy: 56.
2. RSI ideal sell: 44.
3. `trend_score` est plafonne a 2.
4. `slope_score` est plafonne a 2.
5. `pullback_score` est plafonne a 1.5.
6. `body_score` est plafonne a 1.2.
7. `session_quality` vaut 1.0 pendant la fenetre preferee du symbole, sinon 0.55.

### 5.8 Selection du signal

1. Le bot analyse tous les symboles configures.
2. Il conserve les signaux valides.
3. Il choisit le meilleur score.
4. Il compare au seuil de strategie:
   - XAUUSD: `MIN_SIGNAL_SCORE_GOLD`, actuellement 110.
   - FX: `MIN_SIGNAL_SCORE_FX`.
5. Ensuite, a l'ouverture, le bot compare aussi au seuil d'apprentissage effectif, qui est `max(seuil_config, learning.params.min_signal_score)`.

## 6. Ouverture d'ordre

L'ouverture est faite par `open_signal_trade`.

1. Le bot recupere `symbol_info`.
2. Il determine le profil capital selon l'equity.
3. Il limite le nombre de positions par:
   - `STRATEGY.max_positions_total`;
   - `STRATEGY.max_positions_per_symbol`;
   - les limites du profil capital.
4. Il verifie les garde-fous absolus.
5. Il verifie le spread via `safety_guardian.check_spread`.
6. Il reverifie le spread contre `MAX_SPREAD_PIPS_GOLD`.
7. Il verifie la phase de validation:
   - `shadow` bloque les ordres reels;
   - `micro`, `ramp_up` et `full` autorisent sous conditions de performance.
8. Il verifie les frictions:
   - spread actuel;
   - spread anormal;
   - slippage moyen observe;
   - temps d'execution moyen;
   - cout estime vs profit attendu;
   - ratio spread/ATR.
9. Il verifie le score minimum effectif:
   - `max(MIN_SIGNAL_SCORE_GOLD, learning.params.min_signal_score)`.
10. Il calcule le volume de base via le risk manager.
11. Il multiplie le volume par le multiplicateur de phase de validation:
   - `shadow`: 0.0, mais shadow bloque avant.
   - `micro`: 0.1.
   - `ramp_up`: 0.5.
   - `full`: 1.0.
12. Il multiplie aussi le volume par `learning.params.position_size_multiplier`.
13. Il normalise le volume selon `volume_step`, `volume_min`, `volume_max` du broker et le max autorise.
14. Il garde la distance de stop du signal initial.
15. Il calcule le RR effectif avec l'apprentissage:
   - `learning.get_effective_rr_ratio(STRATEGY.take_profit_rr)`.
   - Actuellement cette fonction retourne `learning.params.risk_reward_ratio`, et non le maximum entre config et apprentissage.
16. Il refuse le trade si le risque estime depasse la limite dure, sauf si:
   - le volume est le minimum broker;
   - `ALLOW_MIN_VOLUME_RISK_OVERRUN=1`;
   - le risque estime est sous `MAX_MIN_VOLUME_RISK_PERCENT`.
17. Il envoie un ordre MT5 market `TRADE_ACTION_DEAL`.
18. Le commentaire d'ordre est `scalp:<timeframes>:legacy`.
19. Si l'ordre est accepte, le contexte du trade est stocke pour enrichir le journal a la fermeture.
20. Telegram recoit une notification `OPEN`.

## 7. Calcul du volume et profils de capital

Les profils de capital sont:

1. `micro`: equity de 0 a 100.
   - risque max 0.20%.
   - max 1 position.
   - max volume 0.01.
   - drawdown journalier max 1.5%.
2. `starter`: equity de 100 a 500.
   - risque max 0.35%.
   - max volume 0.03.
   - drawdown journalier max 2.0%.
3. `standard`: equity de 500 a 2000.
   - risque max 0.50%.
   - max volume 0.10.
   - drawdown journalier max 2.5%.
4. `growth`: equity de 2000 a 10000.
   - risque max 0.60%.
   - max volume 0.50.
   - drawdown journalier max 3.0%.
5. `capital`: equity >= 10000.
   - risque max 0.40%.
   - max volume 1.00.
   - drawdown journalier max 2.0%.

Formule de volume:

1. `risk_percent = min(RISK_PER_TRADE_PERCENT, profile.risk_percent)`.
2. `risk_amount = equity * risk_percent / 100`.
3. `stop_pips = distance_stop * pip_factor`.
4. XAUUSD a une valeur de pip par lot codee a `1.0`.
5. Volume brut: `risk_amount / (stop_pips * pip_value_per_lot)`.
6. Volume normalise selon le broker.
7. Volume final applique ensuite:
   - multiplicateur de validation;
   - multiplicateur d'apprentissage;
   - max volume du profil et de la config.

## 8. Gestion des positions ouvertes

La gestion est faite par `manage_open_positions` et `RiskManager.inspect_open_position`.

Pour chaque position:

1. Le bot recupere le tick courant.
2. Il calcule:
   - direction;
   - prix courant de sortie;
   - distance de risque initiale;
   - gain courant en prix;
   - duree d'ouverture.
3. Si les sorties partielles sont activees:
   - a `PARTIAL_TP1_RR`, il ferme `PARTIAL_TP1_FRACTION` et demande le SL au break-even;
   - a `PARTIAL_TP2_RR`, il ferme `PARTIAL_TP2_FRACTION`.
4. Il ferme toute la position si:
   - duree >= `TIME_EXIT_PROFIT_MINUTES_GOLD` et profit positif;
   - duree >= `TIME_EXIT_HARD_MINUTES_GOLD`;
   - duree >= `STAGNATION_EXIT_MINUTES_GOLD`, gain inferieur au seuil de stagnation et profit <= 0.
5. Il deplace le SL au break-even quand le gain atteint `BREAK_EVEN_RR_GOLD`.
6. Il active un trailing stop quand le gain atteint `TRAIL_ACTIVATION_RR_GOLD`.
7. Le trailing stop est calcule sur M1, ATR 14, distance `ATR * TRAIL_ATR_MULTIPLIER_GOLD`.
8. A chaque fermeture, le trade est journalise, envoye aux garde-fous, a la validation et a l'apprentissage.

## 9. Validation progressive reel

La validation est persistante dans `runtime/accounts/<account_key>/validation_state.json`.

Phases:

1. `shadow`:
   - pas de trade reel;
   - decisions enregistrees seulement;
   - duree minimale 7 jours;
   - 20 trades requis;
   - volume multiplier 0.0.
2. `micro`:
   - trades reels autorises;
   - volume multiplier 0.1;
   - duree minimale 7 jours;
   - 15 trades requis avant transition.
3. `ramp_up`:
   - trades reels autorises;
   - volume multiplier 0.5.
4. `full`:
   - trades reels autorises;
   - volume multiplier 1.0.

Important:

1. En `shadow`, `open_signal_trade` refuse l'ordre mais enregistre une decision shadow.
2. En `micro`, le bot peut ouvrir un ordre, mais le volume est reduit a 10% avant normalisation broker.
3. Si la normalisation broker force le volume minimum, le risque reel peut etre plus eleve que prevu.
4. Les transitions normales demandent duree minimale, nombre de trades et performance acceptable.
5. Il existe une methode de passage force qui contourne les verrous.

## 10. Garde-fous absolus

Le module `guardians.py` maintient des limites persistantes dans `guardian_state.json`.

Limites par defaut:

1. Perte journaliere max: 3%.
2. Perte max par trade: 1%.
3. Pertes consecutives max: 5.
4. Spread max FX: 3 pips.
5. Spread max Gold: 50 pips.
6. Drawdown global max: 10%.
7. Trades max par heure: 5.
8. Pause automatique apres blocage: 60 minutes.

Le garde bloque si:

1. perte journaliere >= limite;
2. pertes consecutives >= limite;
3. drawdown global depuis peak >= limite;
4. trades par heure >= limite.

Le spread est verifie separement avant ouverture.

## 11. Filtre news

1. Si `ENABLE_NEWS_GUARD=0`, aucune news ne bloque.
2. Si active, le bot charge `NEWS_HIGH_IMPACT_EVENTS_UTC`.
3. Chaque evenement doit etre au format `NOM@YYYY-MM-DDTHH:MM`.
4. Les heures sans date comme `NFP@12:30` sont ignorees pour eviter de bloquer tous les jours.
5. Pour chaque evenement, le bot bloque de `pause_before_minutes` avant a `pause_after_minutes` apres.
6. Avec la config actuelle, la liste d'evenements est vide.

## 12. Apprentissage automatique simple

Le module `apprentissage.py` ajuste certains parametres selon les resultats.

Parametres internes:

1. `min_signal_score`.
2. `risk_reward_ratio`.
3. `max_trade_duration_minutes`.
4. `max_trades_per_hour`.
5. `entry_confidence_threshold`.
6. `position_size_multiplier`.

Regles principales:

1. Si win rate < 40%, augmente `min_signal_score` de 5.
2. Si win rate > 60%, reduit `min_signal_score` de 3.
3. Si profit factor < 1, reduit `position_size_multiplier` de 0.1.
4. Si profit factor > 2, augmente `position_size_multiplier` de 0.05.
5. Si trop de trades, reduit `max_trades_per_hour`.
6. Si trop peu de trades, augmente `max_trades_per_hour`.

Effet actuel sur le trading:

1. Le score minimum effectif est `max(score_config, learning.params.min_signal_score)`.
2. Le RR effectif est `learning.params.risk_reward_ratio`, pas `TAKE_PROFIT_RR`.
3. Le volume final est multiplie par `learning.params.position_size_multiplier`.

Point critique pour audit:

1. Si l'apprentissage a ete alimente par des resultats de demo ou de test irreels, il peut gonfler `position_size_multiplier`.
2. Si `risk_reward_ratio` interne vaut 1.4, alors `TAKE_PROFIT_RR=2.0` n'est pas respecte a l'ouverture.
3. `max_trades_per_hour` appris ne semble pas directement applique au `SafetyGuardian.limits.max_trades_per_hour`.

## 13. Journalisation et reconciliation

1. Les logs applicatifs vont dans `logs/bot.log`.
2. Les trades fermes vont dans `journal/trades_<account_key>.csv`.
3. Le bot garde aussi un journal global selon la configuration.
4. A l'ouverture, le bot stocke un contexte local:
   - score;
   - ATR;
   - spread;
   - ratio spread/ATR;
   - profondeur pullback;
   - taille corps bougie;
   - timeframe;
   - session;
   - mode `legacy`;
   - heure d'ouverture.
5. A la fermeture, ce contexte enrichit la ligne du journal.
6. Si le bot detecte une position disparue de MT5, il tente de reconstruire le trade depuis l'historique MT5.
7. Les trades fermes avant le debut de session courante peuvent etre ignores.

## 14. Interface web et Telegram

1. Le serveur web expose le statut du bot, la config, les garde-fous, la validation, le learning et les journaux.
2. L'API `/api/status` retourne `current_mode: legacy`.
3. L'API `/api/mode` refuse les changements de mode avec une erreur indiquant que les modes dynamiques sont desactives.
4. La commande Telegram `/mode` indique que le bot est en `legacy`.
5. Telegram peut notifier ouvertures, fermetures, partiels, changements importants et alertes.

## 15. Modes dynamiques

Historique:

1. Le depot contient encore `modes.py`.
2. Le fichier definit plusieurs modes: normal, prudent, offensif, passif, micro, adaptatif.
3. Ces modes modifiaient auparavant score minimum, taille position, spread max, SL, TP, etc.
4. Ils ont ete neutralises dans le moteur de trading car ils ont rendu le bot trop restrictif et ont empeche les trades.

Etat actuel:

1. `main.py` n'appelle plus `mode_manager.get_effective_config()` pour ouvrir un ordre.
2. `main.py` ne change plus automatiquement de mode.
3. Le commentaire d'ordre et la telemetry indiquent `legacy`.
4. Des references a `mode_manager` peuvent rester pour la compatibilite des performances et de l'interface, mais elles ne modifient plus la decision d'entree.

## 16. Points suspects a auditer en priorite

1. Le modele de signal est tres rigide:
   - tendance M15 et M5 doivent etre alignees;
   - pullback M1 doit traverser exactement l'EMA rapide;
   - RSI doit tomber dans une fenetre fixe;
   - wick rejection fixe;
   - extension ATR fixe.
2. Le score peut etre eleve surtout grace a la tendance, meme si l'entree est tardive ou si le pullback est mediocre.
3. Le filtre `entry_extension_atr` peut refuser beaucoup de trades en forte tendance, mais ceux qui passent peuvent encore etre pris apres un mouvement deja etendu.
4. La conversion pips XAUUSD utilise `100.0`; verifier que cela correspond bien au broker, aux digits et a la notion de pip souhaitee.
5. La valeur pip XAUUSD par lot est codee a `1.0`; verifier la valeur reelle du contrat broker.
6. Le RR effectif vient de l'apprentissage et peut ignorer `TAKE_PROFIT_RR=2.0`.
7. Le multiplicateur de taille de l'apprentissage peut augmenter le volume apres une periode de resultats favorables, meme si ces resultats ne sont pas robustes.
8. En phase `micro`, le volume est multiplie par 0.1 puis normalise; si le broker impose 0.01 lot minimum, le risque peut devenir plus important que le calcul initial.
9. `ALLOW_MIN_VOLUME_RISK_OVERRUN=1` autorise un risque superieur a la limite dure si le volume est le minimum broker et si le risque estime reste sous 10%.
10. Les sorties temporelles peuvent fermer des trades gagnants trop tot ou laisser des perdants jusqu'au hard timeout selon volatilite.
11. Les sorties partielles changent le profil RR reel: fermer 50% a 1R puis 25% a 1.5R reduit fortement le gain moyen si le TP final est rare.
12. Le bot ne semble pas backtester dans ce flux; il trade live/demo selon signaux temps reel.
13. Le filtre news est manuel; si la liste est vide, aucune news reelle ne bloque.
14. Les garde-fous de performance validation comparent des listes demo/shadow/reel qui peuvent etre vides ou pas comparables.
15. Les resultats passes dans l'apprentissage peuvent venir d'un autre compte ou contexte si les fichiers runtime ne sont pas isoles comme attendu.

## 17. Questions utiles pour une amelioration externe

1. Le setup tendance + pullback EMA est-il statistiquement positif sur XAUUSD M1/M5/M15 avec les couts reels?
2. Les seuils RSI actuels sont-ils justifies ou sur-optimises?
3. Faut-il remplacer le signal unique par un regime detector: tendance, range, volatilite extreme, news?
4. Le stop `1.5 ATR M1` est-il coherent avec un TP effectif parfois `1.4R`?
5. Les sorties partielles ameliorent-elles vraiment l'esperance ou seulement le win rate?
6. Le trailing stop ATR M1 est-il trop serre sur l'or?
7. Le calcul du volume XAUUSD correspond-il exactement au contrat MT5 du broker?
8. Faut-il desactiver l'apprentissage automatique tant qu'il n'est pas valide hors echantillon?
9. Faut-il separer les parametres demo, shadow et reel pour ne pas contaminer l'apprentissage?
10. Faut-il ajouter un vrai calendrier economique au lieu d'une liste manuelle?

