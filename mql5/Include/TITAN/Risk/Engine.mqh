//+------------------------------------------------------------------+
//| TITAN — the decision chain, end to end, without sending          |
//| account -> ledger -> guardian state -> news -> exposure ->        |
//| proposal -> guardian check -> order plan -> journal.             |
//| THIS BUILD CANNOT TRADE: there is no send function anywhere in   |
//| it, the guardian refuses every entry outside the Strategy Tester |
//| (CONTEXT_NOT_TESTER), and no strategy is qualified.              |
//+------------------------------------------------------------------+
#ifndef TITAN_ENGINE_MQH
#define TITAN_ENGINE_MQH

#include <TITAN_Research/Guardian.mqh>
#include "../Core/AccountDetect.mqh"
#include "../Core/AccountRules.mqh"
#include "../Core/Health.mqh"
#include "../Core/Ledger.mqh"
#include "../Core/Logger.mqh"
#include "../Core/PragueTime.mqh"
#include "../Market/NewsCalendar.mqh"
#include "../Execution/OrderPlan.mqh"
#include "../Bridge/StatusWriter.mqh"
#include "EntryRules.mqh"
#include "StateStore.mqh"
#include "Controls.mqh"

#define TITAN_QUALIFIED_STRATEGIES 0        // strategies that passed validation and Omar approved
#define TITAN_OFFSET_UNCONFIRMED   100000
#define TITAN_MAX_ALERTS           200

struct TitanEngineConfig
  {
   bool              is_tester;
   double            profile_size;
   string            rule_set;
   int               confirmed_offset_min;   // server minus UTC; TITAN_OFFSET_UNCONFIRMED = unknown
   double            commission_per_lot_side; // account currency; negative = unknown (blocks)
   bool              input_kill;
   bool              input_block;
   string            reset_reason;
   bool              push_alerts;
   bool              email_alerts;
   bool              tester_calendar_ok;     // Strategy Tester only: it has no calendar
  };

// Worst overnight swap for one lot in account currency, >= 0; -1 when the broker's swap mode isn't
// one TITAN can convert.
double TitanWorstSwapPerLot(const string symbol, const TitanSymbolSpec &s, const double price)
  {
   double lo = SymbolInfoDouble(symbol, SYMBOL_SWAP_LONG), sh = SymbolInfoDouble(symbol, SYMBOL_SWAP_SHORT);
   if(!MathIsValidNumber(lo) || !MathIsValidNumber(sh))
      return(-1.0);
   double worst = MathMax(0.0, MathMax(-lo, -sh));
   long mode = SymbolInfoInteger(symbol, SYMBOL_SWAP_MODE);
   if(mode == SYMBOL_SWAP_MODE_DISABLED)
      return(0.0);
   if(mode == SYMBOL_SWAP_MODE_POINTS)
      return(s.tick_size > 0.0 ? worst * s.point / s.tick_size * s.tick_value_loss : -1.0);
   if(mode == SYMBOL_SWAP_MODE_CURRENCY_DEPOSIT)
      return(worst);
   if(mode == SYMBOL_SWAP_MODE_INTEREST_CURRENT || mode == SYMBOL_SWAP_MODE_INTEREST_OPEN)
      return(price > 0.0 ? worst / 100.0 / 360.0 * price * s.contract_size : -1.0);
   return(-1.0);
  }

class CTitanEngine
  {
private:
   TitanEngineConfig m_cfg;
   CTitanLogger     *m_log;
   CTitanStateStore  m_store;
   CTitanNewsCalendar m_news;
   TitanRuleSet      m_rules;
   GState            m_state;
   TitanLedger       m_ledger;
   bool              m_opened;
   bool              m_save_failed;
   string            m_state_problem;
   string            m_recognition;
   double            m_size;
   double            m_day_start;
   datetime          m_day;               // Prague day m_day_start belongs to (UTC instant)
   bool              m_clock_ok;
   int               m_offset_s;
   double            m_equity, m_balance;
   int               m_foreign_positions, m_foreign_orders;
   string            m_news_status, m_news_block;
   string            m_last_blocks;
   string            m_last_state;
   string            m_last_decision;     // JSON object or "null"

   void              Alert(const string kind, const string subject, const int severity, const string text)
     {
      datetime now = TimeGMT();
      if(ArraySize(g_alerts) >= TITAN_MAX_ALERTS)
         ArrayRemove(g_alerts, 0, TITAN_MAX_ALERTS / 2);
      if(!GAlertSend(now, kind, subject, severity, text))
         return;
      m_log.Warn("alert", StringFormat("%s/%s severity %d: %s", kind, subject, severity, text));
      if(m_cfg.is_tester)
         return;                              // neither channel works in the tester
      string msg = "TITAN " + kind + ": " + text;
      if(m_cfg.push_alerts && !SendNotification(StringSubstr(msg, 0, 255)))
         m_log.Error("alert", "push failed, error " + IntegerToString(GetLastError()));
      if(m_cfg.email_alerts && !SendMail("TITAN alert: " + kind, msg))
         m_log.Error("alert", "email failed, error " + IntegerToString(GetLastError()));
     }

   void              Save(void)
     {
      m_save_failed = !m_store.Save(m_state);
      if(m_save_failed)
         Alert("STATE", "save", 3, "guardian state could not be saved; entries are blocked");
     }

   void              OpenState(const TitanAccount &acc)
     {
      m_store.Open(acc.server, acc.login);
      m_store.ForgetTesterRun();
      string r = m_store.Load(m_state);
      m_opened = true;
      if(r == "NEW")
         m_log.Info("state", "first start on this account: new guardian state");
      else
         if(r != "")
           {
            m_state_problem = r;
            m_state.manual_entry_block = true;
            Alert("STATE", "load", 3, r + ": entries blocked until Omar resets with a reason");
           }
      Save();
     }

   void              ReadExposure(void)
     {
      // This build never opens anything, so whatever is open belongs to someone else. TITAN leaves
      // it alone and does not trade beside it.
      m_foreign_positions = PositionsTotal();
      m_foreign_orders = OrdersTotal();
     }

public:
                     CTitanEngine(void) : m_log(NULL), m_opened(false), m_save_failed(false),
                                          m_state_problem(""), m_recognition("NO_HISTORY;"), m_size(0),
                                          m_day_start(0), m_day(0), m_clock_ok(false), m_offset_s(0),
                                          m_equity(0), m_balance(0), m_foreign_positions(0),
                                          m_foreign_orders(0), m_news_status("UNAVAILABLE"),
                                          m_news_block(""), m_last_blocks("#"), m_last_state("#"),
                                          m_last_decision("null")
     {
      GStateInit(m_state);
     }

   bool              Init(const TitanEngineConfig &cfg, CTitanLogger *log)
     {
      m_cfg = cfg;
      m_log = log;
      TitanLoadRuleSet(cfg.rule_set, m_rules);
      if(!TitanRuleSetKnown(cfg.rule_set))
         m_log.Warn("rules", "FTMO rule set not confirmed: using the strictest one");
      if(!GTightenDaily(m_rules.restrict_pct, m_rules.stop_pct, m_rules.daily_loss_pct) &&
         (g_daily_stop_pct != m_rules.stop_pct || g_firm_daily_pct != m_rules.daily_loss_pct))
        {
         m_log.Error("rules", "daily limits refused");
         return(false);
        }
      return(true);
     }

   datetime          NowUtc(void) const { return(TimeTradeServer() - m_offset_s); }

   // Full refresh from the broker's records. Runs on the timer and at the FTMO day change.
   void              Cycle(const TitanAccount &acc, const int server_utc_offset_s)
     {
      m_offset_s = server_utc_offset_s;
      m_clock_ok = (m_cfg.confirmed_offset_min != TITAN_OFFSET_UNCONFIRMED &&
                    m_cfg.confirmed_offset_min * 60 == server_utc_offset_s);
      if(!acc.valid)
         return;                                // health already blocks; keep the last known state
      if(!m_opened)
         OpenState(acc);
      datetime now = NowUtc();
      m_equity = acc.equity;
      m_balance = acc.balance;

      if(TitanResetIsNew(m_cfg.reset_reason))
        {
         TitanManualReset(m_state, m_cfg.reset_reason);
         m_state_problem = "";
         Save();
         Alert("RESET", "manual", 1, "manual reset: " + m_cfg.reset_reason);
        }
      string stop = TitanApplyControls(m_state, m_cfg.input_kill, m_cfg.input_block);
      if(stop != "")
        {
         Save();
         Alert("STOP", "control", 4, stop);
        }
      if(!m_save_failed)
         TitanClearRequestFile();

      if(!TitanReadLedger(server_utc_offset_s, now, m_ledger))
         m_recognition = "HISTORY_UNAVAILABLE;";
      else
         m_recognition = TitanRecognise(m_ledger.kinds, m_ledger.amounts, m_ledger.n, acc.currency,
                                        acc.balance, m_cfg.profile_size, m_size);
      if(m_recognition != "")
         Alert("ACCOUNT", m_recognition, 2, "account not recognised: " + m_recognition);
      bool usable = (m_recognition == "" && m_clock_ok);
      m_day = TrPragueDayStart(now);
      m_day_start = usable ? TitanDayStartBalance(m_ledger.times, m_ledger.amounts, m_ledger.kinds,
                                                  m_ledger.n, now, m_size) : 0.0;
      if(usable)
        {
         datetime until = 0;
         int streak = 0;
         bool blocked = TitanLossStreakBlocks(m_ledger.closed_utc, m_ledger.closed_net, m_ledger.n_closed,
                                              now, until, streak);
         if(m_ledger.n_closed > 0)
            m_state.streak = streak;
         if(blocked && until > m_state.streak_latch_until)
           {
            m_state.streak_latch_until = until;
            Save();
            Alert("RISK", "loss_streak", 2, "two losing trades in a row: no entries until the next FTMO day");
           }
        }
      ReadExposure();
      if(m_foreign_positions + m_foreign_orders > 0)
         Alert("ACCOUNT", "foreign", 3, StringFormat("%d position(s) and %d order(s) that are not TITAN's",
                                                    m_foreign_positions, m_foreign_orders));
      if(m_cfg.is_tester && m_cfg.tester_calendar_ok)
        { m_news_status = "OK"; m_news_block = ""; }
      else
         m_news.Check(TimeTradeServer(), m_news_status, m_news_block);
      Equity(acc.equity);
     }

   // Every tick and every cycle: move the loss latches. Returns false when a full Cycle is due.
   bool              Equity(const double equity)
     {
      if(!m_opened)
         return(true);
      m_equity = equity;
      datetime now = NowUtc();
      if(m_clock_ok && TrPragueDayStart(now) != m_day)
         return(false);                         // new FTMO day: the day-start balance is out of date
      bool changed = false;
      if(m_day_start > 0.0)
         changed = GOnEquity(m_state, now, equity, m_size, m_day_start);
      else
         // Clock or history not proven: the total-loss floor still holds, on the profile's size.
         changed = GOnEquityTotalOnly(m_state, equity, m_cfg.profile_size);
      if(changed || m_save_failed)
         Save();
      string st = StateName();
      if(st != m_last_state)
        {
         if(st == "HALTED_TOTAL" || st == "HALTED_DAY" || st == "RESTRICTED")
            Alert("RISK", st, st == "RESTRICTED" ? 2 : 3, StringFormat("%s at equity %.2f", st, equity));
         m_log.Info("guardian", "state " + st);
         m_last_state = st;
        }
      return(true);
     }

   string            StateName(void) const
     {
      return(GStateName(m_state, NowUtc(), m_equity, m_size, m_day_start));
     }

   // Every reason an entry is impossible right now, before looking at any proposal.
   string            Blocks(const bool health_ok) const
     {
      string r = "SENDING_NOT_BUILT;";
      if(TITAN_QUALIFIED_STRATEGIES == 0)
         r += "NO_QUALIFIED_STRATEGY;";
      if(!health_ok)
         r += "HEALTH_BLOCKED;";
      if(!m_clock_ok)
         r += "CLOCK_NOT_CONFIRMED;";
      if(m_recognition != "")
         r += "ACCOUNT_NOT_RECOGNISED;";
      if(m_state_problem != "")
         r += m_state_problem + ";";
      if(m_save_failed)
         r += "STATE_NOT_SAVED;";
      string st = StateName();
      if(st != "NORMAL" && st != "RESTRICTED")
         r += st + ";";
      if(m_state.manual_entry_block)
         r += "ENTRY_BLOCK_MANUAL;";
      if(m_state.streak_latch_until > NowUtc())
         r += "LOSS_STREAK_LATCH;";
      if(m_foreign_positions > 0)
         r += "FOREIGN_EXPOSURE;";
      if(m_foreign_orders > 0)
         r += "FOREIGN_ORDERS;";
      if(m_news_status != "OK")
         r += "CALENDAR_UNAVAILABLE;";
      else
         if(m_news_block != "")
            r += "CALENDAR_BLOCK;";
      string wk = TrWeekendBlock(NowUtc(), G_WEEKEND_BEFORE_MIN, G_WEEKEND_AFTER_MIN);
      if(wk != "")
         r += wk + ";";
      return(r);
     }

   // Runs one proposal through the whole chain and journals the result. Returns true when it would
   // have been sent. Nothing is sent.
   bool              Decide(const GProposal &raw, const TitanSymbolSpec &spec, const bool health_ok)
     {
      GProposal p = raw;
      string r = "";
      double vol = 0.0, wc = 0.0;
      TitanOrderPlan plan;
      ZeroMemory(plan);
      if(!health_ok)          GAdd(r, "HEALTH_BLOCKED");
      if(!m_clock_ok)         GAdd(r, "CLOCK_NOT_CONFIRMED");
      if(m_recognition != "") GAdd(r, "ACCOUNT_NOT_RECOGNISED");
      if(m_save_failed)       GAdd(r, "STATE_NOT_SAVED");
      if(m_foreign_orders > 0) GAdd(r, "FOREIGN_ORDERS");
      if(m_ledger.entries_today >= G_MAX_ENTRIES_DAY) GAdd(r, "MAX_ENTRIES_DAY");
      if(m_ledger.last_entry_utc > 0 && p.time - m_ledger.last_entry_utc < G_MIN_MINUTES_BETWEEN * 60)
         GAdd(r, "ENTRY_SPACING");
      MqlTick tick;
      if(!SymbolInfoTick(spec.name, tick))
         GAdd(r, "STALE_QUOTE");
      else
        {
         SymbolFacts f;
         f.point = spec.point;
         f.tick_size = spec.tick_size;
         f.tick_value_loss = spec.tick_value_loss;
         f.volume_min = spec.volume_min;
         f.volume_step = spec.volume_step;
         f.volume_max = spec.volume_max;
         f.stops_level_points = (int)spec.stops_level;
         f.freeze_level_points = (int)spec.freeze_level;
         f.commission_per_lot_side = m_cfg.commission_per_lot_side;
         f.swap_per_lot_night_worst = TitanWorstSwapPerLot(spec.name, spec, tick.ask);
         // Margin always comes from the broker's own calculation, so gold at 1:15 on a 1:30 account
         // is sized correctly without anyone typing in a leverage.
         f.margin_per_lot = 0.0;
         double mg = 0.0;
         if(OrderCalcMargin(p.side > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, spec.name, 1.0,
                            p.side > 0 ? tick.ask : tick.bid, mg))
            f.margin_per_lot = mg;
         p.entry = p.side > 0 ? tick.ask : tick.bid;      // the price it would really get
         if(spec.tick_size > 0.0 && p.stop > 0.0)
            p.stop = TitanStopToTick(p.stop, p.side, spec);
         GMarket m;
         m.bid = tick.bid;
         m.ask = tick.ask;
         m.quote_time = tick.time - m_offset_s;
         m.equity = m_equity;
         m.balance = m_balance;
         m.free_margin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
         m.calendar_status = m_news_status;
         m.calendar_block = m_news_block;
         GOpenPos op[];
         ArrayResize(op, m_foreign_positions);
         for(int i = 0; i < m_foreign_positions; i++)
           { ZeroMemory(op[i]); op[i].owned = false; }
         string g = GPreTrade(m_state, p, m, f, op, m_foreign_positions, m_size, m_day_start,
                              m_cfg.is_tester, -1.0, false, vol, wc);
         string codes[];
         int n = g == "" ? 0 : StringSplit(g, ',', codes);
         for(int i = 0; i < n; i++)
            GAdd(r, codes[i]);
         if(vol > 0.0)
           {
            TitanBuildPlan(spec, p.sid, p.side, vol, p.entry, p.stop, p.target, G_SLIPPAGE_USD, plan);
            if(!plan.ok)
               GAdd(r, plan.reason);
           }
        }
      bool would_send = (r == "" && plan.ok);
      if(would_send)
        {
         GRecordEntry(m_state, p.time, p.hash);
         Save();
         if(m_save_failed)
           { r = "STATE_NOT_SAVED"; would_send = false; }
        }
      m_last_decision = "{" + TitanJsonStr("time_utc", TitanIsoUtc(p.time)) +
                        ",\"strategy\":" + IntegerToString(p.sid) + "," +
                        TitanJsonStr("side", p.side > 0 ? "BUY" : "SELL") + "," +
                        TitanJsonStr("result", would_send ? "WOULD_SEND" : "REFUSED") + "," +
                        TitanJsonStr("reasons", r) +
                        ",\"volume\":" + DoubleToString(vol, 2) +
                        ",\"entry\":" + DoubleToString(plan.price, spec.digits) +
                        ",\"stop\":" + DoubleToString(plan.sl, spec.digits) +
                        ",\"target\":" + DoubleToString(plan.tp, spec.digits) +
                        ",\"worst_case\":" + DoubleToString(wc, 2) + ",\"sent\":false}";
      Journal(m_last_decision);
      return(would_send);
     }

   void              Journal(const string line)
     {
      MqlDateTime t;
      TimeToStruct(NowUtc(), t);
      string path = StringFormat("%s\\journal\\decisions_%04d%02d%02d.jsonl", TitanDir(), t.year, t.mon, t.day);
      int h = FileOpen(path, FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON | FILE_SHARE_READ);
      if(h == INVALID_HANDLE)
        {
         Alert("JOURNAL", "write", 3, "decision journal not writable");
         return;
        }
      FileSeek(h, 0, SEEK_END);
      FileWriteString(h, line + "\r\n");
      FileClose(h);
     }

   string            Num(const double v) const { return(DoubleToString(v, 2)); }

   string            StatusJson(const bool health_ok)
     {
      Floors f;
      bool have = (m_day_start > 0.0);
      GFloors(have ? m_size : m_cfg.profile_size, have ? m_day_start : m_cfg.profile_size, f);
      string blocks = Blocks(health_ok);
      if(blocks != m_last_blocks)
        {
         m_log.Info("gates", blocks);
         m_last_blocks = blocks;
        }
      datetime when = 0;
      string next = m_news.Next(TimeTradeServer(), when);
      string al = "";
      int n = ArraySize(g_alerts);
      for(int i = MathMax(0, n - 20); i < n; i++)
         al += (al == "" ? "" : ",") + "{" + TitanJsonStr("time_utc", TitanIsoUtc(g_alerts[i].t)) + "," +
               TitanJsonStr("key", g_alerts[i].key) + ",\"severity\":" + IntegerToString(g_alerts[i].severity) +
               "," + TitanJsonStr("text", g_alerts[i].text) + "}";
      return("{" + TitanJsonStr("state", StateName()) + "," + TitanJsonStr("blocks", blocks) +
             ",\"account\":{\"size\":" + Num(m_size) + ",\"profile_size\":" + Num(m_cfg.profile_size) + "," +
             TitanJsonStr("problems", m_recognition) + "," + TitanJsonStr("rule_set", m_rules.name) +
             ",\"rule_set_confirmed\":" + (TitanRuleSetKnown(m_cfg.rule_set) ? "true" : "false") + "}" +
             ",\"limits\":{\"known\":" + (have ? "true" : "false") +
             ",\"day_start_balance\":" + Num(m_day_start) +
             ",\"daily_restrict\":" + Num(f.daily_restrict) + ",\"daily_stop\":" + Num(f.daily_stop) +
             ",\"ftmo_daily\":" + Num(f.firm_daily) + ",\"total_restrict\":" + Num(f.total_restrict) +
             ",\"total_stop\":" + Num(f.total_stop) + ",\"ftmo_total\":" + Num(f.firm_total) + "}" +
             ",\"equity_low_today\":" + (m_state.equity_min_today == DBL_MAX ? "null" : Num(m_state.equity_min_today)) +
             ",\"loss_streak\":" + IntegerToString(m_state.streak) +
             ",\"entries_today\":" + IntegerToString(m_ledger.entries_today) +
             ",\"foreign_positions\":" + IntegerToString(m_foreign_positions) +
             ",\"foreign_orders\":" + IntegerToString(m_foreign_orders) +
             ",\"calendar\":{" + TitanJsonStr("status", m_news_status) + "," +
             TitanJsonStr("block", m_news_block) + "," + TitanJsonStr("next", next) + "," +
             TitanJsonStr("next_utc", when > 0 ? TitanIsoUtc(when - m_offset_s) : "") + "}" +
             ",\"qualified_strategies\":" + IntegerToString(TITAN_QUALIFIED_STRATEGIES) +
             ",\"last_decision\":" + m_last_decision + ",\"alerts\":[" + al + "]}");
     }
  };

#endif
