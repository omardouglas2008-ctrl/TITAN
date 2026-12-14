//+------------------------------------------------------------------+
//|                                           TITAN_DataCoverage.mq5 |
//| Audits how much XAUUSD history the connected (FTMO) server       |
//| actually provides, before any claim about a 10-year history.     |
//| Read-only. Run on an XAUUSD chart. Output: Experts tab + CSV in  |
//| Common\Files\TITAN\coverage\.                                    |
//| Tick data may need several runs while MT5 downloads history.     |
//+------------------------------------------------------------------+
#property script_show_inputs
#property version "0.10"

input int InpFirstYear = 2014;   // First year to check
input int InpTickRetries = 5;    // Retries per sample day while ticks download

string Iso(const datetime t) { return(TimeToString(t, TIME_DATE | TIME_MINUTES)); }

// Second Wednesday of March of `year` (a normal trading day, away from holidays).
datetime SampleDay(const int year)
  {
   MqlDateTime d;
   ZeroMemory(d);
   d.year = year; d.mon = 3; d.day = 1;
   datetime t = StructToTime(d);
   TimeToStruct(t, d);
   int first_wed = 1 + ((3 - d.day_of_week + 7) % 7);
   d.day = first_wed + 7;
   return(StructToTime(d));
  }

double Median(double &v[])
  {
   int n = ArraySize(v);
   if(n == 0) return(0.0);
   ArraySort(v);
   return((n % 2 == 1) ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]));
  }

void OnStart(void)
  {
   string sym = _Symbol;
   if(StringFind(sym, "XAUUSD") != 0)
     {
      Print("TITAN coverage: run this on an XAUUSD chart (current: ", sym, ")");
      return;
     }
   string server = AccountInfoString(ACCOUNT_SERVER);
   double point = SymbolInfoDouble(sym, SYMBOL_POINT);
   string fname = StringFormat("TITAN\\coverage\\coverage_%s.csv", TimeToString(TimeLocal(), TIME_DATE));
   StringReplace(fname, ".", "-");
   StringReplace(fname, "-csv", ".csv");
   int h = FileOpen(fname, FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_COMMON, ',');
   if(h == INVALID_HANDLE)
     {
      Print("TITAN coverage: cannot write file, error ", GetLastError());
      return;
     }
   FileWrite(h, "server", server, "symbol", sym, "run_local", Iso(TimeLocal()));

   ENUM_TIMEFRAMES tfs[] = {PERIOD_M1, PERIOD_H1, PERIOD_D1};
   FileWrite(h, "timeframe", "server_first_date", "terminal_first_date", "series_first_date", "bars_in_terminal");
   for(int i = 0; i < ArraySize(tfs); i++)
     {
      datetime srv  = (datetime)SeriesInfoInteger(sym, tfs[i], SERIES_SERVER_FIRSTDATE);
      datetime term = (datetime)SeriesInfoInteger(sym, tfs[i], SERIES_TERMINAL_FIRSTDATE);
      datetime ser  = (datetime)SeriesInfoInteger(sym, tfs[i], SERIES_FIRSTDATE);
      long bars     = SeriesInfoInteger(sym, tfs[i], SERIES_BARS_COUNT);
      FileWrite(h, EnumToString(tfs[i]), Iso(srv), Iso(term), Iso(ser), bars);
      PrintFormat("TITAN coverage %s: server first %s, terminal first %s, bars %I64d",
                  EnumToString(tfs[i]), Iso(srv), Iso(term), bars);
     }

   MqlDateTime now;
   TimeToStruct(TimeTradeServer(), now);
   FileWrite(h, "year", "m1_bars_in_year", "sample_day", "ticks_on_sample_day",
             "ticks_with_bid_ask", "median_spread_points", "status");
   for(int y = InpFirstYear; y <= now.year; y++)
     {
      MqlDateTime a; ZeroMemory(a); a.year = y; a.mon = 1; a.day = 1;
      MqlDateTime b; ZeroMemory(b); b.year = y + 1; b.mon = 1; b.day = 1;
      int m1 = Bars(sym, PERIOD_M1, StructToTime(a), StructToTime(b) - 60);

      datetime day = SampleDay(y);
      MqlTick ticks[];
      int n = -1;
      if(day < TimeTradeServer())
        {
         for(int k = 0; k < InpTickRetries && n <= 0; k++)
           {
            ResetLastError();
            n = CopyTicksRange(sym, ticks, COPY_TICKS_ALL, (ulong)day * 1000, (ulong)(day + 86400) * 1000 - 1);
            if(n <= 0) Sleep(2000);
           }
        }
      int with_quotes = 0;
      double spreads[];
      ArrayResize(spreads, MathMax(n, 0));
      for(int j = 0; j < n; j++)
        if(ticks[j].bid > 0 && ticks[j].ask >= ticks[j].bid)
          {
           spreads[with_quotes] = (ticks[j].ask - ticks[j].bid) / point;
           with_quotes++;
          }
      ArrayResize(spreads, with_quotes);
      string status = (n > 0 && with_quotes > 0) ? "REAL_TICKS" : (m1 > 0 ? "M1_ONLY" : "UNAVAILABLE");
      FileWrite(h, y, m1, Iso(day), n, with_quotes, DoubleToString(Median(spreads), 1), status);
      PrintFormat("TITAN coverage %d: M1 bars %d, sample %s ticks %d (with bid/ask %d), median spread %.1f pts -> %s",
                  y, m1, Iso(day), n, with_quotes, Median(spreads), status);
     }
   FileClose(h);
   Print("TITAN coverage written to Common\\Files\\", fname,
         ". If ticks show 0 for years that should exist, run again: MT5 may still be downloading.");
  }
