//+------------------------------------------------------------------+
//| TITAN — writes the EA status envelope for Python/dashboard       |
//| File: Common\Files\TITAN\state\ea_status.json (atomic replace).  |
//| Format matches python/titan/bridge/messages.py (schema v1).      |
//+------------------------------------------------------------------+
#ifndef TITAN_STATUS_WRITER_MQH
#define TITAN_STATUS_WRITER_MQH

#include "../Core/Version.mqh"

#define TITAN_SEQ_GV "TITAN.bridge.seq"

string TitanJsonEscape(const string s)
  {
   string r = s;
   StringReplace(r, "\\", "\\\\");
   StringReplace(r, "\"", "\\\"");
   StringReplace(r, "\r", "\\r");
   StringReplace(r, "\n", "\\n");
   StringReplace(r, "\t", "\\t");
   return(r);
  }

string TitanJsonStr(const string key, const string val)
  {
   return("\"" + key + "\":\"" + TitanJsonEscape(val) + "\"");
  }

string TitanIsoUtc(const datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t, d);
   return(StringFormat("%04d-%02d-%02dT%02d:%02d:%02dZ", d.year, d.mon, d.day, d.hour, d.min, d.sec));
  }

// Monotonic sequence number persisted in a terminal global variable.
long TitanNextSeq(void)
  {
   double v = GlobalVariableCheck(TITAN_SEQ_GV) ? GlobalVariableGet(TITAN_SEQ_GV) : 0.0;
   v += 1.0;
   GlobalVariableSet(TITAN_SEQ_GV, v);
   return((long)v);
  }

// Writes UTF-8 text to Common\Files\<path> via a temp file + FileMove.
bool TitanAtomicWriteCommon(const string path, const string text)
  {
   string tmp = path + ".tmp";
   int h = FileOpen(tmp, FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(h == INVALID_HANDLE)
      return(false);
   uchar bytes[];
   int n = StringToCharArray(text, bytes, 0, WHOLE_ARRAY, CP_UTF8);
   if(n > 0 && bytes[n - 1] == 0)
      n--;                                 // drop terminating NUL
   uint written = FileWriteArray(h, bytes, 0, n);
   FileClose(h);
   if((int)written != n)
      return(false);
   return(FileMove(tmp, FILE_COMMON, path, FILE_COMMON | FILE_REWRITE));
  }

bool TitanWriteStatus(const string payload_json, const int ttl_s)
  {
   string env = "{" +
                "\"schema_version\":" + IntegerToString(TITAN_BRIDGE_SCHEMA) + "," +
                TitanJsonStr("kind", "ea_status") + "," +
                TitanJsonStr("source", "ea") + "," +
                "\"seq\":" + IntegerToString(TitanNextSeq()) + "," +
                TitanJsonStr("created_utc", TitanIsoUtc(TimeGMT())) + "," +
                "\"ttl_s\":" + IntegerToString(ttl_s) + "," +
                "\"payload\":" + payload_json + "}";
   return(TitanAtomicWriteCommon(TITAN_COMMON_DIR + "\\state\\ea_status.json", env));
  }

#endif
