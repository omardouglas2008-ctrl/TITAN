# TITAN data-source register

Every source TITAN uses or considered, with its status, permitted use and evidence. A source
may only be ingested into TITAN's database or code when its status is **APPROVED** here.
Last reviewed: 2026-12-14. Terms change; re-check before each new ingestion.

| # | Source | What | Status | Permitted use (as documented) | Evidence / notes |
|---|---|---|---|---|---|
| S1 | **FTMO MT5 broker feed** | XAUUSD ticks (bid/ask), M1+ bars, spreads, contract specs, executions; other FTMO symbols (e.g. DXY CFD, indices) for context | **APPROVED (primary)** | Strategy Tester backtests and live/demo trading in Omar's own terminal | Authoritative for prices, spreads and execution. **Coverage not yet audited**: run `TITAN_DataCoverage.mq5`. Exporting broker history out of the terminal into TITAN's DB: check FTMO's account terms before Phase 5 (low risk, not yet verified). |
| S2 | **TradingView (MCP connector)** | Charts, candles, indicators, news headlines, calendar, Pine Script | **RESTRICTED: no ingestion** | Personal use only. No storage in databases, no bulk collection, no automated trading/bots ([MCP docs](https://www.tradingview.com/mcp/docs/)). Omar's plan: 10 calls/day. | Only permitted TITAN use: optional **Pine Script idea checks run inside TradingView**. Results are exploratory and never count as validation. See `docs/TRADINGVIEW_AUDIT.md`. |
| S3 | **Dukascopy historical ticks** | Independent XAUUSD tick history | **BLOCKED pending written permission** | Website terms (reviewed 2026-12-14): non-commercial personal use; content "may not be used to construct a database of any kind" nor stored in databases; no scrapers/robots/bots "without the prior express written consent of DUKASCOPY" ([Terms of Use](https://www.dukascopy.com/swiss/pl/legal-pages/terms-of-use/)). | Building TITAN's research dataset from it would need **Dukascopy's written consent**. Third-party downloaders (e.g. Tickstory) say users remain bound by Dukascopy's terms. Next step: Omar asks Dukascopy for written permission, or we pick a vendor licensed for this use. Even if approved, it would not reproduce FTMO execution conditions. |
| S4 | **US government releases**: BLS (CPI, NFP), BEA (PCE, GDP), Federal Reserve (FOMC statements, calendar, H.10 dollar index, H.15 rates), US Treasury (yield curve) | Macro values and **release timestamps** | **APPROVED (pending per-source check at ingestion)** | US federal government works are generally public domain; each agency's site terms are checked when its ingestion module is built. | Release schedules give the publication time used for look-ahead protection. |
| S5 | **FRED / ALFRED** (St. Louis Fed) | Macro series with **vintages** (what was known on each date) | **APPROVED for public-domain series only** | FRED terms: some series are third-party copyrighted (e.g. ICE indices). Only series marked public domain are ingested. | ALFRED vintages prevent look-ahead bias from revised data. |
| S6 | **CFTC Commitments of Traders** | Gold futures positioning (weekly) | **APPROVED** | Public CFTC publication | Data as of Tuesday, **published Friday 15:30 ET**: must be keyed to the publication time, not the as-of date. |
| S7 | **US Dollar Index (DXY)** | Dollar strength context | **Via S1 or S5 only** | ICE's DXY is proprietary. Use FTMO's DXY CFD in MT5 (S1), or the Fed's trade-weighted dollar index from H.10/FRED (S4/S5). | No direct ICE data. |
| S8 | **CME gold futures data** (prices, volume, open interest) | Futures context | **NOT APPROVED** | CME market data is licensed. | Use CFTC COT (S6) for positioning. Revisit only with a proper licence. |
| S9 | **MT5 built-in economic calendar** | Event times and importance for R2 | **APPROVED (live)** | Part of the MT5 terminal | Not available in the Strategy Tester; history is exported to a file by the TITAN script for backtests. |

## Rules

1. Execution prices, spreads and backtests come from S1 only. No other source can override them.
2. Every ingested dataset records: source id, URL/endpoint, retrieval time (UTC), source timezone,
   publication timestamp per record where applicable, coverage range, gaps found, file hash, licence
   status, and the version of the ingestion code.
3. Gaps are reported, never filled with invented prices.
4. A source's status changes only by an entry in `docs/DECISIONS.md`.
