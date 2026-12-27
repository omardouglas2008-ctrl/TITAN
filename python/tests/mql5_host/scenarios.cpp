// TITAN.mq5 on a simulated terminal: each scenario drives the real EA code through OnInit, OnTimer,
// OnTick and OnDeinit. Built and run by test_mql5_host.py.
#include "mt5_host.h"
#include "Experts/TITAN/TITAN.mq5"

static int fails = 0;
static std::string scenario;
static void ok(const char *what, bool good) {
    printf("%s  %s: %s\n", good ? "PASS" : "FAIL", scenario.c_str(), what);
    if (!good) { fails++; printf("      state=%s blocks=%s\n", g_engine.StateName().s.c_str(), g_engine.Blocks(g_health.ok).s.c_str()); }
}
static bool has(const string &s, const char *x) { return s.s.find(x) != std::string::npos; }
static string blocks() { return g_engine.Blocks(g_health.ok); }
static string state() { return g_engine.StateName(); }

static void forget() {                                  // what a restart of the EA loses
    g_engine = CTitanEngine(); g_alerts.v.clear(); g_last_reasons = "#"; g_last_bar = 0; g_bars = 0; g_lock = INVALID_HANDLE;
    g_daily_restrict_pct = 2.0; g_daily_stop_pct = 3.0; g_firm_daily_pct = 5.0;
}
static void deposit(double x) { H.deals.push_back({DEAL_TYPE_BALANCE, 0, HostDate("2026.12.21 09:00"), 0, 0, x, 0, 0, 0, 0}); }
static void begin(const char *name, bool tester = false) {
    scenario = name; H = Host(); H.tester = tester; deposit(10000);
    H.events = {{{1, "ISM Manufacturing PMI", CALENDAR_IMPORTANCE_HIGH, 0}, HostDate("2026.12.30 15:00")}};
    InpExpectedServer = "OANDA-Demo-1"; InpExpectedLogin = 123456; InpConfirmedServerUtcOffsetMin = 120;
    InpCommissionPerLotSide = 5.0; InpKill = InpEntryBlock = false; InpManualReset = ""; InpPushAlerts = true;
    InpTesterServerUtcOffsetMin = 120; InpTesterCalendarOk = tester; InpTesterSelfTestBars = 0;
    forget();
}
static void restart() { OnDeinit(0); forget(); OnInit(); }
static void step(int seconds = 5) { H.utc += seconds; OnTimer(); }
static void equity(double e) { H.equity = e; OnTick(); }
static void trade(long id, double net, const char *open_utc, const char *close_utc, long magic = 7700001) {
    H.deals.push_back({DEAL_TYPE_BUY, DEAL_ENTRY_IN, HostDate(open_utc) + H.offset, id, magic, 0, 0, 0, 0, 0.1});
    H.deals.push_back({DEAL_TYPE_SELL, DEAL_ENTRY_OUT, HostDate(close_utc) + H.offset, id, magic, net, 0, 0, 0, 0.1});
    H.balance += net; H.equity = H.balance;
}
static GProposal proposal(double risk = 0.10, double stop = 5) {
    GProposal p = GProposal(); p.time = H.utc; p.hash = H.utc; p.sid = 1; p.side = 1; p.entry = H.ask; p.stop = H.ask - stop;
    p.target = H.ask + 2 * stop; p.risk_pct = risk; p.expires = H.utc + 90; p.planned_exit_by = H.utc + 3600; return p;
}
static std::string last_line() {
    for (auto &f : H.files) if (f.first.find("decisions_") != std::string::npos) {
        std::string t = f.second.substr(0, f.second.size() - 2); size_t p = t.rfind('\n'); return p == std::string::npos ? t : t.substr(p + 1); }
    return "";
}
static double field(const std::string &j, const char *k) { size_t p = j.find("\"" + std::string(k) + "\":"); return p == std::string::npos ? NAN : atof(j.c_str() + p + strlen(k) + 3); }
static std::string decide(const GProposal &p) { g_engine.Decide(p, g_spec, g_health.ok); return last_line(); }
static std::string state_file() { for (auto &f : H.files) if (f.first.find("guardian_") != std::string::npos) return f.first; return ""; }

int main(int argc, char **argv) {
    begin("healthy live start");
    ok("starts", OnInit() == INIT_SUCCEEDED);
    ok("health passes", g_health.ok);
    ok("the only blocks are: cannot send, nothing qualified", blocks() == "SENDING_NOT_BUILT;NO_QUALIFIED_STRATEGY;");
    std::string d = decide(proposal());
    ok("outside the tester every entry is refused", has(string(d), "\"reasons\":\"CONTEXT_NOT_TESTER\""));
    ok("nothing marked as sent", has(string(d), "\"sent\":false") && !has(string(d), "WOULD_SEND"));
    if (argc > 1) { step(); FILE *f = fopen(argv[1], "wb"); fputs(H.files["TITAN\\state\\ea_status.json"].c_str(), f); fclose(f); }

    begin("chain in the tester", true);
    OnInit(); d = decide(proposal());
    ok("accepted end to end", has(string(d), "WOULD_SEND") && has(string(d), "\"reasons\":\"\""));
    ok("worst case stays inside 0.10% of equity", field(d, "worst_case") > 0 && field(d, "worst_case") <= 10.0);
    // (5.00 stop + 0.30 slippage) x 100 oz + 2 x 5.00 commission is over $500 a lot, so $10 of risk buys 0.01
    ok("volume is a whole step", std::fabs(field(d, "volume") * 100 - std::round(field(d, "volume") * 100)) < 1e-9);
    ok("live files untouched by a test run", H.files.count("TITAN\\state\\ea_status.json") == 0 && state_file().find("TITAN_TESTER") == 0);
    H.utc += 60; ok("30 minutes between entries", has(string(decide(proposal())), "ENTRY_SPACING"));

    begin("sizing limits", true); H.deals.clear(); H.balance = H.equity = 10000; deposit(10000); OnInit();
    d = decide(proposal(0.10, 60)); ok("a stop too wide for 0.10% is refused, never rounded up", has(string(d), "VOLUME_BELOW_MIN"));
    H.symbol_leverage = 0.01; ok("margin comes from the broker's own calculation", has(string(decide(proposal(0.10, 5))), "MARGIN_INSUFFICIENT"));
    H.symbol_leverage = 15; H.margin_ok = false; ok("unknown margin refuses", has(string(decide(proposal())), "MISSING_FACT"));
    H.margin_ok = true; H.swap_mode = 3; ok("unknown swap mode refuses", has(string(decide(proposal())), "MISSING_FACT"));
    H.swap_mode = 5; H.ask = H.bid + 0.6; ok("spread above $0.50 refuses", has(string(decide(proposal())), "SPREAD_TOO_WIDE"));
    H.ask = H.bid + 0.3; H.quote_age = 40; ok("old quote refuses", has(string(decide(proposal())), "STALE_QUOTE"));
    H.quote_age = 0; ok("risk above 0.25% refuses", has(string(decide(proposal(0.30, 5))), "RISK_PCT_INVALID"));

    begin("commission not verified", true); InpCommissionPerLotSide = -1; OnInit();
    ok("refused", has(string(decide(proposal())), "MISSING_FACT"));

    begin("account checks"); H.deals.clear(); H.balance = H.equity = 100000; deposit(100000); OnInit();
    ok("a 100k account on the 10k build is refused", has(blocks(), "ACCOUNT_NOT_RECOGNISED"));
    begin("account checks"); H.deals.clear(); H.deals.push_back({DEAL_TYPE_BALANCE, 0, 0, 0, 0, 10000, 0, 0, 0, 0}); H.balance = 9900; OnInit();
    ok("history that doesn't add up is refused", has(blocks(), "ACCOUNT_NOT_RECOGNISED"));
    begin("account checks"); H.history_ok = false; OnInit(); ok("unreadable history is refused", has(blocks(), "ACCOUNT_NOT_RECOGNISED"));
    begin("account checks"); H.login = 999; OnInit(); ok("another login is refused", has(blocks(), "HEALTH_BLOCKED"));
    begin("clock"); InpConfirmedServerUtcOffsetMin = 180; OnInit(); ok("server clock differing from the confirmed one blocks", has(blocks(), "CLOCK_NOT_CONFIRMED"));
    equity(9290); ok("the total stop still works without a clock", state() == "HALTED_TOTAL");

    begin("daily stop"); OnInit(); equity(9800); ok("restricted at -2%", state() == "RESTRICTED");
    equity(9700); ok("halted at -3%", state() == "HALTED_DAY");
    equity(10000); ok("recovery does not lift it", state() == "HALTED_DAY");
    restart(); ok("a restart does not lift it", state() == "HALTED_DAY");
    H.utc = HostDate("2026.12.28 22:59:50"); OnTick(); ok("still halted before 00:00 Prague", state() == "HALTED_DAY");
    H.utc = HostDate("2026.12.28 23:00:05"); OnTick(); ok("lifted at the next FTMO day", state() == "NORMAL");
    ok("one push per alert, no repeats", std::count_if(H.pushes.begin(), H.pushes.end(), [](auto &s) { return s.find("HALTED_DAY") != std::string::npos; }) <= 2);

    begin("total stop"); trade(1, -600, "2026.12.24 09:00", "2026.12.24 10:00"); OnInit();
    ok("restricted at -5% total", state() == "RESTRICTED");
    equity(9300); ok("halted at -7%", state() == "HALTED_TOTAL");
    equity(10000); restart(); H.utc += 86400; step(); ok("stays after recovery, restart and a new day", state() == "HALTED_TOTAL");

    begin("day change uses the new balance"); OnInit(); trade(1, 300, "2026.12.28 10:01", "2026.12.28 11:00"); H.utc = HostDate("2026.12.28 22:00"); step();
    equity(10001); ok("before midnight measured from 10,000", state() == "NORMAL");
    H.utc = HostDate("2026.12.28 23:00:01"); equity(10101); ok("after midnight 199 below 10,300 is still normal", state() == "NORMAL");
    equity(10100); ok("200 below 10,300 restricts", state() == "RESTRICTED");

    begin("3% daily accounts"); { TitanEngineConfig c = TitanEngineConfig(); c.profile_size = 10000; c.rule_set = "SWING_3PCT"; c.confirmed_offset_min = 120;
        g_engine.Init(c, &g_log); TitanReadAccount(g_acc); g_engine.Cycle(g_acc, 7200);
        H.equity = 9880.01; g_engine.Equity(H.equity); ok("normal just above -1.2%", state() == "NORMAL");
        g_engine.Equity(9880); ok("restricted at -1.2%", state() == "RESTRICTED");
        g_engine.Equity(9820); ok("halted at -1.8%, well before FTMO's 3%", state() == "HALTED_DAY"); }
    begin("unconfirmed rule set"); { TitanEngineConfig c = TitanEngineConfig(); c.profile_size = 10000; c.rule_set = "UNCONFIRMED"; c.confirmed_offset_min = 120;
        g_engine.Init(c, &g_log); TitanReadAccount(g_acc); g_engine.Cycle(g_acc, 7200); g_engine.Equity(9820); ok("uses the strictest levels", state() == "HALTED_DAY"); }

    begin("two losses"); trade(1, -10, "2026.12.28 07:00", "2026.12.28 07:30"); trade(2, -10, "2026.12.28 08:00", "2026.12.28 08:30"); OnInit();
    ok("blocked", has(blocks(), "LOSS_STREAK_LATCH"));
    trade(3, 50, "2026.12.28 09:00", "2026.12.28 09:30"); step(); ok("a later win does not lift it", has(blocks(), "LOSS_STREAK_LATCH"));
    H.files.erase(state_file()); restart(); ok("deleting the state file does not lift it", has(blocks(), "LOSS_STREAK_LATCH"));
    H.utc = HostDate("2026.12.29 08:00"); step(); ok("lifted the next FTMO day", !has(blocks(), "LOSS_STREAK_LATCH"));
    begin("other people's losses"); trade(1, -10, "2026.12.28 07:00", "2026.12.28 07:30", 5); trade(2, -10, "2026.12.28 08:00", "2026.12.28 08:30", 0); OnInit();
    ok("don't count as TITAN's", !has(blocks(), "LOSS_STREAK_LATCH"));

    begin("state file missing"); OnInit(); H.files.erase(state_file()); restart(); ok("blocked", has(blocks(), "STATE_MISSING") && has(blocks(), "ENTRY_BLOCK_MANUAL"));
    restart(); ok("block survives the next restart", has(blocks(), "ENTRY_BLOCK_MANUAL"));
    InpManualReset = "checked, file was lost"; restart(); ok("a written reason clears it", !has(blocks(), "ENTRY_BLOCK_MANUAL"));
    H.gv[(TITAN_GV_ENTRY_BLOCK).s] = 1; restart(); ok("the same reason can't clear a new stop", has(blocks(), "ENTRY_BLOCK_MANUAL"));
    InpManualReset = "short"; restart(); ok("a reason under 10 characters does nothing", has(blocks(), "ENTRY_BLOCK_MANUAL"));
    begin("state file damaged"); OnInit(); H.files[state_file()][80] ^= 1; restart(); ok("blocked", has(blocks(), "STATE_CORRUPT"));
    begin("state file empty"); OnInit(); H.files[state_file()] = ""; restart(); ok("blocked", has(blocks(), "STATE_CORRUPT"));
    begin("old state file restored"); OnInit(); { std::string old = H.files[state_file()]; equity(9290); ok("halted first", state() == "HALTED_TOTAL"); H.files[state_file()] = old; }
    H.equity = 10000; restart(); ok("the older copy is recognised and blocks", has(blocks(), "STATE_OUTDATED"));
    begin("stopped between the two writes"); OnInit(); for (auto &g : H.gv) if (g.first.find("TITAN.state.") == 0) g.second -= 1; restart();
    ok("is not mistaken for an old file", !has(blocks(), "STATE_"));
    begin("disk full"); OnInit(); H.files_ok = false; equity(9700); ok("entries blocked while state can't be saved", has(blocks(), "STATE_NOT_SAVED"));
    H.files_ok = true; step(); ok("recovers by itself once it can", !has(blocks(), "STATE_NOT_SAVED") && state() == "HALTED_DAY");
    restart(); ok("and the halt was saved", state() == "HALTED_DAY");

    begin("dashboard stop"); OnInit(); H.files["TITAN\\requests\\stop.txt"] = "TITAN1|ENTRY_BLOCK|x"; step();
    ok("entry block applied, request consumed", has(blocks(), "ENTRY_BLOCK_MANUAL") && !H.files.count("TITAN\\requests\\stop.txt") && state() == "NORMAL");
    H.files["TITAN\\requests\\stop.txt"] = "TITAN1|KILL|x"; step(); restart(); ok("kill survives a restart", state() == "KILLED");
    H.files["TITAN\\requests\\stop.txt"] = "TITAN1|RESET|x"; step(); ok("a request can never clear a stop", state() == "KILLED");
    begin("garbled stop request"); OnInit(); H.files["TITAN\\requests\\stop.txt"] = "\x01??"; step(); ok("counts as KILL", state() == "KILLED");
    begin("kill by terminal variable"); OnInit(); H.gv[(TITAN_GV_KILL).s] = 1; step(); H.gv.erase((TITAN_GV_KILL).s); restart(); ok("stays after the variable is gone", state() == "KILLED");
    begin("kill by input"); InpKill = true; OnInit(); InpManualReset = "trying to clear it"; restart(); ok("wins over a reset while it is on", state() == "KILLED");

    begin("news"); H.events[0].second = H.utc + 31 * 60; OnInit(); ok("31 minutes before: open", !has(blocks(), "CALENDAR"));
    step(60); ok("30 minutes before: blocked", has(blocks(), "CALENDAR_BLOCK"));
    H.utc = H.events[0].second + 30 * 60; step(0); ok("30 minutes after: blocked", has(blocks(), "CALENDAR_BLOCK"));
    step(1); ok("then open again", !has(blocks(), "CALENDAR"));
    begin("news"); H.events[0] = {{1, "Nonfarm Payrolls", 3, 0}, H.utc + 60 * 60}; OnInit(); ok("payrolls block 60 minutes before", has(blocks(), "CALENDAR_BLOCK"));
    begin("news"); H.calendar_ok = false; OnInit(); ok("no calendar blocks", has(blocks(), "CALENDAR_UNAVAILABLE"));
    begin("news"); H.events.clear(); OnInit(); ok("an empty calendar blocks", has(blocks(), "CALENDAR_UNAVAILABLE"));
    begin("news"); H.events[0] = {{1, "Fed Chair Speech", 3, CALENDAR_TIMEMODE_TENTATIVE}, H.utc + 3600}; OnInit(); ok("a big event today without a time blocks", has(blocks(), "CALENDAR_UNAVAILABLE"));

    begin("other trades on the account"); H.positions = 1; OnInit(); ok("a position blocks", has(blocks(), "FOREIGN_EXPOSURE"));
    begin("other trades on the account"); H.orders = 1; OnInit(); ok("a pending order blocks", has(blocks(), "FOREIGN_ORDERS"));
    begin("weekend"); H.utc = HostDate("2027.01.02 12:00"); H.session = false; OnInit(); ok("closed", has(blocks(), "WEEKEND_CLOSED"));
    begin("connection lost"); OnInit(); H.connected = false; step(); ok("blocks", has(blocks(), "HEALTH_BLOCKED"));
    begin("second copy"); OnInit(); { int first = g_lock; g_lock = INVALID_HANDLE; ok("refused while the first runs", OnInit() == INIT_FAILED);
        OnDeinit(0); ok("still refused after the second gives up", OnInit() == INIT_FAILED);
        H.open.erase(first); ok("allowed after a crash", OnInit() == INIT_SUCCEEDED); }

    begin("second tester run", true); OnInit(); H.gv.clear(); restart(); ok("an earlier run's file doesn't block it", !has(blocks(), "STATE_") && !has(blocks(), "ENTRY_BLOCK_MANUAL"));
    begin("old price"); H.quote_age = 100; OnInit(); { size_t n = H.log.size(); H.quote_age = 105; step(); ok("logged once, not at every check", H.log.substr(n).find("price data stale") == std::string::npos && has(blocks(), "HEALTH_BLOCKED")); }

    begin("self test in the tester", true); InpTesterSelfTestBars = 4; OnInit(); for (int i = 0; i < 96; i++) { H.utc += 900; OnTick(); }
    { long sent = 0, refused = 0; for (auto &f : H.files) if (f.first.find("decisions_") != std::string::npos) for (size_t p = 0; (p = f.second.find("\"result\":\"", p)) != std::string::npos; p++) (f.second.compare(p + 10, 5, "WOULD") == 0 ? sent : refused)++;
      ok("a day of proposals: 24 decided", sent + refused == 24); ok("never more than 3 per FTMO day", sent >= 1 && sent <= 6); }

    printf("scenarios: %d failed\n", fails);
    return fails ? 1 : 0;
}
