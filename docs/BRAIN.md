# TITAN Brain (learning layer) — design and first code

The Brain is how TITAN learns from its own results without letting learning raise risk on its own.
It is deterministic Python, not Claude. The four Claude agents argue about *changes*; the Brain keeps
the *evidence*. Code: `python/titan/brain/` (research stage, not wired to the EA yet).

## What it does
| Part | File | Output | Effect on trading |
|---|---|---|---|
| Evidence ledger | `evidence.py` | Per (strategy, version, regime): trades, mean R, a shrunk estimate and an 80% lower bound | none directly |
| Strategy weight | `weights.py` | `w_strategy` in [0, 1] for `score = setup_quality x regime_fit x validated_edge_weight` and §6 adaptive risk | **decreases apply at once; increases wait for Omar's approval record** |
| Drift alarm | `drift.py` | Page-Hinkley alarm when results fall below the approved backtest expectancy | feeds R4/R3, which can only suspend |

## Why these choices
- **Skeptical prior.** Every cell starts at "no edge" worth 30 trades, so a lucky streak earns nothing:
  10 winners in a row still give weight 0. Weight comes from the *lower bound*, and full weight needs a
  lower bound of +0.15 R per trade after costs.
- **Per regime.** A trend strategy can be good in TRENDING and bad in RANGING. Cells are per regime so
  the selector learns where each strategy works, which is the core of the 7-strategy design.
- **One-way ratchet.** Same rule as R3: automation may reduce or suspend, only Omar may raise.
- **Drift is slow on gold, and that's measured.** Trade results have an SD of about 1.4 R, so with the
  calibrated defaults (delta 0.20 R, threshold 20 R) a strategy that drops from +0.2 R to -0.3 R is
  flagged after a median of ~60 trades, with ~7% false alarms per 200 trades at the expected edge.
  The R3 hard loss caps (3 R / 8 R) stay as the fast backstop.

## The learning loop
1. EA journal → closed trades with strategy, version, regime, session, costs, net R.
2. Brain updates cells, weights and drift every trade (backtest OOS, demo and live kept separate).
3. Weekly: the Researcher proposes a change from Brain evidence; the Skeptic and Execution Reviewer
   attack it; the Judge rules approve / reject / test further.
4. Approved ideas are pre-registered and tested in the MT5 Strategy Tester (walk-forward, Monte Carlo).
5. Omar approves any version or weight increase. Nothing deploys automatically.

## Not done yet
Wiring to the EA (weights file the EA reads and clamps), DB tables for cells, and the agents' use of
Brain evidence. These belong to Phases 5, 8 and 9 and wait for those phases' approval.
