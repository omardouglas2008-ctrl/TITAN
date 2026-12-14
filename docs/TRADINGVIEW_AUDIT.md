# TradingView connection audit (2026-12-14)

Requested by Omar: find out exactly what the existing TradingView connection lets Claude access,
before TITAN depends on any of it. All results below come from read-only calls made on
2026-12-14 between 01:14 and 01:20 UTC, plus TradingView's own MCP documentation. Nothing was
created or changed in Omar's TradingView account.

## 1. What the connection is

It's TradingView's official **MCP server** (connector), used through Claude. It's a documented
programmatic interface; no scraping or undocumented endpoints were used. TradingView lists 38
tools in 9 groups: watchlists, market data, symbol search, screener, news, documents, economic
calendar, alerts, and Pine Script ([MCP docs](https://www.tradingview.com/mcp/docs/)).

## 2. What was verified by calling it

| Capability | Result | Evidence |
|---|---|---|
| Symbol search | ✅ | `XAUUSD` → FX_IDC, OANDA, FOREXCOM, FXCM, Pepperstone, IC, Vantage, Capital.com, TVC:GOLD, MCX:GOLD |
| Live quote | ✅ realtime | OANDA:XAUUSD bid 3733.12 / ask 3733.25, `update_mode: streaming`, timezone America/New_York |
| 15m candles | ✅ | 5 recent bars returned; **history starts 2026-06-30** (~5.5 months) |
| 1m candles | ✅ | 5,000 bars/page; **history starts 2026-11-29** (~2 weeks) |
| Daily candles | ✅ | back to 1994; daily bars open at **22:00 UTC (17:00 New York)** |
| Indicators | ✅ | 4h technicals snapshot (RSI, ADX, MACD, EMAs/SMAs, ratings) |
| News | ✅ headlines only | 194 XAUUSD headlines (Reuters, Dow Jones); `permission: headline`, `paywall: true`, so full stories aren't included |
| Economic calendar | ✅ | US high-importance events for 14–19 Dec (PPI, Retail Sales, Housing); history since 2003, ~31 days ahead |
| Alerts (list) | ❓ not verified | blocked by the daily quota (below) |
| Screener, Pine indicators, Pine backtests | ❓ not tested | tools are offered; not called, to save quota |

## 3. Limits found

- **Daily quota: the connection was blocked after 10 calls today** ("daily usage limit … 10-minute
  cooldown"). That matches TradingView's published limit of **10 calls/day** for the Essential (or
  a legacy) plan ([blog](https://www.tradingview.com/blog/en/tradingview-mcp-pine-script-and-daily-limits-62532/)).
  Other limits: Plus 20, Premium 50, Ultimate 500; an AI add-on gives 500/day and 50/minute.
- **Intraday depth is short**: about 2 weeks of 1m and 5.5 months of 15m. That isn't enough for TITAN's
  backtests (which need years of tick data), even with more calls.
- Data delay depends on Omar's plan and exchange subscriptions (OANDA:XAUUSD was realtime).
- TradingView's XAUUSD is a *different feed* from FTMO's (OANDA, FXCM, etc. quotes); its daily bar
  boundary (17:00 New York) differs from MT5 server-midnight bars, so prices and candles won't match
  1:1 by design.

## 4. Terms of use (the deciding factor)

TradingView's MCP terms ([MCP docs](https://www.tradingview.com/mcp/docs/)) say:
- **personal use only**;
- **no automated trading**: don't connect it to automated trading or bots, and don't let an AI client
  place, change or cancel orders;
- **no bulk collection or storage in a database or dataset**: fetch only what the current question needs;
- no sharing or reselling the data, and no using it to train AI models.

## 5. What this means for TITAN

TITAN is an automated trading system with a research database. Under those terms:

| Omar's requirement | Compatible? |
|---|---|
| MT5 broker data is authoritative for prices, spreads and backtests | ✅ already the design |
| TradingView never overrides execution prices | ✅ (and it can't be wired into TITAN at all, see below) |
| Store source/timestamp/timezone/quality for every *imported* TradingView dataset | ❌ the terms forbid storing TradingView data in a database or dataset |
| Automatic cross-check of TradingView vs MT5 prices inside TITAN | ❌ that's an automated pipeline feeding a trading bot |
| TradingView for Omar's own research and chart analysis, asked through Claude in conversation | ✅ personal, on-demand use |
| Subscription upgrade | **Not needed and not proven useful**: a bigger quota doesn't change the terms or the short intraday history |

## 6. Recommendation

1. **Don't integrate the TradingView connection into TITAN's code, database or decision pipeline.**
2. Use it **manually** for research: in a conversation, Claude can pull a chart, indicators, news
   headlines or the calendar for Omar's own analysis. Conclusions that Omar decides on (e.g. "add a
   DXY filter to test") can be written down as *ideas to test*, without storing TradingView data.
3. Get everything TITAN needs automatically from sources licensed for that use:
   - prices, spreads, ticks, backtest data: **MT5/FTMO** (unchanged);
   - economic calendar: **MT5's built-in calendar** (already planned, R2);
   - cross-market context (DXY, US indices, yields, silver): whatever symbols the FTMO MT5 server
     offers. Check the symbol list in Phase 3.
4. If cross-checking MT5 prices against an independent feed is still wanted, use a source whose terms
   allow storage and automated use (e.g. a paid historical tick vendor). Evaluate that separately, and
   only if a real need shows up.
5. No TradingView upgrade.

This is a recommendation; Omar decides. Nothing about TradingView has been added to TITAN's
code or config.
