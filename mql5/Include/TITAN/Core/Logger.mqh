//+------------------------------------------------------------------+
//| TITAN — logger: Experts journal + daily file in Common\Files     |
//+------------------------------------------------------------------+
#ifndef TITAN_LOGGER_MQH
#define TITAN_LOGGER_MQH

#include "Version.mqh"

enum ENUM_TITAN_LOG_LEVEL { TLOG_DEBUG = 0, TLOG_INFO = 1, TLOG_WARN = 2, TLOG_ERROR = 3 };

class CTitanLogger
  {
private:
   ENUM_TITAN_LOG_LEVEL m_min_level;
   bool                 m_file_ok;

   string            LevelName(const ENUM_TITAN_LOG_LEVEL lvl) const
     {
      switch(lvl)
        {
         case TLOG_DEBUG: return("DEBUG");
         case TLOG_INFO:  return("INFO");
         case TLOG_WARN:  return("WARN");
         default:         return("ERROR");
        }
     }

   string            FileName() const
     {
      MqlDateTime t;
      TimeToStruct(TimeGMT(), t);
      return(StringFormat("%s\\logs\\titan_%04d%02d%02d.log", TITAN_COMMON_DIR, t.year, t.mon, t.day));
     }

public:
                     CTitanLogger(void) : m_min_level(TLOG_INFO), m_file_ok(true) {}

   void              SetLevel(const ENUM_TITAN_LOG_LEVEL lvl) { m_min_level = lvl; }
   bool              FileOk(void) const { return(m_file_ok); }

   void              Log(const ENUM_TITAN_LOG_LEVEL lvl, const string kind, const string msg)
     {
      if(lvl < m_min_level)
         return;
      string line = StringFormat("%s|%s|%s|%s", TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS),
                                 LevelName(lvl), kind, msg);
      Print("TITAN ", line);
      int h = FileOpen(FileName(), FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON | FILE_SHARE_READ);
      if(h == INVALID_HANDLE)
        {
         if(m_file_ok)
            Print("TITAN WARN|logger|cannot open log file, error ", GetLastError());
         m_file_ok = false;
         return;
        }
      m_file_ok = true;
      FileSeek(h, 0, SEEK_END);
      FileWriteString(h, line + "\r\n");
      FileClose(h);
     }

   void              Info(const string kind, const string msg)  { Log(TLOG_INFO, kind, msg); }
   void              Warn(const string kind, const string msg)  { Log(TLOG_WARN, kind, msg); }
   void              Error(const string kind, const string msg) { Log(TLOG_ERROR, kind, msg); }
  };

#endif
