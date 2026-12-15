# Quantpedia research intelligence — proposal (awaiting Omar's approval)

Status: **PROPOSAL, nothing implemented.** Requested by Omar 2026-12-15. Live trading stays disabled.
Omar wants Quantpedia to be TITAN's **main source of strategy ideas**. This document covers the
acceptance items he listed: architecture, dependencies, authorized access, licensing and API,
research workflow, evaluation method, tests, failure handling and costs.

## 1. Summary

- Quantpedia becomes the main *idea* source. It never becomes *evidence*: every idea still has to pass
  TITAN's 8-stage validation on FTMO's XAUUSD data in the MQL5 Strategy Tester.
- **Licensing is the gate.** Quantpedia's Terms of Service forbid copying, reproducing or uploading its
  content "in whole or in part, without the express prior written consent". So until Quantpedia
  agrees in writing, TITAN stores **only its own hypothesis cards** (our words, our numbers to test)
  with a link back, never Quantpedia's text, statistics, code or equity curves.
- **Access plan, in order:** (A) now: Omar's own subscription, human-selected pages, Claude reads a page
  only when Omar or the research queue points it at one, no bulk access; (B) ask Quantpedia in writing
  for permission to store extracts and to use the Pro API inside a private research system; (C) only
  with that permission: API integration.
- New code lives in `python/titan/research_intel/` and only writes **proposals**. It can't touch the
  EA, the Risk Guardian, strategy activation or risk settings, and tests prove it.

## 2. What Quantpedia offers and what it costs (checked 2026-12-15)

| Plan | Price (12 months) | Includes | Missing |
|---|---|---|---|
| Prime | not listed on the plan page | 100+ premium strategies, 7 reports | research papers, updates, out-of-sample screening, API |
| Premium | $599 (3 months $449; 3 years $1,199) | 900+ strategies, 1000s of papers, 10-15 new strategies/month | out-of-sample screening, API, full reports |
| Pro | $799 (3 months $599; 3 years $1,599) | Premium + out-of-sample screening (~800 strategies, ~400 with monthly-updated code and backtests), API ("contact us"), ~40 reports incl. correlation and VaR | API terms not published |

Sources: [pricing](https://quantpedia.com/pricing), [Pro plan](https://quantpedia.com/plans/pro/),
[Premium plan](https://quantpedia.com/plans/premium/), [FAQ](https://quantpedia.com/how-it-works/faq/),
[Terms of Service](https://quantpedia.com/terms-of-service/) (last modified 2023-09-08).

Quantpedia's own FAQ calls itself "an idea generator, not a source of trading signals", and says only a
subset of strategies has out-of-sample backtests, written for QuantConnect (mostly ETFs/futures, daily
or monthly). Most are cross-sectional (many assets) and can't run on one instrument. Expect a small
share to be relevant to XAUUSD.

## 3. Licensing and API assessment

| Question | Finding | Consequence |
|---|---|---|
| May we store Quantpedia content in TITAN's DB? | ToS: no copying/reproducing/uploading without express prior written consent | No. Store our own cards + URL only, until consent |
| May we scrape or bulk-download? | Not addressed in ToS; the copying clause covers it; Omar's brief forbids it | No |
| Is there an API? | Pro only, terms on request | Ask Quantpedia (draft below) |
| Commercial / team use | "Contact us for an enterprise pricing offer" | Ask whether a private, personal trading system counts as personal use |
| May we trade an idea from Quantpedia? | FAQ expects users to adapt ideas; ToS puts research responsibility on the reader | Yes, ideas are not protected; we re-implement from the academic paper |

**Proposed data-source register entry (needs Omar's decision before it applies):**
`S10 Quantpedia | strategy ideas, paper references | RESTRICTED: reading only, no storage of its content |
TITAN stores own-words hypothesis cards + URL; API/extract storage only after Quantpedia's written consent`.

**Draft request to Quantpedia (for Omar to send from his account, not sent):**
> I'm a Quantpedia subscriber building a private, non-redistributed research system for my own
> trading. May I (1) store short excerpts and the published statistics of strategies I select, with
> attribution, in a private database for my own research, and (2) use the Pro API for this? Nothing
> would be shared or republished. What plan and terms would cover this?

## 4. Architecture

```mermaid
flowchart LR
  subgraph External["External, read-only"]
    QP["Quantpedia (Omar's login; API only after consent)"]
    PAP["Original papers (SSRN, journals)"]
  end
  subgraph Python["Python research layer (no trading authority)"]
    RQ["Research queue: what to read next"]
    HC["Hypothesis cards (own words + URL)"]
    QS["Research quality score"]
    RI["Regime intelligence features"]
    PI["Portfolio intelligence"]
    BR["Brain: evidence, weights, drift"]
    AG["4 Claude agents: Researcher, Skeptic, Execution Reviewer, Judge"]
  end
  subgraph Validation["Validation (MQL5 is the evidence)"]
    ST["MT5 Strategy Tester on FTMO XAUUSD ticks"]
    WF["Walk-forward, Monte Carlo, cost and stress tests (Python on EA logs)"]
    DEMO["Demo forward test"]
  end
  OMAR(("Omar's approval"))
  EA["TITAN EA: 7 strategies + approved new ones, Risk Guardian, kill switch"]

  QP -- "Omar or queue points at a page" --> HC
  PAP --> HC
  RQ --> HC --> QS --> AG
  RI --> AG
  PI --> AG
  BR --> AG
  AG -- "TEST_FURTHER" --> ST --> WF --> DEMO --> OMAR
  OMAR -- "approved version only" --> EA
  EA -- "journal" --> BR
  EA -- "journal" --> PI
```

Nothing in the Python layer has an arrow into the EA except through Omar's approval.

## 5. Dependency map

| Component | Needs first | Phase |
|---|---|---|
| Hypothesis card schema + store | Phase 9 DB (can start as files) | can start after approval, independent |
| Research quality score | card schema | same |
| Agent review of cards | Phase 8 agent layer (structured outputs) | 8 |
| Regime intelligence features | Phase 3 regime detector + FTMO data export | 3 |
| Testing a card | Phase 4 strategy framework in MQL5, Phase 10 tester pipeline | 4, 10 |
| Portfolio intelligence | EA journal with per-strategy R and exposure | 7, 9 |
| Brain integration | PR #4 brain code + Phase 5 selection | 5 |
| API integration | Quantpedia written consent + Omar's approval | after consent |

## 6. Research workflow

1. **Discover**: Omar, the Researcher agent or the research queue picks a Quantpedia page to read
   (search terms: gold, commodities, trend/time-series momentum, volatility, intraday seasonality,
   FX/dollar). One page per request, never bulk.
2. **Card**: Claude writes a hypothesis card in its own words (template in §8) with the Quantpedia URL
   and the original paper reference. No copied text, tables or statistics.
3. **Score** research quality (§7). Below threshold → archived with reason.
4. **Debate**: Researcher argues for, Skeptic against (overfitting, data snooping, cost, XAUUSD fit),
   Execution Reviewer checks CFD execution (spread, swaps, stop distance, FTMO hours). Judge rules
   REJECT / TEST_FURTHER. All outputs are schema-validated JSON; invalid → REJECT (fail closed).
5. **Pre-register** the test: exact rules, parameters, data split, pass thresholds from
   `docs/PHASE0_AUDIT.md` §8. Frozen before any test runs.
6. **Test** in the 8-stage pipeline. Every result is reported, failures included.
7. **Omar decides.** Approval adds a strategy version as *disabled*; enabling is a separate approval.
8. **Provenance**: card, scores, agent outputs, test IDs and decisions linked in the experiment log.

## 7. Evaluation method

**Research quality score (0-100), each item with written evidence:**

| Item | Points | Asks |
|---|---|---|
| Fits one instrument | 20 | Works on XAUUSD alone, not only cross-sectionally |
| Timeframe fit | 10 | D1/H4/H1/M15 horizon, holding period fits FTMO Swing |
| Evidence quality | 20 | Peer-reviewed or long sample; out-of-sample period; data-snooping correction (SPA, Reality Check, deflated Sharpe) |
| Costs | 15 | Survives realistic spread, commission, swap |
| Mechanism | 15 | Plausible economic or behavioral reason |
| Independence | 10 | Adds something the 7 strategies don't already do |
| Testability | 10 | Needs only approved data |

**Rules for evidence:** Quantpedia's reported performance is context, never a pass. A card passes only
on TITAN's own MQL5 results on FTMO data. Multiple-testing control: every card tested is counted;
acceptance uses deflated Sharpe/haircut for the number of ideas tried.

**Regime intelligence (brief item 3):** candidate features, each tested as a *filter* on the 7 families:

| Feature | Measure |
|---|---|
| Trend strength | ADX(14) on H4/D1; slope of 50-day regression / ATR |
| Absolute momentum | sign of 3/6/12-month return |
| Time-series momentum | volatility-scaled 12-month return |
| Volatility regime | ATR percentile vs 1-year history; realized vs 1-year median |
| Mean-reversion conditions | variance ratio / Hurst on H1; z-score vs 20-day mean |
| Momentum deterioration | 1-month vs 12-month momentum divergence; falling ADX in trend |
| Regime transition | change in the regime label with hysteresis; probability from the detector |

A feature is kept only if it improves out-of-sample expectancy or drawdown for at least one family in
walk-forward tests, without being tuned on the out-of-sample years.

## 8. New strategy card (brief item 4)

Every proposed strategy, including ones beyond the original seven, must fill all of:
`id, title, quantpedia_url, paper_reference, hypothesis, mechanism, entry_rules (exact), exit_rules,
stop_loss_method, position_management, suitable_regimes, unsuitable_regimes, known_weaknesses,
cost_assumptions (spread, commission, swap, slippage in points), data_needed (approved sources only),
test_plan (in-sample/OOS split, walk-forward windows, Monte Carlo, stress), pass_thresholds (from §8 of
the Phase 0 audit), status`. A card missing any field is rejected by the schema. New strategies enter
disabled and never reach live trading without the full pipeline and Omar's approval.

## 9. Portfolio intelligence (brief item 5)

All strategies trade XAUUSD, so they share one underlying risk. Methods:

| Need | Method |
|---|---|
| Strategy correlation | correlation of daily R per strategy (Pearson and Spearman), rolling 60 trading days |
| Signal overlap | share of days both strategies are in the market; same-direction overlap (Jaccard) |
| Combined exposure | net lots × stop distance in $ across open positions (the Guardian already caps open risk at 0.50%) |
| Drawdown contribution | each strategy's share of portfolio R during the worst drawdowns |
| Clustering | hierarchical clustering on 1 - correlation; strategies in one cluster share one risk budget |
| Risk-adjusted evaluation | Sharpe, Sortino, Calmar, deflated Sharpe, max DD in R, time under water |

Output is advisory: it can recommend lowering or capping a cluster's budget, never raising it, and the
Guardian's caps stay the hard limit.

## 10. Preserved architecture

Unchanged: independent MQL5 Risk Guardian, 4-agent architecture, 7 strategies, controlled learning,
FTMO protections, kill switch, human approval. The research layer has no order, risk or activation
interface; tests in §11 enforce that.

## 11. Tests required before this is called working

- Card schema: missing or invalid field rejected; card containing long verbatim text (>25 words copied
  from the source page) rejected.
- No network access in `research_intel` except a single-URL fetch function that refuses bulk use
  (rate limit, one URL per call, logged) and is off unless Omar enables it.
- Import boundary: `research_intel` can't import order, risk or EA bridge code; trading code can't
  import `research_intel`.
- Quality score: known-answer tests for each item.
- Agents: invalid JSON, missing verdict, timeout → REJECT.
- Regime features: known-answer tests on synthetic series (pure trend, pure noise, mean-reverting).
- Portfolio: known correlations and overlaps on synthetic R streams.
- Provenance: every decision traceable to card, agent outputs and test IDs.

## 12. Failure handling

| Failure | Behaviour |
|---|---|
| Quantpedia unreachable / login expired | queue pauses; nothing else affected; no trading impact |
| Claude API down or invalid output | card stays PENDING / REJECT; never "approved by default" |
| Licensing unclear or consent refused | stay at reading-only (plan A) |
| Card can't be tested with approved data | status BLOCKED_DATA, reported |
| Research layer crashes | EA unaffected: it has no dependency on this layer |

## 13. Infrastructure and API costs (estimates)

| Item | Cost |
|---|---|
| Quantpedia Premium (ideas + papers) | $599/year |
| Quantpedia Pro (adds out-of-sample screening, correlations, API) | $799/year; API terms unknown |
| Claude API, 4-agent review of one card (~120k input + ~20k output tokens on Claude Opus 5.5 at $4/$20 per million) | about $0.90 per card; ~$18/month at 20 cards; about half with batch processing |
| Compute | runs on Omar's PC; no new servers |

Recommendation: start with **Premium** for ideas, upgrade to **Pro** only if Quantpedia grants API/storage
consent or the out-of-sample screens prove useful. Omar decides.

## 14. Decisions needed from Omar

1. Approve this design (or change it).
2. Which plan: Premium, Pro, or keep the current subscription if he already has one.
3. Send the consent request to Quantpedia (draft in §3)?
4. Add S10 Quantpedia to the data-source register as "reading only" until consent.
