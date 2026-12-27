//+------------------------------------------------------------------+
//| TITAN — emergency controls (Omar 2026-12-14, R9)                 |
//| ENTRY_BLOCK: no new entries. KILL: no new entries and, once      |
//| TITAN can trade, close its own positions. Sources: an EA input,  |
//| the terminal variables TITAN.KILL / TITAN.ENTRY_BLOCK, or a      |
//| request file from the dashboard. Requests can only stop TITAN:   |
//| no file or variable can clear a stop, only the EA's own reset    |
//| input can.                                                       |
//+------------------------------------------------------------------+
#ifndef TITAN_CONTROLS_MQH
#define TITAN_CONTROLS_MQH

#include "StateStore.mqh"

#define TITAN_GV_KILL        "TITAN.KILL"
#define TITAN_GV_ENTRY_BLOCK "TITAN.ENTRY_BLOCK"
#define TITAN_GV_RESET       "TITAN.reset"

// Request text: "TITAN1|KILL|<anything>". Anything that isn't a clean ENTRY_BLOCK or KILL still
// means somebody tried to stop TITAN: it counts as KILL, the default emergency mode.
string TitanParseRequest(const string text)
  {
   string f[];
   int n = StringSplit(text, '|', f);
   if(n >= 2 && f[0] == "TITAN1" && f[1] == "ENTRY_BLOCK")
      return("ENTRY_BLOCK");
   return("KILL");
  }

string TitanRequestPath(void)
  {
   return(TitanDir() + "\\requests\\stop.txt");
  }

// Applies every active stop to the state. Returns what changed ("" = nothing).
string TitanApplyControls(GState &s, const bool input_kill, const bool input_block)
  {
   string why = "";
   string req = "";
   bool have_file = FileIsExist(TitanRequestPath(), FILE_COMMON);
   if(have_file)
      req = TitanParseRequest(TitanReadTextCommon(TitanRequestPath()));
   bool gv_kill = GlobalVariableCheck(TITAN_GV_KILL) && GlobalVariableGet(TITAN_GV_KILL) != 0.0;
   bool gv_block = GlobalVariableCheck(TITAN_GV_ENTRY_BLOCK) && GlobalVariableGet(TITAN_GV_ENTRY_BLOCK) != 0.0;
   if((input_kill || gv_kill || req == "KILL") && !s.killed)
     {
      s.killed = true;
      s.kill_reason = input_kill ? "EA input" : gv_kill ? "terminal variable" : "dashboard request";
      why = "KILL by " + s.kill_reason;
     }
   if((input_block || gv_block || req == "ENTRY_BLOCK") && !s.manual_entry_block)
     {
      s.manual_entry_block = true;
      why += (why == "" ? "" : "; ") + "ENTRY_BLOCK";
     }
   return(why);
  }

// Called only after the state with the stop in it is safely on disk.
void TitanClearRequestFile(void)
  {
   if(FileIsExist(TitanRequestPath(), FILE_COMMON))
      FileDelete(TitanRequestPath(), FILE_COMMON);
  }

// A reset needs a written reason and works once per reason text, so a forgotten input can't clear
// the next stop after a restart. 48 bits of the hash fit exactly in a terminal variable.
double TitanResetToken(const string reason)
  {
   string h = GSha256(reason);
   double v = 0.0;
   for(int i = 0; i < 12; i++)
     {
      ushort c = StringGetCharacter(h, i);
      v = v * 16.0 + (c >= 'a' ? c - 'a' + 10 : c - '0');
     }
   return(v);
  }

bool TitanResetIsNew(const string reason)
  {
   return(StringLen(reason) >= 10 &&
          !(GlobalVariableCheck(TITAN_GV_RESET) && GlobalVariableGet(TITAN_GV_RESET) == TitanResetToken(reason)));
  }

// Clears kill, entry block and the total-loss halt. It never clears today's daily stop or the
// two-loss block: those end only at the next FTMO day.
void TitanManualReset(GState &s, const string reason)
  {
   s.killed = false;
   s.kill_reason = "";
   s.manual_entry_block = false;
   s.halted_total = false;
   GlobalVariableDel(TITAN_GV_KILL);
   GlobalVariableDel(TITAN_GV_ENTRY_BLOCK);
   TitanClearRequestFile();
   GlobalVariableSet(TITAN_GV_RESET, TitanResetToken(reason));
   GlobalVariablesFlush();
  }

#endif
