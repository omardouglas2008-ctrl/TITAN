# Account and instrument verification (Phase 1)

TITAN refuses to treat any MT5 account as "the FTMO account" until Omar has matched it against
FTMO's own records and the result is written into `config/ftmo_2step_swing_100k.json`.
Detection is read-only: TITAN never logs in, never asks for or stores a password.

## What we know (2026-12-15)
- Omar's FTMO 10k Swing **free trial** appears in the **OANDA MetaTrader 5** terminal as server
  **`OANDA-Demo-1`**, company *OANDA Corporation*, hedging, leverage 1:30, USD, balance ≈ $9.6k.
- FTMO's US offering is run with OANDA: FTMO US says to search broker **"OANDA Corporation"** in
  MT5, uses MT5 for Evaluation, Free Trial and Rewards accounts, and labels instruments as
  simulated with a **`.sim`** suffix, e.g. `XAUUSD.sim`
  ([FTMO US MT5 setup guide](https://thepayoutreport.com/ftmo-us-mt5-setup-guide-servers-symbols-settings/),
  [FTMO US: how it works](https://ftmo.oanda.com/how-it-works/)).
  FTMO US states MT5 server time is **GMT+2 +DST**, Swing leverage up to 1:30, hedging
  ([account specifications](https://ftmo.oanda.com/faq/what-are-the-account-specifications/)) —
  consistent with the UTC+2 we measured.
- None of this proves that login on `OANDA-Demo-1` **is** Omar's FTMO trial: OANDA also offers
  ordinary OANDA demo accounts on demo servers. Only FTMO's own records can settle it.
- FTMO US (ftmo.oanda.com) may have different rules from ftmo.com, which the risk config was
  verified against on 2026-12-13. **Re-verify the rules for the account type actually purchased
  before Phase 2.** No limits were changed.

## What Omar needs to get from FTMO (Client Area → Accounts → the account → Credentials)
Do **not** send the password to anyone, and don't paste it into chat, GitHub or any file.

| Item | Where | Compare with |
|---|---|---|
| Account type (Free Trial / 2-Step Challenge / Verification / Rewards) and size | FTMO Client Area | config profile (`FTMO_2STEP_SWING_100K`) |
| **Login number** | Credentials | MT5 Navigator / `titan.detect` "Login" |
| **Server name**, exactly as FTMO shows it | Credentials | `titan.detect` "Server" (now `OANDA-Demo-1`) |
| Platform (MT5) and broker named by FTMO | Credentials / setup e-mail | `titan.detect` "Company" |
| Account currency and starting balance | Client Area | `titan.detect` Currency / Balance |
| Rules for that account (daily loss, max loss, reset time, min days) | ftmo.oanda.com or ftmo.com, whichever sold it | `config/…json` `ftmo` section |

If FTMO's login + server match what `titan.detect` prints, the account is the FTMO account.
If either differs, the terminal is logged into a different (e.g. plain OANDA demo) account.

## How a confirmed account is recorded (only after Omar's explicit confirmation)
In `config/ftmo_2step_swing_100k.json`, `account`:
```json
"expected_server": "<server exactly as FTMO shows it>",
"expected_login": <login number>,
"identity_verified_by": "Omar",
"identity_source": "FTMO Client Area credentials, <date>",
"server_utc_offset_s": 7200
```
The config loader refuses a half-filled block (server without login, login without who/where
it was verified, a non-integer login, an offset that isn't whole quarter-hours).
Health also blocks when the account balance doesn't fit the profile (the $100k profile accepts
$90k–$150k), so a $10k trial can't run under the $100k limits even if its login were entered.
A $10k trial would need its own profile file.

## Instrument identity (XAUUSD.sim)
`XAUUSD.sim` reports base, profit and margin currency **USD** (a normal XAU/USD symbol reports
base XAU). Omar's decision (2026-12-15, DECISIONS.md): accept it **only when explicitly
configured**, never by name similarity. All three are required:
1. `instrument.symbol = "XAUUSD.sim"`
2. `instrument.allow_usd_base_currency = true`
3. `instrument.expected_spec` = the full metadata Omar verified (name, description, path,
   currencies, calc mode, contract size, digits, point, tick size, volume min/step/max).

Get the block with (read-only):
```
.venv\Scripts\python -m titan.detect --terminal-path "C:\Program Files\OANDA MetaTrader 5\terminal64.exe" --inspect-symbol XAUUSD.sim
```
Check it against FTMO US's simulated-asset list (ftmo.oanda.com/simulated-assets) or FTMO
support before pinning it: that page didn't render its table to Claude, so the contract spec
couldn't be confirmed from FTMO documentation yet. Values seen on 2026-12-15: description
"Simulated Trading - Rolling Gold", calc mode 4 (CFD), contract 100, digits 3, tick 0.001,
tick value 0.1, volume 0.01–10.

Even when pinned, every run re-checks: description/path must say gold, contract must be 100 oz,
tick value = contract × tick size, digits/point, volume limits, calc mode, margin currency, and
an exact match with the pinned values. Any drift → REJECTED, logged with the reasons, BLOCKED.
The MQL5 EA does not implement the exception yet: on an `XAUUSD.sim` chart it reports BLOCKED
(`base_currency_not_XAU`).
