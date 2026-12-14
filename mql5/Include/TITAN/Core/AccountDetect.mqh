//+------------------------------------------------------------------+
//| TITAN — account detection (server, login, margin mode)           |
//| Nothing is hard-coded: everything is read from the terminal.     |
//+------------------------------------------------------------------+
#ifndef TITAN_ACCOUNT_DETECT_MQH
#define TITAN_ACCOUNT_DETECT_MQH

enum ENUM_TITAN_EXEC_MODE
  {
   TEXEC_BLOCKED        = 0,   // exchange / unknown margin mode: no trading
   TEXEC_SINGLE_OWNER   = 1,   // netting: one strategy owns the net position
   TEXEC_MULTI_STRATEGY = 2    // hedging: one position per strategy (own magic)
  };

struct TitanAccount
  {
   bool              valid;
   long              login;
   string            server;
   string            company;
   string            currency;
   ENUM_ACCOUNT_MARGIN_MODE margin_mode;
   ENUM_ACCOUNT_TRADE_MODE  trade_mode;   // demo / contest / real
   long              leverage;
   double            balance;
   double            equity;
   bool              trade_allowed;
   bool              trade_expert;
  };

bool TitanReadAccount(TitanAccount &a)
  {
   ZeroMemory(a);
   ResetLastError();
   a.login    = AccountInfoInteger(ACCOUNT_LOGIN);
   a.server   = AccountInfoString(ACCOUNT_SERVER);
   a.company  = AccountInfoString(ACCOUNT_COMPANY);
   a.currency = AccountInfoString(ACCOUNT_CURRENCY);
   a.margin_mode = (ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   a.trade_mode  = (ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   a.leverage = AccountInfoInteger(ACCOUNT_LEVERAGE);
   a.balance  = AccountInfoDouble(ACCOUNT_BALANCE);
   a.equity   = AccountInfoDouble(ACCOUNT_EQUITY);
   a.trade_allowed = (AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) != 0);
   a.trade_expert  = (AccountInfoInteger(ACCOUNT_TRADE_EXPERT) != 0);
   a.valid = (a.login > 0 && StringLen(a.server) > 0 && StringLen(a.currency) > 0 && a.balance > 0.0);
   return(a.valid);
  }

ENUM_TITAN_EXEC_MODE TitanExecModeFor(const ENUM_ACCOUNT_MARGIN_MODE m)
  {
   if(m == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
      return(TEXEC_MULTI_STRATEGY);
   if(m == ACCOUNT_MARGIN_MODE_RETAIL_NETTING)
      return(TEXEC_SINGLE_OWNER);
   return(TEXEC_BLOCKED);
  }

string TitanExecModeName(const ENUM_TITAN_EXEC_MODE m)
  {
   switch(m)
     {
      case TEXEC_MULTI_STRATEGY: return("MULTI_STRATEGY");
      case TEXEC_SINGLE_OWNER:   return("SINGLE_OWNER");
      default:                   return("BLOCKED");
     }
  }

string TitanMarginModeName(const ENUM_ACCOUNT_MARGIN_MODE m)
  {
   switch(m)
     {
      case ACCOUNT_MARGIN_MODE_RETAIL_HEDGING: return("HEDGING");
      case ACCOUNT_MARGIN_MODE_RETAIL_NETTING: return("NETTING");
      case ACCOUNT_MARGIN_MODE_EXCHANGE:       return("EXCHANGE");
      default:                                 return("UNKNOWN");
     }
  }

string TitanTradeModeName(const ENUM_ACCOUNT_TRADE_MODE m)
  {
   switch(m)
     {
      case ACCOUNT_TRADE_MODE_DEMO:    return("DEMO");
      case ACCOUNT_TRADE_MODE_CONTEST: return("CONTEST");
      case ACCOUNT_TRADE_MODE_REAL:    return("REAL");
      default:                         return("UNKNOWN");
     }
  }

#endif
