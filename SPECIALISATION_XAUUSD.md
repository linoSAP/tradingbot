# Comportement global du bot XAUUSD

Ce document décrit le comportement attendu du bot dans sa configuration spécialisée XAUUSD. Le bot doit rester capable de travailler sur un compte démo comme sur un compte réel, avec des historiques séparés, des phases de validation conservées, et une gestion du risque adaptée au capital disponible.

## Objectif

Le bot est conçu pour analyser le marché de l'or (`XAUUSD`), détecter des opportunités de scalping, ouvrir des trades quand les conditions sont réunies, gérer les positions ouvertes, journaliser les résultats, puis adapter progressivement certains paramètres à partir des performances observées.

Le bot ne doit pas s'arrêter de travailler simplement parce que le compte change. Il doit distinguer les contextes :

- démo avec gros capital, par exemple `100K+`
- réel avec petit capital, par exemple `10 $`
- réel avec capital plus important, par exemple `10K`

Chaque contexte doit avoir ses propres états runtime, journaux et statistiques afin d'éviter que les résultats démo influencent les décisions ou rapports du réel.

## Symboles et timeframes

Par défaut, le bot est spécialisé sur :

```env
TRADING_SYMBOLS=XAUUSD
```

L'analyse utilise trois horizons :

```env
SCALP_TIMEFRAME_ENTRY=1
SCALP_TIMEFRAME_CONFIRM=5
SCALP_TIMEFRAME_TREND=15
```

Le rôle des timeframes est le suivant :

- `M1` : entrée et timing court terme
- `M5` : confirmation intermédiaire
- `M15` : tendance principale

Le bot cherche donc des entrées courtes, mais dans une structure de marché confirmée.

## Cycle de travail

À chaque boucle, le bot :

1. vérifie la connexion MT5 ;
2. synchronise le solde, l'equity et les positions ouvertes ;
3. met à jour les garde-fous de risque ;
4. gère les positions déjà ouvertes ;
5. analyse le marché ;
6. filtre les signaux ;
7. ouvre un trade si toutes les conditions passent ;
8. réconcilie les positions fermées par TP, SL ou fermeture manuelle ;
9. journalise les résultats ;
10. met à jour la validation, les garde-fous et l'apprentissage.

Même lorsqu'il n'ouvre aucun trade, le bot doit continuer à scanner, diagnostiquer, enregistrer l'état courant et expliquer dans les logs pourquoi les signaux sont refusés.

## Conditions d'ouverture

Un trade ne peut être ouvert que si toutes les couches suivantes valident l'entrée.

### 1. État général

Le bot doit être actif, connecté à MT5, dans la fenêtre horaire autorisée, hors période de news bloquée, et sans blocage de latence si le garde-latence est activé.

### 2. Conditions de marché

Le signal XAUUSD doit passer les filtres techniques :

- tendance EMA cohérente sur la tendance principale ;
- confirmation de tendance sur le timeframe intermédiaire ;
- pullback détecté ;
- RSI dans une zone acceptable ;
- ATR suffisant ;
- volatilité ni trop faible ni extrême ;
- spread acceptable ;
- ratio spread/ATR acceptable ;
- bougie d'entrée suffisamment significative ;
- score technique supérieur au minimum configuré.

### 3. Garde-fous

Le bot vérifie ensuite :

- perte journalière maximale ;
- drawdown global maximal ;
- pertes consécutives ;
- spread maximum ;
- nombre maximal de trades par heure ;
- nombre maximal de positions ouvertes.

La limite opérationnelle souhaitée est :

```env
MAX_TRADES_PER_HOUR=5
```

## Phases de validation

Les phases de validation restent actives. Elles ne remplacent pas la logique métier du bot ; elles modulent simplement l'autorisation et la taille des trades.

### Shadow

Le bot analyse le marché et enregistre les décisions, mais n'envoie pas d'ordre réel.

### Micro

Le bot peut envoyer des ordres réels, mais avec une taille réduite par la phase.

La phase micro sert à tester l'exécution réelle, le slippage, le spread, les refus broker et le comportement du bot avec un capital limité.

### Ramp Up

Le bot augmente progressivement la taille autorisée si la phase précédente est validée.

### Full

Le bot utilise la taille normale calculée par la gestion du risque, tout en respectant les limites globales.

## Gestion du capital

Le bot sélectionne automatiquement un profil de capital selon l'equity du compte.

Exemples :

- `10 $` réel : profil très petit capital ;
- `10K` réel : profil capital plus large ;
- `100K+` démo : profil gros capital.

Chaque profil définit :

- risque maximal par trade ;
- positions maximales ;
- volume maximal ;
- drawdown journalier maximal.

Le compte réel à `10 $` ne doit pas être comparé à l'ancien compte démo. Ses résultats, pertes, gains, blocages et statistiques doivent partir de son propre capital de départ.

## Gestion des lots

Le bot calcule d'abord un volume théorique selon :

- equity ;
- pourcentage de risque ;
- distance du stop-loss ;
- valeur du pip ;
- phase de validation ;
- mode de trading ;
- apprentissage.

Ensuite, il normalise le volume selon les contraintes du broker :

- `volume_min` ;
- `volume_step` ;
- `volume_max`.

Si le volume calculé est trop petit pour le broker, le bot peut l'ajuster au minimum broker lorsque la configuration l'autorise. Ce comportement est utile pour les petits comptes, car un compte de `10 $` peut souvent produire un volume théorique inférieur au minimum accepté.

Les limites souhaitées sont :

```env
MAX_AUTO_LOT=1.0
ALLOW_LOT_ABOVE_1=0
ALLOW_MIN_VOLUME_RISK_OVERRUN=1
MAX_MIN_VOLUME_RISK_PERCENT=10.0
```

Comportement attendu :

- le bot ne doit pas ouvrir automatiquement plus de `1.00 lot` ;
- les lots supérieurs à `1.00` doivent exiger une configuration manuelle explicite ;
- si le broker refuse un lot trop petit, le bot peut monter au minimum broker ;
- si ce minimum broker devient trop risqué, le bot doit refuser le trade.

## Démo et réel

Le bot doit pouvoir passer d'un compte démo à un compte réel sans mélanger :

- journal des trades ;
- état de validation ;
- état des garde-fous ;
- statistiques d'apprentissage ;
- session de test ;
- capital de référence.

Le contexte du compte est identifié par :

- type de compte : `demo` ou `real` ;
- serveur MT5 ;
- login MT5.

Les données runtime doivent être séparées par compte dans :

```text
runtime/accounts/<account_key>/
```

Les journaux de trades doivent aussi être séparés par compte, avec un alias courant conservé pour l'interface :

```text
journal/trades_<account_key>.csv
journal/trades.csv
```

## Journalisation

Chaque trade fermé doit être enregistré avec :

- heure de fermeture UTC ;
- ticket ;
- symbole ;
- direction ;
- volume ;
- prix d'entrée ;
- prix de sortie ;
- stop-loss ;
- take-profit ;
- profit ;
- raison de fermeture ;
- score du setup ;
- ATR d'entrée ;
- spread d'entrée ;
- timeframe ;
- durée du trade.

Le bot doit ignorer les anciens trades fermés avant le début de la session courante, afin que la réconciliation MT5 ne réimporte pas l'historique d'un autre contexte.

## Sécurité réelle

Pour un serveur MT5 réel, le bot exige une confirmation explicite :

```env
ALLOW_LIVE_TRADING=1
```

Sans cette variable, le bot refuse de démarrer sur un serveur qui ne ressemble pas à une démo.

Cette protection évite de lancer accidentellement le réel avec une configuration prévue pour la démo.

## Comportement attendu avec 10 $

Sur un compte réel de `10 $`, le bot doit :

- continuer à analyser le marché ;
- continuer à afficher les raisons de refus ;
- utiliser la phase micro si elle est active ;
- limiter fortement les tailles ;
- ne pas importer les résultats démo ;
- ne pas bloquer à cause d'un ancien capital de `100K+` ;
- journaliser uniquement les résultats de ce test réel ;
- refuser les trades dont le minimum broker dépasse le plafond de risque configuré.

Avec un si petit capital, il est normal que plusieurs signaux soient refusés si le minimum de lot broker rend le stop-loss trop dangereux. Le bot doit toutefois continuer à scanner et à documenter ces refus.

## Comportement attendu avec démo 100K+

Sur démo, le bot peut travailler avec un gros capital et produire plus de données d'observation.

Cependant :

- la démo ne doit pas polluer le réel ;
- les lots restent plafonnés automatiquement à `MAX_AUTO_LOT` ;
- les lots supérieurs à `1.00` demandent `ALLOW_LOT_ABOVE_1=1` ;
- les résultats démo restent dans le contexte démo.

## Paramètres importants

```env
TRADING_SYMBOLS=XAUUSD
SCALP_TIMEFRAME_ENTRY=1
SCALP_TIMEFRAME_CONFIRM=5
SCALP_TIMEFRAME_TREND=15

RISK_PER_TRADE_PERCENT=0.6
MAX_DAILY_DRAWDOWN_PERCENT=3.0
MAX_POSITIONS_TOTAL=2
MAX_POSITIONS_PER_SYMBOL=1

MAX_AUTO_LOT=1.0
ALLOW_LOT_ABOVE_1=0
ALLOW_MIN_VOLUME_RISK_OVERRUN=1
MAX_MIN_VOLUME_RISK_PERCENT=10.0

MAX_SPREAD_PIPS_GOLD=35.0
MIN_SIGNAL_SCORE_GOLD=118.0
MIN_ATR_PIPS_GOLD=80.0
MIN_PULLBACK_PIPS_GOLD=18.0
```

## Principe central

La stratégie doit rester stable : analyse technique, scoring, filtres de marché, gestion du trade et sorties ne doivent pas changer selon l'historique du compte précédent.

Ce qui doit s'adapter automatiquement, c'est le contexte :

- capital disponible ;
- type de compte ;
- limites de lot ;
- garde-fous ;
- journaux ;
- état de validation ;
- apprentissage ;
- session de test.

Le bot doit donc continuer à travailler, mais chaque compte doit avoir sa propre mémoire.
