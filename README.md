# PROJECT TITAN

Automated XAUUSD trading system for MetaTrader 5 (MQL5 execution + deterministic risk guardian,
Python research / Claude review / monitoring). Target: FTMO $100k 2-Step Swing evaluation.

**Status: dry run. The EA reads the account, applies every risk rule and records what it would do.
No code that sends an order exists, no strategy has passed testing, and it has not been tested on a
live or demo account. No profitability is claimed or implied.**

- Run the EA and the dashboard: [docs/RUN_GUIDE.md](docs/RUN_GUIDE.md)
- Security and reliability audit: [docs/AUDIT_2026-12-27.md](docs/AUDIT_2026-12-27.md)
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
