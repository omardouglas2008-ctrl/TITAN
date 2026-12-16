# FTMO US $10k trial — read-only check on Omar's PC (2026-12-16)

Run by `trial_check.py` (local helper, not in the repo) from a plain copy of commit 77bfd03 at
2026-12-16 00:38 UTC (02:38 server time). Read-only: no login, no orders, no terminal or EA
changes; NasdaqDay untouched. The login is masked here; the unmasked local files stay on the PC.

Python tests (Windows, Python 3.13.17): `270 passed, 6 skipped in 1.75s` (the 6 are
`test_repo_hygiene`, which need a git checkout and run in CI).

## 1. Without the identity file — exit 1 (expected)
```
Account identity file: none (identity unverified)
Server: OANDA-Demo-1
Login: ***056
Account identity: UNVERIFIED - not treated as the FTMO account (see docs/ACCOUNT_VERIFICATION.md)
Symbol verdict: ACCEPTED
Estimated server UTC offset: +2.00 h (estimate; wrong if market closed). Not confirmed in config.
Health: BLOCKED
  - server 'OANDA-Demo-1' / login ***056 not yet confirmed by Omar against FTMO's credentials (docs/ACCOUNT_VERIFICATION.md)
  - server UTC offset not confirmed: tick freshness can't be verified
  - XAUUSD price data stale or missing
Live trading enabled in config: False
```
The identity file was then written only after the script checked the terminal showed server
`OANDA-Demo-1` and a login ending 056 (what Omar confirmed on 2026-12-15).

## 2. With the identity file — exit 0
```
=== TITAN account detection (read-only) ===
Profile: ftmo_us_free_trial_2step_swing_10k.json
Account identity file: C:\Users\User\Desktop\claude\titan-phase1-fix\final\config\local\ftmo_us_free_trial_2step_swing_10k.account.json
Server: OANDA-Demo-1
Login: ***056
Company: OANDA Corporation
Margin mode: HEDGING -> MULTI_STRATEGY
Currency: USD  Leverage: 1:30
Balance: 9578.04  Equity: 9578.04
Account identity: matches the account confirmed by Omar
Gold spec: {
  "name": "XAUUSD.sim", "digits": 3, "point": 0.001, "tick_size": 0.001,
  "tick_value": 0.1, "tick_value_loss": 0.1, "contract_size": 100.0,
  "volume_min": 0.01, "volume_step": 0.01, "volume_max": 10.0,
  "stops_level": 5, "freeze_level": 0, "trade_mode": 4, "filling_mode": 1,
  "currency_profit": "USD", "currency_base": "USD", "usd_base_explicit": true,
  "calc_mode": 4, "currency_margin": "USD",
  "description": "Simulated Trading - Rolling Gold",
  "path": "OANDA Simulation Trading\\Simulated Trading - Rolling Commodities\\XAUUSD.sim"
}
Symbol verdict: ACCEPTED
NOTE: XAUUSD.sim reports base currency USD instead of XAU; accepted only because config names it, allows it and pins its identity (decision 2026-12-15).
Last tick (server clock): 2026-12-16 02:38:11.039000
PC clock (UTC):           2026-12-16 00:38:11.080000
Bid/Ask: 3694.4 / 3694.82
Estimated server UTC offset: +2.00 h (estimate; wrong if market closed). Confirmed: +2.00 h -> MATCH
Health: OK
Live trading enabled in config: False
```
(Gold spec JSON reflowed onto fewer lines; values unchanged.) Log line:
`symbol XAUUSD.sim ACCEPTED`, basis `explicit name, USD-base compatibility exception`, reasons `[]`.
