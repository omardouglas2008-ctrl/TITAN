# TITAN decision log

Decisions are changed only by Omar, and every change is recorded here with a date. Claude must not
silently change risk limits, acceptance thresholds or architecture decisions.

## 2026-12-13 — Phase 0 approval (Omar)

Omar approved the architecture (`docs/ARCHITECTURE.md`) and the phased development process
(`docs/PHASE0_AUDIT.md`), with these decisions:

### Risk
| Item | Decision | Config key |
|---|---|---|
| Initial risk per trade | 0.10%–0.25% of equity | `risk_per_trade_min_pct`, `risk_per_trade_max_pct` |
| Maximum risk per trade | 0.50%, only for a strategy that has passed validation | `risk_per_trade_validated_max_pct` |
| Combined open risk | 0.50% initially | `max_open_risk_pct` |
| Absolute combined ceiling | 1.00%; raising toward it needs Omar's explicit approval | `max_open_risk_ceiling_pct` |
| Max open positions | 2, same direction only (initially) | `max_open_positions`, `allow_opposite_positions` |
| Basis | Actual account equity and broker specs read from the terminal | — |
| Drawdown lockouts | Configurable, stricter than FTMO, not bypassable by AI. Current values: daily restrict 2% / stop 3% (FTMO 5%), total restrict 5% / stop 7% (FTMO 10%) | `daily_loss_*`, `total_loss_*` |

### Weekend
- Holding is allowed only where the account type and current FTMO rules allow it (Swing: allowed, re-verify before deployment).
- Configurable per strategy (`weekend_holding = STRATEGY_OPT_IN`). A strategy must declare it supports holding.
- Gap risk is counted in the guardian's worst-case loss. Until the gap allowance has been measured from data, `weekend_gap_allowance_points = null` and **no position is held over the weekend**.
- Spread, swap and reopening volatility: no new entries in the last `weekend_no_new_entries_minutes_before_close` minutes before the close or the first `weekend_reopen_no_entries_minutes` after reopening. Triple-swap and weekend swap costs are included in the worst-case cost.
- No trade is ever opened to exploit the market close.

### Deployment
- Development and initial testing on Omar's PC. Design supports moving to a Windows VPS later (paths and secrets from config/environment, no machine-specific hard-coding). A VPS is not required for development.
- Secure configuration (secrets never in the repo) and reliable recovery after restarts (persistent state + reconciliation before new orders).

### FTMO server and account
- The EA detects server, login, company and margin mode automatically. No server name is hard-coded.
- Trading stays disabled until Omar confirms the detected server and login during account setup (`account.expected_server`, `account.expected_login`).

### NasdaqDay
- TITAN is fully independent: it does not modify, merge with or depend on NasdaqDay. Its location is not needed.

### Process
- Live trading disabled (`live_trading_enabled = false`). Each phase: run its tests, report results, then wait for approval.
- Pre-registered strategy acceptance thresholds in `docs/PHASE0_AUDIT.md` §8 are approved as part of the process and are frozen.

### Backtesting must validate the real MQL5 code (new requirement)
- Strategy approval evidence comes **only** from running the compiled TITAN EA (same `.ex5` as for demo) in the MT5 Strategy Tester on real ticks, so the actual MQL5 strategy, risk and execution code is what gets tested.
- Python orchestrates tester runs, validates data, and computes walk-forward, Monte Carlo, stress and FTMO-simulation results from the EA's own trade and decision logs.
- Python reference models are for research only; their results never count toward approval.
- Execution behaviour (SL verification, retcode handling, partial fills, duplicates after restart) is tested in the tester and on demo, not simulated in Python.

## 2026-12-14 — Sustainable payout objective (Omar)

**Business objective:** a robust system that can produce consistent FTMO rewards, with an initial
planning goal of **≥ $1,000 payout per eligible reward period** on the $100k 2-Step account.

| Reward ratio | Gross simulated profit needed | % of $100k |
|---|---|---|
| 80% (2-Step default) | $1,250.00 | 1.25% |
| 90% (Scaling Plan / Premium conditions met) | $1,111.12 | 1.11% |

Verified 2026-12-14 on [ftmo.com](https://ftmo.com/en/faq/how-do-i-withdraw-my-profits/): 2-Step reward is 80%
of simulated profit, rising to 90% if Scaling Plan or Premium Programme conditions are met; a claim
can be requested on the 14th day after the first trade or any later day.

**Rules (binding):**
1. Account protection and FTMO objectives come first.
2. Optimise for consistent, positive risk-adjusted performance and long-term survival.
3. ~1.25% per period is sought only when market conditions support it. It is a **planning figure,
   not a trading target**.
4. The payout target is **never an input** to risk %, position size, strategy selection, trade
   frequency or the Risk Guardian. Enforced: `payout_planning.influences_trading` must be `false`
   or the config is rejected.
5. A missed target never triggers more trades, bigger size, martingale, revenge trading or recovery
   sizing.
6. Gross profit, reward share, estimated payout and actual payout are tracked **separately**
   (`reward_periods` table).
7. Not every period will be profitable; reports must show losing and flat periods.
8. Part of each withdrawal is reserved for future challenge fees (see the reserve policy below).
   Money needed for essential expenses is never used to recover trading losses.

**Engineering note (Claude):** 1.25% per 14-day period at 0.10–0.25% risk per trade means about
+5 R (at 0.25%) to +12.5 R (at 0.10%) net per period. At a realistic expectancy of +0.2 R per trade
that's ~25–60 winning-expectancy trades per period, more than the current 3-trades/day cap and the
"don't force trades" rule are likely to produce. Over a year it is ~30%+, which is high for this risk
level. Backtests (Phase 5) will show what the strategies actually support; if it's less, the target
is what changes, not the risk.

## 2026-12-14 — Replacement-challenge reserve policy (Omar)

| Rule | Value | Where enforced |
|---|---|---|
| Contribution rate | **50%** of every *actual received* payout | `research/reserve.py` |
| Reserve target | current fee of one replacement $100k 2-Step challenge × **1.25** | `ReservePolicy.target` |
| After target is reached | **25%** of future payouts | `contribution()` |
| Payout that crosses the target | 50% until the target is hit, 25% of the remainder of that payout | `contribution()` |
| Fee unknown | stay at 50% (safer) | `contribution()` |
| Balance falls below target again (fee rises, or after an approved purchase) | back to 50% | `contribution()` |
| Source of money | only payouts FTMO has actually paid; simulated profit and estimated payouts never count | DB trigger on `reserve_ledger` |
| Separation | reserve balance tracked in its own ledger, never mixed with trading capital or equity | `reserve_ledger` table |
| Purchases | **never automatic**; every challenge purchase needs Omar's approval | `auto_purchase=false` (config rejects `true`); withdrawals require `approved_by` |
| Trading | reserve target/balance never influence trading or risk | config + import-boundary test |

**Challenge fee (updated 2026-12-14 by Omar):** provisional standard fee **$619 USD** →
reserve target **$773.75 USD** (incl. 25% buffer). This is *not* Omar's confirmed purchase price
(`challenge_fee_status = PROVISIONAL`). Before buying, Omar provides the actual checkout amount;
the config is then updated to that amount and the status set to `CONFIRMED`. The fee stays a
config value, never hard-coded.

## 2026-12-15 — XAUUSD.sim compatibility exception (Omar)

Omar's FTMO 10k Swing free trial runs on **OANDA-Demo-1** in the OANDA MT5 terminal (with
NasdaqDay attached; never touched). Gold there is `XAUUSD.sim` ("Simulated Trading - Rolling
Gold"), which reports base **and** profit currency USD instead of XAU/USD.
Omar chose: accept it **only when explicitly configured** — a compatibility exception, not a
weakening of validation. His follow-up the same day tightened this: identity must be verified
from authoritative metadata, otherwise reject. Implemented as: config `instrument.symbol` +
`allow_usd_base_currency: true` + `expected_spec` (the full broker metadata Omar verified) are
all required; a `--symbol` on the command line alone is not enough. Shipped config: all off.
Account identity: `expected_server/login` only with `identity_verified_by/source`; the trial on
OANDA-Demo-1 is NOT assumed to be FTMO's (docs/ACCOUNT_VERIFICATION.md).

| Rule | Where enforced |
|---|---|
| Auto-detection never selects a USD/USD symbol; only an explicit `--symbol` / configured name can | `MT5Connector.find_gold_symbol` |
| The name must be XAUUSD + suffix (no `GOLD.sim`, `XAUEUR.sim`, …); profit currency must be USD | `_usd_base_gold` |
| The exception covers only the named symbol | `_usd_base_allowed` |
| Broker description/path must say gold/XAU; contract size must be exactly 100 oz | `SymbolSpec.problems` |
| All standard checks still apply: tick size/value (= contract × tick size), digits/point, volume min/step/max, trade mode, profit currency USD, **calculation mode** (FOREX/CFD/CFDLEVERAGE/FOREX_NO_LEVERAGE only), **margin currency** (XAU or USD) | `SymbolSpec.problems` (applies to every symbol, not only .sim) |
| Any missing/inconsistent value → rejected, health BLOCKED | `validated_symbol_spec`, `evaluate_health` |
| Exact spec + ACCEPTED/REJECTED + reasons logged | `MT5Connector.assess_symbol` (logger `titan.data.mt5`) |
| Live trading stays disabled | config |

## 2026-12-15/16 — Target profile = $10k FTMO US Free Trial; account identity confirmed (Omar)

Omar (2026-12-15): the account on **`OANDA-Demo-1`** (login ending 056) **is** his FTMO trial
(checked in the FTMO Client Area); TITAN's target profile is the **$10k** trial ("the 100k is
passed"); it was sold via **FTMO US** (trader.ftmo.oanda.com).

Implemented 2026-12-16 (PR 5, for Omar's review):
- New profile `config/ftmo_us_free_trial_2step_swing_10k.json`: initial capital $10,000, FTMO
  limits 5% daily / 10% static unchanged, Free Trial target 5% and 2 min days (informational),
  **internal limits identical to the approved ones** (no limit changed). Rules re-verified on
  ftmo.oanda.com 2026-12-16. `titan.detect` defaults to this profile; the $100k profile stays.
- Trial product: see the 2026-12-16 entry below (2-Step, confirmed).
- The login is **not** committed. Omar's confirmed identity goes in git-ignored
  `config/local/<profile>.account.json` on his PC; that file can hold only the account identity
  fields and is refused if it tries to change anything else, names another profile, or
  duplicates identity set in the profile.
- `XAUUSD.sim` pinned in the trial profile (`allow_usd_base_currency: true` + full
  `expected_spec`) from Omar's terminal (2026-12-15), cross-checked against FTMO's XAUUSD.sim
  card (contract 100, max 10 lots per trade). This is the explicit configuration Option A
  requires; it awaits Omar's review in PR 5 and can be reverted by setting the flag to false.
- Server offset recorded as UTC+2 (measured + FTMO "GMT+2 with DST"); a DST change blocks until
  updated.

## 2026-12-16 — 2-Step Free Trial confirmed; shared-account policy proposed (Omar)

Omar: "My FTMO US account is a $10,000 Free Trial — 2-Step. The 2-Step account type is
confirmed, not assumed." He asked to mark it CONFIRMED, re-verify the objectives against the
official FTMO US rules, keep the $10k and $100k profiles separate, keep all risk limits unchanged,
keep live trading disabled, not merge PR 5 or start Phase 2, and document how TITAN accounts for
NasdaqDay's exposure and losses before any trading is enabled.
- Profile: `product.challenge = "2-Step"`, `challenge_status = "CONFIRMED"`, by Omar.
- Re-verified on ftmo.oanda.com (Free Trial page + 2-Step Trading Objectives, 2026-12-16): 5%
  target, 5% daily loss from the 00:00 CE(S)T balance (initial capital on day 1), 10% static max
  loss, 2 minimum trading days, 14 days, equity includes open P/L, swaps and commissions. All
  match the profile; no value changed.
- `$100k` profile untouched; `titan.detect` uses the $10k trial profile by default.
- `docs/SHARED_ACCOUNT_POLICY.md` (status PROPOSED): all limits measured on the whole account;
  TITAN never touches foreign positions; unbounded or unknown foreign risk blocks entries; foreign
  worst case enters the headroom test; attribution kept separate. The trial profile records
  `shared_account.policy_status = PROPOSED`. Decision for Omar before trading: share the account,
  give TITAN the trial alone (recommended), or trade TITAN on a separate demo.

## 2026-12-16 — Exclusive trial and Real FTMO Evaluation Mode (Omar)

Omar's directive "EXCLUSIVE FTMO TRIAL & REAL EVALUATION DIRECTIVE" decided the open
shared-account question: **TITAN gets exclusive use of the $10k Free Trial.** Omar removes
NasdaqDay himself; TITAN must *verify* (never assume) that no NasdaqDay or other positions,
pending orders or EAs remain before any trading is enabled. NasdaqDay's code and settings are
never touched. `docs/SHARED_ACCOUNT_POLICY.md` stays as the safety net: anything foreign still
blocks entries.

Real Evaluation Mode: the trial is treated exactly like a paid Challenge. Every loss counts as
real; NO TRADE is always acceptable; no extra aggression, no chasing the target, no revenge or
forced trades, no trading to fill minimum days; risk limits unchanged (0.10-0.25% per trade,
0.50% validated ceiling, 0.50% combined open risk, no martingale/grid/averaging, SL required,
no AI override of the MQL5 Risk Guardian).

Two separate objective sets, measured and reported only (`evaluation.influences_trading: false`,
enforced by the loaders and by a static import test):
- ACTUAL_FREE_TRIAL: 5% target, 5% daily (from the 00:00 Prague balance; initial capital on day
  1), 10% static max loss, 2 trading days, 14 days, ends after 7 days without a trade.
- FULL_CHALLENGE_SHADOW: 10% target, same loss limits, 4 trading days, no time limit. Limitation
  stated in every shadow report: FTMO ends the trial at 5% and 2 days, so on a passed trial the
  shadow usually ends INCOMPLETE.

### Plan approval (Omar, 2026-12-16 08:50 UTC)

"I approve Packages 1, 2 and 3 of the Real FTMO Evaluation Mode implementation plan." Conditions:
the same 14-field pin in Python and MQL5; a read-only exclusivity audit that never closes,
modifies or interferes with foreign positions; ACTUAL_FREE_TRIAL and FULL_CHALLENGE_SHADOW with
separate reports; the shadow never influences execution, risk, strategy selection or sizing;
tests for every package with green CI and successful MQL5 testing on his PC; live trading off;
limits preserved; PR 5 not merged automatically; no Phase 2, no trades. **Packages 4 and 5 stay
unapproved** until Omar reviews this work.

Implemented in PR 5 (commits 95c4333, 836840c, 0a0db36):
1. Parity: `python -m titan.codegen` compiles the profile's pin (with a SHA-256 fingerprint that
   `titan.detect` also prints) into `mql5/Include/TITAN/Generated/InstrumentPin.mqh`; the EA's
   `TitanSpecProblems` returns the same codes in the same order as Python for 46 shared cases
   (`python/tests/fixtures/spec_parity_cases.json`). CI fails on a stale generated file.
2. Exclusivity: `python -m titan.audit` + `TITAN_AccountAudit.mq5` (charts and their EAs). Verdict
   EXCLUSIVE only if there are no foreign or unverified positions, orders, deals since the
   removal time, and no other EA on a chart; anything unchecked = UNVERIFIED. Stored in the DB;
   any later foreign activity reverts it in the daily reports.
3. Evaluation: `python -m titan.evaluate` writes `reports/actual-<date>` and
   `reports/shadow-<date>` (.md/.json, git-ignored) and stores both (DB migration v5).

### Two new entry rules (Omar, 2026-12-16) — enforced deterministically

Omar approved, as stricter rules that loosen nothing:
- **Loss streak:** after two consecutive losing TITAN trades, no new entries until the next FTMO
  trading day (00:00 Prague).
- **No adding to a losing position.**

Implemented as fixed constants and pure functions in Python (`titan/common/entry_rules.py`) and
MQL5 (`Risk/EntryRules.mqh`), checked against 27 shared cases. No input, config value or AI can
switch them off. They are **not wired to any order path yet**: that is Package 4 (Risk
Guardian), which is not approved. Readings chosen, for Omar to confirm:
- a trade is losing when its net result (profit + commission + swap + fee) is at least one cent
  below zero; break-even ends a streak;
- only TITAN's own trades count;
- the streak does not reset at the day change: a third loss in a row blocks the rest of that day;
- a position is losing when price moved against it or its floating P/L (profit + swap) is below
  zero; missing prices count as losing.

## 2026-12-16 (evening) — Packages 1-3 reviewed; next account is a fresh $100k (Omar)

Omar reviewed PR 5 and Packages 1-3. **Packages 4-5 are not authorized**; PR 5 is not merged;
trading stays disabled; the NasdaqDay project and its files stay untouched.

### Entry-rule readings: confirmed by Omar
- A trade is a loss when its net result (profit + commission + swap + fees) is negative by at
  least one cent. Omar wrote "below -$0.01"; the code counts a net result of exactly -$0.01 as a
  loss too (`net < -0.005`, i.e. at least one cent after rounding to the cent), as documented
  above. Unchanged; flagged to Omar in case he meant that a one-cent loss is break-even.
- A break-even trade resets the losing streak.
- Only TITAN-owned trades count.
- The streak carries across the FTMO day boundary; after two consecutive losses, new entries are
  blocked until the next FTMO trading day.
- A position is losing if price has moved against it or its floating P/L including swap is
  negative; missing price information counts as losing.

### The trial and the next account
- The $10k Free Trial is left to expire (by its first deposit, around 2026-12-17 05:18 UTC).
  TITAN never traded it.
- Omar will give TITAN a **fresh $100,000 FTMO 2-Step Swing account**. Expected nominal Swing
  leverage 1:30 (ftmo.com also lists Swing at 1:30, re-read 2026-12-16). Conditions: verify the
  actual gold symbol, leverage, margin requirements and all broker specifications from the new
  terminal; never reuse the trial's identity or assume its XAUUSD.sim spec; keep the $100k profile
  separate from the trial profile; fresh identity verification and exclusivity audit; preserve
  all risk limits; live trading disabled.
- Done (PR 5): `config/ftmo_2step_swing_100k.json` gets `product` (status AWAITING_ACCOUNT,
  provider not assumed), `account.expected_leverage = 30`, no identity, no symbol pin, and a
  `verification` block with six items (account identity, server UTC offset, leverage, gold symbol
  spec, margin, exclusivity audit), all PENDING. Health blocks until the block is VERIFIED;
  the loader refuses VERIFIED with pending items or without a pin and leverage; codegen refuses an
  unverified profile. FTMO 2-Step objectives re-read 2026-12-16 on ftmo.com and ftmo.oanda.com:
  10% / 5% targets, 5% daily from the 00:00 CE(S)T balance, 10% static, 4 minimum days. Limits
  unchanged. Procedure: `docs/ACCOUNT_VERIFICATION.md` (New $100k account).
- To verify margin from the terminal, the read-only connector may now call `order_calc_margin`.
  It only calculates the margin a hypothetical order would need; `order_send` and `order_check`
  stay unreachable and tests prove it. `titan.detect --inspect-symbol` prints margin for 1.00 lot
  buy and sell, the leverage that implies on the symbol, and the stop-out levels.
- Not done yet: the daily evaluation reports (Package 3) run on profiles with an `evaluation`
  block; the $100k profile has none. Its objective would be the Challenge itself (10%, 4 days, no
  time limit, no shadow). Added when Omar wants reports for that account.

## 2026-12-22 — Safety-control fixes (proposal branch, not merged)

Omar asked for help improving TITAN. This branch fixes two findings from the Stage 1 review.
Nothing is wired to an order path, live trading stays disabled, and no other limit changes.

### Two-loss block: a win no longer lifts it (rule decided by Omar 2026-12-17)
Omar chose the stricter persistent daily latch on 2026-12-17. The research guardian already
follows it; `entry_rules.py` and `Risk/EntryRules.mqh` did not: a win or break-even closing after
the second loss removed the block the same day. Now, once two losses in a row close within an FTMO
day, entries stay blocked until the next FTMO day. The win still restarts the count.

### Spread and slippage limits in dollars per ounce (values PROPOSED, Omar to confirm)
The guardian counted these limits in broker points: 50 and 30. A point is $0.01 on 2-digit gold but
$0.001 on 3-digit gold such as XAUUSD.sim, so the same setting meant ten times less there:

| Limit | 2-digit, before | 3-digit, before | Both, now |
|---|---|---|---|
| Maximum spread | $0.50 | $0.05 | $0.50 |
| Slippage allowance in the worst-case loss | $0.30 | $0.03 | $0.30 |

- 2-digit behaviour is unchanged.
- On 3-digit gold the slippage allowance gets stricter. Before, a $0.30 slip on a trade planned to
  risk $100 could lose about $121 with a $1 stop; now it stays within $100.
- On 3-digit gold the spread cap gets **looser in effect** ($0.05 to $0.50). That is the
  value the limit had on the symbol it was tested on, but it must be checked against spreads
  measured on the $100k account.
- The profile keys are now `max_spread_usd_per_oz` and `worst_case_slippage_usd_per_oz`. No code
  reads them yet; a test keeps them equal to the Python and MQL5 constants.
- `weekend_gap_allowance_points` is still in points. It is null, so weekend holds stay refused; it
  needs the same change before a value is ever set.
- `Guardian.mqh` and `EntryRules.mqh` have not been compiled in MetaEditor since this change.

## 2026-12-27 — Final bot, section 5 of Omar's completion checklist (branch, not merged)

Omar sent the completion checklist and asked for it to be completed. The integration is built as code
that **cannot send an order**. On 2026-12-16 Packages 4-5 were held for a separate approval. What is
built here covers their decision side only; the send step, fill checks and closing positions are still
not built and still need that approval. Demo testing and deployment each need Omar's own yes.

- **Daily levels on a 3% account.** ftmo.com now lists a 3% daily limit and a 6% Verification target
  for 2-Step Swing accounts bought from 2026-12-17 by traders from selected countries (read
  2026-12-27). TITAN's approved 3% daily stop would then sit exactly on FTMO's limit. On those
  accounts TITAN uses 1.2% / 1.8%, the same shares of FTMO's limit as 2% / 3% are of 5%. Limits can
  only get stricter this way. Until Omar confirms the rule set (`ftmo.rule_set`), the strict one is
  used and the account stays unverified.
- **Account size** comes from the first deposit in the account's history, never from today's
  balance. Any other deposit, withdrawal, credit or cent that doesn't add up blocks trading.
- **Leverage** is never typed in for sizing: margin comes from the broker's own calculation, so gold
  at 1:15 on a 1:30 account is handled. The 1:15 figure itself is still to be read from the terminal.
- **Anything open on the account that isn't TITAN's** blocks new entries and is never touched.
- **A stop can be requested from outside** (dashboard, terminal variable), but only a new written
  reason in the EA's own inputs can clear one.
- `test_entry_rules.py` no longer says that only tests use the entry rules: the dry-run engine does
  now. It checks instead that this build has no send step.
