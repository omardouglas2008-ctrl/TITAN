# Shared-account policy: NasdaqDay and other positions TITAN doesn't own

**Status: PROPOSED (2026-12-16), not implemented.** Omar asked for this before any trading is
enabled. It changes no risk limit. Live trading stays disabled. The Risk Guardian (Phase 2)
implements it only after Omar approves it, and TITAN does not trade on an account that holds
positions it doesn't own until that code is built and tested.

## 1. Why it matters
- Omar's FTMO US $10k 2-Step Free Trial (`OANDA-Demo-1`) also runs **NasdaqDay** (US100.sim,
  attached on both H1 and M15). TITAN never modifies, closes or depends on NasdaqDay (DECISIONS.md).
- FTMO measures its limits on the **whole account**: equity = balance + all open P/L ± swaps −
  commissions, whoever opened the positions (ftmo.oanda.com Trading Objectives, read 2026-12-16).
  A NasdaqDay loss uses up the same $500 daily and $1,000 total budget TITAN is guarding, and a
  NasdaqDay breach ends the trial for TITAN too.
- TITAN can't see NasdaqDay's plans, can't limit its size and doesn't know its magic number yet.

## 2. Principles
1. **Every limit is measured on the whole account.** FTMO floors and TITAN's internal
   restrict/stop levels use account balance and equity, never TITAN's own P/L. Other bots' losses
   therefore shrink TITAN's room, so TITAN stops earlier, never later. No limit is changed.
2. **TITAN never touches what it doesn't own.** Ownership = TITAN magic range (7700000–7700099)
   **and** a TITAN journal record (decision 2026-12-14). Anything else is *foreign*. TITAN never
   closes, modifies or hedges a foreign position, even in a kill switch.
3. **Unknown foreign risk = no new TITAN entries.** If TITAN can't bound a foreign position's
   possible loss, it assumes the worst and blocks entries (fail closed).
4. **Clean attribution.** TITAN's own statistics (strategy health, backtest-vs-live drift) use only
   TITAN-owned deals. Foreign P/L is recorded separately and never mixed in.

## 3. Classifying positions (every timer tick and before every entry)
Read all open positions and pending orders (read-only: `PositionsTotal/PositionGet*`,
`OrdersTotal/OrderGet*`; Python mirror `positions_get`, `orders_get`, `history_deals_get` added to
the read-only allow-list in Phase 2).

| Class | Rule | Counts toward account limits | TITAN may act on it |
|---|---|---|---|
| TITAN-owned | magic in range **and** journal record | yes | yes (its own exits, kill switch) |
| Unverified | magic in TITAN's range but **no** journal record | yes, as foreign | **no**; ENTRY_BLOCK + alert (possible magic collision) |
| Foreign | any other magic, including 0 (manual) and NasdaqDay | yes | **no** |

## 4. Worst-case loss of a foreign position
For each foreign position, TITAN estimates the most it can still lose from the current price:
- **With a stop-loss:** loss from the current price to the SL, valued with the symbol's tick value
  (loss side), plus that symbol's measured gap/slippage allowance, plus swap to the next rollover.
- **Without a stop-loss:** unbounded → TITAN enters ENTRY_BLOCK while it is open.
- **Gap allowance unknown** (no measured value for that symbol yet, e.g. US100.sim): treated as
  unbounded → ENTRY_BLOCK. Measuring it follows the same method as the weekend gap allowance
  (`weekend_gap_allowance_points`) and needs Omar's approval of the value.
- **Foreign pending orders:** assumed to fill; their SL-to-entry risk is added the same way (no SL →
  unbounded → block).
- **Foreign position on TITAN's own symbol (XAUUSD.sim):** ENTRY_BLOCK on that symbol, so fills,
  ownership and attribution never mix.

## 5. Pre-trade headroom test (extends ARCHITECTURE.md §7)
```
E          = current account equity (all positions)
F_foreign  = Σ worst-case remaining loss of foreign positions and pending orders (§4)
R_titan    = Σ worst-case remaining loss of TITAN's open positions
R_new      = worst-case loss of the proposed trade (entry→SL, spread, slippage, commission)
floor_int  = max(day-start balance − 3% × initial, initial × 93%)   # TITAN's internal stops
require    E − F_foreign − R_titan − R_new ≥ floor_int + buffer
```
- Day-start balance is read from the account at 00:00 CE(S)T, so it already includes every bot's
  closed P/L.
- TITAN's own caps stay as approved and apply to TITAN's risk only: per-trade 0.10–0.25%
  (0.50% validated), max open risk 0.50% (ceiling 1.00% with approval), max 2 positions.
  Foreign exposure is never a reason to *raise* any of them.
- Free margin after the trade is checked on the whole account (MT5 margin is account-wide).

## 6. Continuous monitoring and responses
| Condition (whole account) | Risk Guardian state | What TITAN does |
|---|---|---|
| Equity below daily restrict (day-start − 2% × initial) or total restrict (95% of initial) | RESTRICTED | reduced risk, as ARCHITECTURE.md §7 |
| Equity at/below internal daily stop (day-start − 3% × initial) | HALTED_DAY | no new entries until 00:00 CE(S)T, as §7 today |
| Equity at/below internal total stop (93% of initial) | HALTED_TOTAL | no new entries, manual reset by Omar only, as §7 today |
| Unbounded or unverified foreign exposure | ENTRY_BLOCK | no new entries; existing TITAN trades keep their server-side SL |
| Foreign worst case alone exceeds 50% of the headroom to FTMO's daily or total floor | alert | push + e-mail to Omar (deduped): "foreign positions are endangering the account" |

The states and their meaning are unchanged from ARCHITECTURE.md §7; the only change is that the
levels are measured on the whole account. When TITAN closes positions (KILLED / kill switch), it
closes only its own. Whether to stop NasdaqDay is
Omar's decision; TITAN only reports.

## 7. Recording and reporting
- Journal every foreign position seen (ticket, symbol, magic, volume, SL/TP, open time) and every
  foreign deal, read-only, for audit.
- Daily report splits P/L into TITAN, NasdaqDay (by its magic once known) and other/manual.
- Strategy-health (R3) and drift checks use TITAN deals only.
- Phase 2 first step: read NasdaqDay's magic from its open positions or deal history (read-only)
  and confirm it is outside 7700000–7700099.

## 8. Worked example: the trial on 2026-12-16 (balance $9,578.04, no open positions)
| Level | Value | Room left |
|---|---|---|
| FTMO Max Loss floor (static 90%) | $9,000.00 | $578.04 |
| TITAN internal total stop (93%) | $9,300.00 | **$278.04** |
| TITAN internal total restrict (95%) | $9,500.00 | $78.04 |
| FTMO daily floor (day-start − $500) | $9,078.04 | $500.00 |
| TITAN daily stop (day-start − $300) | $9,278.04 | $300.00 |

NasdaqDay's earlier losses mean TITAN would start in RESTRICTED after another $78 of loss and
stop for good after $278. One TITAN trade risks $10–$25 (0.10–0.25% of $10,000), so a single bad
NasdaqDay day could end TITAN's test before TITAN has traded.

## 9. Risks TITAN cannot remove
- NasdaqDay can breach FTMO's limits on its own; TITAN can't prevent it.
- A gap on US100 can jump past any allowance; TITAN's headroom only reduces the chance.
- Results on a shared account aren't clean evidence of TITAN's edge, because a breach or limit stop
  may come from the other bot.

## 10. Decision Omar needs to make before any trading is enabled (not now)
FTMO allows one Free Trial at a time, so the two bots can't each have their own FTMO trial.
- **A. Share the account under this policy.** TITAN's room shrinks with NasdaqDay's losses, and a
  NasdaqDay breach ends TITAN's test.
- **B. Give TITAN the FTMO trial alone** (detach NasdaqDay from it, or run NasdaqDay on a separate
  non-FTMO demo) when TITAN's demo trading starts. Clean results; this policy still runs as a
  safety net for manual trades.
- **C. TITAN trades a separate plain demo; the FTMO trial stays read-only for TITAN.**

Recommendation: **B** for any test meant to show how TITAN does against FTMO rules. The policy
above applies in every option.

## 11. Acceptance tests (Phase 2, MQL5 unit tests + Python mirror)
- Foreign loss lowers equity → TITAN reaches RESTRICTED/HALTED at the right whole-account levels.
- Foreign position without SL, or with unknown gap allowance → ENTRY_BLOCK; removed → unblocked.
- Foreign position on XAUUSD.sim → entries blocked on that symbol only.
- Magic in TITAN's range without a journal record → ENTRY_BLOCK + alert, position never touched.
- Kill switch closes only TITAN-owned tickets; a recorded trading-call log proves no call
  ever names a foreign ticket.
- Headroom test rejects a trade that fits TITAN's caps but not the whole-account room.
- Day-start balance includes foreign closed P/L.
- Strategy-health statistics exclude foreign deals.
