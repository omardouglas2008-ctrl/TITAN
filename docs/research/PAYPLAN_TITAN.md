# FTMO weekly pay plan, applied to TITAN (planning model, not a backtest)

Run: `cd python && python -m titan.research.payplan_sim --sims 400` (2026-12-15, seed 7, 104 weeks,
400 paths per row). Code: `python/titan/research/payplan_sim.py`; tests in
`python/tests/test_brain_and_payplan.py`.

**Read this first.** No price data is used. Every row assumes an edge (win rate, payoff, trades per day,
costs 0.05 R per trade, 2% of losses at 2 R). None of these edges has been measured for TITAN. The
table answers "what edge would TITAN need for the plan to work at the approved risk", nothing more.
The model is planning arithmetic only and is barred from trading code by tests.

## Why the existing pay-plan numbers don't carry over

The "FTMO weekly pay plan" doc models a different bot (StackLeverage 3x/4x/6x, includes a bitcoin
position, files `quest_50k/...`, not in this repo). TITAN is limited to 0.10-0.25% risk per trade
(0.50% only for validated strategies) by Omar's 2026-12-13 decisions. At those limits the challenge
alone needs +40 R (phase 1, +10%) and +20 R (phase 2, +5%) at 0.25% risk, so the time to the first
reward is set almost entirely by **R earned per trading day = expectancy x trades per day**.

## Results

Edges: no edge = 40% wins at 1.5 R; thin = 42% / 1.6 R; modest = 45% / 1.7 R; good = 48% / 1.8 R;
all at 1 trade per day except "selective" (0.5/day). Fee $619 (config, provisional). 4 accounts are
bought one a week; reward every 2 weeks, 80% split, balance assumed to reset to $100k after a reward.
Bot bank pays 15% of the balance above 4 fees every Friday (rule from the pay-plan doc).

| Plan | Edge | Expectancy (R/trade, net) | First reward, months: median (1 in 10 slower) | Paths with any reward in 2 yrs | Net $/month over 2 yrs: median (1 in 10 worse) | Weeks paying $250+ after first reward | Median Friday pay after first reward | Breaches / yr |
|---|---|---|---|---|---|---|---|---|
| approved 0.25% everywhere | no edge (costs only) | -0.06 | never | 0% | -$207 (-$310) | 0% | $0 | 2.11 |
| approved 0.25% everywhere | thin edge | +0.03 | 18.0 (23.2) | 8% | -$103 (-$207) | 27% | $89 | 0.49 |
| approved 0.25% everywhere | modest edge | +0.15 | 16.3 (21.9) | 74% | $497 (-$103) | 60% | $421 | 0.02 |
| approved 0.25% everywhere | good edge | +0.28 | 10.1 (15.9) | 100% | $2,659 ($1,278) | 86% | $961 | 0.01 |
| approved 0.25% everywhere | good edge, selective | +0.28 | 17.5 (21.6) | 69% | $375 (-$103) | 61% | $442 | 0.01 |
| PROPOSAL 0.50% in challenge, 0.25% funded | no edge (costs only) | -0.06 | 14.0 (21.2) | 8% | -$388 (-$595) | 13% | $0 | 5.5 |
| PROPOSAL 0.50% in challenge, 0.25% funded | thin edge | +0.03 | 13.8 (21.6) | 55% | -$103 (-$336) | 33% | $116 | 2.24 |
| PROPOSAL 0.50% in challenge, 0.25% funded | modest edge | +0.15 | 8.7 (15.9) | 98% | $1,526 ($423) | 66% | $477 | 0.37 |
| PROPOSAL 0.50% in challenge, 0.25% funded | good edge | +0.28 | 5.3 (8.7) | 100% | $3,686 ($2,318) | 88% | $984 | 0.05 |
| PROPOSAL 0.50% in challenge, 0.25% funded | good edge, selective | +0.28 | 9.9 (16.1) | 98% | $1,369 ($480) | 68% | $468 | 0.05 |
| 1 account, 0.25% | good edge | +0.28 | 10.4 (15.9) | 100% | $689 ($348) | 48% | $247 | 0.00 |

## Findings

1. **Four accounts are the safe lever.** They multiply payout about 4x without raising risk on any
   account. With a good edge, 4 accounts at 0.25% clear Omar's $1,000-per-period goal; 1 account doesn't.
2. **At 0.25% the plan is slow.** Even with a good edge the first reward is ~10 months away; with a
   modest edge ~16 months, and 1 in 4 paths get nothing in 2 years.
3. **Trade frequency matters as much as edge.** Halving trades per day roughly doubles the wait.
   "Don't force trades" stays: the answer is more *independent valid* setups (7 strategies), not lower bars.
4. **Without a real edge, more accounts and more risk only burn fees faster** (-$207/month at 0.25%,
   -$388/month at 0.50%). The plan must wait for strategies that pass validation.
5. **Decision for Omar, not applied:** using the already-approved 0.50% (validated strategies only) in
   the challenge phase, where the worst case is the $619 fee rather than funded capital, roughly halves
   the time to first reward for a validated edge. It is a change to how risk is applied, so it's Omar's call.

## Model limits
Same trades on every live account (one bot); fixed-fraction of initial balance; no swaps; no
weekend gaps beyond the 2 R tail; FTMO balance-after-reward reset is an assumption; FTMO may change rules.
