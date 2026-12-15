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
   string            currency_base;
   string            currency_margin;
   long              calc_mode;       // ENUM_SYMBOL_CALC_MODE
   string            description;
   string            path;
  };

// Name pre-filter only: gold symbol names start with XAUUSD (brokers may add a suffix,
// e.g. "XAUUSD.r"). The name never proves identity: TitanSpecProblems also requires
// base XAU / profit USD (a USD-base symbol such as XAUUSD.sim is rejected by the EA; the
// explicit-config exception exists only in Python for now - Phase 1 review 2026-12-15).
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
   s.currency_base   = SymbolInfoString(name, SYMBOL_CURRENCY_BASE);
   s.currency_margin = SymbolInfoString(name, SYMBOL_CURRENCY_MARGIN);
   s.calc_mode       = SymbolInfoInteger(name, SYMBOL_TRADE_CALC_MODE);
   s.description     = SymbolInfoString(name, SYMBOL_DESCRIPTION);
   s.path            = SymbolInfoString(name, SYMBOL_PATH);
   return(true);
  }

bool TitanSupportedCalcMode(const long m)
  {
   return(m == SYMBOL_CALC_MODE_FOREX || m == SYMBOL_CALC_MODE_CFD ||
          m == SYMBOL_CALC_MODE_CFDLEVERAGE || m == SYMBOL_CALC_MODE_FOREX_NO_LEVERAGE);
  }

bool TitanClose(const double a, const double b, const double rel)
  {
   return(MathAbs(a - b) <= rel * MathMax(MathAbs(a), MathAbs(b)));
  }

// Returns "" if the spec is usable for position sizing, otherwise the reasons.
// Mirrors python/titan/common/models.py SymbolSpec.problems (standard XAU/USD path).
string TitanSpecProblems(const TitanSymbolSpec &s, const string acct_ccy = "")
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
   if(StringLen(p) > 0)
      return(p);                   // relations below are meaningless with bad inputs
   if(s.digits < 0 || s.digits > 8 || !TitanClose(s.point, MathPow(10.0, -s.digits), 1e-6))
      p += "point_digits_mismatch;";
   if(s.tick_size + 1e-12 < s.point) p += "tick_size<point;";
   double ratio = s.volume_min / s.volume_step;
   if(MathAbs(ratio - MathRound(ratio)) > 1e-6) p += "volume_min_not_step_multiple;";
   if(s.stops_level < 0 || s.freeze_level < 0) p += "negative_stops_level;";
   if(s.trade_mode == SYMBOL_TRADE_MODE_DISABLED) p += "trading_disabled;";
   if(s.currency_base != "XAU")   p += "base_currency_not_XAU;";
   if(s.currency_profit != "USD") p += "profit_currency_not_USD;";
   if(s.currency_margin != "XAU" && s.currency_margin != "USD") p += "margin_currency_invalid;";
   if(!TitanSupportedCalcMode(s.calc_mode)) p += "calc_mode_unsupported;";
   if(acct_ccy != "" && acct_ccy == s.currency_profit)
     {
      double tv = s.contract_size * s.tick_size;
      if(!TitanClose(s.tick_value, tv, 0.01))      p += "tick_value_mismatch;";
      if(!TitanClose(s.tick_value_loss, tv, 0.01)) p += "tick_value_loss_mismatch;";
     }
   return(p);
  }

#endif
