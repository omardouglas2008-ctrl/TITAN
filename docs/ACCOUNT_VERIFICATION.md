# Account and instrument verification (Phase 1)

TITAN refuses to treat any MT5 account as "the FTMO account" until Omar has matched it against
FTMO's own records and the result is written into a git-ignored identity file on his PC.
Detection is read-only: TITAN never logs in, never asks for or stores a password, and the
login number is never committed to GitHub.

## Status (2026-12-16)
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
The MQL5 EA does not implement the exception yet: on an `XAUUSD.sim` chart it reports BLOCKED
(`base_currency_not_XAU`). That has to be built (with the same pin) before any Strategy Tester
run on `XAUUSD.sim`.
