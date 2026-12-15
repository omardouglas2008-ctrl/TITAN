# Strategy ideas to test (from research, NOT validated)

Sources are ideas only. Nothing here counts as evidence for TITAN until the MQL5 EA passes the
pre-registered tests in the MT5 Strategy Tester on FTMO data. Omar asked (2026-12-15) to use
Quantpedia as an idea source.

| # | Idea | Evidence found | How TITAN would use it | Test (pre-registered) |
|---|---|---|---|---|
| I1 | Gold time-series trend filter (moving-average / 1-12 month momentum) | Bartsch, Baur, Dichtl, Drobetz via [Quantpedia](https://quantpedia.com/an-extensive-test-of-market-timing-strategies-in-the-gold-market/): >4,000 gold timing rules 1990-2015; after Hansen's SPA data-snooping test only a few **technical** rules beat buy-and-hold, mainly by stepping out after long down-trends. Seasonal and fundamental rules did not survive. | D1 regime/direction filter for strategies 1, 2 and 6: trade long only in an established uptrend, stand aside or short-only after prolonged down-trends | Same strategies with vs without filter; OOS expectancy and max DD; filter must not be tuned on OOS years |
| I2 | Gold + Treasury joint momentum regime | [Quantpedia](https://quantpedia.com/cross-asset-price-based-regimes-for-gold/) 1969-2025: best forward gold returns when both gold and 7-10y Treasury 12-month momentum are positive; worst when both negative. No costs, reconstructed early data, numbers only in images. | Regime input (risk-off / stand-aside when both negative). Treasury yields from FRED public-domain series (approved source S5) | Regime-split expectancy of each strategy; reject if gains come from < 3 years |
| I3 | Overnight / session effect | [Quantified Strategies](https://quantifiedstrategies.substack.com/p/a-quantitative-look-at-the-gold-overnight): GLD close-to-open ~+0.04% per night, intraday ~flat; author says too small after costs. | Session filter, not a strategy: prefer entries aligned with Asian/London session drift; check against XAUUSD swap cost | Session-split expectancy from FTMO ticks; reject if edge < round-trip cost + swap |

Next: run these as filters on the existing 7 strategy families in Phase 4/10. Expect most to fail; report all.
