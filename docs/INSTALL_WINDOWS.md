# Running TITAN Phase 1 on your PC (Windows)

Phase 1 **never trades**. It only reads your account and checks that everything TITAN needs is there.

## 1. Get the code
The repository is private. Either use [GitHub Desktop](https://desktop.github.com/) (sign in,
clone `omardouglas2008-ctrl/TITAN`, switch to the branch under review), or install
[Git for Windows](https://git-scm.com/download/win) and in PowerShell:
```
cd $HOME\Documents
git clone https://github.com/omardouglas2008-ctrl/TITAN.git
cd TITAN
git checkout claude/project-thread-apsh7i
```
(Git asks you to sign in to GitHub in the browser; never type a token into a file.)

## 2. Copy the MQL5 files into MetaTrader 5
In MT5: **File → Open Data Folder**. That opens a folder that contains `MQL5`. Copy:

| From the repo | To the MT5 data folder |
|---|---|
| `mql5\Include\TITAN\` (whole folder) | `MQL5\Include\TITAN\` |
| `mql5\Experts\TITAN\TITAN.mq5` | `MQL5\Experts\TITAN\TITAN.mq5` |
| `mql5\Scripts\TITAN\TITAN_UnitTests.mq5` | `MQL5\Scripts\TITAN\TITAN_UnitTests.mq5` |

Nothing goes near NasdaqDay's files.

## 3. Compile (MetaEditor)
Open each `.mq5` in MetaEditor (F4 in MT5) and press **Compile** (F7). Send me the full
"Errors" tab output for each, even if it says 0 errors. **I could not compile these files myself**,
so this is the first real compile.

## 4. Run the MQL5 unit tests
In MT5 Navigator → Scripts → TITAN → drag `TITAN_UnitTests` onto any chart.
The **Experts** tab shows `PASS`/`FAIL` lines and a final `TITAN unit tests: N passed, M failed`. Send me that output.

## 5. Attach the EA (read-only)
Open an **XAUUSD** chart (any timeframe), drag `TITAN` onto it, leave inputs at default, OK.
The chart shows `TITAN … BLOCKED … TRADING DISABLED (Phase 1)`. It's expected to say BLOCKED:
the server and login haven't been confirmed yet. The Experts tab prints the detected
**server, login, margin mode** and the XAUUSD contract specification. Send me those lines;
you confirm the server/login, and I record them in the config.

The EA also writes `TITAN\state\ea_status.json` and `TITAN\logs\` under
`%APPDATA%\MetaQuotes\Terminal\Common\Files\`.

## 6. Python check (required to close Phase 1)
Python 3.13 is installed for your user (done 2026-12-15 with `winget install -e --id
Python.Python.3.13 --scope user`). In PowerShell, from the repo:
```
cd python
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,mt5]"
.venv\Scripts\python -m pytest
```
(Calling `.venv\Scripts\python` directly avoids PowerShell's script-execution policy that can
block `activate`.) Expected: `N passed`, no failures.

Read-only account check (MT5 must already be open and logged in; TITAN never logs in or trades).
With several terminals open, always name the one to read:
```
.venv\Scripts\python -m titan.detect --terminal-path "C:\Program Files\OANDA MetaTrader 5\terminal64.exe"
.venv\Scripts\python -m titan.detect --terminal-path "C:\Program Files\OANDA MetaTrader 5\terminal64.exe" --inspect-symbol XAUUSD.sim
```
Exit codes: 0 read + health OK, 1 read but BLOCKED (expected until the account is confirmed),
2 MT5 data couldn't be read or the symbol was rejected, 3 config invalid, 4 database unavailable.
It prints server, login, the gold symbol verdict with reasons, server clock vs your PC's UTC
clock, and an *estimated* server UTC offset. See `docs/ACCOUNT_VERIFICATION.md` for how the
account and `XAUUSD.sim` get confirmed. The output contains your login number: share it
privately, not in GitHub.

The default profile is your $10k FTMO US Free Trial
(`config/ftmo_us_free_trial_2step_swing_10k.json`); pass `--config` for another. Your confirmed
login and server go in `config\local\ftmo_us_free_trial_2step_swing_10k.account.json`
(git-ignored, format in `docs/ACCOUNT_VERIFICATION.md`); detect picks it up automatically and
prints which file it used. Without it, health stays BLOCKED (exit 1).

## Secrets
No API keys are needed in Phase 1. From Phase 7 the Anthropic key goes in an environment
variable or Windows Credential Manager, never in a file in this repo.
