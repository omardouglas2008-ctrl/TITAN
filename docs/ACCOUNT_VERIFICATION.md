# Account and instrument verification (Phase 1)

TITAN refuses to treat any MT5 account as "the FTMO account" until Omar has matched it against
FTMO's own records and the result is written into a git-ignored identity file on his PC.
Detection is read-only: TITAN never logs in, never asks for or stores a password, and the
login number is never committed to GitHub.

## Status (2026-12-16, evening)
- **Next account: a fresh $100,000 FTMO 2-Step Swing account** (Omar 2026-12-16 23:12 UTC).
  Omar lets the $10k Free Trial expire and then gives TITAN the new account. Its profile
  `config/ftmo_2step_swing_100k.json` is prepared but **verification is PENDING**: health stays
  BLOCKED and no EA can be generated from it until every item in
  [New $100k account](#new-100k-account-omar-2026-12-16) is verified and Omar confirms it.
  Nothing from the trial (identity, XAUUSD.sim pin, broker terms) carries over.

## Earlier status (2026-12-16, $10k trial)
- **Target profile:** `config/ftmo_us_free_trial_2step_swing_10k.json` — Omar's $10k FTMO US
  Free Trial (Omar 2026-12-15: "10k, the 100k is passed"). `titan.detect` now defaults to it.
  The $100k profile is kept unchanged for later.
- **Account confirmed by Omar (2026-12-15):** the trial is the account on server
  **`OANDA-Demo-1`** (login ending 056, company OANDA Corporation, hedging, 1:30, USD), checked
  against his FTMO Client Area. FTMO US = ftmo.oanda.com, broker OANDA Corporation, `.sim`
  symbols ([how it works](https://ftmo.oanda.com/how-it-works/)).
- **Product confirmed by Omar (2026-12-16): $10,000 Free Trial, 2-Step**
  (`product.challenge_status = CONFIRMED`). It stays separate from the $100k challenge profile.
  The FTMO US Free Trial page
  ([ftmo.oanda.com/ftmo-free-trial](https://ftmo.oanda.com/ftmo-free-trial/), re-read 2026-12-16)
  says the trial uses the FTMO Challenge Trading Objectives with two changes (target 10% → 5%,
  minimum days 4 → 2):

| | 2-Step trial | 1-Step trial | Instant trial |
|---|---|---|---|
| Profit target | 5% (halved) | 5% (halved) | none |
| Max Loss | 10% static | 10% balance-based, end-of-day trailing | 10% balance-based, intraday trailing |
| Max Daily Loss | 5% | **3%** | **3%** |
| Min trading days | 2 | none | none |
| Consistency rule | none | 50% | 30% |
| Duration | 14 days; ends early on pass, breach, or no trade in the first 7 days | same | same |

  The 1-Step and Instant columns are for reference only; this profile models the 2-Step trial.
- **Other bots on the account:** NasdaqDay trades the same trial. How TITAN accounts for that is in
  `docs/SHARED_ACCOUNT_POLICY.md` (proposed; TITAN doesn't trade a shared account until approved
  and implemented).

## The identity file (on Omar's PC only)
`config/local/` is git-ignored. For the trial profile the file is
`config/local/ftmo_us_free_trial_2step_swing_10k.account.json`:
```json
{
  "profile": "FTMO_US_FREE_TRIAL_2STEP_SWING_10K",
  "account": {
    "expected_server": "OANDA-Demo-1",
    "expected_login": <full login number from MT5 / FTMO Client Area>,
    "identity_verified_by": "Omar",
    "identity_source": "FTMO US Client Area, confirmed by Omar 2026-12-15",
    "server_utc_offset_s": 7200
  }
}
```
`titan.detect` loads it automatically when it sits next to the profile (or via
`--account-file`). The loader refuses a file that:
- contains anything besides `profile` and `account` — it can never change a limit, the
  instrument pin or `live_trading_enabled`;
- names a different profile;
- has an unknown or missing account field, a non-integer login, no `identity_verified_by` /
  `identity_source`, or an offset that isn't whole quarter-hours;
- duplicates identity that is also set in the profile (two sources of truth → refused).

**New trial = new login.** FTMO allows one Free Trial at a time, 14 days each; a new trial will
very likely have a new login, so health reports `server_matches` = false (BLOCKED) until Omar
confirms the new login and the file is updated.

**Daylight saving.** FTMO US gives server time as GMT+2 with DST; we measured UTC+2 on
2026-12-15. When DST starts in March the server moves to UTC+3: `titan.detect` then prints
`MISMATCH (DST change?)` and tick freshness fails (BLOCKED) until `server_utc_offset_s` becomes
10800. Failing closed is intended; an automatic DST rule can come later.

## Checking a (new) account against FTMO (Client Area → Accounts → the account → Credentials)
Do **not** send the password to anyone, and don't paste it into chat, GitHub or any file.

| Item | Where | Compare with |
|---|---|---|
| Account type (Free Trial 2-Step / 1-Step / Instant, Challenge, Verification, Rewards) and size | FTMO Client Area | config profile (`FTMO_US_FREE_TRIAL_2STEP_SWING_10K`) |
| **Login number** | Credentials | MT5 Navigator / `titan.detect` "Login" |
| **Server name**, exactly as FTMO shows it | Credentials | `titan.detect` "Server" (now `OANDA-Demo-1`) |
| Platform (MT5) and broker named by FTMO | Credentials / setup e-mail | `titan.detect` "Company" |
| Account currency and starting balance | Client Area | `titan.detect` Currency / Balance |
| Rules for that account (daily loss, max loss, reset time, min days) | ftmo.oanda.com or ftmo.com, whichever sold it | `config/…json` `ftmo` section |

If FTMO's login + server match what `titan.detect` prints, the account is the FTMO account.
If either differs, the terminal is logged into a different (e.g. plain OANDA demo) account.

## Health checks that still apply after confirmation
Every run re-checks the live terminal against the file: server and login must match exactly,
account currency USD, balance inside the profile's range (the $10k profile accepts
$9,000–$15,000; the $100k profile $90k–$150k), the confirmed server offset, tick freshness and
the instrument pin. Anything off → BLOCKED.

## Instrument identity (XAUUSD.sim)
`XAUUSD.sim` reports base, profit and margin currency **USD** (a normal XAU/USD symbol reports
base XAU). Omar's decision (2026-12-15, DECISIONS.md): accept it **only when explicitly
configured**, never by name similarity. All three are required, and since 2026-12-16 the $10k
trial profile sets them (pending Omar's review in PR 5):
1. `instrument.symbol = "XAUUSD.sim"`
2. `instrument.allow_usd_base_currency = true`
3. `instrument.expected_spec` = the full metadata (name, description, path, currencies, calc
   mode, contract size, digits, point, tick size, volume min/step/max).

Where the pinned values come from:
- Omar's terminal, read-only, 2026-12-15 (`--inspect-symbol XAUUSD.sim`): description
  "Simulated Trading - Rolling Gold", path "OANDA Simulation Trading\Simulated Trading - Rolling
  Commodities\XAUUSD.sim", base/profit/margin USD, calc mode 4 (CFD leverage), contract 100,
  digits 3, point and tick 0.001, tick value 0.1, volume 0.01 / 0.01 / 10.
- FTMO's own card ([ftmo.oanda.com/simulated-assets/#xauusd.sim](https://ftmo.oanda.com/simulated-assets/#xauusd.sim),
  read 2026-12-16): "Simulated Trading - Rolling Gold - FTMO", **contract size 100**, margin
  1.5% (1:66.67), **Swing leverage 1:20**, swap long -6.5 / short 2.98 (percentage), commission
  0.0014 PERCENT/VOLUME, **max volume per trade 10** (matches the terminal), max total volume 30,
  hours Mon–Fri 01:05–23:59 GMT+2. These broker terms are stored as information in the profile
  (`instrument.broker_terms`); Phase 2 cost models must re-check them.

Even when pinned, every run re-checks: description/path must say gold, contract must be 100 oz,
tick value = contract × tick size, digits/point, volume limits, calc mode, margin currency, and
an exact match with the pinned values. Any drift → REJECTED, logged with the reasons, BLOCKED.
Since 2026-12-16 (Package 1) the MQL5 EA applies the same pin: `python -m titan.codegen`
compiles the profile's 14 pinned fields into the EA, and both sides return the same problem codes
for 46 shared cases.

## New $100k account (Omar 2026-12-16)
Omar's conditions: verify the actual gold symbol, leverage, margin requirements and every broker
specification **from the new terminal**; don't reuse the trial's identity or assume its
`XAUUSD.sim` spec; keep the $100k profile separate; fresh identity verification and exclusivity
audit; risk limits unchanged; live trading disabled.

What enforces it:
- The profile's `verification` block lists seven items, all `PENDING`. Health reports
  `account_verified` = false (BLOCKED) until `status` is `VERIFIED`, and the loader refuses
  `VERIFIED` while any item is pending, or without a pinned gold symbol and an expected leverage.
- `python -m titan.codegen --profile` refuses a profile whose verification isn't `VERIFIED`, so the
  EA can't be built from an unverified account. The EA in the repo is still built from the trial
  profile, and its server/login inputs block it on any other account.
- `account.expected_leverage = 30` (Omar's nominal Swing leverage). Every run compares it with the
  terminal; another value blocks until Omar confirms the real one.
- The identity file is per profile (`config/local/ftmo_2step_swing_100k.account.json`); the trial's
  file names another profile and is refused.

**Before logging in:** use an MT5 terminal with **no other EA attached** (a separate install or a
fresh data folder). EAs on a terminal's charts keep running when the terminal switches accounts,
so logging the new account into the terminal where NasdaqDay is attached would let it trade the
new account. The exclusivity audit would catch it, but only afterwards.

Steps (all read-only; nothing is traded, nothing changes in the terminal):

| # | Item | How | Omar confirms against |
|---|---|---|---|
| 1 | account_identity | `python -m titan.detect --config ..\config\ftmo_2step_swing_100k.json --terminal-path "<new terminal>\terminal64.exe"` prints server, login, company, currency, balance, margin mode | FTMO Client Area → Credentials: login, server, account type ($100k, 2-Step, Swing, phase), provider (FTMO or FTMO US) |
| 2 | server_utc_offset | same run, "Estimated server UTC offset" while the market is open | FTMO's stated server time (GMT+2 with DST so far) |
| 3 | leverage | same run, "Leverage: 1:N (expected 1:30 -> MATCH/MISMATCH)" | Client Area / FTMO account specification |
| 4 | gold_symbol_spec | the run lists "Gold-named symbols on this terminal"; then `--inspect-symbol <name>` prints the full spec and the 14-field block to pin | FTMO's symbol list / card for that symbol (contract size, digits, volume limits) |
| 5 | margin | the same `--inspect-symbol` run prints margin for 1.00 lot buy and sell at the current quote, the leverage that implies on gold, and the margin-call / stop-out levels (calculation only, nothing is sent) | FTMO's card for the symbol (leverage or margin %) |
| 6 | exclusivity_audit | drag Scripts → TITAN → TITAN_AccountAudit onto a chart of the new terminal, then `python -m titan.audit --config ..\config\ftmo_2step_swing_100k.json --terminal-path ... --since <account start>` | verdict EXCLUSIVE: no other positions, orders, trades or EAs |
| 7 | ftmo_rule_set | Omar reads the daily loss limit on the order form or in the Client Area: 5% = `STANDARD`, 3% = `SWING_3PCT` | the same page; the terminal can't show it |

After Omar confirms each item:
1. The identity file is written on his PC with the five identity fields (never committed).
2. The confirmed spec is pinned in the profile (`instrument.symbol`, `expected_spec`, and
   `allow_usd_base_currency` only if the symbol reports base USD), with the margin findings as
   information; `expected_leverage` changes only if Omar confirms another value.
3. Each item is set to `VERIFIED`, then `status` to `VERIFIED`, in a reviewed commit.
4. `python -m titan.codegen --profile ..\config\ftmo_2step_swing_100k.json` rebuilds the EA's pin;
   the EA is compiled and its unit tests run on Omar's PC; `titan.detect` must then say Health OK.

The EA also needs two verified inputs: the server's time minus UTC in minutes, and the commission per
lot and side. `titan.detect` also prints the account size it recognised from the first deposit.

Trading stays disabled throughout: no order code exists, and Packages 4-5 (Risk Guardian, tester
validation) need Omar's separate approval.
