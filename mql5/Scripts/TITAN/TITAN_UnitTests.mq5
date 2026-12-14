//+------------------------------------------------------------------+
//|                                              TITAN_UnitTests.mq5 |
//| Run as a script on any chart. Prints PASS/FAIL per case and a    |
//| summary in the Experts tab. Test vectors mirror the Python tests |
//| (python/tests/test_ftmo_time.py).                                |
//+------------------------------------------------------------------+
#property script_show_inputs
#property version "0.10"

#include <TITAN/Core/Version.mqh>
#include <TITAN/Core/PragueTime.mqh>
#include <TITAN/Core/AccountDetect.mqh>
#include <TITAN/Core/SymbolSpec.mqh>
#include <TITAN/Bridge/StatusWriter.mqh>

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
   s.point = 0.01; s.tick_size = 0.01; s.tick_value = 1; s.tick_value_loss = 1; s.contract_size = 100;
   s.volume_min = 0.01; s.volume_step = 0.01; s.volume_max = 50; s.trade_mode = SYMBOL_TRADE_MODE_FULL;
   Check("valid spec has no problems", TitanSpecProblems(s) == "");
   s.tick_value_loss = 0;
   Check("zero tick_value_loss is rejected", StringFind(TitanSpecProblems(s), "tick_value_loss") >= 0);
   s.tick_value_loss = 1; s.trade_mode = SYMBOL_TRADE_MODE_DISABLED;
   Check("disabled symbol is rejected", StringFind(TitanSpecProblems(s), "trading_disabled") >= 0);

   // --- magic range / JSON ---
   Check("own magic", TitanIsOwnMagic(7700003));
   Check("foreign magic", !TitanIsOwnMagic(12345));
   Check("json escape", TitanJsonEscape("a\"b\\c") == "a\\\"b\\\\c");
   Check("iso utc", TitanIsoUtc(D'2026.12.13 12:00:05') == "2026-12-13T12:00:05Z");

   PrintFormat("TITAN unit tests: %d passed, %d failed", g_pass, g_fail);
  }
