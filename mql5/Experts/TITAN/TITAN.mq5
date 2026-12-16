//+------------------------------------------------------------------+
//|                                                        TITAN.mq5 |
//| PROJECT TITAN — Phase 1 foundation.                              |
//| THIS VERSION NEVER TRADES. It detects the account, validates the |
//| XAUUSD specification, runs health checks, logs, and publishes    |
//| its status for the Python layer. Order code arrives in Phase 8,  |
//| after the Risk Guardian (Phase 2).                               |
//| Independent of NasdaqDay: shares no files, magics or globals.    |
//+------------------------------------------------------------------+
#property copyright "PROJECT TITAN"
#property version   "0.100"
#property description "TITAN Phase 1 foundation (no trading)"

#include <TITAN/Core/Version.mqh>
#include <TITAN/Core/Logger.mqh>
#include <TITAN/Core/PragueTime.mqh>
#include <TITAN/Core/AccountDetect.mqh>
#include <TITAN/Core/SymbolSpec.mqh>
#include <TITAN/Core/Health.mqh>
#include <TITAN/Generated/InstrumentPin.mqh>
#include <TITAN/Bridge/StatusWriter.mqh>

//--- inputs
input group "Account confirmation (fill in only after Omar confirms)"
input string InpExpectedServer = "";     // Confirmed MT5 server name ("" = not confirmed)
input long   InpExpectedLogin  = 0;      // Confirmed account login (0 = not confirmed)
input group "Operation"
input int    InpHealthIntervalSec = 5;   // Health check interval (seconds)
input int    InpStatusTtlSec      = 30;  // TTL of status messages for Python (seconds)
input int    InpTesterServerUtcOffsetMin = 0; // Strategy Tester only: server time minus UTC (minutes)

//--- state
CTitanLogger    g_log;
TitanAccount    g_acc;
TitanSymbolSpec g_spec;
TitanHealth     g_health;
TitanPin        g_pin;                  // compiled from the profile by python -m titan.codegen
string          g_last_reasons = "#";   // forces the first health log line
bool            g_is_tester = false;

//+------------------------------------------------------------------+
string SpecJson(const TitanSymbolSpec &s)
  {
   return("{" + TitanJsonStr("name", s.name) +
          ",\"digits\":" + IntegerToString(s.digits) +
          ",\"point\":" + DoubleToString(s.point, 10) +
          ",\"tick_size\":" + DoubleToString(s.tick_size, 10) +
          ",\"tick_value\":" + DoubleToString(s.tick_value, 10) +
          ",\"tick_value_loss\":" + DoubleToString(s.tick_value_loss, 10) +
          ",\"contract_size\":" + DoubleToString(s.contract_size, 4) +
          ",\"volume_min\":" + DoubleToString(s.volume_min, 4) +
          ",\"volume_step\":" + DoubleToString(s.volume_step, 4) +
          ",\"volume_max\":" + DoubleToString(s.volume_max, 4) +
          ",\"stops_level\":" + IntegerToString(s.stops_level) +
          ",\"freeze_level\":" + IntegerToString(s.freeze_level) +
          ",\"trade_mode\":" + IntegerToString(s.trade_mode) +
          ",\"filling_mode\":" + IntegerToString(s.filling_mode) +
          ",\"exec_mode\":" + IntegerToString(s.exec_mode) +
          "," + TitanJsonStr("currency_profit", s.currency_profit) +
          "," + TitanJsonStr("currency_base", s.currency_base) +
          "," + TitanJsonStr("currency_margin", s.currency_margin) +
          ",\"calc_mode\":" + IntegerToString(s.calc_mode) +
          "," + TitanJsonStr("description", s.description) +
          "," + TitanJsonStr("path", s.path) + "}");
  }

//+------------------------------------------------------------------+
int ServerUtcOffsetSec(void)
  {
   return(g_is_tester ? InpTesterServerUtcOffsetMin * 60 : TitanServerUtcOffsetLive());
  }

//+------------------------------------------------------------------+
void PublishStatus(void)
  {
   datetime utc = TimeTradeServer() - ServerUtcOffsetSec();
   string payload = "{" +
      TitanJsonStr("version", TITAN_VERSION) + "," +
      TitanJsonStr("state", g_health.ok ? "OK" : "BLOCKED") + "," +
      TitanJsonStr("execution_mode", TitanExecModeName(g_health.exec_mode)) + "," +
      TitanJsonStr("reasons", g_health.reasons) + "," +
      TitanJsonStr("pin_profile", g_pin.profile) + "," +
      TitanJsonStr("pin_sha256", g_pin.sha256) + "," +
      "\"trading_enabled\":false," +
      TitanJsonStr("server", g_acc.server) + "," +
      "\"login\":" + IntegerToString(g_acc.login) + "," +
      TitanJsonStr("company", g_acc.company) + "," +
      TitanJsonStr("account_trade_mode", TitanTradeModeName(g_acc.trade_mode)) + "," +
      TitanJsonStr("margin_mode", TitanMarginModeName(g_acc.margin_mode)) + "," +
      "\"leverage\":" + IntegerToString(g_acc.leverage) + "," +
      "\"balance\":" + DoubleToString(g_acc.balance, 2) + "," +
      "\"equity\":" + DoubleToString(g_acc.equity, 2) + "," +
      "\"server_utc_offset_s\":" + IntegerToString(ServerUtcOffsetSec()) + "," +
      TitanJsonStr("ftmo_day_start_utc", TitanIsoUtc(TitanFtmoDayStartUtc(utc))) + "," +
      "\"symbol\":" + SpecJson(g_spec) + "}";
   if(!TitanWriteStatus(payload, InpStatusTtlSec))
      g_log.Warn("bridge", "status write failed, error " + IntegerToString(GetLastError()));
  }

//+------------------------------------------------------------------+
void RunHealth(void)
  {
   TitanReadAccount(g_acc);
   TitanReadSymbolSpec(_Symbol, g_spec);
   TitanEvaluateHealth(g_acc, g_spec, g_pin, InpExpectedServer, InpExpectedLogin, g_log.FileOk(),
                       g_health);
   if(g_health.reasons != g_last_reasons)       // log only on change
     {
      if(g_health.ok)
         g_log.Info("health", "OK mode=" + TitanExecModeName(g_health.exec_mode));
      else
         g_log.Warn("health", "BLOCKED: " + g_health.reasons);
      g_last_reasons = g_health.reasons;
     }
   PublishStatus();
   Comment(StringFormat("TITAN %s  |  %s  |  mode %s  |  TRADING DISABLED (Phase 1)\n%s",
                        TITAN_VERSION, g_health.ok ? "HEALTH OK" : "BLOCKED",
                        TitanExecModeName(g_health.exec_mode), g_health.reasons));
  }

//+------------------------------------------------------------------+
int OnInit(void)
  {
   g_is_tester = (MQLInfoInteger(MQL_TESTER) != 0);
   TitanLoadPin(g_pin);
   if(!TitanIsGoldSymbol(_Symbol))
     {
      g_log.Error("init", "TITAN only runs on XAUUSD charts; this chart is " + _Symbol);
      return(INIT_FAILED);
     }
   if(InpHealthIntervalSec < 1 || InpStatusTtlSec < InpHealthIntervalSec)
     {
      g_log.Error("init", "invalid timing inputs");
      return(INIT_PARAMETERS_INCORRECT);
     }

   TitanReadAccount(g_acc);
   TitanReadSymbolSpec(_Symbol, g_spec);
   g_log.Info("init", StringFormat("TITAN %s starting on %s, tester=%s", TITAN_VERSION, _Symbol,
                                   g_is_tester ? "yes" : "no"));
   g_log.Info("account", StringFormat("server=%s login=%I64d company=%s currency=%s type=%s margin=%s -> %s leverage=1:%I64d balance=%.2f equity=%.2f",
                                      g_acc.server, g_acc.login, g_acc.company, g_acc.currency,
                                      TitanTradeModeName(g_acc.trade_mode),
                                      TitanMarginModeName(g_acc.margin_mode),
                                      TitanExecModeName(TitanExecModeFor(g_acc.margin_mode)),
                                      g_acc.leverage, g_acc.balance, g_acc.equity));
   g_log.Info("symbol", SpecJson(g_spec));
   // Same fingerprint `python -m titan.detect` prints: proves both sides check the same pin.
   g_log.Info("pin", StringFormat("profile=%s sha256=%s symbol=%s enabled=%s allow_usd_base=%s",
                                  g_pin.profile, g_pin.sha256, g_pin.name,
                                  g_pin.enabled ? "true" : "false",
                                  g_pin.allow_usd_base ? "true" : "false"));
   string spec_problems = TitanSpecProblems(g_spec, g_acc.currency, g_pin);
   if(StringLen(g_pin.name) > 0 && g_spec.name != g_pin.name)
      spec_problems = "symbol_not_configured;" + spec_problems;
   if(StringLen(spec_problems) == 0)
      g_log.Info("symbol", "ACCEPTED " + _Symbol + " basis=" +
                 (TitanUsdBaseExceptionApplies(g_spec, g_pin) ?
                  "explicit name, USD-base compatibility exception, pinned identity matches" :
                  "standard XAU/USD"));
   else
      g_log.Warn("symbol", "REJECTED " + _Symbol + " reasons=" + spec_problems);
   g_log.Info("time", StringFormat("server_utc_offset=%ds prague_offset_now=%ds",
                                   ServerUtcOffsetSec(),
                                   TitanPragueOffsetSeconds(TimeTradeServer() - ServerUtcOffsetSec())));
   if(StringLen(InpExpectedServer) == 0 || InpExpectedLogin <= 0)
      g_log.Warn("account", "server/login not confirmed. Ask Omar to confirm: " + g_acc.server +
                 " / " + IntegerToString(g_acc.login));

   if(!EventSetTimer(InpHealthIntervalSec))
     {
      g_log.Error("init", "EventSetTimer failed");
      return(INIT_FAILED);
     }
   RunHealth();
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   Comment("");
   g_log.Info("deinit", "reason=" + IntegerToString(reason));
  }

//+------------------------------------------------------------------+
void OnTimer(void)
  {
   RunHealth();
  }

//+------------------------------------------------------------------+
void OnTick(void)
  {
   // Phase 1: no trading logic. Health runs on the timer.
  }
//+------------------------------------------------------------------+
