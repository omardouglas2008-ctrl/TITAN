//+------------------------------------------------------------------+
//|                                           TITAN_AccountAudit.mq5 |
//| PROJECT TITAN — read-only account exclusivity audit (Package 2). |
//| Lists every open chart with the EA attached to it, every open    |
//| position, every pending order and the trade deals since a given  |
//| time, prints a verdict and writes                                |
//|   Common\Files\TITAN\audit\account_audit.json                    |
//| for `python -m titan.audit`.                                     |
//| It contains no trading call: it never opens, modifies, closes or |
//| cancels anything, and never detaches or changes another EA.      |
//+------------------------------------------------------------------+
#property copyright "PROJECT TITAN"
#property version   "0.100"
#property description "TITAN read-only account audit (no trading)"
#property script_show_inputs

#include <TITAN/Core/Version.mqh>
#include <TITAN/Bridge/StatusWriter.mqh>

input datetime InpSinceServer = 0;   // NasdaqDay removal time, SERVER clock (0 = last 14 days)

#define TITAN_AUDIT_FILE "TITAN\\audit\\account_audit.json"
#define TITAN_EXPERT_NAME "TITAN"

string PeriodName(const ENUM_TIMEFRAMES tf)
  {
   string s = EnumToString(tf);
   StringReplace(s, "PERIOD_", "");
   return(s);
  }

// TITAN-owned needs the magic range AND TITAN's journal. TITAN has no order code yet, so its
// journal is empty: a TITAN magic alone is UNVERIFIED and blocks like a foreign record.
string OwnerOf(const long magic)
  {
   return(TitanIsOwnMagic(magic) ? "UNVERIFIED_TITAN_MAGIC" : "FOREIGN");
  }

void OnStart(void)
  {
   int blocks = 0;
   string charts = "";
   int chart_count = 0;
   long id = ChartFirst();
   while(id >= 0)
     {
      string expert = ChartGetString(id, CHART_EXPERT_NAME);
      string script = ChartGetString(id, CHART_SCRIPT_NAME);
      string sym = ChartSymbol(id);
      string per = PeriodName(ChartPeriod(id));
      if(chart_count > 0)
         charts += ",";
      charts += "{\"chart_id\":" + IntegerToString(id) + "," + TitanJsonStr("symbol", sym) + "," +
                TitanJsonStr("period", per) + "," + TitanJsonStr("expert", expert) + "," +
                TitanJsonStr("script", script) + "}";
      chart_count++;
      bool foreign = StringLen(expert) > 0 && expert != TITAN_EXPERT_NAME;
      if(foreign)
         blocks++;
      PrintFormat("%s chart %I64d %s %s EA='%s'", foreign ? "BLOCK" : "ok   ", id, sym, per, expert);
      id = ChartNext(id);
     }

   string positions = "";
   int npos = PositionsTotal();
   for(int i = 0; i < npos; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
        {
         blocks++;
         PrintFormat("BLOCK position #%d could not be read (error %d)", i, GetLastError());
         continue;
        }
      long magic = PositionGetInteger(POSITION_MAGIC);
      string sym = PositionGetString(POSITION_SYMBOL);
      double vol = PositionGetDouble(POSITION_VOLUME);
      if(StringLen(positions) > 0)
         positions += ",";
      positions += "{\"ticket\":" + IntegerToString((long)ticket) + ",\"magic\":" + IntegerToString(magic) +
                   "," + TitanJsonStr("symbol", sym) + ",\"volume\":" + DoubleToString(vol, 2) +
                   "," + TitanJsonStr("owner", OwnerOf(magic)) + "}";
      blocks++;
      PrintFormat("BLOCK position %I64u %s %.2f magic %I64d (%s)", ticket, sym, vol, magic, OwnerOf(magic));
     }

   string orders = "";
   int nord = OrdersTotal();
   for(int i = 0; i < nord; i++)
     {
      ulong ticket = OrderGetTicket(i);
      if(ticket == 0)
        {
         blocks++;
         PrintFormat("BLOCK order #%d could not be read (error %d)", i, GetLastError());
         continue;
        }
      long magic = OrderGetInteger(ORDER_MAGIC);
      string sym = OrderGetString(ORDER_SYMBOL);
      if(StringLen(orders) > 0)
         orders += ",";
      orders += "{\"ticket\":" + IntegerToString((long)ticket) + ",\"magic\":" + IntegerToString(magic) +
                "," + TitanJsonStr("symbol", sym) + "," + TitanJsonStr("owner", OwnerOf(magic)) + "}";
      blocks++;
      PrintFormat("BLOCK pending order %I64u %s magic %I64d (%s)", ticket, sym, magic, OwnerOf(magic));
     }

   datetime now_srv = TimeTradeServer();
   datetime since = InpSinceServer > 0 ? InpSinceServer : now_srv - 14 * 86400;
   int ntrade = 0;
   string deals = "";
   bool history_ok = HistorySelect(since, now_srv + 60);
   if(!history_ok)
     {
      blocks++;
      PrintFormat("BLOCK deal history unavailable (error %d)", GetLastError());
     }
   else
     {
      int nd = HistoryDealsTotal();
      for(int i = 0; i < nd; i++)
        {
         ulong t = HistoryDealGetTicket(i);
         if(t == 0)
            continue;
         long type = HistoryDealGetInteger(t, DEAL_TYPE);
         if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL)
            continue;                         // balance/credit operations: not trading
         long magic = HistoryDealGetInteger(t, DEAL_MAGIC);
         string sym = HistoryDealGetString(t, DEAL_SYMBOL);
         datetime when = (datetime)HistoryDealGetInteger(t, DEAL_TIME);
         if(StringLen(deals) > 0)
            deals += ",";
         deals += "{\"ticket\":" + IntegerToString((long)t) + ",\"magic\":" + IntegerToString(magic) +
                  "," + TitanJsonStr("symbol", sym) + "," +
                  TitanJsonStr("time_server", TimeToString(when, TIME_DATE | TIME_SECONDS)) + "," +
                  TitanJsonStr("owner", OwnerOf(magic)) + "}";
         ntrade++;
         if(InpSinceServer > 0)
           {
            blocks++;
            PrintFormat("BLOCK deal %I64u %s magic %I64d at %s (since removal)", t, sym, magic,
                        TimeToString(when, TIME_DATE | TIME_SECONDS));
           }
        }
     }

   string verdict = (InpSinceServer == 0 || !history_ok) ? (blocks > 0 ? "NOT_EXCLUSIVE" : "UNVERIFIED")
                    : (blocks > 0 ? "NOT_EXCLUSIVE" : "EXCLUSIVE");
   string json = "{" + TitanJsonStr("kind", "titan_account_audit") + ",\"schema\":1," +
                 TitanJsonStr("written_utc", TitanIsoUtc(TimeGMT())) + "," +
                 TitanJsonStr("server", AccountInfoString(ACCOUNT_SERVER)) + "," +
                 "\"login\":" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "," +
                 TitanJsonStr("terminal_path", TerminalInfoString(TERMINAL_PATH)) + "," +
                 TitanJsonStr("since_server", InpSinceServer > 0 ?
                              TimeToString(InpSinceServer, TIME_DATE | TIME_SECONDS) : "") + "," +
                 "\"chart_count\":" + IntegerToString(chart_count) + "," +
                 "\"charts\":[" + charts + "]," +
                 "\"positions\":[" + positions + "]," +
                 "\"orders\":[" + orders + "]," +
                 "\"trade_deals\":[" + deals + "]," +
                 TitanJsonStr("script_verdict", verdict) + "," +
                 "\"read_only\":true}";
   FolderCreate("TITAN\\audit", FILE_COMMON);     // no-op if it exists
   bool written = TitanAtomicWriteCommon(TITAN_AUDIT_FILE, json);
   PrintFormat("TITAN account audit: %s | charts %d, positions %d, pending orders %d, trade deals %d%s | file %s",
               verdict, chart_count, npos, nord, ntrade,
               InpSinceServer > 0 ? " since removal" : " (last 14 days, no removal time given)",
               written ? "written" : "NOT written");
  }
