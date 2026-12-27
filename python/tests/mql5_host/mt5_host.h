// A small simulated MetaTrader 5 terminal for TITAN's tests (see translate.py for what this proves
// and what it doesn't). Only the calls TITAN uses exist; there is deliberately no trading call, so
// code that tried to trade would not even build here.
#pragma once
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <vector>

typedef long datetime;
typedef unsigned long ulong;
typedef unsigned int uint;
typedef unsigned char uchar;
typedef unsigned short ushort;

struct string {
    std::string s;
    string() {}
    string(const char *c) : s(c ? c : "") {}
    string(const std::string &x) : s(x) {}
    string &operator+=(const string &o) { s += o.s; return *this; }
};
inline string operator+(const string &a, const string &b) { return string(a.s + b.s); }
inline bool operator==(const string &a, const string &b) { return a.s == b.s; }
inline bool operator!=(const string &a, const string &b) { return a.s != b.s; }
inline bool operator<(const string &a, const string &b) { return a.s < b.s; }

template <class T> struct MqlArr {
    std::vector<T> v;
    T &operator[](long i) { return v.at(i); }                 // out of range throws, as MT5 stops the EA
    const T &operator[](long i) const { return v.at(i); }
};
template <> struct MqlArr<bool> {
    std::vector<char> v;
    char &operator[](long i) { return v.at(i); }
    const char &operator[](long i) const { return v.at(i); }
};
template <class T> int ArraySize(const MqlArr<T> &a) { return (int)a.v.size(); }
template <class T> int ArrayResize(MqlArr<T> &a, int n) { a.v.resize(n); return n; }
template <class T, size_t N> void ArrayInitialize(T (&a)[N], T x) { for (auto &e : a) e = x; }
template <class T, size_t N> void ArrayInitialize(T (&a)[N], int x) { for (auto &e : a) e = (T)x; }
template <class T> bool ArrayRemove(MqlArr<T> &a, int from, int n) {
    a.v.erase(a.v.begin() + from, a.v.begin() + std::min<size_t>(from + n, a.v.size())); return true; }
template <class T> void ZeroMemory(T &x) { x = T(); }
template <class T> T *GetPointer(T &x) { return &x; }
#define WHOLE_ARRAY -1

// ---- math and strings ----
inline double MathAbs(double x) { return std::fabs(x); }
template <class A, class B> auto MathMax(A a, B b) -> decltype(a + b) { return a > b ? a : b; }
template <class A, class B> auto MathMin(A a, B b) -> decltype(a + b) { return a < b ? a : b; }
inline double MathFloor(double x) { return std::floor(x); }
inline double MathPow(double a, double b) { return std::pow(a, b); }
inline double MathCeil(double x) { return std::ceil(x); }
inline double MathRound(double x) { return std::round(x); }
inline bool MathIsValidNumber(double x) { return std::isfinite(x); }
inline double NormalizeDouble(double x, int d) { double p = std::pow(10.0, d); return std::round(x * p) / p; }
inline int StringLen(const string &s) { return (int)s.s.size(); }
inline ushort StringGetCharacter(const string &s, int i) { return (uchar)s.s.at(i); }
inline int StringFind(const string &s, const string &x, int from = 0) { auto p = s.s.find(x.s, from); return p == std::string::npos ? -1 : (int)p; }
inline string StringSubstr(const string &s, int a, int n = -1) { return a >= (int)s.s.size() ? string() : string(s.s.substr(a, n < 0 ? std::string::npos : n)); }
inline bool StringToUpper(string &s) { for (auto &c : s.s) c = toupper(c); return true; }
inline bool StringToLower(string &s) { for (auto &c : s.s) c = tolower(c); return true; }
inline int StringReplace(string &s, const string &a, const string &b) {
    int n = 0; for (size_t p = 0; (p = s.s.find(a.s, p)) != std::string::npos; p += b.s.size(), n++) s.s.replace(p, a.s.size(), b.s); return n; }
inline int StringSplit(const string &s, ushort sep, MqlArr<string> &out) {
    out.v.clear(); std::string cur;
    for (char c : s.s) { if ((uchar)c == sep) { out.v.push_back(cur); cur.clear(); } else cur += c; }
    out.v.push_back(cur); return (int)out.v.size(); }
inline long StringToInteger(const string &s) { return atoll(s.s.c_str()); }
inline double StringToDouble(const string &s) { return atof(s.s.c_str()); }
inline string IntegerToString(long x) { return std::to_string(x); }
inline string DoubleToString(double x, int d = 8) { char b[400]; snprintf(b, sizeof b, "%.*f", d, x); return b; }
template <class T> T HostArg(T x) { return x; }
inline const char *HostArg(const string &s) { return s.s.c_str(); }
template <class... A> string StringFormat(const string &f, const A &...a) {
    std::string g = f.s; for (size_t p; (p = g.find("%I64d")) != std::string::npos;) g.replace(p, 5, "%ld");
    char b[8192]; snprintf(b, sizeof b, g.c_str(), HostArg(a)...); return b; }
enum { CP_UTF8 = 65001 };
inline int StringToCharArray(const string &s, MqlArr<uchar> &a, int start = 0, int n = -1, int = 0) {
    a.v.assign(s.s.begin(), s.s.end()); if (n < 0) a.v.push_back(0); return (int)a.v.size(); }
inline string CharArrayToString(const MqlArr<uchar> &a, int start, int n, int = 0) {
    std::string r(a.v.begin() + start, a.v.begin() + start + n); return string(r.c_str()); }

// ---- SHA-256 ----
enum { CRYPT_HASH_SHA256 = 1 };
inline int CryptEncode(int, const MqlArr<uchar> &src, const MqlArr<uchar> &, MqlArr<uchar> &dst) {
    static const uint32_t K[64] = {
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    std::vector<uchar> m = src.v; uint64_t bits = m.size() * 8; m.push_back(0x80);
    while (m.size() % 64 != 56) m.push_back(0);
    for (int i = 7; i >= 0; i--) m.push_back((bits >> (8 * i)) & 255);
    auto R = [](uint32_t x, int n) { return (x >> n) | (x << (32 - n)); };
    for (size_t o = 0; o < m.size(); o += 64) {
        uint32_t w[64]; for (int i = 0; i < 16; i++) w[i] = m[o+4*i]<<24 | m[o+4*i+1]<<16 | m[o+4*i+2]<<8 | m[o+4*i+3];
        for (int i = 16; i < 64; i++) w[i] = w[i-16] + (R(w[i-15],7)^R(w[i-15],18)^(w[i-15]>>3)) + w[i-7] + (R(w[i-2],17)^R(w[i-2],19)^(w[i-2]>>10));
        uint32_t a[8]; memcpy(a, h, 32);
        for (int i = 0; i < 64; i++) {
            uint32_t t1 = a[7] + (R(a[4],6)^R(a[4],11)^R(a[4],25)) + ((a[4]&a[5])^(~a[4]&a[6])) + K[i] + w[i];
            uint32_t t2 = (R(a[0],2)^R(a[0],13)^R(a[0],22)) + ((a[0]&a[1])^(a[0]&a[2])^(a[1]&a[2]));
            memmove(a + 1, a, 28); a[4] += t1; a[0] = t1 + t2; }
        for (int i = 0; i < 8; i++) h[i] += a[i]; }
    dst.v.clear(); for (int i = 0; i < 32; i++) dst.v.push_back(h[i/4] >> (24 - 8*(i%4)) & 255);
    return 32; }

// ---- time ----
struct MqlDateTime { int year, mon, day, hour, min, sec, day_of_week, day_of_year; };
inline long HostDays(int y, int m, int d) { y -= m <= 2; long era = y / 400; unsigned yoe = y - era * 400;
    unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1; return era * 146097 + (long)(yoe * 365 + yoe / 4 - yoe / 100 + doy) - 719468; }
inline datetime StructToTime(const MqlDateTime &t) { return HostDays(t.year, t.mon, t.day) * 86400 + t.hour * 3600 + t.min * 60 + t.sec; }
inline bool TimeToStruct(datetime t, MqlDateTime &o) {
    long z = t / 86400 + 719468, era = z / 146097; unsigned doe = z - era * 146097, yoe = (doe - doe/1460 + doe/36524 - doe/146096) / 365;
    unsigned doy = doe - (365*yoe + yoe/4 - yoe/100), mp = (5*doy + 2) / 153;
    o.day = doy - (153*mp + 2)/5 + 1; o.mon = mp < 10 ? mp + 3 : mp - 9; o.year = yoe + era*400 + (o.mon <= 2);
    long s = t % 86400; o.hour = s/3600; o.min = s%3600/60; o.sec = s%60; o.day_of_week = (t/86400 + 4) % 7; o.day_of_year = 0; return true; }
inline datetime HostDate(const char *c) { MqlDateTime t = {}; sscanf(c, "%d.%d.%d %d:%d:%d", &t.year, &t.mon, &t.day, &t.hour, &t.min, &t.sec); return StructToTime(t); }
enum { TIME_DATE = 1, TIME_MINUTES = 2, TIME_SECONDS = 4 };
inline string TimeToString(datetime t, int f = 3) { MqlDateTime d; TimeToStruct(t, d); char b[40];
    snprintf(b, sizeof b, f == TIME_DATE ? "%04d.%02d.%02d" : "%04d.%02d.%02d %02d:%02d:%02d", d.year, d.mon, d.day, d.hour, d.min, d.sec); return b; }

// ---- constants (values as in MetaTrader 5) ----
enum ENUM_ACCOUNT_MARGIN_MODE { ACCOUNT_MARGIN_MODE_RETAIL_NETTING, ACCOUNT_MARGIN_MODE_EXCHANGE, ACCOUNT_MARGIN_MODE_RETAIL_HEDGING };
enum ENUM_ACCOUNT_TRADE_MODE { ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_CONTEST, ACCOUNT_TRADE_MODE_REAL };
enum { ACCOUNT_LOGIN = 100, ACCOUNT_SERVER, ACCOUNT_COMPANY, ACCOUNT_CURRENCY, ACCOUNT_MARGIN_MODE, ACCOUNT_TRADE_MODE,
       ACCOUNT_LEVERAGE, ACCOUNT_BALANCE, ACCOUNT_EQUITY, ACCOUNT_TRADE_ALLOWED, ACCOUNT_TRADE_EXPERT, ACCOUNT_MARGIN_FREE };
enum { SYMBOL_DIGITS = 200, SYMBOL_POINT, SYMBOL_TRADE_TICK_SIZE, SYMBOL_TRADE_TICK_VALUE, SYMBOL_TRADE_TICK_VALUE_LOSS,
       SYMBOL_TRADE_CONTRACT_SIZE, SYMBOL_VOLUME_MIN, SYMBOL_VOLUME_STEP, SYMBOL_VOLUME_MAX, SYMBOL_TRADE_STOPS_LEVEL,
       SYMBOL_TRADE_FREEZE_LEVEL, SYMBOL_TRADE_MODE, SYMBOL_FILLING_MODE, SYMBOL_TRADE_EXEMODE, SYMBOL_CURRENCY_PROFIT,
       SYMBOL_CURRENCY_BASE, SYMBOL_CURRENCY_MARGIN, SYMBOL_TRADE_CALC_MODE, SYMBOL_DESCRIPTION, SYMBOL_PATH,
       SYMBOL_SWAP_LONG, SYMBOL_SWAP_SHORT, SYMBOL_SWAP_MODE };
enum { SYMBOL_CALC_MODE_FOREX = 0, SYMBOL_CALC_MODE_FUTURES = 1, SYMBOL_CALC_MODE_CFD = 2, SYMBOL_CALC_MODE_CFDLEVERAGE = 4, SYMBOL_CALC_MODE_FOREX_NO_LEVERAGE = 5 };
enum { SYMBOL_TRADE_MODE_DISABLED = 0, SYMBOL_TRADE_MODE_FULL = 4 };
enum { SYMBOL_FILLING_FOK = 1, SYMBOL_FILLING_IOC = 2 };
enum { SYMBOL_TRADE_EXECUTION_REQUEST, SYMBOL_TRADE_EXECUTION_INSTANT, SYMBOL_TRADE_EXECUTION_MARKET };
enum { SYMBOL_SWAP_MODE_DISABLED, SYMBOL_SWAP_MODE_POINTS, SYMBOL_SWAP_MODE_CURRENCY_SYMBOL, SYMBOL_SWAP_MODE_CURRENCY_MARGIN,
       SYMBOL_SWAP_MODE_CURRENCY_DEPOSIT, SYMBOL_SWAP_MODE_INTEREST_CURRENT, SYMBOL_SWAP_MODE_INTEREST_OPEN };
enum { DEAL_TYPE_BUY, DEAL_TYPE_SELL, DEAL_TYPE_BALANCE, DEAL_TYPE_CREDIT, DEAL_TYPE_CHARGE };
enum { DEAL_ENTRY_IN, DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT, DEAL_ENTRY_OUT_BY };
enum { DEAL_TYPE = 300, DEAL_ENTRY, DEAL_TIME, DEAL_POSITION_ID, DEAL_MAGIC, DEAL_PROFIT, DEAL_COMMISSION, DEAL_SWAP, DEAL_FEE, DEAL_VOLUME };
enum { TERMINAL_CONNECTED = 400, TERMINAL_TRADE_ALLOWED, MQL_TRADE_ALLOWED, MQL_TESTER };
enum { INIT_SUCCEEDED = 0, INIT_FAILED = 1, INIT_PARAMETERS_INCORRECT = 32767 };
enum ENUM_DAY_OF_WEEK { SUNDAY };
enum { PERIOD_M15 = 15 };
enum { ORDER_TYPE_BUY, ORDER_TYPE_SELL };
enum { CALENDAR_IMPORTANCE_NONE, CALENDAR_IMPORTANCE_LOW, CALENDAR_IMPORTANCE_MODERATE, CALENDAR_IMPORTANCE_HIGH };
enum { CALENDAR_TIMEMODE_DATETIME, CALENDAR_TIMEMODE_DATE, CALENDAR_TIMEMODE_NOTIME, CALENDAR_TIMEMODE_TENTATIVE };
enum { FILE_READ = 1, FILE_WRITE = 2, FILE_BIN = 4, FILE_TXT = 16, FILE_ANSI = 32, FILE_SHARE_READ = 128, FILE_SHARE_WRITE = 256, FILE_REWRITE = 512, FILE_COMMON = 4096 };
enum { INVALID_HANDLE = -1 };

// ---- the simulated terminal ----
struct MqlTick { datetime time; double bid, ask; };
struct MqlCalendarValue { ulong event_id; datetime time; };
struct MqlCalendarEvent { ulong id; string name; int importance, time_mode; };
struct HostDeal { long type, entry, time, pos, magic; double profit, commission, swap, fee, volume; };
struct Host {
    bool tester = false, connected = true, history_ok = true, calendar_ok = true, files_ok = true, margin_ok = true, session = true;
    datetime utc = HostDate("2026.12.28 10:00"); int offset = 7200;
    long login = 123456; string server = "OANDA-Demo-1", currency = "USD"; double balance = 10000, equity = 10000, leverage = 30;
    double symbol_leverage = 15;
    std::vector<HostDeal> deals; int positions = 0, orders = 0;
    std::vector<std::pair<MqlCalendarEvent, datetime>> events;      // time in UTC
    std::map<std::string, std::string> files; std::map<std::string, double> gv;
    double bid = 4400.000, ask = 4400.300; int quote_age = 0; double swap_long = -6.5, swap_short = 2.98; int swap_mode = SYMBOL_SWAP_MODE_INTEREST_CURRENT;
    std::vector<std::string> pushes; int mail = 0; std::string log, comment;
    struct Open { std::string path; size_t pos; int flags; }; std::map<int, Open> open; int next = 1;
};
inline Host H;
inline datetime TimeGMT() { return H.utc; }
inline datetime TimeLocal() { return H.utc; }
inline datetime TimeTradeServer() { return H.utc + H.offset; }
inline int GetLastError() { return 0; }
inline void ResetLastError() {}
template <class... A> void Print(const A &...a) { (void)std::initializer_list<int>{(H.log += string(StringFormat("%s", string(a))).s, 0)...}; H.log += "\n"; }
inline void Print(const string &a, int) { H.log += a.s + "\n"; }
template <class... A> void PrintFormat(const string &f, const A &...a) { string s = StringFormat(f, a...); puts(s.s.c_str()); }
inline void Comment(const string &s) { H.comment = s.s; }
inline long TerminalInfoInteger(int p) { return p == TERMINAL_CONNECTED ? H.connected : 1; }
inline long MQLInfoInteger(int p) { return p == MQL_TESTER ? H.tester : 1; }
inline long AccountInfoInteger(int p) { switch (p) { case ACCOUNT_LOGIN: return H.login; case ACCOUNT_MARGIN_MODE: return ACCOUNT_MARGIN_MODE_RETAIL_HEDGING; case ACCOUNT_TRADE_MODE: return 0; case ACCOUNT_LEVERAGE: return (long)H.leverage; } return 1; }
inline double AccountInfoDouble(int p) { return p == ACCOUNT_BALANCE ? H.balance : H.equity; }
inline string AccountInfoString(int p) { return p == ACCOUNT_SERVER ? H.server : p == ACCOUNT_CURRENCY ? H.currency : string("OANDA Corporation"); }
#define HOST_SYMBOL "XAUUSD.sim"
#define _Symbol string(HOST_SYMBOL)
inline bool SymbolSelect(const string &, bool) { return true; }
inline long SymbolInfoInteger(const string &, int p) { switch (p) { case SYMBOL_DIGITS: return 3; case SYMBOL_TRADE_MODE: return 4; case SYMBOL_FILLING_MODE: return 2; case SYMBOL_TRADE_EXEMODE: return 2; case SYMBOL_TRADE_CALC_MODE: return 4; case SYMBOL_SWAP_MODE: return H.swap_mode; } return 0; }
inline double SymbolInfoDouble(const string &, int p) { switch (p) { case SYMBOL_POINT: case SYMBOL_TRADE_TICK_SIZE: return 0.001; case SYMBOL_TRADE_TICK_VALUE: case SYMBOL_TRADE_TICK_VALUE_LOSS: return 0.1; case SYMBOL_TRADE_CONTRACT_SIZE: return 100; case SYMBOL_VOLUME_MIN: case SYMBOL_VOLUME_STEP: return 0.01; case SYMBOL_VOLUME_MAX: return 10; case SYMBOL_SWAP_LONG: return H.swap_long; case SYMBOL_SWAP_SHORT: return H.swap_short; } return 0; }
inline string SymbolInfoString(const string &, int p) { switch (p) { case SYMBOL_DESCRIPTION: return "Simulated Trading - Rolling Gold"; case SYMBOL_PATH: return "OANDA Simulation Trading\\Simulated Trading - Rolling Commodities\\XAUUSD.sim"; } return "USD"; }
inline bool SymbolInfoSessionTrade(const string &, ENUM_DAY_OF_WEEK, uint i, datetime &a, datetime &b) { a = 0; b = 86400; return H.session && i == 0; }
inline bool SymbolInfoTick(const string &, MqlTick &t) { t.time = H.utc + H.offset - H.quote_age; t.bid = H.bid; t.ask = H.ask; return true; }
inline datetime iTime(const string &, int, int) { return (H.utc + H.offset) / 900 * 900; }
inline bool OrderCalcMargin(int, const string &, double lots, double price, double &m) { m = lots * 100 * price / H.symbol_leverage; return H.margin_ok; }
inline int PositionsTotal() { return H.positions; }
inline int OrdersTotal() { return H.orders; }
inline bool HistorySelect(datetime, datetime) { return H.history_ok; }
inline int HistoryDealsTotal() { return (int)H.deals.size(); }
inline ulong HistoryDealGetTicket(int i) { return i + 1; }
inline long HistoryDealGetInteger(ulong t, int p) { auto &d = H.deals.at(t - 1); switch (p) { case DEAL_TYPE: return d.type; case DEAL_ENTRY: return d.entry; case DEAL_TIME: return d.time; case DEAL_POSITION_ID: return d.pos; case DEAL_MAGIC: return d.magic; } return 0; }
inline double HistoryDealGetDouble(ulong t, int p) { auto &d = H.deals.at(t - 1); switch (p) { case DEAL_PROFIT: return d.profit; case DEAL_COMMISSION: return d.commission; case DEAL_SWAP: return d.swap; case DEAL_FEE: return d.fee; case DEAL_VOLUME: return d.volume; } return 0; }
inline bool CalendarValueHistory(MqlArr<MqlCalendarValue> &v, datetime a, datetime b, const void *, const string &) { v.v.clear(); if (!H.calendar_ok) return false;
    for (auto &e : H.events) if (e.second + H.offset >= a && e.second + H.offset <= b) v.v.push_back({e.first.id, e.second + H.offset}); return true; }
inline bool CalendarEventById(ulong id, MqlCalendarEvent &o) { for (auto &e : H.events) if (e.first.id == id) { o = e.first; return true; } return false; }
inline bool GlobalVariableCheck(const string &n) { return H.gv.count(n.s) > 0; }
inline double GlobalVariableGet(const string &n) { return H.gv.count(n.s) ? H.gv[n.s] : 0; }
inline datetime GlobalVariableSet(const string &n, double v) { H.gv[n.s] = v; return H.utc; }
inline bool GlobalVariableDel(const string &n) { return H.gv.erase(n.s) > 0; }
inline void GlobalVariablesFlush() {}
inline bool SendNotification(const string &s) { H.pushes.push_back(s.s); return true; }
inline bool SendMail(const string &, const string &) { H.mail++; return true; }
inline bool EventSetTimer(int) { return true; }
inline void EventKillTimer() {}
inline bool FileIsExist(const string &p, int = 0) { return H.files.count(p.s) > 0; }
inline bool FileDelete(const string &p, int = 0) { return H.files.erase(p.s) > 0; }
inline bool FileMove(const string &a, int, const string &b, int) { if (!H.files_ok || !H.files.count(a.s)) return false; H.files[b.s] = H.files[a.s]; H.files.erase(a.s); return true; }
inline int FileOpen(const string &p, int f) {
    // like Windows: a file opened without a share flag can't be opened again until it is closed
    for (auto &o : H.open) if (o.second.path == p.s && !(o.second.flags & (FILE_SHARE_READ | FILE_SHARE_WRITE))) return -1;
    if ((f & FILE_WRITE) && !H.files_ok) return -1; if (!(f & FILE_WRITE) && !H.files.count(p.s)) return -1;
    if ((f & FILE_WRITE) && !(f & FILE_READ)) H.files[p.s] = ""; H.files[p.s]; int h = H.next++; H.open[h] = {p.s, 0, f}; return h; }
inline void FileClose(int h) { H.open.erase(h); }
enum { SEEK_END_ = 2 };
inline bool FileSeek(int h, long, int) { H.open[h].pos = H.files[H.open[h].path].size(); return true; }
inline uint FileWriteString(int h, const string &s) { H.files[H.open[h].path] += s.s; return (uint)s.s.size(); }
inline uint FileWriteArray(int h, const MqlArr<uchar> &a, int from, int n) { H.files[H.open[h].path].append(a.v.begin() + from, a.v.begin() + from + n); return n; }
inline uint FileReadArray(int h, MqlArr<uchar> &a) { auto &t = H.files[H.open[h].path]; a.v.assign(t.begin(), t.end()); return (uint)a.v.size(); }
inline string FileReadString(int h) { return H.files[H.open[h].path]; }
