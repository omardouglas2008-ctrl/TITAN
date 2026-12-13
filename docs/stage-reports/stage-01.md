# Stage 1 report — inspection and architecture (2026-12-13)

## Completed
- Architecture designed: docs/ARCHITECTURE.md (component map, decision pipeline, regime/strategy/risk/agent designs, validation gate, storage, repo layout).
- Current FTMO 2-Step Swing rules checked on ftmo.com and written to docs/FTMO_RULES.md and config/ftmo_2step_swing_100k.json.
- Repository skeleton created.
- Python risk-config validator (rejects any config looser than FTMO or outside 0.10–0.50% risk) and FTMO day-boundary helper (Prague midnight incl. DST).

## Tests actually run
- `pytest` on Python 3.13 in Claude's Linux container: 17 passed (config validation, unsafe-config rejection, daily floor maths, Prague day boundaries incl. 23h/25h DST days).
- No MQL5 code written or compiled (MetaEditor not available in this environment).

## Incomplete / blocked
- Omar's ChatGPT conversation could not be read (JS-only page, host blocked). Awaiting pasted content.
- Omar's computer was offline: MT5 install, data folder, broker contract specs and NasdaqDay location not inspected.
- GitHub repo `titan` not created yet (repo creation blocked in session); files live in the project folder.
- Unverified FTMO items listed in FTMO_RULES.md.

## Defects found
- None in the code written. Design-level risk noted: strategies exist twice (MQL5 live, Python research) and can drift; parity tests planned.

## Risks
- Gaps/outages can carry losses past stops and internal buffers; a VPS is strongly advised.
- No evidence yet that any of the seven strategies has an edge on XAUUSD after costs.
- Internal limits (3% daily / 7% total) are proposals for Omar's approval.

## Next: Stage 2 — Foundation
EA skeleton (TITAN.mq5): inputs, config, logger, symbol and account validation, broker contract-spec read-out,
server-time → Prague mapping, heartbeat and the bridge folder. Needs: MetaEditor on Omar's PC to compile.
