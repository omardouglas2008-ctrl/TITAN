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

// Pinned instrument identity, generated from the profile by `python -m titan.codegen` into
// <TITAN/Generated/InstrumentPin.mqh> (TitanLoadPin). Same 14 fields as Python's
// PINNED_SPEC_KEYS (models.py). enabled=false: the profile pins nothing.
struct TitanPin
  {
   bool              enabled;
   bool              allow_usd_base;
   string            profile;
   string            sha256;
   string            name;
   string            description;
   string            path;
   string            currency_base;
   string            currency_profit;
   string            currency_margin;
   long              calc_mode;
   double            contract_size;
   int               digits;
   double            point;
   double            tick_size;
   double            volume_min;
   double            volume_step;
   double            volume_max;
  };

string TitanUpper(const string x)
  {
   string y = x;
   StringToUpper(y);
   return(y);
  }

string TitanLower(const string x)
  {
   string y = x;
   StringToLower(y);
   return(y);
  }

bool TitanAsciiAlnum(const ushort c)
  {
   return((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'));
  }

// XAUUSD (any letter case) plus an optional broker suffix: one of . _ - + # ! then up to 8 ASCII
// letters/digits ("XAUUSD.r", "XAUUSDm", "XAUUSD-ECN", "XAUUSD.sim"). Mirrors models.py
// is_gold_name (ASCII only, whole string). A name never proves identity; TitanSpecProblems does.
bool TitanIsGoldName(const string name)
  {
   string prefix = "XAUUSD";
   int n = StringLen(name);
   if(n < 6)
      return(false);
   for(int i = 0; i < 6; i++)
     {
      ushort c = StringGetCharacter(name, i);
      if(c >= 'a' && c <= 'z')
         c = (ushort)(c - 32);
      if(c != StringGetCharacter(prefix, i))
         return(false);
     }
   if(n == 6)
      return(true);
   ushort c0 = StringGetCharacter(name, 6);
   int from = (c0 == '.' || c0 == '_' || c0 == '-' || c0 == '+' || c0 == '#' || c0 == '!') ? 7 : 6;
   if(n - from > 8)
      return(false);
   for(int i = from; i < n; i++)
      if(!TitanAsciiAlnum(StringGetCharacter(name, i)))
         return(false);
   return(true);
  }

bool TitanIsGoldSymbol(const string name)
  {
   return(TitanIsGoldName(name));
  }

// Decision 2026-12-15: a USD-base gold symbol (XAUUSD.sim) only when the profile names it and
// allows it. Mirrors models.py usd_base_exception_applies.
bool TitanUsdBaseExceptionApplies(const TitanSymbolSpec &s, const TitanPin &p)
  {
   return(p.allow_usd_base && StringLen(p.name) > 0 && s.name == p.name && TitanIsGoldName(s.name) &&
          TitanUpper(s.currency_base) == "USD" && TitanUpper(s.currency_profit) == "USD");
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

// Python math.isclose(a, b, rel_tol=rel) with abs_tol=0.
bool TitanClose(const double a, const double b, const double rel)
  {
   return(MathAbs(a - b) <= rel * MathMax(MathAbs(a), MathAbs(b)));
  }

// Python math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12): the pinned-value comparison.
bool TitanPinEq(const double a, const double b)
  {
   return(MathAbs(a - b) <= MathMax(1e-9 * MathMax(MathAbs(a), MathAbs(b)), 1e-12));
  }

bool TitanPositiveFinite(const double v)
  {
   return(MathIsValidNumber(v) && v > 0.0);
  }

// Differences from the pin, keys in sorted order (as Python's mismatch_findings).
string TitanPinMismatches(const TitanSymbolSpec &s, const TitanPin &p)
  {
   string r = "";
   if(s.calc_mode != p.calc_mode)                     r += "pin_mismatch_calc_mode;";
   if(!TitanPinEq(s.contract_size, p.contract_size))  r += "pin_mismatch_contract_size;";
   if(s.currency_base != p.currency_base)             r += "pin_mismatch_currency_base;";
   if(s.currency_margin != p.currency_margin)         r += "pin_mismatch_currency_margin;";
   if(s.currency_profit != p.currency_profit)         r += "pin_mismatch_currency_profit;";
   if(s.description != p.description)                 r += "pin_mismatch_description;";
   if(s.digits != p.digits)                           r += "pin_mismatch_digits;";
   if(s.name != p.name)                               r += "pin_mismatch_name;";
   if(s.path != p.path)                               r += "pin_mismatch_path;";
   if(!TitanPinEq(s.point, p.point))                  r += "pin_mismatch_point;";
   if(!TitanPinEq(s.tick_size, p.tick_size))          r += "pin_mismatch_tick_size;";
   if(!TitanPinEq(s.volume_max, p.volume_max))        r += "pin_mismatch_volume_max;";
   if(!TitanPinEq(s.volume_min, p.volume_min))        r += "pin_mismatch_volume_min;";
   if(!TitanPinEq(s.volume_step, p.volume_step))      r += "pin_mismatch_volume_step;";
   return(r);
  }

// Returns "" if the spec is usable for position sizing, otherwise ';'-terminated reason codes.
// Mirrors python/titan/common/models.py SymbolSpec.problem_codes code for code, in the same
// order (shared cases: python/tests/fixtures/spec_parity_cases.json -> Generated/SpecParityCases.mqh).
string TitanSpecProblems(const TitanSymbolSpec &s, const string acct_ccy, const TitanPin &pin)
  {
   string p = "";
   if(!TitanPositiveFinite(s.point))           p += "point_invalid;";
   if(!TitanPositiveFinite(s.tick_size))       p += "tick_size_invalid;";
   if(!TitanPositiveFinite(s.tick_value))      p += "tick_value_invalid;";
   if(!TitanPositiveFinite(s.tick_value_loss)) p += "tick_value_loss_invalid;";
   if(!TitanPositiveFinite(s.contract_size))   p += "contract_size_invalid;";
   if(!TitanPositiveFinite(s.volume_min))      p += "volume_min_invalid;";
   if(!TitanPositiveFinite(s.volume_step))     p += "volume_step_invalid;";
   if(!TitanPositiveFinite(s.volume_max))      p += "volume_max_invalid;";
   if(StringLen(p) > 0)
      return(p);                               // relations below are meaningless with bad inputs
   if(s.digits < 0 || s.digits > 8)
      p += "digits_out_of_range;";
   else
      if(!TitanClose(s.point, MathPow(10.0, -s.digits), 1e-6))
         p += "point_digits_mismatch;";
   if(s.tick_size + 1e-12 < s.point)          p += "tick_size_below_point;";
   if(s.volume_max < s.volume_min)            p += "volume_max_below_min;";
   if(s.volume_step > s.volume_max)           p += "volume_step_above_max;";
   double ratio = s.volume_min / s.volume_step;
   if(MathAbs(ratio - MathRound(ratio)) > 1e-6) p += "volume_min_not_step_multiple;";
   if(s.stops_level < 0 || s.freeze_level < 0)  p += "negative_stops_or_freeze_level;";
   if(s.trade_mode == SYMBOL_TRADE_MODE_DISABLED) p += "trading_disabled;";
   bool usd_base = TitanUsdBaseExceptionApplies(s, pin);
   string base = TitanUpper(s.currency_base);
   if(StringLen(base) > 0 && base != "XAU" && !(usd_base && base == "USD"))
      p += "base_currency_not_xau;";
   if(TitanUpper(s.currency_profit) != "USD")  p += "profit_currency_not_usd;";
   if(!TitanSupportedCalcMode(s.calc_mode))    p += "calc_mode_unsupported;";
   string margin = TitanUpper(s.currency_margin);
   if(StringLen(margin) == 0)
      p += "margin_currency_missing;";
   else
      if(margin != "XAU" && margin != "USD")
         p += "margin_currency_invalid;";
   if(StringLen(acct_ccy) > 0 && TitanUpper(acct_ccy) == TitanUpper(s.currency_profit))
     {
      double tv = s.contract_size * s.tick_size;
      if(!TitanClose(s.tick_value, tv, 0.01))      p += "tick_value_mismatch;";
      if(!TitanClose(s.tick_value_loss, tv, 0.01)) p += "tick_value_loss_mismatch;";
     }
   bool pinned = pin.enabled && s.name == pin.name;
   if(usd_base)
     {
      string text = TitanLower(s.description + " " + s.path);
      if(StringFind(text, "gold") < 0 && StringFind(text, "xau") < 0)
         p += "not_identified_as_gold;";
      if(!TitanClose(s.contract_size, 100.0, 1e-9))
         p += "contract_not_100oz;";
      if(!pinned)
         p += "identity_not_pinned;";
     }
   if(pinned)
      p += TitanPinMismatches(s, pin);
   return(p);
  }

// No pin: the standard XAU/USD path only (a USD-base symbol is always rejected).
string TitanSpecProblems(const TitanSymbolSpec &s, const string acct_ccy = "")
  {
   TitanPin none;
   ZeroMemory(none);
   return(TitanSpecProblems(s, acct_ccy, none));
  }

#endif
