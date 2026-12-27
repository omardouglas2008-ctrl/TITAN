//+------------------------------------------------------------------+
//| TITAN — economic calendar gate (Omar 2026-12-14, R2)             |
//| No new entries 30 minutes either side of high-impact USD events, |
//| 60 minutes for FOMC / Fed rate decision, NFP and CPI. Anything   |
//| missing or unclear is not "no news": it blocks (fail closed).    |
//+------------------------------------------------------------------+
#ifndef TITAN_NEWS_CALENDAR_MQH
#define TITAN_NEWS_CALENDAR_MQH

#define TITAN_NEWS_MIN       30
#define TITAN_NEWS_TIER1_MIN 60
#define TITAN_NEWS_REFRESH_S 300

bool TitanIsTier1Event(const string name)
  {
   string n = name;
   StringToUpper(n);
   return(StringFind(n, "FOMC") >= 0 || StringFind(n, "FED INTEREST RATE DECISION") >= 0 ||
          StringFind(n, "NONFARM PAYROLLS") >= 0 || StringFind(n, "CPI") >= 0);
  }

// Both ends of the window are blocked. Same clock for both times.
bool TitanInNewsWindow(const datetime event_time, const datetime now, const bool tier1)
  {
   long w = (tier1 ? TITAN_NEWS_TIER1_MIN : TITAN_NEWS_MIN) * 60;
   long d = (long)now - (long)event_time;
   return(d >= -w && d <= w);
  }

class CTitanNewsCalendar
  {
private:
   datetime          m_loaded;              // server time of the last good read
   string            m_status;
   string            m_names[];
   datetime          m_times[];             // server clock, as the terminal reports them
   bool              m_tier1[];

   void              Load(const datetime now_srv)
     {
      m_loaded = now_srv;
      ArrayResize(m_names, 0);
      ArrayResize(m_times, 0);
      ArrayResize(m_tier1, 0);
      MqlCalendarValue v[];
      if(!CalendarValueHistory(v, now_srv - 7200, now_srv + 7 * 86400, NULL, "USD"))
        {
         m_status = "UNAVAILABLE";
         return;
        }
      int n = ArraySize(v);
      if(n == 0)                            // a week without a single USD event does not happen
        {
         m_status = "INCOMPLETE";
         return;
        }
      for(int i = 0; i < n; i++)
        {
         MqlCalendarEvent ev;
         if(!CalendarEventById(v[i].event_id, ev))
           {
            m_status = "INCOMPLETE";
            return;
           }
         if(ev.importance != CALENDAR_IMPORTANCE_HIGH && !TitanIsTier1Event(ev.name))
            continue;
         // A big event without a clock time can't be put in a window: block its whole day.
         bool no_time = (ev.time_mode != CALENDAR_TIMEMODE_DATETIME);
         if(no_time && (long)v[i].time / 86400 == (long)now_srv / 86400)
           {
            m_status = "INCOMPLETE";
            return;
           }
         if(no_time)
            continue;
         int k = ArraySize(m_names);
         ArrayResize(m_names, k + 1);
         ArrayResize(m_times, k + 1);
         ArrayResize(m_tier1, k + 1);
         m_names[k] = ev.name;
         m_times[k] = v[i].time;
         m_tier1[k] = TitanIsTier1Event(ev.name);
        }
      m_status = "OK";
     }

public:
                     CTitanNewsCalendar(void) : m_loaded(0), m_status("UNAVAILABLE") {}

   // status: OK, UNAVAILABLE or INCOMPLETE. block: name of the event whose window we are in.
   void              Check(const datetime now_srv, string &status, string &block)
     {
      if(m_loaded == 0 || now_srv - m_loaded >= TITAN_NEWS_REFRESH_S || now_srv < m_loaded)
         Load(now_srv);
      status = m_status;
      block = "";
      for(int i = 0; i < ArraySize(m_names) && status == "OK" && block == ""; i++)
         if(TitanInNewsWindow(m_times[i], now_srv, m_tier1[i]))
            block = m_names[i];
     }

   // Next listed event at or after now ("" when none).
   string            Next(const datetime now_srv, datetime &when) const
     {
      string name = "";
      when = 0;
      for(int i = 0; i < ArraySize(m_names); i++)
         if(m_times[i] >= now_srv && (when == 0 || m_times[i] < when))
           {
            when = m_times[i];
            name = m_names[i];
           }
      return(name);
     }
  };

#endif
