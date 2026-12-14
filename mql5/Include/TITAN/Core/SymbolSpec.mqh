//+------------------------------------------------------------------+
//| TITAN — XAUUSD contract specification read-out and validation    |
//+------------------------------------------------------------------+
#ifndef TITAN_SYMBOL_SPEC_MQH
#define TITAN_SYMBOL_SPEC_MQH

struct TitanSymbolSpec
  {
   string            name;
   int               digits;
   double            point;
   double            tick_size;
   double            tick_value;
   double            tick_value_loss;
   double            contract_size;
   double            volume_min;
   double            volume_step;
   double            volume_max;
   long              stops_level;
   long              freeze_level;
   long              trade_mode;      // ENUM_SYMBOL_TRADE_MODE
   long              filling_mode;    // bit flags SYMBOL_FILLING_FOK / _IOC
   long              exec_mode;       // ENUM_SYMBOL_TRADE_EXECUTION
   string            currency_profit;
  };

// Gold symbol names start with XAUUSD (brokers may add a suffix, e.g. "XAUUSD.r").
bool TitanIsGoldSymbol(const string name)
  {
   return(StringFind(name, "XAUUSD") == 0);
  }

bool TitanReadSymbolSpec(const string name, TitanSymbolSpec &s)
  {
   ZeroMemory(s);
   s.name = name;
   if(!SymbolSelect(name, true))
      return(false);
   s.digits          = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
   s.point           = SymbolInfoDouble(name, SYMBOL_POINT);
   s.tick_size       = SymbolInfoDouble(name, SYMBOL_TRADE_TICK_SIZE);
   s.tick_value      = SymbolInfoDouble(name, SYMBOL_TRADE_TICK_VALUE);
   s.tick_value_loss = SymbolInfoDouble(name, SYMBOL_TRADE_TICK_VALUE_LOSS);
   s.contract_size   = SymbolInfoDouble(name, SYMBOL_TRADE_CONTRACT_SIZE);
   s.volume_min      = SymbolInfoDouble(name, SYMBOL_VOLUME_MIN);
   s.volume_step     = SymbolInfoDouble(name, SYMBOL_VOLUME_STEP);
   s.volume_max      = SymbolInfoDouble(name, SYMBOL_VOLUME_MAX);
   s.stops_level     = SymbolInfoInteger(name, SYMBOL_TRADE_STOPS_LEVEL);
   s.freeze_level    = SymbolInfoInteger(name, SYMBOL_TRADE_FREEZE_LEVEL);
   s.trade_mode      = SymbolInfoInteger(name, SYMBOL_TRADE_MODE);
   s.filling_mode    = SymbolInfoInteger(name, SYMBOL_FILLING_MODE);
   s.exec_mode       = SymbolInfoInteger(name, SYMBOL_TRADE_EXEMODE);
   s.currency_profit = SymbolInfoString(name, SYMBOL_CURRENCY_PROFIT);
   return(true);
  }

// Returns "" if the spec is usable for position sizing, otherwise the reasons.
string TitanSpecProblems(const TitanSymbolSpec &s)
  {
   string p = "";
   if(!(s.point > 0.0))           p += "point<=0;";
   if(!(s.tick_size > 0.0))       p += "tick_size<=0;";
   if(!(s.tick_value > 0.0))      p += "tick_value<=0;";
   if(!(s.tick_value_loss > 0.0)) p += "tick_value_loss<=0;";
   if(!(s.contract_size > 0.0))   p += "contract_size<=0;";
   if(!(s.volume_min > 0.0))      p += "volume_min<=0;";
   if(!(s.volume_step > 0.0))     p += "volume_step<=0;";
   if(!(s.volume_max >= s.volume_min)) p += "volume_max<volume_min;";
   if(s.trade_mode == SYMBOL_TRADE_MODE_DISABLED) p += "trading_disabled;";
   return(p);
  }

#endif
