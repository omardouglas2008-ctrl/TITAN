# FTMO rules used by TITAN

Checked on 2026-12-13 against ftmo.com. FTMO changes rules; re-verify before every phase that
touches risk limits, and before going live. Values are config (`config/ftmo_2step_swing_100k.json`),
never hard-coded.

## Verified (official FTMO pages)

| Rule | Value | Source |
|---|---|---|
| Profit target | 10% Challenge, 5% Verification | [Trading Objectives](https://ftmo.com/en/trading-objectives/) |
| Maximum Daily Loss | 5% of initial capital ($5,000). Limit recalculated at 00:00 CE(S)T as balance at that time − 5% of initial capital | Trading Objectives |
| Maximum Loss | 10% of initial capital, static: equity must stay above $90,000 | Trading Objectives |
| Equity definition | Balance + open P/L ± swaps − commissions (floating losses count) | Trading Objectives |
| Minimum trading days | 4 (a day with at least one position opened, CE(S)T) | Trading Objectives |
| Swing: news trading | No restriction (also exempt from the XAUUSD/DXY 2-minute news rule) | [Swing FAQ](https://ftmo.com/en/faq/ftmo-swing-account-type/), [XAUUSD update](https://ftmo.com/en/blog/updated-trading-conditions-for-the-dollar-index-dxy-and-xauusd/) |
| Swing: weekend / overnight holding | Allowed | Swing FAQ |
| Swing leverage | 1:30 (vs 1:100 Standard) | Swing FAQ |
| Account type switch | Standard → Swing not allowed | Swing FAQ |

## FTMO US Free Trial — Omar's current target (checked 2026-12-16, ftmo.oanda.com)

Profile: `config/ftmo_us_free_trial_2step_swing_10k.json` ($10,000). FTMO US is FTMO's US
offering with broker OANDA Corporation (`.sim` symbols). **Omar confirmed a 2-Step Free Trial on
2026-12-16.** FTMO US: the trial uses the FTMO Challenge Trading Objectives with two changes,
target 10% → 5% and minimum trading days 4 → 2. Free Trial results don't count toward an FTMO
Rewards Account. Re-checked against the official 2-Step objectives on 2026-12-16:

| Rule | 2-Step Free Trial | Source |
|---|---|---|
| Profit target | 5% (halved from 10%) | [FTMO US Free Trial](https://ftmo.oanda.com/ftmo-free-trial/) |
| Maximum Daily Loss | 5% of initial ($500). Limit = balance at 00:00 CE(S)T − $500; on the first day the initial capital is used. Equity (balance + open P/L ± swaps − commissions) must stay above it | Free Trial page, [2-Step Trading Objectives](https://ftmo.oanda.com/trading-objectives/#2-step) |
| Maximum Loss | 10% of initial, static: equity must stay above $9,000 | Free Trial page, 2-Step Trading Objectives |
| Minimum trading days | 2 (4 on the paid product). A trading day = a day 00:00–23:59:59 CE(S)T on which at least one position is opened | Free Trial page, 2-Step Trading Objectives |
| Limits apply to | the whole account, whoever opened the positions (NasdaqDay included) | 2-Step Trading Objectives; see `SHARED_ACCOUNT_POLICY.md` |
| Duration | 14 days; ends early when every objective is met, any is breached, or nothing is traded in the first 7 days | Free Trial page |
| Trials | Unlimited, one at a time | Free Trial page |
| 1-Step / Instant trials (not modelled) | 3% daily, trailing 10% Max Loss, consistency 50% / 30% | Free Trial page |
| XAUUSD.sim | contract 100, margin 1.5% (1:66.67), **Swing 1:20**, max 10 lots per trade, 30 lots total, commission 0.0014 PERCENT/VOLUME, swap -6.5 / +2.98 (%), Mon–Fri 01:05–23:59 GMT+2 | [XAUUSD.sim card](https://ftmo.oanda.com/simulated-assets/#xauusd.sim) |

## Not yet verified (must check before Stage 3 sign-off)

- Per-asset leverage/margin for XAUUSD on Swing on ftmo.com (FTMO US: 1:20, see above).
- Time limits for 2-Step phases (believed unlimited; not confirmed on the page read).
- Full Forbidden Trading Practices list (HFT, tick scalping, gap/latency exploitation, copying, etc.).
- Whether any consistency/best-day rule applies to the 2-Step FTMO Account stage.
- Actual commission per lot and contract size on Omar's FTMO server (read from the terminal in Stage 2).
