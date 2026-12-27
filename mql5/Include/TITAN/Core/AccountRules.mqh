//+------------------------------------------------------------------+
//| TITAN — automatic account recognition and FTMO rule sets         |
//| Twin of python/titan/common/account_rules.py (same reason codes, |
//| same order; shared cases: Generated/AccountCases.mqh).           |
//| The size comes from the account's own first deposit, never from  |
//| today's balance. Pure functions: nothing here reads the terminal.|
//+------------------------------------------------------------------+
#ifndef TITAN_ACCOUNT_RULES_MQH
#define TITAN_ACCOUNT_RULES_MQH

#define TITAN_CENT_TOL 0.005

struct TitanRuleSet
  {
   string            name;
   double            daily_loss_pct;
   double            max_loss_pct;
   double            restrict_pct;           // TITAN's own daily levels, stricter than FTMO's
   double            stop_pct;
   double            challenge_target_pct;
   double            verification_target_pct;
  };

// Unknown or unconfirmed names get the strictest set (3% daily).
void TitanLoadRuleSet(const string name, TitanRuleSet &r)
  {
   bool standard = (name == "STANDARD");
   r.name                    = standard ? "STANDARD" : "SWING_3PCT";
   r.daily_loss_pct          = standard ? 5.0 : 3.0;
   r.max_loss_pct            = 10.0;
   r.challenge_target_pct    = 10.0;
   r.verification_target_pct = standard ? 5.0 : 6.0;
   // Approved 2% / 3% are 40% / 60% of the standard 5% limit; scaled down with FTMO's, never up.
   r.restrict_pct            = NormalizeDouble(MathMin(2.0, 0.40 * r.daily_loss_pct), 6);
   r.stop_pct                = NormalizeDouble(MathMin(3.0, 0.60 * r.daily_loss_pct), 6);
  }

bool TitanRuleSetKnown(const string name)
  {
   return(name == "STANDARD" || name == "SWING_3PCT");
  }

// 0 = not an FTMO account size
double TitanFtmoSize(const double deposit)
  {
   double sizes[5] = {10000.0, 25000.0, 50000.0, 100000.0, 200000.0};
   for(int i = 0; i < 5; i++)
      if(MathAbs(sizes[i] - deposit) <= TITAN_CENT_TOL)
         return(sizes[i]);
   return(0.0);
  }

// kinds[]/amounts[]: balance-changing deals, oldest first (BALANCE, TRADE, CREDIT, OTHER).
// Returns "" when recognised and equal to the profile's size, else ';'-terminated reasons.
string TitanRecognise(const string &kinds[], const double &amounts[], const int n,
                      const string currency, const double balance, const double profile_size,
                      double &size)
  {
   size = 0.0;
   if(!MathIsValidNumber(balance))
      return("NONFINITE_INPUT;");
   double sum = 0.0;
   bool extra = false, unknown = false;
   for(int i = 0; i < n; i++)
     {
      if(!MathIsValidNumber(amounts[i]))
         return("NONFINITE_INPUT;");
      if(kinds[i] != "CREDIT")
         sum += amounts[i];
      if(i > 0 && kinds[i] == "BALANCE")
         extra = true;
      if(kinds[i] != "BALANCE" && kinds[i] != "TRADE")
         unknown = true;
     }
   string r = "";
   if(currency != "USD")
      r += "CURRENCY_NOT_USD;";
   if(n <= 0)
      r += "NO_HISTORY;";
   else
     {
      if(kinds[0] != "BALANCE" || amounts[0] <= 0.0)
         r += "FIRST_ENTRY_NOT_DEPOSIT;";
      else
        {
         size = TitanFtmoSize(amounts[0]);
         if(size <= 0.0)
            r += "DEPOSIT_NOT_AN_FTMO_SIZE;";
        }
     }
   if(extra)
      r += "EXTRA_BALANCE_OPERATION;";
   if(unknown)
      r += "UNKNOWN_ENTRY;";
   if(n > 0 && MathAbs(sum - balance) > TITAN_CENT_TOL)
      r += "LEDGER_MISMATCH;";
   if(size > 0.0 && MathAbs(size - profile_size) > TITAN_CENT_TOL)
      r += "SIZE_DIFFERS_FROM_PROFILE;";
   return(r);
  }

#endif
