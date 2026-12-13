# PROJECT TITAN

Automated XAUUSD trading system for MetaTrader 5 (MQL5 execution + deterministic risk guardian,
Python research / Claude review / monitoring). Target: FTMO $100k 2-Step Swing evaluation.

**Status: Phase 1 (foundation) built, awaiting compile on Windows. Live trading disabled. No trading code exists. Not tested on any account. No
profitability is claimed or implied.**

- Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- FTMO rules and verification status: [docs/FTMO_RULES.md](docs/FTMO_RULES.md)
- Decisions log: [docs/DECISIONS.md](docs/DECISIONS.md)
- Phase 0 audit and plan: [docs/PHASE0_AUDIT.md](docs/PHASE0_AUDIT.md)
- Windows install / first run: [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md)
- Stage reports: [docs/stage-reports/](docs/stage-reports/)
- Risk config: [config/ftmo_2step_swing_100k.json](config/ftmo_2step_swing_100k.json)

TITAN is independent of NasdaqDay: no shared files, magic numbers or global variables.

## Python tests

```
cd python
python -m pip install pytest
python -m pytest
```
