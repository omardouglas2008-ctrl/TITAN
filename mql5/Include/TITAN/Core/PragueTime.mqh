//+------------------------------------------------------------------+
//| TITAN — FTMO trading day (00:00 Europe/Prague, EU DST rules)     |
//| EU summer time: last Sunday of March 01:00 UTC to last Sunday of |
//| October 01:00 UTC. CET = UTC+1, CEST = UTC+2.                    |
//| Mirrors python/titan/common/ftmo_time.py; same test vectors.     |
//+------------------------------------------------------------------+
#ifndef TITAN_PRAGUE_TIME_MQH
#define TITAN_PRAGUE_TIME_MQH

// 01:00 UTC on the last Sunday of the given month (March or October, both 31 days).
datetime TitanLastSunday0100Utc(const int year, const int month)
  {
   MqlDateTime t;
   ZeroMemory(t);
   t.year = year;
   t.mon  = month;
   t.day  = 31;
   datetime d31 = StructToTime(t);
   MqlDateTime chk;
   TimeToStruct(d31, chk);              // fills day_of_week (0 = Sunday)
   return(d31 - chk.day_of_week * 86400 + 3600);
  }

int TitanPragueOffsetSeconds(const datetime utc)
  {
   MqlDateTime t;
   TimeToStruct(utc, t);
   datetime dst_start = TitanLastSunday0100Utc(t.year, 3);
   datetime dst_end   = TitanLastSunday0100Utc(t.year, 10);
   return((utc >= dst_start && utc < dst_end) ? 7200 : 3600);
  }

// UTC instant at which the FTMO day containing `utc` started.
datetime TitanFtmoDayStartUtc(const datetime utc)
  {
   datetime local = utc + TitanPragueOffsetSeconds(utc);
   datetime local_midnight = local - (local % 86400);
   // DST changes happen at 02:00/03:00 local, never at midnight, so exactly one
   // of the two offsets is consistent with the midnight instant.
   for(int off = 3600; off <= 7200; off += 3600)
     {
      datetime cand = local_midnight - off;
      if(TitanPragueOffsetSeconds(cand) == off)
         return(cand);
     }
   return(local_midnight - 3600);       // unreachable for valid input
  }

datetime TitanFtmoDayEndUtc(const datetime utc)
  {
   datetime start = TitanFtmoDayStartUtc(utc);
   // the next midnight is 23, 24 or 25 hours later
   return(TitanFtmoDayStartUtc(start + 26 * 3600));
  }

// Broker server time minus UTC, rounded to 15 minutes. Live only: in the
// Strategy Tester TimeGMT() follows simulated server time, so the offset must
// come from an input there (see TITAN.mq5).
int TitanServerUtcOffsetLive(void)
  {
   long diff = (long)(TimeTradeServer() - TimeGMT());
   return((int)(MathRound(diff / 900.0) * 900));
  }

#endif
