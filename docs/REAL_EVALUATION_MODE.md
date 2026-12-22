# Real FTMO Evaluation Mode — how to run the checks

Approved by Omar on 2026-12-16 (Packages 1-3). Everything here is **read-only**: nothing places,
modifies, closes or cancels an order or position, and nothing changes another EA or a chart.
Live trading stays disabled. Background and decisions: `docs/DECISIONS.md` (2026-12-16 entries).

Run the commands from `python\` with the venv's Python, on the PC where the FTMO trial's terminal
is logged in. The account identity file `config/local/ftmo_us_free_trial_2step_swing_10k.account.json`
(git-ignored) must exist; it holds Omar's confirmed login, server and server UTC offset.

## 1. Instrument pin (Package 1)

Python and the EA check XAUUSD.sim against the same 14 pinned fields from the trial profile.

```
python -m titan.codegen            # after editing the profile's instrument block or the cases
python -m titan.codegen --check    # CI runs this as a test
```

`titan.detect` prints `Instrument pin: XAUUSD.sim sha256 <hash>`. The EA logs the same hash at
start (`pin profile=... sha256=...`). If the two differ, the EA was built from another profile:
rebuild it before trusting either.

## 2. Exclusivity audit (Package 2)

After Omar removes NasdaqDay from both charts:

1. In the trial's MT5 terminal, drag **Scripts > TITAN > TITAN_AccountAudit** onto any chart. Set
   `InpSinceServer` to the removal time **on the server clock** (in winter the trial server is
   UTC+2, i.e. Chicago time + 8 hours). It prints a verdict in the Experts tab and writes
   `Common\Files\TITAN\audit\account_audit.json`. It lists charts and EAs; it changes nothing.
2. Within 15 minutes, run

   ```
   python -m titan.audit --terminal-path "C:\Program Files\OANDA MetaTrader 5\terminal64.exe" --since 2026-12-16T15:00-06:00
   ```

   with the removal time and its UTC offset (Chicago is -06:00 in winter).

Exit codes: 0 EXCLUSIVE, 1 NOT_EXCLUSIVE, 5 UNVERIFIED, 2 MT5 unreadable, 3 config, 4 database.
EXCLUSIVE needs all of: no foreign or unverified positions, no foreign or unverified pending
orders, no foreign trades since the removal time, no other EA on any chart, a fresh chart report
for the same account. Anything not checked makes the verdict UNVERIFIED, which counts as not
exclusive. An EA in another terminal or on a VPS logged in to the same account is invisible
here; its trades would show up as foreign deals on the next audit or daily report.

## 3. Daily reports (Package 3)

```
python -m titan.evaluate --terminal-path "C:\Program Files\OANDA MetaTrader 5\terminal64.exe"
```

Writes two separate reports and stores them in the database:

- `reports/actual-<Prague date>.md/.json` — ACTUAL_FREE_TRIAL: 5% target ($500, balance $10,500
  with all positions closed), 5% daily loss from the 00:00 Prague balance, 10% static ($9,000),
  2 trading days, 14 days, ends after 7 days without a trade.
- `reports/shadow-<Prague date>.md/.json` — FULL_CHALLENGE_SHADOW: 10% target ($1,000), same loss
  limits, 4 trading days, no time limit. On a passed trial it usually ends INCOMPLETE because
  FTMO closes the trial at 5% and 2 days.

Each report shows: starting balance today, current balance and equity, daily and overall P/L,
distance to the daily and max loss limits, target progress, trading days, open risk to stop-loss,
trades, win rate, profit factor, max drawdown, results per strategy or source, exclusivity, and
rule violations or near-breaches (including TITAN's stricter internal levels).

The reports need a profile with an `evaluation` block. Only the $10k trial profile has one; the $100k Challenge profile (next account, Omar 2026-12-16) gets its own objective set when Omar wants reports for it.

Limits of the reports: TITAN sees equity only at recorded snapshots (each run records one) and
whenever no position is open. FTMO watches equity continuously and its Account MetriX is
authoritative. The reports never feed risk, entries, strategy choice or position sizing.

## 4. Entry rules approved 2026-12-16

Two losing TITAN trades in a row block new entries until the next FTMO day, even if a later trade
that day wins; TITAN never adds to a losing position. Both exist as fixed, tested functions in Python and MQL5 but are not yet
connected to any order path (Package 4, not approved).
