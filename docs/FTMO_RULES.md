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

## Not yet verified (must check before Stage 3 sign-off)

- Per-asset leverage/margin for XAUUSD on Swing (the 1:30 figure is the headline number).
- Time limits for 2-Step phases (believed unlimited; not confirmed on the page read).
- Full Forbidden Trading Practices list (HFT, tick scalping, gap/latency exploitation, copying, etc.).
- Whether any consistency/best-day rule applies to the 2-Step FTMO Account stage.
- Actual commission per lot and contract size on Omar's FTMO server (read from the terminal in Stage 2).
