//+------------------------------------------------------------------+
//|                                              TITAN_UnitTests.mq5 |
//| Run as a script on any chart. Prints PASS/FAIL per case and a    |
//| summary in the Experts tab. Test vectors mirror the Python tests |
//| (python/tests/test_ftmo_time.py); the symbol-spec and gold-name  |
//| cases are generated from python/tests/fixtures/                  |
//| spec_parity_cases.json, the same file the Python tests use.      |
//+------------------------------------------------------------------+
#property script_show_inputs
#property version "0.100"

#include <TITAN/Core/Version.mqh>
#include <TITAN/Core/PragueTime.mqh>
#include <TITAN/Core/AccountDetect.mqh>
#include <TITAN/Core/SymbolSpec.mqh>
#include <TITAN/Bridge/StatusWriter.mqh>
#include <TITAN/Generated/InstrumentPin.mqh>
#include <TITAN/Generated/SpecParityCases.mqh>
#include <TITAN/Risk/EntryRules.mqh>
#include <TITAN/Generated/EntryRuleCases.mqh>
#include <TITAN/Core/AccountRules.mqh>
#include <TITAN/Generated/AccountCases.mqh>
#include <TITAN/Execution/OrderPlan.mqh>
#include <TITAN/Market/NewsCalendar.mqh>
#include <TITAN/Risk/StateStore.mqh>
#include <TITAN/Risk/Controls.mqh>

int g_pass = 0, g_fail = 0;

void Check(const string name, const bool ok)
  {
   if(ok) g_pass++; else g_fail++;
   PrintFormat("%s  %s", ok ? "PASS" : "FAIL", name);
  }

void CheckTime(const string name, const datetime got, const datetime want)
  {
   if(got != want)
      PrintFormat("   got %s want %s", TimeToString(got, TIME_DATE | TIME_SECONDS),
                  TimeToString(want, TIME_DATE | TIME_SECONDS));
   Check(name, got == want);
  }

void OnStart(void)
  {
   // --- Prague / FTMO day boundaries (UTC in, UTC out) ---
   CheckTime("winter day start", TitanFtmoDayStartUtc(D'2026.12.13 10:00'), D'2026.12.12 23:00');
   CheckTime("winter day end",   TitanFtmoDayEndUtc(D'2026.12.13 10:00'),   D'2026.12.13 23:00');
   CheckTime("summer day start", TitanFtmoDayStartUtc(D'2026.07.01 12:00'), D'2026.06.30 22:00');
   CheckTime("late UTC evening belongs to next Prague day (winter)",
             TitanFtmoDayStartUtc(D'2026.12.13 23:30'), D'2026.12.13 23:00');
   CheckTime("late UTC evening belongs to next Prague day (summer)",
             TitanFtmoDayStartUtc(D'2026.07.01 22:30'), D'2026.07.01 22:00');
   CheckTime("DST start instant 2026", TitanLastSunday0100Utc(2026, 3),  D'2026.03.29 01:00');
   CheckTime("DST end instant 2026",   TitanLastSunday0100Utc(2026, 10), D'2026.10.25 01:00');
   datetime s1 = TitanFtmoDayStartUtc(D'2026.03.29 12:00'), e1 = TitanFtmoDayEndUtc(D'2026.03.29 12:00');
   CheckTime("spring-forward day start", s1, D'2026.03.28 23:00');
   CheckTime("spring-forward day end",   e1, D'2026.03.29 22:00');
   Check("spring-forward day is 23h", (e1 - s1) == 23 * 3600);
   datetime s2 = TitanFtmoDayStartUtc(D'2026.10.25 12:00'), e2 = TitanFtmoDayEndUtc(D'2026.10.25 12:00');
   Check("fall-back day is 25h", (e2 - s2) == 25 * 3600);
   Check("offset winter = 3600", TitanPragueOffsetSeconds(D'2026.01.15 12:00') == 3600);
   Check("offset summer = 7200", TitanPragueOffsetSeconds(D'2026.08.15 12:00') == 7200);

   // --- execution mode mapping ---
   Check("hedging -> MULTI_STRATEGY", TitanExecModeFor(ACCOUNT_MARGIN_MODE_RETAIL_HEDGING) == TEXEC_MULTI_STRATEGY);
   Check("netting -> SINGLE_OWNER",   TitanExecModeFor(ACCOUNT_MARGIN_MODE_RETAIL_NETTING) == TEXEC_SINGLE_OWNER);
   Check("exchange -> BLOCKED",       TitanExecModeFor(ACCOUNT_MARGIN_MODE_EXCHANGE) == TEXEC_BLOCKED);

   // --- symbol checks ---
   Check("XAUUSD is gold", TitanIsGoldSymbol("XAUUSD"));
   Check("XAUUSD.r is gold", TitanIsGoldSymbol("XAUUSD.r"));
   Check("EURUSD is not gold", !TitanIsGoldSymbol("EURUSD"));
   Check("US100.cash is not gold", !TitanIsGoldSymbol("US100.cash"));
   TitanSymbolSpec s;
   ZeroMemory(s);
   s.digits = 2; s.point = 0.01; s.tick_size = 0.01; s.tick_value = 1; s.tick_value_loss = 1;
   s.contract_size = 100; s.volume_min = 0.01; s.volume_step = 0.01; s.volume_max = 50;
   s.trade_mode = SYMBOL_TRADE_MODE_FULL; s.currency_base = "XAU"; s.currency_profit = "USD";
   s.currency_margin = "XAU"; s.calc_mode = SYMBOL_CALC_MODE_CFD;
   Check("valid spec has no problems", TitanSpecProblems(s, "USD") == "");
   s.tick_value_loss = 0;
   Check("zero tick_value_loss is rejected", StringFind(TitanSpecProblems(s), "tick_value_loss") >= 0);
   s.tick_value_loss = 1; s.trade_mode = SYMBOL_TRADE_MODE_DISABLED;
   Check("disabled symbol is rejected", StringFind(TitanSpecProblems(s), "trading_disabled") >= 0);
   s.trade_mode = SYMBOL_TRADE_MODE_FULL; s.currency_base = "USD";
   Check("USD-base gold (XAUUSD.sim) is rejected by the EA",
         StringFind(TitanSpecProblems(s), "base_currency_not_xau") >= 0);
   s.currency_base = "XAU"; s.calc_mode = SYMBOL_CALC_MODE_FUTURES;
   Check("futures calc mode is rejected", StringFind(TitanSpecProblems(s), "calc_mode_unsupported") >= 0);
   s.calc_mode = SYMBOL_CALC_MODE_CFD; s.currency_margin = "EUR";
   Check("EUR margin currency is rejected", StringFind(TitanSpecProblems(s), "margin_currency_invalid") >= 0);
   s.currency_margin = "XAU"; s.tick_value = 10;
   Check("tick value != contract x tick size is rejected",
         StringFind(TitanSpecProblems(s, "USD"), "tick_value_mismatch") >= 0);
   s.tick_value = 1; s.digits = 3;
   Check("point/digits mismatch is rejected", StringFind(TitanSpecProblems(s), "point_digits_mismatch") >= 0);
   s.digits = 2; s.volume_min = 0.015;
   Check("volume_min not a step multiple is rejected",
         StringFind(TitanSpecProblems(s), "volume_min_not_step_multiple") >= 0);
   s.volume_min = 0.01;
   Check("restored spec is valid again", TitanSpecProblems(s, "USD") == "");

   // --- Python/MQL5 parity: same cases, same codes, same order ---
   int parity_fail = 0;
   for(int i = 0; i < TitanParityCaseCount(); i++)
     {
      string label, acct, expect;
      TitanSymbolSpec ps;
      TitanPin pp;
      if(!TitanParityCase(i, label, ps, pp, acct, expect))
        {
         parity_fail++;
         PrintFormat("   parity case %d missing", i);
         continue;
        }
      string got = TitanSpecProblems(ps, acct, pp);
      if(got != expect)
        {
         parity_fail++;
         PrintFormat("   parity %d '%s': got '%s' want '%s'", i, label, got, expect);
        }
     }
   Check(StringFormat("spec parity: %d shared cases match Python", TitanParityCaseCount()),
         TitanParityCaseCount() > 0 && parity_fail == 0);
   int name_fail = 0;
   for(int i = 0; i < TitanGoldNameCaseCount(); i++)
     {
      string nm;
      bool want;
      if(!TitanGoldNameCase(i, nm, want) || TitanIsGoldName(nm) != want)
        {
         name_fail++;
         PrintFormat("   gold name %d '%s': want %s", i, nm, want ? "true" : "false");
        }
     }
   Check(StringFormat("gold names: %d shared cases match Python", TitanGoldNameCaseCount()),
         TitanGoldNameCaseCount() > 0 && name_fail == 0);
   TitanPin pin;
   TitanLoadPin(pin);
   Check("compiled pin is enabled and complete", pin.enabled && pin.name == "XAUUSD.sim" &&
         pin.allow_usd_base && pin.sha256 == TITAN_PIN_SHA256 && StringLen(pin.sha256) == 64);
   TitanSymbolSpec sim;
   ZeroMemory(sim);
   sim.name = pin.name; sim.description = pin.description; sim.path = pin.path;
   sim.currency_base = pin.currency_base; sim.currency_profit = pin.currency_profit;
   sim.currency_margin = pin.currency_margin; sim.calc_mode = pin.calc_mode;
   sim.contract_size = pin.contract_size; sim.digits = pin.digits; sim.point = pin.point;
   sim.tick_size = pin.tick_size; sim.volume_min = pin.volume_min; sim.volume_step = pin.volume_step;
   sim.volume_max = pin.volume_max; sim.tick_value = sim.contract_size * sim.tick_size;
   sim.tick_value_loss = sim.tick_value; sim.trade_mode = SYMBOL_TRADE_MODE_FULL;
   Check("XAUUSD.sim matching the compiled pin is accepted", TitanSpecProblems(sim, "USD", pin) == "");
   Check("XAUUSD.sim without the pin is rejected",
         TitanSpecProblems(sim, "USD") == "base_currency_not_xau;");
   sim.volume_max = 20.0;
   Check("XAUUSD.sim differing from the pin is rejected",
         TitanSpecProblems(sim, "USD", pin) == "pin_mismatch_volume_max;");

   // --- entry rules approved 2026-12-16 (shared cases with Python) ---
   int streak_fail = 0;
   for(int i = 0; i < TitanStreakCaseCount(); i++)
     {
      string label;
      datetime now_utc, until_want, until_got;
      datetime closes[];
      double nets[];
      bool allowed;
      int streak;
      if(!TitanStreakCase(i, label, now_utc, closes, nets, allowed, until_want))
        {
         streak_fail++;
         continue;
        }
      bool blocked = TitanLossStreakBlocks(closes, nets, ArraySize(closes), now_utc, until_got, streak);
      if(blocked == allowed || (blocked && until_got != until_want))
        {
         streak_fail++;
         PrintFormat("   streak %d '%s': blocked=%s until %s", i, label, blocked ? "true" : "false",
                     TimeToString(until_got, TIME_DATE | TIME_SECONDS));
        }
     }
   Check(StringFormat("loss streak: %d shared cases match Python", TitanStreakCaseCount()),
         TitanStreakCaseCount() > 0 && streak_fail == 0);
   int loser_fail = 0;
   for(int i = 0; i < TitanLoserCaseCount(); i++)
     {
      string label, symbol, side;
      string syms[], sides[];
      double opens[], currents[], floats[];
      bool allowed;
      if(!TitanLoserCase(i, label, symbol, side, syms, sides, opens, currents, floats, allowed))
        {
         loser_fail++;
         continue;
        }
      bool refused = TitanAddsToLoser(symbol, side, syms, sides, opens, currents, floats, ArraySize(syms));
      if(refused == allowed)
        {
         loser_fail++;
         PrintFormat("   add-to-loser %d '%s': refused=%s", i, label, refused ? "true" : "false");
        }
     }
   Check(StringFormat("no adding to a loser: %d shared cases match Python", TitanLoserCaseCount()),
         TitanLoserCaseCount() > 0 && loser_fail == 0);
   Check("loss-streak limit is 2", TITAN_LOSS_STREAK_LIMIT == 2);

   // --- account recognition and FTMO rule sets (shared cases with Python) ---
   int acc_fail = 0;
   for(int i = 0; i < TitanAccountCaseCount(); i++)
     {
      string label, currency, want;
      string kinds[];
      double balance, profile, size_want, size_got;
      double amounts[];
      if(!TitanAccountCase(i, label, currency, balance, profile, kinds, amounts, size_want, want))
        {
         acc_fail++;
         continue;
        }
      string got = TitanRecognise(kinds, amounts, ArraySize(kinds), currency, balance, profile, size_got);
      if(got != want || size_got != size_want)
        {
         acc_fail++;
         PrintFormat("   account %d '%s': got '%s' %.2f", i, label, got, size_got);
        }
     }
   Check(StringFormat("account recognition: %d shared cases match Python", TitanAccountCaseCount()),
         TitanAccountCaseCount() > 0 && acc_fail == 0);
   int set_fail = 0;
   for(int i = 0; i < TitanRuleSetCaseCount(); i++)
     {
      string name;
      double v[];
      TitanRuleSet rs;
      if(!TitanRuleSetCase(i, name, v))
        {
         set_fail++;
         continue;
        }
      TitanLoadRuleSet(name, rs);
      if(rs.daily_loss_pct != v[0] || rs.max_loss_pct != v[1] || rs.restrict_pct != v[2] ||
         rs.stop_pct != v[3] || rs.challenge_target_pct != v[4] || rs.verification_target_pct != v[5])
        {
         set_fail++;
         PrintFormat("   rule set %d '%s' differs", i, name);
        }
     }
   Check(StringFormat("FTMO rule sets: %d shared cases match Python", TitanRuleSetCaseCount()),
         TitanRuleSetCaseCount() > 0 && set_fail == 0);

   // --- daily limits can only become stricter ---
   Check("daily limits tighten to 1.2/1.8/3", GTightenDaily(1.2, 1.8, 3.0) && g_daily_stop_pct == 1.8);
   Check("daily limits never loosen", !GTightenDaily(2.0, 3.0, 5.0) && g_daily_stop_pct == 1.8);
   Check("stop must stay inside FTMO's limit", !GTightenDaily(1.0, 1.5, 1.5) && g_firm_daily_pct == 3.0);

   // --- news windows ---
   datetime ev = D'2026.12.30 15:00:00';
   Check("news 30 min before is blocked", TitanInNewsWindow(ev, ev - 1800, false));
   Check("news 30 min 1 s before is open", !TitanInNewsWindow(ev, ev - 1801, false));
   Check("news 30 min after is blocked", TitanInNewsWindow(ev, ev + 1800, false));
   Check("big news 60 min before is blocked", TitanInNewsWindow(ev, ev - 3600, true));
   Check("big news names", TitanIsTier1Event("FOMC Statement") && TitanIsTier1Event("Nonfarm Payrolls") &&
         TitanIsTier1Event("Core CPI m/m") && !TitanIsTier1Event("ISM Manufacturing PMI"));

   // --- order plan (never sent) ---
   TitanSymbolSpec ps = sim;
   ps.tick_size = 0.01;
   ps.point = 0.01;
   ps.digits = 2;
   ps.volume_min = 0.01;
   ps.volume_step = 0.01;
   ps.volume_max = 10.0;
   ps.filling_mode = SYMBOL_FILLING_IOC;
   Check("buy stop rounds towards the entry", MathAbs(TitanStopToTick(4395.301, 1, ps) - 4395.31) < 1e-9);
   Check("sell stop rounds towards the entry", MathAbs(TitanStopToTick(4405.309, -1, ps) - 4405.30) < 1e-9);
   TitanOrderPlan plan;
   TitanBuildPlan(ps, 1, 1, 0.02, 4400.0, 4395.0, 4410.0, 0.30, plan);
   Check("order plan", plan.ok && plan.magic == TITAN_MAGIC_BASE + 1 && plan.deviation_points == 30 &&
         plan.filling == "IOC");
   TitanBuildPlan(ps, 1, 1, 0.015, 4400.0, 4395.0, 4410.0, 0.30, plan);
   Check("volume off the broker's step is refused", !plan.ok && plan.reason == "VOLUME_INVALID");
   TitanBuildPlan(ps, 1, 1, 0.02, 4400.0, 0.0, 4410.0, 0.30, plan);
   Check("no stop is refused", !plan.ok && plan.reason == "NO_STOP");
   TitanBuildPlan(ps, 1, -1, 0.02, 4400.0, 4395.0, 4390.0, 0.30, plan);
   Check("stop on the wrong side is refused", !plan.ok && plan.reason == "STOP_WRONG_SIDE");
   Check("no send step in this build", !TITAN_SENDING_BUILT);

   // --- saved state and stop requests ---
   string dumps;
   long rev;
   string wrapped = TitanStateWrap("abc@def", 7);
   Check("saved state reads back", TitanStateUnwrap(wrapped, dumps, rev) && dumps == "abc@def" && rev == 7);
   Check("changed state is detected", !TitanStateUnwrap(wrapped + "x", dumps, rev));
   Check("empty state is detected", !TitanStateUnwrap("", dumps, rev));
   Check("stop request: entry block", TitanParseRequest("TITAN1|ENTRY_BLOCK|x") == "ENTRY_BLOCK");
   Check("stop request: anything unclear is a kill", TitanParseRequest("TITAN1|KILL|x") == "KILL" &&
         TitanParseRequest("") == "KILL" && TitanParseRequest("RESET") == "KILL");

   // --- magic range / JSON ---
   Check("own magic", TitanIsOwnMagic(7700003));
   Check("foreign magic", !TitanIsOwnMagic(12345));
   Check("json escape", TitanJsonEscape("a\"b\\c") == "a\\\"b\\\\c");
   Check("iso utc", TitanIsoUtc(D'2026.12.13 12:00:05') == "2026-12-13T12:00:05Z");

   PrintFormat("TITAN unit tests: %d passed, %d failed", g_pass, g_fail);
  }
