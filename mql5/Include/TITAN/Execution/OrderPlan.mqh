//+------------------------------------------------------------------+
//| TITAN — order plan (what TITAN would send, never sent)           |
//| Turns an approved proposal into broker-ready numbers and checks  |
//| them. THIS BUILD HAS NO SEND FUNCTION: the plan is written to    |
//| the decision journal and stops there. Adding a send step needs   |
//| Omar's explicit approval and its own review.                     |
//+------------------------------------------------------------------+
#ifndef TITAN_ORDER_PLAN_MQH
#define TITAN_ORDER_PLAN_MQH

#include "../Core/SymbolSpec.mqh"
#include "../Core/Version.mqh"

#define TITAN_SENDING_BUILT false

struct TitanOrderPlan
  {
   bool              ok;
   string            reason;          // "" when ok
   string            symbol;
   string            side;            // BUY | SELL
   double            volume;
   double            price;
   double            sl;
   double            tp;
   int               deviation_points;
   long              magic;
   string            filling;         // FOK | IOC | RETURN
  };

// Rounds to the tick grid; dir > 0 up, dir < 0 down, 0 nearest.
double TitanToTick(const double price, const TitanSymbolSpec &s, const int dir)
  {
   double k = price / s.tick_size;
   double r = (dir > 0) ? MathCeil(k - 1e-6) : (dir < 0) ? MathFloor(k + 1e-6) : MathRound(k);
   return(NormalizeDouble(r * s.tick_size, s.digits));
  }

// The stop moves towards the entry by at most one tick, so rounding never adds risk.
double TitanStopToTick(const double stop, const int side, const TitanSymbolSpec &s)
  {
   return(TitanToTick(stop, s, side > 0 ? 1 : -1));
  }

string TitanFillingName(const TitanSymbolSpec &s)
  {
   if((s.filling_mode & SYMBOL_FILLING_FOK) != 0)
      return("FOK");
   if((s.filling_mode & SYMBOL_FILLING_IOC) != 0)
      return("IOC");
   // RETURN is only valid outside market execution
   return(s.exec_mode == SYMBOL_TRADE_EXECUTION_MARKET ? "" : "RETURN");
  }

void TitanBuildPlan(const TitanSymbolSpec &s, const int sid, const int side, const double volume,
                    const double entry, const double stop, const double target,
                    const double slippage_usd, TitanOrderPlan &p)
  {
   p.ok = false;
   p.reason = "";
   p.symbol = s.name;
   p.side = side > 0 ? "BUY" : "SELL";
   p.volume = volume;
   p.magic = TITAN_MAGIC_BASE + sid;
   p.price = 0.0;
   p.sl = 0.0;
   p.tp = 0.0;
   p.deviation_points = 0;
   p.filling = TitanFillingName(s);
   if(side != 1 && side != -1)
     { p.reason = "SIDE_INVALID"; return; }
   if(sid < 1 || sid > 7)
     { p.reason = "STRATEGY_INVALID"; return; }
   if(!MathIsValidNumber(entry) || !MathIsValidNumber(stop) || !MathIsValidNumber(target) ||
      !MathIsValidNumber(volume) || s.tick_size <= 0.0 || s.point <= 0.0 || s.volume_step <= 0.0)
     { p.reason = "NONFINITE_INPUT"; return; }
   if(stop <= 0.0)
     { p.reason = "NO_STOP"; return; }
   p.price = TitanToTick(entry, s, 0);
   p.sl = TitanStopToTick(stop, side, s);
   p.tp = target > 0.0 ? TitanToTick(target, s, 0) : 0.0;
   p.deviation_points = (int)MathFloor(slippage_usd / s.point + 1e-6);
   double steps = volume / s.volume_step;
   if(volume < s.volume_min - 1e-12 || volume > s.volume_max + 1e-12 ||
      MathAbs(steps - MathRound(steps)) > 1e-6)
     { p.reason = "VOLUME_INVALID"; return; }
   if((p.price - p.sl) * side <= 0.0)
     { p.reason = "STOP_WRONG_SIDE"; return; }
   if(p.tp > 0.0 && (p.tp - p.price) * side <= 0.0)
     { p.reason = "TARGET_WRONG_SIDE"; return; }
   if(p.filling == "")
     { p.reason = "FILLING_UNSUPPORTED"; return; }
   p.ok = true;
  }

#endif
