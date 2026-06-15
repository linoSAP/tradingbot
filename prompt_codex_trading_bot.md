# PROMPT AGENT CODEX — Refonte du bot de scalping XAUUSD
## Dépôt cible : `trading-bot`

---

> **Instructions générales à l'agent**
>
> Tu es un agent de développement expert en trading algorithmique et en Python/MT5.
> Tu vas modifier le dépôt `trading-bot` de façon incrémentale, module par module,
> en respectant scrupuleusement l'ordre des tâches ci-dessous.
>
> **Avant chaque tâche** :
> - Lis l'intégralité des fichiers concernés.
> - Vérifie l'API MT5 Python officielle (documentation MetaQuotes, module `mt5linux` ou `MetaTrader5`).
> - Pour toute formule financière, réfère-toi à des sources reconnues :
>   documentation MetaQuotes MT5, QuantLib, documentation officielle des brokers,
>   ou publications académiques (SSRN, arXiv finance).
> - Ne copie jamais les exemples de ce prompt tels quels : ils sont des guides
>   conceptuels. Tu dois écrire le code adapté au dépôt existant, après lecture
>   des fichiers réels.
> - Après chaque tâche, génère un résumé des changements effectués, des fichiers
>   modifiés, et des tests à exécuter pour valider.
>
> **Contraintes impératives** :
> - Ne pas casser la structure existante (lock fichier, Telegram, web server,
>   journalisation, validation progressive, garde-fous).
> - Tout nouveau paramètre doit être ajouté dans `.env` avec une valeur par défaut
>   sûre et documenté dans un commentaire.
> - Tout nouveau calcul financier doit logguer ses valeurs intermédiaires au niveau
>   DEBUG pour permettre l'audit.
> - Les tests doivent pouvoir tourner en mode `shadow` sans ouvrir d'ordre réel.

---

## CONTEXTE DU PROJET

Le bot est un scalper XAUUSD sur MetaTrader 5 via Python. Il utilise une stratégie
EMA 9/21 multi-timeframe (M1 entrée, M5 confirmation, M15 tendance) avec un système
de scoring, des garde-fous de risque, une validation progressive (shadow/micro/
ramp_up/full) et un module d'apprentissage automatique simple.

**Problèmes critiques identifiés lors de l'audit :**

1. Pip value XAUUSD codée en dur à `1.0` — potentiellement erroné selon le broker.
2. SL à `1.5 × ATR(M1)` — trop serré, dans la zone de bruit du marché de l'or.
3. Aucune détection de régime de marché (trend vs range vs volatilité extrême).
4. Aucun filtre de biais directionnel sur timeframe supérieur (H1/H4).
5. Module d'apprentissage actif sur sizing et RR sans validation hors échantillon.
6. Sorties partielles dégradant l'espérance mathématique réelle.
7. Cooldown post-SL insuffisant, permettant des rafales de trades perdants.
8. Score trop fortement pondéré sur la tendance, sous-pondérant la qualité d'entrée.

---

## TÂCHE 0 — Pré-requis : lecture et cartographie du dépôt

**Objectif** : Comprendre la structure exacte avant toute modification.

**Actions** :

1. Lire et cartographier les fichiers suivants dans leur intégralité :
   `main.py`, `strategie.py`, `indicateurs.py`, `risk_manager.py`,
   `guardians.py`, `apprentissage.py`, `config.py`, `connexion.py`, `modes.py`.

2. Identifier dans `config.py` ou dans le code tous les endroits où les valeurs
   suivantes sont définies ou utilisées :
   - `pip_factor` ou équivalent pour XAUUSD (chercher `100.0`)
   - `pip_value_per_lot` ou équivalent (chercher `1.0`)
   - `STOP_ATR_MULTIPLIER`
   - `PARTIAL_TP1_RR`, `PARTIAL_TP1_FRACTION`, `PARTIAL_TP2_RR`, `PARTIAL_TP2_FRACTION`
   - `TAKE_PROFIT_RR`
   - tout cooldown post-fermeture de position

3. Lire `runtime/accounts/*/learning_params.json` (ou équivalent) pour noter
   les valeurs actuelles apprises par le module d'apprentissage.

4. Produire en sortie un fichier `audit_cartographie.md` listant :
   - chaque fichier et sa responsabilité principale
   - chaque paramètre critique et sa valeur actuelle + fichier source
   - les dépendances entre modules (qui appelle quoi)

**Aucune modification de code dans cette tâche.**

---

## TÂCHE 1 — Correction critique : pip value XAUUSD dynamique

**Priorité** : BLOQUANTE — à effectuer avant toute autre modification.

**Problème** :
La valeur pip par lot pour XAUUSD est codée en dur dans le calcul de volume.
Sur MT5, cette valeur dépend du broker, de la taille du contrat (généralement
100 oz pour un lot standard) et de la précision de cotation (2 ou 3 décimales).
Une valeur incorrecte fausse tout le sizing par un facteur pouvant aller jusqu'à 100.

**Référence à consulter** :
- Documentation MetaQuotes MT5 Python : `symbol_info()` retourne `trade_tick_value`
  et `trade_tick_size`. Ces deux champs permettent de calculer la valeur monétaire
  exacte d'un mouvement de prix unitaire pour n'importe quel symbole et broker.
- La formule standard est : `pip_value_per_lot = (pip_size / tick_size) × tick_value`
  où `pip_size` est la taille d'un pip dans les unités du symbole (0.01 pour XAUUSD
  chez la plupart des brokers), `tick_size` et `tick_value` viennent de `symbol_info`.
- Vérifier également `symbol_info().trade_contract_size` qui retourne la taille
  du contrat en unités (typiquement 100 pour XAUUSD = 100 oz par lot standard).

**Actions** :

1. Dans `risk_manager.py` (ou le fichier qui calcule le volume), créer une fonction
   `get_pip_value_per_lot(symbol: str) -> float` qui :
   - Appelle `mt5.symbol_info(symbol)` pour récupérer `tick_value`, `tick_size`,
     et `contract_size` en temps réel.
   - Calcule la valeur pip dynamiquement selon la formule référencée ci-dessus.
   - Logge au niveau INFO les valeurs intermédiaires :
     `tick_value`, `tick_size`, `contract_size`, `pip_size`, `pip_value_per_lot`.
   - Lève une exception explicite si `symbol_info()` retourne `None`.
   - Met en cache le résultat pour éviter des appels MT5 à chaque trade, avec
     invalidation du cache toutes les heures.

2. Remplacer toutes les occurrences de la valeur codée en dur (`1.0`) dans le
   calcul de volume par un appel à cette nouvelle fonction.

3. Dans `.env`, ajouter un paramètre de sécurité :
   ```
   # Valeur pip par lot XAUUSD attendue (vérification de cohérence au démarrage)
   # Mettre à 0 pour désactiver la vérification. Exemple : 1.0 pour contrat 100oz
   EXPECTED_PIP_VALUE_XAUUSD=0
   ```
   Au démarrage, si `EXPECTED_PIP_VALUE_XAUUSD > 0`, le bot compare la valeur
   calculée dynamiquement à la valeur attendue. Si l'écart dépasse 10%, il logge
   une alerte CRITICAL et bloque le démarrage sauf si `ALLOW_PIP_VALUE_MISMATCH=1`.

4. Même logique pour `pip_factor` (le facteur de conversion en pips, actuellement
   `100.0` pour XAUUSD) : le dériver de `1.0 / tick_size` plutôt que de le coder
   en dur, et vérifier la cohérence avec le nombre de digits du symbole via
   `symbol_info().digits`.

**Tests attendus** :
- Logger la valeur calculée en mode shadow sur un compte demo.
- Vérifier manuellement dans MT5 (clic droit → Spécification du symbole) que
  `trade_tick_value`, `trade_tick_size` et `trade_contract_size` correspondent.
- Simuler un calcul de volume sur un equity fictif de 1000 USD, risque 0.6%,
  stop 150 pips, et vérifier que le lot résultant est cohérent avec un calculateur
  externe (myfxbook.com/forex-calculators/position-size).

---

## TÂCHE 2 — Correction du stop-loss : passer de ATR(M1) à ATR(M5) avec plancher structurel

**Priorité** : HAUTE

**Problème** :
Le SL actuel à `1.5 × ATR(M1)` place le stop dans la zone de bruit normale du
marché de l'or sur M1. L'ATR M1 capture le bruit tick-à-tick. Le résultat observé
est une chasse systématique du SL avant que le setup ne se déroule (9 trades perdants
sur 9 le 07/05/2026 dans les logs fournis).

**Principe de correction** :
Un SL professionnel sur XAUUSD scalping doit être placé au-delà d'un niveau que
le prix a une raison structurelle de ne pas franchir si le setup est valide.
Deux approches complémentaires :

- **ATR du timeframe de confirmation (M5)** : l'ATR M5 lisse le bruit M1 et
  reflète la volatilité à l'échelle où le setup est confirmé.
- **Swing structurel M5** : le plus bas (pour un BUY) ou le plus haut (pour un SELL)
  des N dernières bougies M5, avec une marge de sécurité.

Le SL final est le maximum des deux distances (le plus large), ce qui garantit
que même en volatilité élevée, le stop n'est pas dans la zone de bruit.

**Référence à consulter** :
- Concept du "structural stop" : placer le SL juste au-delà du swing high/low
  récent le plus significatif sur le timeframe de confirmation. Rechercher
  "structural stop loss scalping" sur des ressources de trading quantitatif
  (par exemple, articles de Dave Bergstrom sur le swing-based SL, ou la
  documentation de la bibliothèque `backtesting.py` pour les exemples de SL adaptatif).
- Pour le calcul du swing low/high sur un DataFrame pandas : chercher l'index
  du minimum/maximum sur une fenêtre glissante dans les N dernières bougies.

**Actions** :

1. Dans `config.py` ou `.env`, ajouter les paramètres suivants avec leurs valeurs
   par défaut :
   ```
   # Stop Loss — nouvelle logique
   STOP_ATR_TIMEFRAME_GOLD=5          # Timeframe ATR pour SL (5 = M5)
   STOP_ATR_MULTIPLIER_GOLD=2.0       # Multiplier ATR M5 (était 1.5 sur M1)
   STOP_SWING_LOOKBACK_GOLD=10        # Nombre de bougies M5 pour le swing structurel
   STOP_SWING_MARGIN_PIPS_GOLD=5.0    # Marge de sécurité au-delà du swing (en pips)
   STOP_USE_STRUCTURAL=1              # 1 = prendre le max(ATR, swing), 0 = ATR seul
   ```

2. Dans `strategie.py` ou le module de calcul du signal, créer une fonction
   `compute_stop_distance(direction, df_m5, symbol_info, atr_m5, config) -> float`
   qui :
   - Calcule `stop_atr = atr_m5 × STOP_ATR_MULTIPLIER_GOLD` (en unités de prix).
   - Si `STOP_USE_STRUCTURAL=1` :
     - Pour un BUY : trouve le minimum des low sur les `STOP_SWING_LOOKBACK_GOLD`
       dernières bougies M5, ajoute `STOP_SWING_MARGIN_PIPS_GOLD` en dessous.
     - Pour un SELL : trouve le maximum des high sur les N dernières bougies M5,
       ajoute la marge au-dessus.
     - Calcule `stop_structural` comme la distance entre le prix d'entrée et ce niveau.
   - Retourne `max(stop_atr, stop_structural)`.
   - Logge les deux distances calculées pour audit.

3. Remplacer dans `open_signal_trade` (ou équivalent) l'ancien calcul de distance
   SL par un appel à cette nouvelle fonction.
   **Important** : la distance SL retournée est ensuite utilisée pour calculer le
   volume (via la formule de risque) ET pour positionner le SL réel de l'ordre MT5.
   Vérifier que les deux usages sont mis à jour.

4. Adapter le calcul du TP en conséquence : `tp_distance = sl_distance × TAKE_PROFIT_RR`.

**Tests attendus** :
- En mode shadow, logger pour chaque signal : `stop_atr_m5`, `stop_structural`,
  `stop_final`, `tp_final`, et le RR résultant.
- Vérifier sur les données historiques du 07/05/2026 (heure des trades perdants)
  que les SL calculés avec la nouvelle logique auraient survécu aux mouvements
  observés avant le take profit.

---

## TÂCHE 3 — Implémentation du détecteur de régime de marché

**Priorité** : HAUTE

**Problème** :
Le bot trade dans tous les contextes de marché : tendance propre, range, volatilité
de news, retournement. Un scalping trend-following (EMA pullback) n'a d'espérance
positive que dans les phases de tendance propre. En range ou en volatilité extrême,
chaque entrée est un pari à pile ou face avec des frictions.

**Concept** :
Un détecteur de régime à deux dimensions : force de tendance (ADX) et niveau de
volatilité relative (ATR actuel vs ATR moyen). Ce détecteur produit un label parmi :
`TREND_NORMAL`, `TREND_HIGH_VOL`, `RANGE`, `EXTREME_VOL`, `UNKNOWN`.

Le signal de trading n'est autorisé que dans `TREND_NORMAL`. Les autres régimes
bloquent les entrées ou déclenchent un comportement adapté.

**Référence à consulter** :
- ADX (Average Directional Index) de J. Welles Wilder : indicateur non-directionnel
  mesurant la force de tendance. ADX > 25 indique une tendance, ADX < 20 un range.
  Chercher l'implémentation dans `pandas_ta` ou `ta-lib` (déjà utilisé dans
  `indicateurs.py` ?). Sinon, l'algorithme de calcul ADX est documenté dans
  "New Concepts in Technical Trading Systems" (Wilder, 1978) et sur Investopedia.
- Volatilité relative : comparer l'ATR courant à sa moyenne mobile sur N périodes.
  Un ratio > 2.0 indique une volatilité anormale (news, spike).
- Pour l'implémentation dans pandas : chercher `pandas_ta.adx()` ou calculer
  manuellement à partir des colonnes high/low/close du DataFrame M15.

**Actions** :

1. Dans `config.py` ou `.env`, ajouter :
   ```
   # Détection de régime
   REGIME_TIMEFRAME=15             # Timeframe pour ADX (15 = M15)
   REGIME_ADX_PERIOD=14            # Période ADX
   REGIME_ADX_TREND_MIN=25         # ADX minimum pour considérer une tendance
   REGIME_ADX_RANGE_MAX=20         # ADX maximum pour considérer un range
   REGIME_ATR_PERIOD=14            # Période ATR pour volatilité relative
   REGIME_ATR_BASELINE_PERIOD=50   # Période de la moyenne de référence ATR
   REGIME_ATR_EXTREME_RATIO=2.0    # Ratio ATR/moyenne au-delà duquel = volatilité extrême
   REGIME_ATR_HIGH_RATIO=1.5       # Ratio ATR/moyenne = volatilité élevée mais tradeable
   ENABLE_REGIME_FILTER=1          # 0 pour désactiver (rétrocompatibilité)
   ```

2. Créer un nouveau fichier `regime.py` contenant une classe `RegimeDetector` avec :

   - `__init__(self, config)` : initialise les paramètres depuis config.
   - `detect(self, df_m15: pd.DataFrame) -> dict` : retourne un dictionnaire :
     ```python
     {
       "label": "TREND_NORMAL" | "TREND_HIGH_VOL" | "RANGE" | "EXTREME_VOL" | "UNKNOWN",
       "adx": float,          # valeur ADX courante
       "atr_current": float,  # ATR courant
       "atr_baseline": float, # ATR moyen de référence
       "atr_ratio": float,    # ratio atr_current / atr_baseline
       "is_tradeable": bool,  # True uniquement si label == TREND_NORMAL
       "reason": str          # explication textuelle du label
     }
     ```
   - La logique de classification doit être :
     1. Si les données M15 sont insuffisantes (moins de `REGIME_ATR_BASELINE_PERIOD`
        bougies) → label `UNKNOWN`, `is_tradeable=False`.
     2. Calculer ADX(14) sur M15.
     3. Calculer ATR(14) courant et ATR moyen sur les 50 dernières bougies.
     4. Si `atr_ratio > REGIME_ATR_EXTREME_RATIO` → `EXTREME_VOL`, non tradeable.
     5. Sinon si `adx < REGIME_ADX_RANGE_MAX` → `RANGE`, non tradeable.
     6. Sinon si `adx >= REGIME_ADX_TREND_MIN` et `atr_ratio <= REGIME_ATR_HIGH_RATIO`
        → `TREND_NORMAL`, tradeable.
     7. Sinon si `adx >= REGIME_ADX_TREND_MIN` et `atr_ratio > REGIME_ATR_HIGH_RATIO`
        → `TREND_HIGH_VOL`, non tradeable (tendance mais trop volatile pour M1).
     8. Autres cas → `UNKNOWN`, non tradeable par précaution.

3. Dans `strategie.py`, instancier `RegimeDetector` et appeler `detect()` au début
   de chaque cycle de scan. Si `ENABLE_REGIME_FILTER=1` et `is_tradeable=False`,
   retourner immédiatement `None` (pas de signal) avec log DEBUG du reason.

4. Ajouter le champ `regime_label` dans le contexte du trade stocké à l'ouverture,
   pour que le journal CSV contienne le régime au moment de l'entrée.

5. Exposer le régime courant dans l'API `/api/status` du serveur web.

6. Notifier Telegram lorsque le régime change (ex : passage de `TREND_NORMAL`
   à `EXTREME_VOL`).

**Tests attendus** :
- Rétrospectivement sur les données du 07/05/2026, calculer le régime heure par
  heure et vérifier qu'il aurait bloqué ou autorisé les trades correctement.
- Vérifier que le bot reste silencieux pendant les phases de range évidents
  (regarder les historiques de prix XAUUSD sur des jours calmes : Asian session
  typiquement entre 0h et 6h UTC).

---

## TÂCHE 4 — Filtre de biais directionnel sur H1

**Priorité** : HAUTE

**Problème** :
Le bot peut prendre des positions BUY sur M15 alors que la tendance H1 est clairement
baissière, et vice-versa. Ces trades counter-trend ont une probabilité de succès
structurellement plus faible.

**Concept** :
Utiliser la position du prix par rapport à une EMA lente sur H1 comme filtre
directionnel. Uniquement BUY si prix > EMA_H1. Uniquement SELL si prix < EMA_H1.
Ce filtre seul réduit considérablement les trades contre-tendance de fond.

**Référence à consulter** :
- Concept du "higher timeframe bias filter" : pratique standard en trading
  algorithmique multi-timeframe. Référence académique : "Multi-Timeframe Technical
  Analysis" — chercher des articles sur SSRN avec les termes "multi-timeframe
  momentum filter" ou "higher timeframe trend filter".
- Dans MT5 Python : charger des bougies H1 via `mt5.copy_rates_from_pos()` avec
  `TIMEFRAME_H1`. La mécanique est identique aux chargements M15/M5/M1 déjà présents.

**Actions** :

1. Dans `config.py` ou `.env`, ajouter :
   ```
   # Filtre biais directionnel H1
   ENABLE_H1_BIAS_FILTER=1
   H1_BIAS_EMA_PERIOD=50         # EMA lente sur H1 pour le biais directionnel
   H1_BIAS_CANDLES=100           # Nombre de bougies H1 à charger
   H1_BIAS_BUFFER_PIPS=0         # Zone neutre autour de l'EMA (0 = pas de zone neutre)
   ```

2. Dans `indicateurs.py`, ajouter une fonction `compute_h1_bias(symbol, config)`
   qui :
   - Charge `H1_BIAS_CANDLES` bougies H1 via MT5.
   - Calcule l'EMA(`H1_BIAS_EMA_PERIOD`) sur le close.
   - Retourne un dictionnaire :
     ```python
     {
       "bias": "BUY" | "SELL" | "NEUTRAL",
       "price": float,    # dernier close H1
       "ema": float,      # valeur EMA H1 courante
       "distance_pips": float  # distance price/EMA en pips
     }
     ```
   - Si `H1_BIAS_BUFFER_PIPS > 0`, retourner `NEUTRAL` quand le prix est dans
     la zone tampon autour de l'EMA.

3. Dans `strategie.py`, intégrer ce filtre après la détection de régime :
   - Si `ENABLE_H1_BIAS_FILTER=1` :
     - Un signal BUY n'est autorisé que si `h1_bias["bias"] == "BUY"`.
     - Un signal SELL n'est autorisé que si `h1_bias["bias"] == "SELL"`.
     - Si `h1_bias["bias"] == "NEUTRAL"`, bloquer le signal avec log DEBUG.
   - Logguer la valeur du biais H1 à chaque scan pour audit.

4. Ajouter `h1_bias` et `h1_ema` dans le contexte du trade.

5. Optimisation : mettre en cache le biais H1 et le recalculer uniquement
   à la fermeture d'une nouvelle bougie H1 (toutes les 60 minutes), pas à
   chaque cycle de scan de 10 secondes.

**Tests attendus** :
- Vérifier sur les données du 07/05/2026 si le biais H1 était BUY ou SELL
  pendant la session de trades perdants. Si SELL ou NEUTRAL, le filtre aurait
  bloqué tous ces trades.

---

## TÂCHE 5 — Cooldown intelligent post-SL

**Priorité** : HAUTE

**Problème** :
La capture d'écran montre 9 trades en moins de 2 heures, dont 8 perdants. Le bot
ré-entre dès qu'un signal passe le score, sans attendre que le contexte de marché
change. Des rafales de SL consécutifs indiquent que le marché n'est pas dans les
conditions pour lesquelles la stratégie est conçue.

**Actions** :

1. Dans `config.py` ou `.env`, ajouter :
   ```
   # Cooldown post-SL
   COOLDOWN_AFTER_SL_MINUTES=15       # Pause après 1 SL sur le même symbole
   COOLDOWN_AFTER_2SL_MINUTES=60      # Pause après 2 SL consécutifs sur le même symbole
   COOLDOWN_AFTER_3SL_MINUTES=240     # Pause après 3 SL consécutifs (4h)
   COOLDOWN_CONSECUTIVE_SL_RESET=1    # Réinitialiser le compteur après un trade gagnant
   ```

2. Dans `risk_manager.py` (ou `guardians.py`), maintenir un état par symbole :
   ```python
   # Structure à conserver en mémoire (et éventuellement en fichier runtime)
   symbol_cooldown_state = {
     "XAUUSD": {
       "consecutive_sl_count": 0,
       "last_sl_timestamp": None,
       "cooldown_until": None
     }
   }
   ```

3. À chaque fermeture de position (dans la logique de gestion des positions
   ouvertes), mettre à jour cet état :
   - Si fermeture en SL (profit < 0 et close_reason == "sl") :
     - Incrémenter `consecutive_sl_count`.
     - Calculer `cooldown_until` selon la table de config.
   - Si fermeture en TP ou autre (profit >= 0) et `COOLDOWN_CONSECUTIVE_SL_RESET=1` :
     - Remettre `consecutive_sl_count` à 0.

4. Dans `strategie.py` (conditions préalables au scan), vérifier si
   `cooldown_until` est dans le futur pour le symbole concerné. Si oui,
   retourner `None` avec log INFO indiquant la durée de cooldown restante.

5. Notifier Telegram quand un cooldown est activé (ex : "⚠️ XAUUSD — cooldown
   60 min après 2 SL consécutifs").

**Note importante** :
Le paramètre `cooldown` déjà existant dans le code (cooldown après cloture)
doit être conservé. Le nouveau cooldown post-SL vient s'y ajouter, il ne le
remplace pas. Vérifier qu'ils ne se contredisent pas.

---

## TÂCHE 6 — Révision du scoring : rééquilibrage des poids

**Priorité** : MOYENNE-HAUTE

**Problème** :
Le score actuel alloue 48 points sur 110 à la tendance seule (`trend_score × 34`
+ `slope_score × 14`). Un trade peut donc atteindre le seuil de 110 avec une
tendance forte mais une entrée de mauvaise qualité (pullback médiocre, spread
limite, extension élevée). Le score ne discrimine pas assez sur la qualité
d'entrée elle-même.

**Principe de révision** :
Maintenant que la tendance est filtrée en amont (régime + biais H1), le score
doit se concentrer sur la **qualité de l'entrée** : profondeur du pullback,
qualité du body de la bougie, spread, RSI optimal, absence d'extension.
La tendance garde un poids mais moins dominant.

**Actions** :

1. Lire attentivement le calcul de score actuel dans `strategie.py` pour identifier
   toutes les composantes et leurs poids exacts.

2. Proposer une révision des poids selon cette logique générale (les valeurs exactes
   sont à calibrer, mais l'ordre de magnitude doit respecter ces proportions) :

   | Composante         | Poids actuel (approx.) | Poids cible (approx.) | Raison |
   |--------------------|------------------------|-----------------------|--------|
   | trend_score        | 34                     | 20                    | Déjà filtré par régime + H1 |
   | slope_score        | 14                     | 10                    | Idem |
   | rsi_score          | 16                     | 18                    | Qualité momentum |
   | pullback_score     | 10                     | 20                    | Qualité d'entrée — clé |
   | body_score         | 6                      | 14                    | Conviction de la bougie |
   | spread_score       | 12                     | 12                    | Coût direct, garder |
   | extension_score    | 8                      | 6                     | Déjà dans les filtres |

   **Important** : ne pas modifier les poids sans d'abord faire tourner le bot
   en mode shadow sur au moins 3 jours avec les deux systèmes en parallèle (ancien
   et nouveau score loggués) pour comparer la distribution des scores et le taux
   de filtrage.

3. Ajouter dans le journal CSV les colonnes `score_detail_trend`, `score_detail_pullback`,
   `score_detail_body`, `score_detail_rsi`, `score_detail_spread` pour permettre
   l'analyse post-hoc de la contribution de chaque composante aux trades gagnants
   et perdants.

4. Ajouter dans `.env` un mode de comparaison :
   ```
   SCORE_VERSION=2   # 1 = ancienne pondération, 2 = nouvelle pondération
   ```
   Les deux versions coexistent dans le code, sélectionnées par ce paramètre.
   En mode shadow, logguer les deux scores pour chaque signal.

---

## TÂCHE 7 — Révision des sorties : simplification vers TP unique + break-even

**Priorité** : MOYENNE

**Problème** :
Le système de sorties partielles actuel (TP1 50% à 1R, TP2 25% à 1.5R) produit
un gain moyen pondéré d'environ 1.37R au lieu de 2R théorique, sans certitude
que le TP final est atteint. Sur un SL serré et avec les frictions spread de l'or,
l'espérance mathématique résultante peut être négative.

**Calcul de référence** (à vérifier avec les données réelles du journal) :
- Gain moyen si TP1+TP2+TP3 tous atteints : 50%×1R + 25%×1.5R + 25%×2R = 1.375R
- Gain moyen si TP1 atteint, TP2 non : 50%×1R + 25%×(-1R) + 25%×(-1R) = 0R
- Le système est rentable seulement si le taux de succès de TP1 est très élevé
  ET que TP2 et TP3 s'enchaînent bien.

**Concept de remplacement** :
TP unique à 2R avec activation du break-even à 0.8R. Ce système est plus simple
à backtester, plus prévisible, et maximise les gains sur les trades qui "partent".

**Actions** :

1. Dans `.env`, ajouter :
   ```
   # Mode de sortie
   EXIT_MODE=PARTIAL         # PARTIAL = ancien système, SINGLE = TP unique
   SINGLE_TP_RR=2.0          # RR pour le TP unique (mode SINGLE)
   SINGLE_BE_RR=0.8          # Seuil de déclenchement du break-even (mode SINGLE)
   SINGLE_BE_BUFFER_PIPS=2   # Buffer au-dessus/dessous du prix d'entrée pour le BE
   ```

2. Dans le gestionnaire de positions, conditionner la logique de sortie
   à `EXIT_MODE` :
   - `PARTIAL` : comportement actuel inchangé.
   - `SINGLE` :
     - Placer le TP à l'ouverture à `entree + sl_distance × SINGLE_TP_RR`.
     - Quand le gain flottant atteint `sl_distance × SINGLE_BE_RR`, déplacer
       le SL au niveau du prix d'entrée + `SINGLE_BE_BUFFER_PIPS` (break-even
       légèrement positif pour couvrir les frictions).
     - Pas de fermeture partielle.
     - Le trailing stop ATR existant reste actif au-delà du break-even.

3. En mode shadow, logger pour chaque position les deux sorties simulées
   (PARTIAL et SINGLE) pour permettre la comparaison.

4. Ne pas désactiver le mode PARTIAL immédiatement. Passer à `EXIT_MODE=SINGLE`
   en production uniquement après 50 trades shadow en mode SINGLE avec
   un résultat moyen positif.

---

## TÂCHE 8 — Neutralisation sécurisée du module d'apprentissage sur le sizing

**Priorité** : MOYENNE

**Problème** :
Le module d'apprentissage peut réduire le `risk_reward_ratio` effectif en dessous
du `TAKE_PROFIT_RR` configuré, et augmenter le `position_size_multiplier` sur la
base de résultats non représentatifs (demo, shadow, petits échantillons). Ces
modifications silencieuses rendent le bot imprévisible et potentiellement
non-conforme à ses propres règles de risque.

**Actions** :

1. Dans `.env`, ajouter :
   ```
   # Contrôle du module d'apprentissage
   LEARNING_AFFECT_SIZING=0      # 0 = désactiver l'effet sur position_size_multiplier
   LEARNING_AFFECT_RR=0          # 0 = désactiver l'effet sur risk_reward_ratio
   LEARNING_AFFECT_SCORE=1       # 1 = conserver l'ajustement du score minimum
   LEARNING_MIN_TRADES=50        # Nombre minimum de trades réels avant activation
   LEARNING_MAX_SIZE_MULT=1.2    # Plafond absolu du position_size_multiplier
   LEARNING_MIN_SIZE_MULT=0.5    # Plancher absolu du position_size_multiplier
   LEARNING_MAX_RR=3.0           # Plafond absolu du risk_reward_ratio appris
   LEARNING_MIN_RR=1.5           # Plancher absolu (ne jamais descendre sous 1.5R)
   ```

2. Dans `apprentissage.py`, appliquer ces paramètres :
   - Si `LEARNING_AFFECT_SIZING=0` : `position_size_multiplier` est toujours
     retourné à 1.0 quelle que soit la logique d'apprentissage.
   - Si `LEARNING_AFFECT_RR=0` : `risk_reward_ratio` retourne toujours
     `TAKE_PROFIT_RR` de la config.
   - Quel que soit le mode, appliquer les plafonds et planchers.
   - Si le nombre de trades dans l'historique est inférieur à `LEARNING_MIN_TRADES`,
     forcer `position_size_multiplier=1.0` et `risk_reward_ratio=TAKE_PROFIT_RR`.

3. Remettre les fichiers `learning_params.json` à leurs valeurs par défaut
   (telles que définies dans `apprentissage.py`) avant le prochain démarrage.
   **Attention** : ne pas supprimer l'historique des trades qui alimente
   l'apprentissage — uniquement réinitialiser les paramètres calculés.

4. Ajouter dans Telegram et dans l'API `/api/status` l'état du module
   d'apprentissage : valeurs actuelles des paramètres, nombre de trades
   utilisés pour le calcul, et indicateurs `LEARNING_AFFECT_SIZING` /
   `LEARNING_AFFECT_RR`.

---

## TÂCHE 9 — Isolation des données d'apprentissage par contexte de trading

**Priorité** : BASSE-MOYENNE

**Problème** :
L'apprentissage peut être alimenté par des trades shadow ou demo dont les
conditions d'exécution (spread simulé, pas de slippage réel) ne sont pas
représentatives du trading réel. Cela peut biaiser `position_size_multiplier`
à la hausse sur des résultats artificiellement bons.

**Actions** :

1. Dans le journal des trades (CSV et/ou base de données), s'assurer que chaque
   trade est tagué avec son contexte :
   ```
   trade_context: "shadow" | "micro" | "ramp_up" | "full"
   is_real_order: bool   # True si un ordre MT5 réel a été passé
   ```
   Ces champs existent peut-être déjà — vérifier avant d'ajouter.

2. Dans `apprentissage.py`, filtrer les trades utilisés pour le calcul des
   paramètres selon :
   ```
   LEARNING_USE_SHADOW=0       # 0 = exclure les trades shadow du calcul
   LEARNING_USE_MICRO=0        # 0 = exclure les trades micro (volume ×0.1)
   LEARNING_USE_DEMO_ACCOUNT=0 # 0 = exclure si le compte est identifié comme demo
   ```

3. Si après filtrage le nombre de trades est inférieur à `LEARNING_MIN_TRADES`,
   utiliser les valeurs par défaut (pas d'apprentissage actif).

---

## TÂCHE 10 — Calibration et documentation finale

**Priorité** : POST-IMPLÉMENTATION

**Actions** :

1. **Documentation** : mettre à jour (ou créer) un fichier `ARCHITECTURE.md`
   dans le dépôt décrivant :
   - La nouvelle chaîne de décision complète (régime → biais H1 → signal EMA →
     scoring → ouverture → gestion → sortie).
   - Tous les nouveaux paramètres `.env` avec leurs valeurs par défaut et leur
     impact.
   - Les formules de calcul de pip value, volume, SL et TP avec leurs sources.

2. **Mode shadow étendu** : faire tourner le bot en mode shadow pendant au moins
   7 jours après toutes les modifications, en loggant pour chaque cycle de scan :
   - Le régime détecté.
   - Le biais H1.
   - Le nombre de signaux bloqués par chaque filtre.
   - Le score de chaque signal (même bloqué).
   - La décision finale et son motif.

3. **Rapport de performance shadow** : créer un script `scripts/shadow_report.py`
   qui lit le journal shadow et produit :
   - Nombre de signaux bloqués par filtre (régime, biais H1, cooldown, score).
   - Distribution des scores des signaux bloqués vs autorisés.
   - Win rate simulé (en supposant que les ordres shadow auraient été exécutés).
   - Espérance mathématique simulée avec les nouveaux SL/TP.

4. **Checklist pré-production** : avant de passer en mode `micro` ou `ramp_up`,
   vérifier manuellement :
   - [ ] Pip value dynamique validée contre la spec MT5 du broker.
   - [ ] Au moins 50 trades shadow avec nouveau SL/TP loggués.
   - [ ] Win rate shadow > 45% sur ces 50 trades.
   - [ ] Aucun cooldown de plus de 4 heures consécutives sur une session London/NY.
   - [ ] Module d'apprentissage avec `LEARNING_AFFECT_SIZING=0` et
         `LEARNING_AFFECT_RR=0` confirmés.
   - [ ] Régime correctement identifié sur les sessions passées (validation visuelle).

---

## ANNEXE A — Ordre d'implémentation recommandé

```
TÂCHE 0  → Cartographie (aucun risque, obligatoire)
TÂCHE 1  → Pip value dynamique (bloquant, priorité absolue)
TÂCHE 8  → Neutralisation apprentissage (sécurité, avant tout trade)
TÂCHE 5  → Cooldown post-SL (sécurité immédiate)
TÂCHE 2  → Nouveau SL (impact direct sur chasse du prix)
TÂCHE 3  → Détecteur de régime (filtrage des contextes défavorables)
TÂCHE 4  → Filtre biais H1 (filtrage directionnel)
TÂCHE 6  → Révision scoring (optimisation, moins urgente)
TÂCHE 7  → Révision sorties (optimisation, à valider en shadow)
TÂCHE 9  → Isolation données apprentissage (hygiène long terme)
TÂCHE 10 → Documentation et calibration (obligatoire avant production)
```

---

## ANNEXE B — Paramètres `.env` récapitulatifs (nouveaux uniquement)

```dotenv
# === TÂCHE 1 : Pip value ===
EXPECTED_PIP_VALUE_XAUUSD=0
ALLOW_PIP_VALUE_MISMATCH=0

# === TÂCHE 2 : Stop Loss ===
STOP_ATR_TIMEFRAME_GOLD=5
STOP_ATR_MULTIPLIER_GOLD=2.0
STOP_SWING_LOOKBACK_GOLD=10
STOP_SWING_MARGIN_PIPS_GOLD=5.0
STOP_USE_STRUCTURAL=1

# === TÂCHE 3 : Régime ===
ENABLE_REGIME_FILTER=1
REGIME_TIMEFRAME=15
REGIME_ADX_PERIOD=14
REGIME_ADX_TREND_MIN=25
REGIME_ADX_RANGE_MAX=20
REGIME_ATR_PERIOD=14
REGIME_ATR_BASELINE_PERIOD=50
REGIME_ATR_EXTREME_RATIO=2.0
REGIME_ATR_HIGH_RATIO=1.5

# === TÂCHE 4 : Biais H1 ===
ENABLE_H1_BIAS_FILTER=1
H1_BIAS_EMA_PERIOD=50
H1_BIAS_CANDLES=100
H1_BIAS_BUFFER_PIPS=0

# === TÂCHE 5 : Cooldown ===
COOLDOWN_AFTER_SL_MINUTES=15
COOLDOWN_AFTER_2SL_MINUTES=60
COOLDOWN_AFTER_3SL_MINUTES=240
COOLDOWN_CONSECUTIVE_SL_RESET=1

# === TÂCHE 6 : Score ===
SCORE_VERSION=2

# === TÂCHE 7 : Sorties ===
EXIT_MODE=PARTIAL
SINGLE_TP_RR=2.0
SINGLE_BE_RR=0.8
SINGLE_BE_BUFFER_PIPS=2

# === TÂCHE 8 : Apprentissage ===
LEARNING_AFFECT_SIZING=0
LEARNING_AFFECT_RR=0
LEARNING_AFFECT_SCORE=1
LEARNING_MIN_TRADES=50
LEARNING_MAX_SIZE_MULT=1.2
LEARNING_MIN_SIZE_MULT=0.5
LEARNING_MAX_RR=3.0
LEARNING_MIN_RR=1.5

# === TÂCHE 9 : Isolation données ===
LEARNING_USE_SHADOW=0
LEARNING_USE_MICRO=0
LEARNING_USE_DEMO_ACCOUNT=0
```

---

## ANNEXE C — Sources de référence pour l'agent

L'agent doit consulter ces ressources (et non les copier) pour implémenter
chaque composante correctement :

- **MT5 Python API officielle** :
  `https://www.mql5.com/en/docs/python_metatrader5`
  Fonctions clés : `symbol_info()`, `copy_rates_from_pos()`, `order_send()`.

- **Calcul ADX** :
  Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*.
  Implémentation Python : bibliothèque `pandas_ta` — `pandas_ta.adx()`.
  Documentation : `https://github.com/twopirllc/pandas-ta`.

- **Pip value et contrat XAUUSD** :
  MetaQuotes symbol specification :
  `symbol_info().trade_tick_value`, `.trade_tick_size`, `.trade_contract_size`.
  Référence broker : vérifier dans MT5 → Market Watch → clic droit → Specification.

- **Structural stop loss** :
  Concept de swing high/low pour placement de SL : rechercher "swing-based stop
  loss quantitative trading" sur SSRN (`https://ssrn.com`).

- **Détection de régime** :
  Pour une implémentation simple ADX-based : documentation LuxAlgo sur les
  régimes de marché (`https://www.luxalgo.com/blog/market-regimes-explained`).
  Pour une implémentation avancée HMM (non requise dans ce sprint) :
  bibliothèque `hmmlearn` en Python.

- **Espérance mathématique des sorties partielles** :
  Tharp, V. K. *Trade Your Way to Financial Freedom* — chapitre sur l'espérance.
  Calculer : E = (win_rate × avg_gain) - (loss_rate × avg_loss) pour chaque
  configuration de sortie.

---

*Fin du prompt. Toute question de l'agent sur une ambiguïté du code existant
doit être posée avant de modifier, pas après.*
