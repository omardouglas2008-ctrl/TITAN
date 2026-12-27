//+------------------------------------------------------------------+
//| TITAN research — Risk Guardian (twin of python/titan/engine/guardian.py)
//| Deterministic; no AI, calendar or bridge needed to manage existing
//| risk. Approved limits are compile-time constants (cannot be loosened
//| by inputs). THIS BUILD: Strategy Tester only (see Execution.mqh).
//+------------------------------------------------------------------+
#ifndef TITAN_R_GUARDIAN_MQH
#define TITAN_R_GUARDIAN_MQH
#include "TimeRules.mqh"

#define G_DAILY_RESTRICT_PCT 2.0
#define G_DAILY_STOP_PCT     3.0
#define G_TOTAL_RESTRICT_PCT 5.0
#define G_TOTAL_STOP_PCT     7.0
#define G_FIRM_DAILY_PCT     5.0
#define G_FIRM_TOTAL_PCT     10.0
#define G_RISK_MIN_PCT       0.10
#define G_RISK_MAX_INIT_PCT  0.25
#define G_RISK_VALIDATED_PCT 0.50
#define G_MAX_OPEN_RISK_PCT  0.50
// US dollars per ounce (the unit XAUUSD is quoted in), never broker points: a point is 0.01 on
// 2-digit gold and 0.001 on 3-digit gold
#define G_MAX_SPREAD_USD     0.50
#define G_SLIPPAGE_USD       0.30
#define G_MAX_ENTRIES_DAY    3
#define G_MIN_MINUTES_BETWEEN 30
#define G_MAX_POSITIONS      1        // approved maximum is 2; this build starts with one
#define G_LOSS_STREAK_LIMIT  2
#define G_WEEKEND_BEFORE_MIN 120
#define G_WEEKEND_AFTER_MIN  60
#define G_MAX_QUOTE_AGE_S    30
#define G_HALF_CENT          0.005
#define G_MAGIC_BASE         7700000
#define G_MAGIC_MAX          7700099

// The account's daily levels. They start at the approved values and can only be tightened, for
// accounts where FTMO's own daily limit is 3% instead of 5% (Swing, bought from 2026-12-17).
double g_daily_restrict_pct = G_DAILY_RESTRICT_PCT;
double g_daily_stop_pct     = G_DAILY_STOP_PCT;
double g_firm_daily_pct     = G_FIRM_DAILY_PCT;

bool GTightenDaily(const double restrict_pct, const double stop_pct, const double firm_pct)
  {
   if(!(restrict_pct > 0 && restrict_pct < stop_pct && stop_pct < firm_pct)) return false;
   if(restrict_pct > g_daily_restrict_pct || stop_pct > g_daily_stop_pct || firm_pct > g_firm_daily_pct) return false;
   g_daily_restrict_pct = restrict_pct; g_daily_stop_pct = stop_pct; g_firm_daily_pct = firm_pct;
   return true;
  }

struct Floors { double daily_restrict, daily_stop, firm_daily, total_restrict, total_stop, firm_total; };

void GFloors(const double initial, const double day_start_bal, Floors &f)
  {
   f.daily_restrict = day_start_bal - g_daily_restrict_pct / 100 * initial;
   f.daily_stop     = day_start_bal - g_daily_stop_pct / 100 * initial;
   f.firm_daily     = day_start_bal - g_firm_daily_pct / 100 * initial;
   f.total_restrict = initial * (1 - G_TOTAL_RESTRICT_PCT / 100);
   f.total_stop     = initial * (1 - G_TOTAL_STOP_PCT / 100);
   f.firm_total     = initial * (1 - G_FIRM_TOTAL_PCT / 100);
  }
double GInternalStop(const Floors &f) { return MathMax(f.daily_stop, f.total_stop); }
double GInternalRestrict(const Floors &f) { return MathMax(f.daily_restrict, f.total_restrict); }

// a price distance as whole broker points, for the MT5 fields that only take points
int GPriceToPoints(const double price, const double point)
  {
   return point > 0 ? (int)MathRound(price / point) : 0;
  }

bool GIsLoss(const double net) { return net < -G_HALF_CENT; }

struct SymbolFacts
  {
   double point, tick_size, tick_value_loss, volume_min, volume_step, volume_max;
   int    stops_level_points, freeze_level_points;
   double commission_per_lot_side, swap_per_lot_night_worst, margin_per_lot;
  };

string GFactsProblems(const SymbolFacts &s)
  {
   double v[9] = {s.point, s.tick_size, s.tick_value_loss, s.volume_min, s.volume_step, s.volume_max,
                  s.commission_per_lot_side, s.swap_per_lot_night_worst, s.margin_per_lot};
   for(int i = 0; i < 9; i++) if(!MathIsValidNumber(v[i])) return "nonfinite";
   if(s.point <= 0 || s.tick_size <= 0 || s.tick_value_loss <= 0) return "tick:nonpositive";
   if(s.volume_min <= 0 || s.volume_step <= 0 || s.volume_max < s.volume_min) return "volume:invalid";
   if(s.commission_per_lot_side < 0 || s.swap_per_lot_night_worst < 0 || s.margin_per_lot <= 0) return "cost:invalid";
   return "";
  }

// gap_points < 0 means unknown
double GWorstCase(const double volume, const double entry, const double stop, const double spread, const SymbolFacts &s,
                  const double gap_points, const int nights)
  {
   double gap = (nights > 0 && gap_points > 0) ? gap_points * s.point : 0.0;
   double dist = MathAbs(entry - stop) + spread + G_SLIPPAGE_USD + gap;
   double ticks = dist / s.tick_size;
   return volume * (ticks * s.tick_value_loss + 2 * s.commission_per_lot_side + nights * s.swap_per_lot_night_worst);
  }

struct SizeResult { bool ok; string reason; double volume, worst_case, risk_money; };

void GSize(const double equity, const double risk_pct, const double entry, const double stop, const double spread,
           const SymbolFacts &s, const double gap_points, const int nights, const bool validated, SizeResult &r)
  {
   r.ok = false; r.volume = 0; r.worst_case = 0; r.risk_money = 0;
   if(!MathIsValidNumber(equity) || !MathIsValidNumber(risk_pct) || !MathIsValidNumber(entry) || !MathIsValidNumber(stop) || !MathIsValidNumber(spread))
     { r.reason = "NONFINITE_INPUT"; return; }
   string p = GFactsProblems(s);
   if(p != "") { r.reason = "MISSING_FACT:" + p; return; }
   double cap = validated ? G_RISK_VALIDATED_PCT : G_RISK_MAX_INIT_PCT;
   if(!(G_RISK_MIN_PCT - 1e-12 <= risk_pct && risk_pct <= cap + 1e-12)) { r.reason = "RISK_PCT_INVALID"; return; }
   if(stop <= 0 || entry <= 0) { r.reason = "NO_STOP"; return; }
   if(nights > 0 && gap_points < 0) { r.reason = "WEEKEND_HOLD_GAP_UNKNOWN"; return; }
   r.risk_money = equity * risk_pct / 100.0;
   double per_lot = GWorstCase(1.0, entry, stop, spread, s, gap_points, nights);
   if(per_lot <= 0) { r.reason = "NO_STOP"; return; }
   double raw = MathMin(r.risk_money / per_lot, s.volume_max);
   double steps = MathFloor(raw / s.volume_step + 1e-9);
   double vol = NormalizeDouble(steps * s.volume_step, 8);
   while(vol > 0 && GWorstCase(vol, entry, stop, spread, s, gap_points, nights) > r.risk_money + 1e-9)
      vol = NormalizeDouble(vol - s.volume_step, 8);
   if(vol < s.volume_min - 1e-12) { r.reason = "VOLUME_BELOW_MIN"; return; }
   r.ok = true; r.reason = "OK"; r.volume = vol;
   r.worst_case = GWorstCase(vol, entry, stop, spread, s, gap_points, nights);
  }

// ---- persistent state ----
struct GState
  {
   bool     killed;
   bool     manual_entry_block;
   bool     halted_total;
   datetime halted_day_until;
   int      streak;
   datetime streak_latch_until;
   datetime entries[64];
   int      n_entries;
   long     last_proposal_hash;
   datetime last_equity_day;
   double   equity_min_today;
   string   kill_reason;
  };

void GStateInit(GState &s)
  {
   s.killed = false; s.manual_entry_block = false; s.halted_total = false; s.halted_day_until = 0;
   s.streak = 0; s.streak_latch_until = 0; s.n_entries = 0; s.last_proposal_hash = 0;
   s.last_equity_day = 0; s.equity_min_today = DBL_MAX; s.kill_reason = "";
   ArrayInitialize(s.entries, 0);
  }

string GStateBody(const GState &s)
  {
   string b = StringFormat("v1|%d|%d|%d|%I64d|%d|%I64d|%I64d|%I64d|%.2f|%s|%d", s.killed, s.manual_entry_block, s.halted_total,
                           (long)s.halted_day_until, s.streak, (long)s.streak_latch_until, s.last_proposal_hash,
                           (long)s.last_equity_day, s.equity_min_today == DBL_MAX ? -1.0 : s.equity_min_today, s.kill_reason, s.n_entries);
   for(int i = 0; i < s.n_entries; i++) b += "|" + IntegerToString((long)s.entries[i]);
   return b;
  }

string GSha256(const string text)
  {
   uchar src[], key[], dst[];
   StringToCharArray(text, src, 0, StringLen(text), CP_UTF8);
   if(CryptEncode(CRYPT_HASH_SHA256, src, key, dst) <= 0) return "";
   string h = "";
   for(int i = 0; i < ArraySize(dst); i++) h += StringFormat("%02x", dst[i]);
   return h;
  }

string GStateDumps(const GState &s) { string b = GStateBody(s); return GSha256(b) + "#" + b; }

// false on corruption (caller latches ENTRY_BLOCK; never a silent reset)
bool GStateLoads(const string text, GState &s)
  {
   int p = StringFind(text, "#");
   if(p != 64) return false;
   string h = StringSubstr(text, 0, 64), b = StringSubstr(text, 65);
   if(GSha256(b) != h) return false;
   string f[];
   int n = StringSplit(b, '|', f);
   if(n < 12 || f[0] != "v1") return false;
   GStateInit(s);
   s.killed = (bool)StringToInteger(f[1]); s.manual_entry_block = (bool)StringToInteger(f[2]); s.halted_total = (bool)StringToInteger(f[3]);
   s.halted_day_until = (datetime)StringToInteger(f[4]); s.streak = (int)StringToInteger(f[5]);
   s.streak_latch_until = (datetime)StringToInteger(f[6]); s.last_proposal_hash = StringToInteger(f[7]);
   s.last_equity_day = (datetime)StringToInteger(f[8]);
   double em = StringToDouble(f[9]); s.equity_min_today = em < 0 ? DBL_MAX : em;
   s.kill_reason = f[10]; s.n_entries = (int)StringToInteger(f[11]);
   if(s.n_entries < 0 || s.n_entries > 64 || n != 12 + s.n_entries) return false;
   for(int i = 0; i < s.n_entries; i++) s.entries[i] = (datetime)StringToInteger(f[12 + i]);
   return true;
  }

bool GStateSave(const GState &s, const string file)
  {
   int h = FileOpen(file + ".tmp", FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(h == INVALID_HANDLE) return false;
   FileWriteString(h, GStateDumps(s));
   FileClose(h);
   FileDelete(file, FILE_COMMON);
   return FileMove(file + ".tmp", FILE_COMMON, file, FILE_COMMON | FILE_REWRITE);
  }

// returns 1 loaded, 0 absent, -1 corrupt
int GStateLoad(GState &s, const string file)
  {
   if(!FileIsExist(file, FILE_COMMON)) return 0;
   int h = FileOpen(file, FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(h == INVALID_HANDLE) return -1;
   string t = FileReadString(h);
   FileClose(h);
   return GStateLoads(t, s) ? 1 : -1;
  }

// ---- states ----
string GStateName(const GState &s, const datetime now, const double equity, const double initial, const double day_start_bal)
  {
   if(s.killed) return "KILLED";
   if(s.halted_total) return "HALTED_TOTAL";
   if(s.halted_day_until > now) return "HALTED_DAY";
   if(day_start_bal > 0)
     {
      Floors f; GFloors(initial, day_start_bal, f);
      if(equity <= GInternalRestrict(f) + G_HALF_CENT) return "RESTRICTED";
     }
   return "NORMAL";
  }

// every tick: equity minimum per Prague day and latches; returns true if a latch changed
bool GOnEquity(GState &s, const datetime now, const double equity, const double initial, const double day_start_bal)
  {
   bool changed = false;
   datetime d = TrPragueDayStart(now);
   if(d != s.last_equity_day) { s.last_equity_day = d; s.equity_min_today = equity; changed = true; }
   else if(equity < s.equity_min_today) s.equity_min_today = equity;
   if(day_start_bal <= 0 || !MathIsValidNumber(equity)) return changed;
   Floors f; GFloors(initial, day_start_bal, f);
   if(equity <= f.total_stop + G_HALF_CENT && !s.halted_total) { s.halted_total = true; changed = true; }
   if(equity <= f.daily_stop + G_HALF_CENT && s.halted_day_until <= now) { s.halted_day_until = TrPragueDayEnd(now); changed = true; }
   return changed;
  }

// clock unknown: the daily floor cannot be placed, the total floor can (it needs only the initial balance)
bool GOnEquityTotalOnly(GState &s, const double equity, const double initial)
  {
   if(!MathIsValidNumber(equity) || initial <= 0) return false;
   Floors f; GFloors(initial, initial, f);
   if(equity <= f.total_stop + G_HALF_CENT && !s.halted_total) { s.halted_total = true; return true; }
   return false;
  }

void GOnPositionCompleted(GState &s, const datetime now, const double net)
  {
   if(GIsLoss(net)) s.streak++; else s.streak = 0;
   if(s.streak >= G_LOSS_STREAK_LIMIT) s.streak_latch_until = (datetime)MathMax((long)s.streak_latch_until, (long)TrPragueDayEnd(now));
  }

void GRecordEntry(GState &s, const datetime now, const long proposal_hash)
  {
   if(s.n_entries >= 64) { for(int i = 0; i < 63; i++) s.entries[i] = s.entries[i + 1]; s.n_entries = 63; }
   s.entries[s.n_entries++] = now;
   s.last_proposal_hash = proposal_hash;
  }

// ---- open positions as the guardian needs them ----
struct GOpenPos { int sid; int side; double entry, price_now, floating, worst_case_remaining; bool owned; };

struct GProposal { long hash; datetime time; int sid; int side; double entry, stop, target, risk_pct; datetime expires, planned_exit_by; };

struct GMarket { double bid, ask; datetime quote_time; double equity, balance, free_margin; string calendar_status, calendar_block; };

void GAdd(string &r, const string code) { if(StringFind("," + r + ",", "," + code + ",") < 0) r += (r == "" ? "" : ",") + code; }

// returns "" when allowed; otherwise comma-separated reason codes. vol/wc filled when sizing succeeded.
string GPreTrade(const GState &s, const GProposal &p, const GMarket &m, const SymbolFacts &sf, const GOpenPos &op[], const int nop,
                 const double initial, const double day_start_bal, const bool is_tester, const double gap_points, const bool validated,
                 double &vol, double &wc)
  {
   string r = "";
   vol = 0; wc = 0;
   datetime now = p.time;
   if(!is_tester) GAdd(r, "CONTEXT_NOT_TESTER");
   double nums[9] = {p.entry, p.stop, p.target, p.risk_pct, m.bid, m.ask, m.equity, m.balance, m.free_margin};
   for(int i = 0; i < 9; i++) if(!MathIsValidNumber(nums[i])) return "NONFINITE_INPUT";
   string st = GStateName(s, now, m.equity, initial, day_start_bal);
   if(st == "KILLED" || st == "HALTED_TOTAL" || st == "HALTED_DAY") GAdd(r, st);
   if(s.manual_entry_block) GAdd(r, "ENTRY_BLOCK_MANUAL");
   if(day_start_bal <= 0) GAdd(r, "MISSING_FACT");
   if(now > p.expires) GAdd(r, "PROPOSAL_EXPIRED");
   if(p.hash != 0 && p.hash == s.last_proposal_hash) GAdd(r, "DUPLICATE_PROPOSAL");
   if(now - m.quote_time > G_MAX_QUOTE_AGE_S || m.quote_time > now) GAdd(r, "STALE_QUOTE");
   if(m.ask < m.bid || m.bid <= 0) GAdd(r, "STALE_QUOTE");
   if(!(sf.point > 0) || m.ask - m.bid > G_MAX_SPREAD_USD + 1e-9) GAdd(r, "SPREAD_TOO_WIDE");
   if(m.calendar_status != "OK") GAdd(r, "CALENDAR_UNAVAILABLE");
   else if(m.calendar_block != "") GAdd(r, "CALENDAR_BLOCK");
   string wk = TrWeekendBlock(now, G_WEEKEND_BEFORE_MIN, G_WEEKEND_AFTER_MIN);
   if(wk != "") GAdd(r, wk);
   if(st == "RESTRICTED" && p.risk_pct > G_RISK_MIN_PCT + 1e-12) GAdd(r, "RISK_PCT_INVALID");
   // never raise risk to win back losses: below the initial balance only the 0.10% floor
   if(m.balance < initial - G_HALF_CENT && p.risk_pct > G_RISK_MIN_PCT + 1e-12) GAdd(r, "RISK_UP_IN_DRAWDOWN");
   int nights = 0;
   if(p.planned_exit_by >= TrWeeklyCloseUtc(now) - G_WEEKEND_BEFORE_MIN * 60 && gap_points < 0) GAdd(r, "WEEKEND_HOLD_GAP_UNKNOWN");
   datetime today0 = TrPragueDayStart(now);
   int today = 0; datetime last = 0;
   for(int i = 0; i < s.n_entries; i++) { if(s.entries[i] >= today0) today++; if(s.entries[i] > last) last = s.entries[i]; }
   if(today >= G_MAX_ENTRIES_DAY) GAdd(r, "MAX_ENTRIES_DAY");
   if(s.n_entries > 0 && now - last < G_MIN_MINUTES_BETWEEN * 60) GAdd(r, "ENTRY_SPACING");
   if(s.streak_latch_until > now) GAdd(r, "LOSS_STREAK_LATCH");
   int own = 0;
   double open_wc = 0;
   for(int i = 0; i < nop; i++)
     {
      open_wc += op[i].worst_case_remaining;
      if(!op[i].owned) { GAdd(r, "FOREIGN_EXPOSURE"); continue; }
      own++;
      if(op[i].side != p.side) GAdd(r, "OPPOSITE_POSITION");
      if(op[i].sid == p.sid) GAdd(r, "SAME_STRATEGY_OPEN");
      if(op[i].side == p.side)
        {
         bool bad = !MathIsValidNumber(op[i].entry) || !MathIsValidNumber(op[i].price_now) || !MathIsValidNumber(op[i].floating) || op[i].entry <= 0 || op[i].price_now <= 0;
         bool against = op[i].side > 0 ? op[i].price_now < op[i].entry : op[i].price_now > op[i].entry;
         if(bad || against || op[i].floating < -G_HALF_CENT) GAdd(r, "ADD_TO_LOSER");
        }
     }
   if(own >= G_MAX_POSITIONS) GAdd(r, "MAX_POSITIONS");
   if(p.stop <= 0) GAdd(r, "NO_STOP");
   else if((p.side > 0 && p.stop >= m.bid) || (p.side < 0 && p.stop <= m.ask)) GAdd(r, "STOP_WRONG_SIDE");
   else
     {
      double min_dist = MathMax(sf.stops_level_points, sf.freeze_level_points) * sf.point;
      double ref = p.side > 0 ? m.bid : m.ask;
      if(MathAbs(ref - p.stop) <= min_dist) GAdd(r, "STOP_INSIDE_BROKER_LEVEL");
     }
   if(p.side != 1 && p.side != -1) GAdd(r, "NO_STOP");
   SizeResult sz;
   GSize(m.equity, p.risk_pct, p.entry, p.stop, m.ask - m.bid, sf, gap_points, nights, validated, sz);
   if(!sz.ok)
     {
      string code = sz.reason;
      int c = StringFind(code, ":");
      if(c > 0) code = StringSubstr(code, 0, c);
      GAdd(r, code);
     }
   else
     {
      if(open_wc + sz.worst_case > m.equity * G_MAX_OPEN_RISK_PCT / 100 + 1e-9) GAdd(r, "OPEN_RISK_CAP");
      if(day_start_bal > 0)
        {
         Floors f; GFloors(initial, day_start_bal, f);
         double after = m.equity - open_wc - sz.worst_case;
         if(after < f.daily_stop) GAdd(r, "HEADROOM_DAILY");
         if(after < f.total_stop) GAdd(r, "HEADROOM_TOTAL");
        }
      if(sz.volume * sf.margin_per_lot > m.free_margin) GAdd(r, "MARGIN_INSUFFICIENT");
      vol = sz.volume; wc = sz.worst_case;
     }
   return r;
  }

// ---- alert sink with de-duplication (tests record; tester cannot push/mail) ----
struct GAlert { string key; datetime t; int severity; int suppressed; string text; };
GAlert g_alerts[];
int GAlertN() { return ArraySize(g_alerts); }

bool GAlertSend(const datetime now, const string kind, const string subject, const int severity, const string text, const int cooldown_s = 900)
  {
   string key = kind + "|" + subject;
   for(int i = ArraySize(g_alerts) - 1; i >= 0; i--)
      if(g_alerts[i].key == key)
        {
         if(severity <= g_alerts[i].severity && now - g_alerts[i].t < cooldown_s) { g_alerts[i].suppressed++; return false; }
         break;
        }
   int n = ArraySize(g_alerts);
   ArrayResize(g_alerts, n + 1);
   g_alerts[n].key = key; g_alerts[n].t = now; g_alerts[n].severity = severity; g_alerts[n].suppressed = 0; g_alerts[n].text = text;
   return true;
  }

bool GIsOwnMagic(const long magic) { return magic >= G_MAGIC_BASE && magic <= G_MAGIC_MAX; }

#endif
