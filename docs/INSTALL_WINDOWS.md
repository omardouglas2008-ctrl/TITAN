# Running TITAN Phase 1 on your PC (Windows)

Phase 1 **never trades**. It only reads your account and checks that everything TITAN needs is there.

## 1. Get the code
Install [Git for Windows](https://git-scm.com/download/win), then in PowerShell:
```
cd $HOME\Documents
git clone https://github.com/omardouglas2008-ctrl/TITAN.git
cd TITAN
git checkout phase-1-foundation
```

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
Python isn't installed on your PC yet (checked 2026-12-15). Install Python 3.13 from
python.org (tick **"Add python.exe to PATH"** in the installer), open a new PowerShell, then:
```
cd $HOME\Documents\TITAN\python
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev,mt5]
python -m pytest
python -m titan.detect
```
`titan.detect` prints the same account/server/spec information from the Python side (the FTMO
MT5 terminal must be open and logged in; it never logs in or trades itself). It also prints the
last tick time in server clock next to your PC's UTC clock and an *estimated* server UTC offset:
send me that output. If it reports several gold symbols, re-run with `--symbol <name>`.
If you have several MT5 terminals open, add `--terminal-path "C:\Program Files\FTMO MetaTrader 5\terminal64.exe"`
(adjust to the real path) so it attaches to the FTMO one.

## Secrets
No API keys are needed in Phase 1. From Phase 7 the Anthropic key goes in an environment
variable or Windows Credential Manager, never in a file in this repo.
