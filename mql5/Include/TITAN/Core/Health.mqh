//+------------------------------------------------------------------+
//| TITAN — health checks (fail closed: any failure = BLOCKED)       |
//| Mirrors python/titan/common/health.py.                           |
//+------------------------------------------------------------------+
#ifndef TITAN_HEALTH_MQH
#define TITAN_HEALTH_MQH

#include "AccountDetect.mqh"
#include "SymbolSpec.mqh"

#define TITAN_MAX_TICK_AGE_SEC 60

struct TitanHealth
  {
   bool                 ok;
   ENUM_TITAN_EXEC_MODE exec_mode;
   string               reasons;      // ';'-separated
   bool                 in_session;
  };

// True if `server_time` falls inside one of the symbol's trading sessions.
bool TitanInTradeSession(const string symbol, const datetime server_time)
  {
   MqlDateTime t;
   TimeToStruct(server_time, t);
   uint secs = (uint)(t.hour * 3600 + t.min * 60 + t.sec);
   datetime from, to;
   for(uint i = 0; i < 10; i++)
     {
      if(!SymbolInfoSessionTrade(symbol, (ENUM_DAY_OF_WEEK)t.day_of_week, i, from, to))
         break;
      uint f = (uint)from, e = (uint)to;
      if(e == 0 || e <= f)
         e = 86400;                       // session runs to end of day
      if(secs >= f && secs < e)
         return(true);
     }
   return(false);
  }

void TitanAddReason(TitanHealth &h, const string r)
  {
   h.ok = false;
   h.reasons += r + ";";
  }

// `pin` = the compiled instrument pin (Generated/InstrumentPin.mqh TitanLoadPin).
void TitanEvaluateHealth(const TitanAccount &acc, const TitanSymbolSpec &spec, const TitanPin &pin,
                         const string expected_server, const long expected_login,
                         const bool logger_ok, TitanHealth &h)
  {
   h.ok = true;
   h.reasons = "";
   h.exec_mode = TEXEC_BLOCKED;
   h.in_session = false;

   if(TerminalInfoInteger(TERMINAL_CONNECTED) == 0)
      TitanAddReason(h, "terminal not connected");
   if(TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) == 0)
      TitanAddReason(h, "AutoTrading disabled in terminal");
   if(MQLInfoInteger(MQL_TRADE_ALLOWED) == 0)
      TitanAddReason(h, "EA not allowed to trade (Allow Algo Trading)");

   if(!acc.valid)
      TitanAddReason(h, "account info unavailable");
   else
     {
      h.exec_mode = TitanExecModeFor(acc.margin_mode);
      if(h.exec_mode == TEXEC_BLOCKED)
         TitanAddReason(h, "unsupported margin mode " + TitanMarginModeName(acc.margin_mode));
      if(!acc.trade_allowed || !acc.trade_expert)
         TitanAddReason(h, "account does not allow EA trading");
      if(StringLen(expected_server) == 0 || expected_login <= 0)
         TitanAddReason(h, "server/login not confirmed by Omar (detected " + acc.server + "/" +
                        IntegerToString(acc.login) + ")");
      else
         if(acc.server != expected_server || acc.login != expected_login)
            TitanAddReason(h, "connected to " + acc.server + "/" + IntegerToString(acc.login) +
                           " but expected " + expected_server + "/" + IntegerToString(expected_login));
     }

   // Python health.py: symbol_configured, then symbol_spec (same codes, see SymbolSpec.mqh).
   if(StringLen(pin.name) > 0 && spec.name != pin.name)
      TitanAddReason(h, "symbol " + spec.name + " differs from configured " + pin.name +
                     " (profile " + pin.profile + ")");
   string sp = TitanSpecProblems(spec, acc.currency, pin);
   if(StringLen(sp) > 0)
      TitanAddReason(h, "symbol spec invalid: " + sp);

   datetime now_srv = TimeTradeServer();
   h.in_session = TitanInTradeSession(spec.name, now_srv);
   if(h.in_session)
     {
      MqlTick tick;
      if(!SymbolInfoTick(spec.name, tick))
         TitanAddReason(h, "no tick available");
      else
        {
         long age = (long)(now_srv - tick.time);
         if(age > TITAN_MAX_TICK_AGE_SEC || age < -TITAN_MAX_TICK_AGE_SEC)
            TitanAddReason(h, "price data stale");   // no age: a changing text would log every check
         if(!(tick.bid > 0.0 && tick.ask > tick.bid))
            TitanAddReason(h, "invalid bid/ask");
        }
     }
   else
      TitanAddReason(h, "market closed");

   if(!logger_ok)
      TitanAddReason(h, "log file not writable");
  }

#endif
