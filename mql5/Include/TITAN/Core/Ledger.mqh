//+------------------------------------------------------------------+
//| TITAN — the account ledger, rebuilt from broker deal history     |
//| Everything the risk code needs from the past (day-start balance, |
//| losing streak, today's entries) is derived from the broker's own |
//| records on every cycle, so a lost or old state file can't hide   |
//| it. Read-only.                                                   |
//+------------------------------------------------------------------+
#ifndef TITAN_LEDGER_MQH
#define TITAN_LEDGER_MQH

#include "Version.mqh"
#include "PragueTime.mqh"

struct TitanLedger
  {
   bool              ok;                 // false: history could not be read
   int               n;                  // balance-changing deals, oldest first
   string            kinds[];
   double            amounts[];
   datetime          times[];            // UTC
   int               n_closed;           // completed positions carrying a TITAN magic
   datetime          closed_utc[];
   double            closed_net[];
   int               entries_today;      // positions with a TITAN magic opened this FTMO day
   datetime          last_entry_utc;
  };

string TitanDealKind(const long type)
  {
   if(type == DEAL_TYPE_BUY || type == DEAL_TYPE_SELL)
      return("TRADE");
   if(type == DEAL_TYPE_BALANCE)
      return("BALANCE");
   if(type == DEAL_TYPE_CREDIT)
      return("CREDIT");
   return("OTHER");
  }

// Balance at the 00:00 Prague that starts now's FTMO day. First day: the initial capital (FTMO).
double TitanDayStartBalance(const datetime &times[], const double &amounts[], const string &kinds[],
                            const int n, const datetime now_utc, const double initial)
  {
   if(n <= 0 || initial <= 0.0)
      return(0.0);
   datetime start = TitanFtmoDayStartUtc(now_utc);
   if(times[0] >= start)
      return(initial);
   double b = 0.0;
   for(int i = 0; i < n; i++)
      if(times[i] < start && kinds[i] != "CREDIT")
         b += amounts[i];
   return(NormalizeDouble(b, 2));
  }

bool TitanReadLedger(const int server_utc_offset_s, const datetime now_utc, TitanLedger &l)
  {
   l.ok = false;
   l.n = 0;
   l.n_closed = 0;
   l.entries_today = 0;
   l.last_entry_utc = 0;
   ArrayResize(l.kinds, 0);
   ArrayResize(l.amounts, 0);
   ArrayResize(l.times, 0);
   ArrayResize(l.closed_utc, 0);
   ArrayResize(l.closed_net, 0);
   if(!HistorySelect(0, TimeTradeServer() + 86400))
      return(false);
   int total = HistoryDealsTotal();
   datetime day_start = TitanFtmoDayStartUtc(now_utc);
   long pos_id[];
   double pos_vol[], pos_net[];
   ArrayResize(l.kinds, total);
   ArrayResize(l.amounts, total);
   ArrayResize(l.times, total);
   for(int i = 0; i < total; i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0)
         return(false);
      long type = HistoryDealGetInteger(tk, DEAL_TYPE);
      double cash = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_COMMISSION) +
                    HistoryDealGetDouble(tk, DEAL_SWAP) + HistoryDealGetDouble(tk, DEAL_FEE);
      datetime t = (datetime)(HistoryDealGetInteger(tk, DEAL_TIME) - server_utc_offset_s);
      string kind = TitanDealKind(type);
      l.kinds[l.n] = kind;
      l.amounts[l.n] = cash;
      l.times[l.n] = t;
      l.n++;
      if(kind != "TRADE")
         continue;
      long id = HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      long entry = HistoryDealGetInteger(tk, DEAL_ENTRY);
      double vol = HistoryDealGetDouble(tk, DEAL_VOLUME);
      int k = -1;
      for(int j = ArraySize(pos_id) - 1; j >= 0 && k < 0; j--)
         if(pos_id[j] == id)
            k = j;
      if(k < 0)
        {
         // A closing deal carries the magic of whoever closed it, so ownership is decided by the
         // opening deal only.
         if(entry != DEAL_ENTRY_IN || !TitanIsOwnMagic(HistoryDealGetInteger(tk, DEAL_MAGIC)))
            continue;
         k = ArraySize(pos_id);
         ArrayResize(pos_id, k + 1);
         ArrayResize(pos_vol, k + 1);
         ArrayResize(pos_net, k + 1);
         pos_id[k] = id;
         pos_vol[k] = 0.0;
         pos_net[k] = 0.0;
         if(t >= day_start)
            l.entries_today++;
         if(t > l.last_entry_utc)
            l.last_entry_utc = t;
        }
      pos_net[k] += cash;
      pos_vol[k] += (entry == DEAL_ENTRY_IN) ? vol : -vol;
      if(entry != DEAL_ENTRY_IN && pos_vol[k] <= 1e-9)
        {
         ArrayResize(l.closed_utc, l.n_closed + 1);
         ArrayResize(l.closed_net, l.n_closed + 1);
         l.closed_utc[l.n_closed] = t;
         l.closed_net[l.n_closed] = NormalizeDouble(pos_net[k], 2);
         l.n_closed++;
        }
     }
   l.ok = true;
   return(true);
  }

#endif
