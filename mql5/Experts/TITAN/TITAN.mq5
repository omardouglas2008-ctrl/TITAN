//+------------------------------------------------------------------+
//|                                                        TITAN.mq5 |
//| PROJECT TITAN — full decision chain, dry run.                    |
//| THIS VERSION NEVER TRADES: it contains no function that can send,|
//| change or close an order. It recognises the account, runs the    |
//| risk guardian and the news gate, and publishes status and alerts |
//| for the dashboard. What it would do goes to a journal.           |
//| Independent of NasdaqDay: shares no files, magics or globals.    |
//+------------------------------------------------------------------+
#property copyright "PROJECT TITAN"
#property version   "0.200"
#property description "TITAN dry run: full decision chain, cannot send orders"

#include <TITAN/Core/Version.mqh>
#include <TITAN/Core/Logger.mqh>
#include <TITAN/Core/PragueTime.mqh>
#include <TITAN/Core/AccountDetect.mqh>
#include <TITAN/Core/SymbolSpec.mqh>
#include <TITAN/Core/Health.mqh>
#include <TITAN/Generated/InstrumentPin.mqh>
#include <TITAN/Generated/AccountProfile.mqh>
#include <TITAN/Bridge/StatusWriter.mqh>
#include <TITAN/Risk/Engine.mqh>

//--- inputs
input group "Account confirmation (fill in only after Omar confirms)"
input string InpExpectedServer = "";     // Confirmed MT5 server name ("" = not confirmed)
input long   InpExpectedLogin  = 0;      // Confirmed account login (0 = not confirmed)
input int    InpConfirmedServerUtcOffsetMin = TITAN_OFFSET_UNCONFIRMED; // Confirmed server time minus UTC, minutes (100000 = not confirmed)
input double InpCommissionPerLotSide = -1.0; // Verified commission per lot and side, USD (-1 = not verified)
input group "Emergency"
input bool   InpKill        = false;     // KILL: stop everything, stays on after restarts
input bool   InpEntryBlock  = false;     // ENTRY BLOCK: no new entries, stays on after restarts
input string InpManualReset = "";        // To clear a stop: write a new reason (10+ characters)
input group "Alerts"
input bool   InpPushAlerts  = false;     // Send alerts to the MetaTrader app on your phone
input bool   InpEmailAlerts = false;     // Send alerts by email (set up in Tools > Options > Email)
input group "Operation"
input int    InpHealthIntervalSec = 5;   // Health check interval (seconds)
input int    InpStatusTtlSec      = 30;  // TTL of status messages for Python (seconds)
input int    InpTesterServerUtcOffsetMin = 0; // Strategy Tester only: server time minus UTC (minutes)
input bool   InpTesterCalendarOk = false;     // Strategy Tester only: assume no news (it has no calendar)
input int    InpTesterSelfTestBars = 0;       // Strategy Tester only: one made-up proposal every N M15 bars (0 = off)

//--- state
CTitanLogger    g_log;
TitanAccount    g_acc;
TitanSymbolSpec g_spec;
TitanHealth     g_health;
TitanPin        g_pin;                  // compiled from the profile by python -m titan.codegen
string          g_last_reasons = "#";   // forces the first health log line
bool            g_is_tester = false;
CTitanEngine    g_engine;
int             g_lock = INVALID_HANDLE; // file held open while this copy runs
datetime        g_last_bar = 0;
int             g_bars = 0;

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
      "\"sending_built\":" + (TITAN_SENDING_BUILT ? "true" : "false") + "," +
      "\"engine\":" + g_engine.StatusJson(g_health.ok) + "," +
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
   g_engine.Cycle(g_acc, ServerUtcOffsetSec());
   if(g_health.reasons != g_last_reasons)       // log only on change
     {
      if(g_health.ok)
         g_log.Info("health", "OK mode=" + TitanExecModeName(g_health.exec_mode));
      else
         g_log.Warn("health", "BLOCKED: " + g_health.reasons);
      g_last_reasons = g_health.reasons;
     }
   PublishStatus();
   Comment(StringFormat("TITAN %s  |  %s  |  guardian %s  |  DRY RUN, CANNOT TRADE\n%s\n%s",
                        TITAN_VERSION, g_health.ok ? "HEALTH OK" : "BLOCKED",
                        g_engine.StateName(), g_health.reasons, g_engine.Blocks(g_health.ok)));
  }

//+------------------------------------------------------------------+
// Every terminal on this PC shares the TITAN folder, so a second copy anywhere would overwrite this
// one's status and could swallow its stop requests. The lock is a file opened without sharing:
// Windows refuses a second opener and frees it by itself if the terminal crashes.
bool ClaimInstance(void)
  {
   if(g_is_tester)
      return(true);
   g_lock = FileOpen(TitanDir() + "\\state\\running.lock", FILE_WRITE | FILE_BIN | FILE_COMMON);
   return(g_lock != INVALID_HANDLE);
  }

//+------------------------------------------------------------------+
// Strategy Tester only: made-up proposals that exercise the chain. Not a strategy, no edge claimed.
void SelfTest(void)
  {
   datetime bar = iTime(_Symbol, PERIOD_M15, 0);
   if(bar == 0 || bar == g_last_bar)
      return;
   g_last_bar = bar;
   if(++g_bars % InpTesterSelfTestBars != 0)
      return;
   MqlTick t;
   if(!SymbolInfoTick(_Symbol, t))
      return;
   GProposal p;
   ZeroMemory(p);
   p.time = TimeTradeServer() - ServerUtcOffsetSec();
   p.hash = (long)bar;
   p.sid = 1;
   p.side = ((g_bars / InpTesterSelfTestBars) % 2 == 0) ? 1 : -1;
   p.entry = p.side > 0 ? t.ask : t.bid;
   p.stop = p.entry - p.side * 5.0;
   p.target = p.entry + p.side * 10.0;
   p.risk_pct = G_RISK_MIN_PCT;
   p.expires = p.time + 90;
   p.planned_exit_by = p.time + 4 * 3600;
   RunHealth();
   g_engine.Decide(p, g_spec, g_health.ok);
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

   TitanEngineConfig cfg;
   cfg.is_tester = g_is_tester;
   cfg.profile_size = TITAN_PROFILE_SIZE;
   cfg.rule_set = TITAN_PROFILE_RULE_SET;
   cfg.confirmed_offset_min = g_is_tester ? InpTesterServerUtcOffsetMin : InpConfirmedServerUtcOffsetMin;
   cfg.commission_per_lot_side = InpCommissionPerLotSide;
   cfg.input_kill = InpKill;
   cfg.input_block = InpEntryBlock;
   cfg.reset_reason = InpManualReset;
   cfg.push_alerts = InpPushAlerts;
   cfg.email_alerts = InpEmailAlerts;
   cfg.tester_calendar_ok = InpTesterCalendarOk;
   if(!g_engine.Init(cfg, GetPointer(g_log)))
      return(INIT_FAILED);
   if(!ClaimInstance())
     {
      g_log.Error("init", "another TITAN is already running on this PC, or the TITAN folder can't be written");
      return(INIT_FAILED);
     }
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
   if(g_lock != INVALID_HANDLE)
      FileClose(g_lock);
   g_lock = INVALID_HANDLE;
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
   if(!g_engine.Equity(AccountInfoDouble(ACCOUNT_EQUITY)))
      RunHealth();                       // new FTMO day: refresh the day-start balance now
   if(g_is_tester && InpTesterSelfTestBars > 0)
      SelfTest();
  }
//+------------------------------------------------------------------+
