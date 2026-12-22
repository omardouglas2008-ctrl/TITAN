//+------------------------------------------------------------------+
//| TITAN research — time rules (twin of python/titan/engine/timeutil.py)
//| Prague: EU DST. New York: US DST. Weekly close: Friday 17:00 NY
//| (research assumption until the broker session table is verified).
//+------------------------------------------------------------------+
#ifndef TITAN_R_TIME_MQH
#define TITAN_R_TIME_MQH

#define TR_DAY 86400

int TrDow(const datetime t) { MqlDateTime s; TimeToStruct(t, s); return s.day_of_week; }
int TrYear(const datetime t) { MqlDateTime s; TimeToStruct(t, s); return s.year; }

datetime TrUtc(const int y, const int m, const int d, const int hh = 0, const int mm = 0, const int ss = 0)
  {
   MqlDateTime s; ZeroMemory(s);
   s.year = y; s.mon = m; s.day = d; s.hour = hh; s.min = mm; s.sec = ss;
   return StructToTime(s);
  }

datetime TrLastSunday(const int y, const int m)
  {
   datetime t = TrUtc(y, m, 31);
   return t - TrDow(t) * TR_DAY;
  }

datetime TrNthSunday(const int y, const int m, const int n)
  {
   datetime first = TrUtc(y, m, 1);
   int dow = TrDow(first);
   return first + ((7 - dow) % 7) * TR_DAY + (n - 1) * 7 * TR_DAY;
  }

int TrPragueOffset(const datetime t)
  {
   int y = TrYear(t);
   datetime st = TrLastSunday(y, 3) + 3600, en = TrLastSunday(y, 10) + 3600;
   return (t >= st && t < en) ? 7200 : 3600;
  }

int TrNewYorkOffset(const datetime t)
  {
   int y = TrYear(t);
   datetime st = TrNthSunday(y, 3, 2) + 7 * 3600, en = TrNthSunday(y, 11, 1) + 6 * 3600;
   return (t >= st && t < en) ? -4 * 3600 : -5 * 3600;
  }

// Broker server clock -> UTC. A rule must be verified per server before it is selected:
//   0 UNVERIFIED     -> -1: the EA makes no decisions and opens nothing (MISSING_FACT)
//   1 EET_EU_DST     server = UTC+2 winter / UTC+3 summer, EU switch dates (verified for the
//                    MetaQuotes-Demo proxy against 469 weekly closes)
//   2 NY_PLUS7       server = New York local + 7 h (UTC+2 / UTC+3 on US switch dates); the NY 17:00
//                    close is always server midnight
//   3 UTC            server = UTC
//   4 FIXED_PLUS2    server = UTC+2 all year
// Server times inside the repeated hour when clocks go back are ambiguous for rules 1 and 2
// (rule 1 reads the summer hour, rule 2 the standard hour). That hour always falls on a Sunday
// while XAUUSD is closed (tested every 15 minutes 2015-2030).
#define TR_SRV_UNVERIFIED 0
#define TR_SRV_EET_EU_DST 1
#define TR_SRV_NY_PLUS7   2
#define TR_SRV_UTC        3
#define TR_SRV_FIXED_PLUS2 4
datetime TrNyLocalToUtc(const long local);
datetime TrServerToUtc(const datetime s, const int rule)
  {
   if(rule == TR_SRV_EET_EU_DST) return s - (TrPragueOffset(s - 3 * 3600) + 3600);
   if(rule == TR_SRV_NY_PLUS7) return TrNyLocalToUtc((long)s - 7 * 3600);
   if(rule == TR_SRV_UTC) return s;
   if(rule == TR_SRV_FIXED_PLUS2) return s - 2 * 3600;
   return (datetime)-1;
  }datetime TrPragueDayStart(const datetime t)
  {
   long local = (long)t + TrPragueOffset(t);
   long mid = local - local % TR_DAY;
   for(int off = 3600; off <= 7200; off += 3600)
      if(TrPragueOffset((datetime)(mid - off)) == off) return (datetime)(mid - off);
   return (datetime)(mid - 3600);
  }

datetime TrPragueDayEnd(const datetime t) { return TrPragueDayStart(TrPragueDayStart(t) + 26 * 3600); }

datetime TrNyLocalToUtc(const long local)
  {
   datetime c = (datetime)(local + 5 * 3600);
   if(TrNewYorkOffset(c) == -4 * 3600) c = (datetime)(local + 4 * 3600);
   return c;
  }

datetime TrWeeklyCloseUtc(const datetime t)
  {
   long local = (long)t + TrNewYorkOffset(t);
   int dow = TrDow((datetime)local);
   return TrNyLocalToUtc(local - local % TR_DAY + (5 - dow) * TR_DAY + 17 * 3600);
  }

datetime TrWeeklyReopenUtc(const datetime t)
  {
   long local = (long)t + TrNewYorkOffset(t);
   int dow = TrDow((datetime)local);
   datetime c = TrNyLocalToUtc(local - local % TR_DAY - dow * TR_DAY + 18 * 3600);
   if(c > t) c = TrNyLocalToUtc(local - local % TR_DAY - (dow + 7) * TR_DAY + 18 * 3600);
   return c;
  }

// "" when not blocked
string TrWeekendBlock(const datetime t, const int before_close_min, const int after_open_min)
  {
   long local = (long)t + TrNewYorkOffset(t);
   if(TrDow((datetime)local) == 0 && (local % TR_DAY) < 18 * 3600) return "WEEKEND_CLOSED";
   datetime cl = TrWeeklyCloseUtc(t), ro = TrWeeklyReopenUtc(t);
   if(t >= cl) return "WEEKEND_CLOSED";
   if(t >= cl - before_close_min * 60) return "WEEKEND_PRE_CLOSE";
   if(t >= ro && t < ro + after_open_min * 60) return "WEEKEND_POST_REOPEN";
   return "";
  }

// 0 ASIA, 1 LONDON, 2 OVERLAP, 3 NEWYORK, 4 LATE
int TrSession(const datetime t)
  {
   int h = (int)(((long)t % TR_DAY) / 3600);
   if(h < 7) return 0;
   if(h < 12) return 1;
   if(h < 16) return 2;
   if(h < 21) return 3;
   return 4;
  }
string TrSessionName(const int s)
  {
   static const string n[5] = {"ASIA", "LONDON", "OVERLAP", "NEWYORK", "LATE"};
   return (s >= 0 && s < 5) ? n[s] : "?";
  }

string TrPragueDate(const datetime t) { return TimeToString(TrPragueDayStart(t) + 6 * 3600, TIME_DATE); }

#endif
