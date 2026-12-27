//+------------------------------------------------------------------+
//| TITAN — two entry rules Omar approved on 2026-12-16              |
//|  1. After two consecutive losing TITAN trades: no new entries     |
//|     until the next FTMO day (00:00 Prague). A later win the same  |
//|     day does not lift the block (Omar 2026-12-17).                |
//|  2. Never add to a losing position (same symbol, same direction). |
//| Pure functions, fixed constants, no inputs that can disable them. |
//| Mirrors python/titan/common/entry_rules.py; shared cases in       |
//| python/tests/fixtures/entry_rule_cases.json (Generated/           |
//| EntryRuleCases.mqh). Used by the dry-run engine (Risk/Engine.mqh); |
//| no order path exists in this build.                               |
//+------------------------------------------------------------------+
#ifndef TITAN_ENTRY_RULES_MQH
#define TITAN_ENTRY_RULES_MQH

#include <TITAN/Core/PragueTime.mqh>

#define TITAN_LOSS_STREAK_LIMIT 2
#define TITAN_HALF_CENT         0.005

bool TitanIsLosingTrade(const double net)
  {
   return(net < -TITAN_HALF_CENT);
  }

// Rule 1. close_utc[]/net[]: TITAN's closed trades (any order). Returns true when entries are
// blocked; until_utc = start of the next FTMO day. streak = losing trades in a row at the end
// (it can be 0 while blocked: a win restarts the count but never lifts today's block).
bool TitanLossStreakBlocks(const datetime &close_utc[], const double &net[], const int n,
                           const datetime now_utc, datetime &until_utc, int &streak)
  {
   until_utc = 0;
   streak = 0;
   if(n <= 0)
      return(false);
   int idx[];
   ArrayResize(idx, n);
   for(int i = 0; i < n; i++)
     {
      int j = i;                               // stable insertion sort by close time
      while(j > 0 && close_utc[idx[j - 1]] > close_utc[i])
        {
         idx[j] = idx[j - 1];
         j--;
        }
      idx[j] = i;
     }
   datetime day_start = TitanFtmoDayStartUtc(now_utc);
   bool latched = false;
   for(int k = 0; k < n; k++)
     {
      streak = TitanIsLosingTrade(net[idx[k]]) ? streak + 1 : 0;
      if(streak >= TITAN_LOSS_STREAK_LIMIT && close_utc[idx[k]] >= day_start)
         latched = true;                       // stays set whatever closes later that day
     }
   if(latched)
      until_utc = TitanFtmoDayEndUtc(now_utc);
   return(latched);
  }

// A position is losing when price moved against it or floating P/L (profit + swap) is below
// -0.005. Invalid values count as losing (fail closed).
bool TitanIsLosingPosition(const string side, const double price_open, const double price_current,
                           const double floating)
  {
   if(!MathIsValidNumber(price_open) || !MathIsValidNumber(price_current) || !MathIsValidNumber(floating))
      return(true);
   if(price_open <= 0.0 || price_current <= 0.0 || (side != "BUY" && side != "SELL"))
      return(true);
   bool against = (side == "BUY") ? (price_current < price_open) : (price_current > price_open);
   return(against || floating < -TITAN_HALF_CENT);
  }

// Rule 2. Would an entry `side` on `symbol` add to a losing TITAN position? true = refuse.
bool TitanAddsToLoser(const string symbol, const string side, const string &syms[],
                      const string &sides[], const double &opens[], const double &currents[],
                      const double &floats[], const int n)
  {
   if(side != "BUY" && side != "SELL")
      return(true);
   for(int i = 0; i < n; i++)
      if(syms[i] == symbol && sides[i] == side &&
         TitanIsLosingPosition(sides[i], opens[i], currents[i], floats[i]))
         return(true);
   return(false);
  }

#endif
