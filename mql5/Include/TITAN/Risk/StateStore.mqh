//+------------------------------------------------------------------+
//| TITAN — guardian state on disk, with proof that it is the newest |
//| Each save writes revision N to the file and then N to a terminal |
//| global variable. On start the two must agree:                    |
//|   file N, variable N     -> newest                               |
//|   file N, variable N - 1 -> newest (stopped between the writes)  |
//|   anything else          -> outdated, missing or unprovable      |
//| Everything but a clean load blocks entries until Omar resets it. |
//+------------------------------------------------------------------+
#ifndef TITAN_STATE_STORE_MQH
#define TITAN_STATE_STORE_MQH

#include <TITAN_Research/Guardian.mqh>
#include "../Core/Version.mqh"
#include "../Bridge/StatusWriter.mqh"

string TitanStateWrap(const string dumps, const long rev)
  {
   string body = IntegerToString(rev) + "@" + dumps;
   return(GSha256(body) + "@" + body);
  }

bool TitanStateUnwrap(const string text, string &dumps, long &rev)
  {
   int a = StringFind(text, "@");
   if(a != 64)
      return(false);
   string body = StringSubstr(text, 65);
   if(GSha256(body) != StringSubstr(text, 0, 64))
      return(false);
   int b = StringFind(body, "@");
   if(b <= 0)
      return(false);
   rev = StringToInteger(StringSubstr(body, 0, b));
   dumps = StringSubstr(body, b + 1);
   return(rev > 0);
  }

string TitanReadTextCommon(const string path)
  {
   int h = FileOpen(path, FILE_READ | FILE_BIN | FILE_COMMON | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(h == INVALID_HANDLE)
      return("");
   uchar bytes[];
   int n = (int)FileReadArray(h, bytes);
   FileClose(h);
   return(n > 0 ? CharArrayToString(bytes, 0, n, CP_UTF8) : "");
  }

class CTitanStateStore
  {
private:
   string            m_file;
   string            m_gv;
   long              m_rev;

public:
                     CTitanStateStore(void) : m_file(""), m_gv(""), m_rev(0) {}

   // One state per account: another login never inherits this one's lockouts or clears them.
   void              Open(const string server, const long login)
     {
      string id = StringSubstr(GSha256(server + "|" + IntegerToString(login)), 0, 12);
      m_file = TitanDir() + "\\state\\guardian_" + id + ".state";
      m_gv = "TITAN.state." + id;
      m_rev = 0;
     }

   // Strategy Tester runs start clean: the file of an earlier run stays on disk, but the terminal
   // variable that proves it doesn't, so it would block. Refuses to do anything outside the tester.
   void              ForgetTesterRun(void)
     {
      if(MQLInfoInteger(MQL_TESTER) == 0)
         return;
      if(FileIsExist(m_file, FILE_COMMON))
         FileDelete(m_file, FILE_COMMON);
      GlobalVariableDel(m_gv);
     }

   // Returns "" (loaded), "NEW" (this account was never seen) or a STATE_* problem.
   string            Load(GState &s)
     {
      GStateInit(s);
      bool have_gv = GlobalVariableCheck(m_gv);
      long gv = have_gv ? (long)GlobalVariableGet(m_gv) : 0;
      m_rev = gv;
      if(!FileIsExist(m_file, FILE_COMMON))
         return(have_gv ? "STATE_MISSING" : "NEW");
      string dumps;
      long rev = 0;
      GState loaded;
      if(!TitanStateUnwrap(TitanReadTextCommon(m_file), dumps, rev) || !GStateLoads(dumps, loaded))
         return("STATE_CORRUPT");
      m_rev = MathMax(gv, rev);
      s = loaded;                            // keep its lockouts even when it is outdated
      if(!have_gv)
         return("STATE_UNPROVEN");
      if(rev != gv && rev != gv + 1)
         return("STATE_OUTDATED");
      if(rev == gv + 1)
         GlobalVariableSet(m_gv, (double)rev);
      return("");
     }

   bool              Save(const GState &s)
     {
      if(!TitanAtomicWriteCommon(m_file, TitanStateWrap(GStateDumps(s), m_rev + 1)))
         return(false);
      m_rev++;
      if(GlobalVariableSet(m_gv, (double)m_rev) == 0)
         return(false);
      GlobalVariablesFlush();
      return(true);
     }
  };

#endif
