"""Known-answer, boundary and restart tests for the research Risk Guardian reference model."""
import json
import math
import re
from pathlib import Path

import pytest

from titan.engine import guardian as G
from titan.engine import timeutil as tu

INIT = 100_000.0
XAU = G.SymbolFacts(point=0.01, tick_size=0.01, tick_value_loss=1.0, volume_min=0.01, volume_step=0.01,
                    volume_max=50.0, stops_level_points=0, freeze_level_points=0,
                    commission_per_lot_side=2.5, swap_per_lot_night_worst=20.0, margin_per_lot=6_000.0)
# Wednesday 2026-12-16 14:00 UTC: not near a weekend, not a Prague day boundary
T = tu.utc(2026, 12, 16, 14, 0)


def guard(**kw):
    return G.Guardian(G.Limits(initial_capital=INIT, **kw))


def mkt(**kw):
    d = dict(bid=2000.00, ask=2000.20, quote_time=T, equity=INIT, balance=INIT, free_margin=INIT,
             calendar_status="OK", calendar_block=None)
    d.update(kw)
    return G.Market(**d)


def prop(**kw):
    d = dict(proposal_id="p1", time=T, strategy="S1", side="BUY", entry=2000.20, stop=1995.20,
             target=2010.20, risk_pct=0.10, expires=T + 900, planned_exit_by=T + 8 * 3600)
    d.update(kw)
    return G.Proposal(**d)


# ---- limits cannot be loosened ----------------------------------------------------------
@pytest.mark.parametrize("kw", [dict(daily_stop_pct=3.5), dict(total_stop_pct=8), dict(risk_max_initial_pct=0.3),
                                dict(risk_validated_max_pct=0.6), dict(max_open_risk_pct=0.6),
                                dict(max_spread_usd=0.51), dict(slippage_allowance_usd=0.29),
                                dict(max_spread_usd=float("nan")), dict(slippage_allowance_usd=float("nan")),
                                dict(max_entries_per_day=4), dict(min_minutes_between_entries=20),
                                dict(max_positions=3), dict(loss_streak_limit=3), dict(firm_daily_pct=6),
                                dict(weekend_before_close_min=60)])
def test_looser_limits_refused(kw):
    with pytest.raises(ValueError):
        G.Limits(initial_capital=INIT, **kw)


def test_stricter_limits_accepted():
    G.Limits(initial_capital=INIT, daily_stop_pct=2.5, max_spread_usd=0.40, max_positions=1)


ROOT = Path(__file__).resolve().parents[2]


def test_spread_and_slippage_limits_agree_everywhere():
    """Python, MQL5 and both profiles hold the same dollar limits, and no point-based copy is left."""
    lim = G.Limits(initial_capital=INIT)
    mqh = (ROOT / "mql5" / "Include" / "TITAN_Research" / "Guardian.mqh").read_text(encoding="utf-8")
    assert float(re.search(r"#define G_MAX_SPREAD_USD\s+([\d.]+)", mqh).group(1)) == lim.max_spread_usd == 0.50
    assert float(re.search(r"#define G_SLIPPAGE_USD\s+([\d.]+)", mqh).group(1)) == lim.slippage_allowance_usd == 0.30
    for name in ("ftmo_2step_swing_100k.json", "ftmo_us_free_trial_2step_swing_10k.json"):
        internal = json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))["internal"]
        assert internal["max_spread_usd_per_oz"] == lim.max_spread_usd
        assert internal["worst_case_slippage_usd_per_oz"] == lim.slippage_allowance_usd
        assert not {"max_spread_points", "worst_case_slippage_points"} & set(internal)


# ---- floors (known answers) --------------------------------------------------------------
def test_floors_known_answer():
    f = G.floors(G.Limits(initial_capital=INIT), 101_000.0)
    assert (f.daily_restrict, f.daily_stop, f.firm_daily) == (99_000.0, 98_000.0, 96_000.0)
    assert (f.total_restrict, f.total_stop, f.firm_total) == (95_000.0, 93_000.0, 90_000.0)
    assert f.internal_stop == 98_000.0 and f.internal_restrict == 99_000.0


def test_floors_static_total_low_balance():
    f = G.floors(G.Limits(initial_capital=INIT), 94_000.0)
    assert f.internal_stop == 93_000.0        # static total stop is stricter than 94k - 3k


# ---- sizing: known answer, round down, monotonic --------------------------------------------
def test_size_known_answer():
    lim = G.Limits(initial_capital=INIT)
    # stop 5.00 away, spread 0.20, slippage allowance 0.30 -> 5.50 = 550 ticks * $1 = $550 + $5 commission per lot
    r = G.size(INIT, 0.10, 2000.20, 1995.20, 0.20, XAU, lim)
    assert r.ok and r.risk_money == 100.0
    assert r.volume == 0.18                   # 100 / 555 = 0.1801 -> 0.18
    assert math.isclose(r.worst_case_loss, 0.18 * 555, rel_tol=1e-12)
    assert r.worst_case_loss <= r.risk_money


def test_size_below_min_rejected_not_rounded_up():
    lim = G.Limits(initial_capital=INIT)
    r = G.size(1_000.0, 0.10, 2000.20, 1950.00, 0.20, XAU, lim)    # $1 risk, 50+ points stop
    assert not r.ok and r.reason == "VOLUME_BELOW_MIN"


@pytest.mark.parametrize("bad", [0.05, 0.26, 0.5, float("nan"), -0.1])
def test_risk_pct_outside_initial_range(bad):
    r = G.size(INIT, bad, 2000.20, 1995.20, 0.20, XAU, G.Limits(initial_capital=INIT))
    assert not r.ok


def test_validated_ceiling_only_when_validated():
    lim = G.Limits(initial_capital=INIT)
    assert not G.size(INIT, 0.5, 2000.2, 1995.2, 0.2, XAU, lim).ok
    assert G.size(INIT, 0.5, 2000.2, 1995.2, 0.2, XAU, lim, validated=True).ok
    assert not G.size(INIT, 0.51, 2000.2, 1995.2, 0.2, XAU, lim, validated=True).ok


def test_size_monotonic():
    lim = G.Limits(initial_capital=INIT)
    prev = None
    for stop_dist in [1, 2, 3, 5, 8, 13, 21]:
        v = G.size(INIT, 0.1, 2000.2, 2000.2 - stop_dist, 0.2, XAU, lim).volume
        assert prev is None or v <= prev       # wider stop never gives more volume
        prev = v
    prev = None
    for spread in [0.0, 0.1, 0.3, 0.5]:
        v = G.size(INIT, 0.1, 2000.2, 1995.2, spread, XAU, lim).volume
        assert prev is None or v <= prev
        prev = v
    vols = [G.size(e, 0.1, 2000.2, 1995.2, 0.2, XAU, lim).volume for e in (50_000, 90_000, 100_000)]
    assert vols == sorted(vols)


def test_worst_case_includes_every_cost():
    lim = G.Limits(initial_capital=INIT, gap_allowance_points=200)
    base = G.worst_case_loss(1.0, 2000.2, 1995.2, 0.2, XAU, lim, nights=0)
    two_nights = G.worst_case_loss(1.0, 2000.2, 1995.2, 0.2, XAU, lim, nights=2)
    assert two_nights == pytest.approx(base + 200 * 1.0 + 2 * 20.0)   # gap 200 ticks + 2 swaps


def test_weekend_hold_needs_gap_allowance():
    r = G.size(INIT, 0.1, 2000.2, 1995.2, 0.2, XAU, G.Limits(initial_capital=INIT), nights=1)
    assert not r.ok and r.reason == "WEEKEND_HOLD_GAP_UNKNOWN"


def test_nonfinite_symbol_fact_blocks():
    bad = G.SymbolFacts(**{**XAU.__dict__, "tick_value_loss": float("nan")})
    assert G.size(INIT, 0.1, 2000.2, 1995.2, 0.2, bad, G.Limits(initial_capital=INIT)).reason.startswith("MISSING_FACT")


# ---- pre-trade --------------------------------------------------------------------------------
def test_clean_proposal_allowed():
    v = G.pre_trade(guard(), prop(), mkt(), XAU, [], INIT)
    assert v.allowed and v.volume == 0.18


def test_not_tester_refused():
    v = G.pre_trade(guard(), prop(), mkt(), XAU, [], INIT, is_tester=False)
    assert not v.allowed and "CONTEXT_NOT_TESTER" in v.reasons


XAU3 = G.SymbolFacts(**{**XAU.__dict__, "point": 0.001, "tick_size": 0.001, "tick_value_loss": 0.1})
BOTH_DIGITS = pytest.mark.parametrize("sym", [XAU, XAU3], ids=["2-digit", "3-digit"])


@BOTH_DIGITS
@pytest.mark.parametrize("spread,ok", [(0.05, True), (0.06, True), (0.50, True), (0.51, False)])
def test_spread_cap_is_50_cents_per_ounce(sym, spread, ok):
    m = mkt(ask=2000.00 + spread)
    v = G.pre_trade(guard(), prop(entry=m.ask), m, sym, [], INIT)
    assert ("SPREAD_TOO_WIDE" not in v.reasons) == ok


def test_spread_cap_edge_on_three_digits():
    m = mkt(ask=2000.501)
    assert "SPREAD_TOO_WIDE" in G.pre_trade(guard(), prop(entry=m.ask), m, XAU3, [], INIT).reasons


@BOTH_DIGITS
def test_size_and_worst_case_same_on_both_digits(sym):
    r = G.size(INIT, 0.10, 2000.20, 1995.20, 0.20, sym, G.Limits(initial_capital=INIT))
    assert r.volume == 0.18 and r.worst_case_loss == pytest.approx(0.18 * 555)


@BOTH_DIGITS
def test_a_30_cent_slip_stays_inside_the_planned_risk(sym):
    lim = G.Limits(initial_capital=INIT)
    for stop_dist in (0.5, 1.0, 5.0, 20.0):
        r = G.size(INIT, 0.10, 2000.20, 2000.20 - stop_dist, 0.20, sym, lim)
        value_per_dollar = sym.tick_value_loss / sym.tick_size
        actual = r.volume * ((stop_dist + 0.20 + 0.30) * value_per_dollar + 2 * sym.commission_per_lot_side)
        assert actual <= r.risk_money + 1e-9


@pytest.mark.parametrize("status", ["UNAVAILABLE", "STALE", "INCOMPLETE", "CHECKSUM_MISMATCH"])
def test_calendar_fail_closed(status):
    v = G.pre_trade(guard(), prop(), mkt(calendar_status=status), XAU, [], INIT)
    assert "CALENDAR_UNAVAILABLE" in v.reasons


def test_calendar_window_blocks():
    assert "CALENDAR_BLOCK" in G.pre_trade(guard(), prop(), mkt(calendar_block="CPI"), XAU, [], INIT).reasons


def test_missing_day_start_blocks():
    assert "MISSING_FACT" in G.pre_trade(guard(), prop(), mkt(), XAU, [], None).reasons


def test_stale_quote_blocks():
    assert "STALE_QUOTE" in G.pre_trade(guard(), prop(), mkt(quote_time=T - 31), XAU, [], INIT).reasons


def test_no_stop_and_wrong_side():
    assert "NO_STOP" in G.pre_trade(guard(), prop(stop=0.0), mkt(), XAU, [], INIT).reasons
    assert "STOP_WRONG_SIDE" in G.pre_trade(guard(), prop(stop=2001.0), mkt(), XAU, [], INIT).reasons
    s = G.SymbolFacts(**{**XAU.__dict__, "stops_level_points": 600})
    assert "STOP_INSIDE_BROKER_LEVEL" in G.pre_trade(guard(), prop(), mkt(), s, [], INIT).reasons


def test_entries_per_day_and_spacing():
    g = guard()
    day0 = tu.prague_day_start(T)
    g.st.entries = [day0 + 3600, day0 + 7200, day0 + 10800]
    assert "MAX_ENTRIES_DAY" in G.pre_trade(g, prop(), mkt(), XAU, [], INIT).reasons
    g2 = guard()
    g2.st.entries = [T - 29 * 60]
    assert "ENTRY_SPACING" in G.pre_trade(g2, prop(), mkt(), XAU, [], INIT).reasons
    g3 = guard()
    g3.st.entries = [T - 30 * 60]
    assert "ENTRY_SPACING" not in G.pre_trade(g3, prop(), mkt(), XAU, [], INIT).reasons


def test_entries_yesterday_do_not_count():
    g = guard()
    y = tu.prague_day_start(T) - 3600
    g.st.entries = [y - 7200, y - 3600, y]
    assert "MAX_ENTRIES_DAY" not in G.pre_trade(g, prop(), mkt(), XAU, [], INIT).reasons


def _pos(**kw):
    d = dict(strategy="S2", side="BUY", entry=1999.0, price_now=2000.0, floating=100.0, worst_case_remaining=0.0)
    d.update(kw)
    return G.OpenPos(**d)


def test_position_rules():
    g2 = G.Guardian(G.Limits(initial_capital=INIT, max_positions=2))
    assert G.pre_trade(g2, prop(), mkt(), XAU, [_pos()], INIT).allowed
    assert "MAX_POSITIONS" in G.pre_trade(guard(), prop(), mkt(), XAU, [_pos()], INIT).reasons
    assert "OPPOSITE_POSITION" in G.pre_trade(g2, prop(), mkt(), XAU, [_pos(side="SELL")], INIT).reasons
    assert "SAME_STRATEGY_OPEN" in G.pre_trade(g2, prop(), mkt(), XAU, [_pos(strategy="S1")], INIT).reasons
    assert "FOREIGN_EXPOSURE" in G.pre_trade(g2, prop(), mkt(), XAU, [_pos(owned=False)], INIT).reasons


@pytest.mark.parametrize("kw", [dict(price_now=1998.0), dict(floating=-0.01), dict(price_now=float("nan")),
                                dict(floating=50.0, price_now=1998.9)])
def test_adding_to_loser_blocked(kw):
    g2 = G.Guardian(G.Limits(initial_capital=INIT, max_positions=2))
    assert "ADD_TO_LOSER" in G.pre_trade(g2, prop(), mkt(), XAU, [_pos(**kw)], INIT).reasons


def test_headroom_and_open_risk():
    # equity just above the daily stop: new worst case pushes below it
    g = guard()
    v = G.pre_trade(g, prop(), mkt(equity=97_050.0), XAU, [], 100_000.0)
    assert "HEADROOM_DAILY" in v.reasons
    v = G.pre_trade(guard(), prop(), mkt(), XAU, [_pos(worst_case_remaining=450.0)],
                    INIT) if False else None
    g2 = G.Guardian(G.Limits(initial_capital=INIT, max_positions=2))
    v = G.pre_trade(g2, prop(), mkt(), XAU, [_pos(worst_case_remaining=450.0)], INIT)
    assert "OPEN_RISK_CAP" in v.reasons


def test_margin_both_ways():
    assert "MARGIN_INSUFFICIENT" in G.pre_trade(guard(), prop(), mkt(free_margin=1_000.0), XAU, [], INIT).reasons
    sell = prop(side="SELL", entry=2000.0, stop=2005.0, target=1990.0)
    assert "MARGIN_INSUFFICIENT" in G.pre_trade(guard(), sell, mkt(free_margin=1_000.0), XAU, [], INIT).reasons
    assert G.pre_trade(guard(), sell, mkt(), XAU, [], INIT).allowed


def test_duplicate_and_expired_proposal():
    g = guard()
    g.record_entry(T - 3600, "p1")
    assert "DUPLICATE_PROPOSAL" in G.pre_trade(g, prop(), mkt(), XAU, [], INIT).reasons
    assert "PROPOSAL_EXPIRED" in G.pre_trade(guard(), prop(expires=T - 1), mkt(), XAU, [], INIT).reasons


def test_nonfinite_inputs_block():
    assert G.pre_trade(guard(), prop(entry=float("inf")), mkt(), XAU, [], INIT).reasons == ("NONFINITE_INPUT",)


def test_weekend_windows():
    fri = tu.utc(2026, 12, 18, 20, 30)       # Friday 15:30 New York (EST): 90 min before close
    p = prop(time=fri, expires=fri + 900, planned_exit_by=fri + 600)
    v = G.pre_trade(guard(), p, mkt(quote_time=fri), XAU, [], INIT)
    assert "WEEKEND_PRE_CLOSE" in v.reasons
    sun = tu.utc(2026, 12, 20, 23, 30)       # Sunday 18:30 New York: 30 min after reopen
    p = prop(time=sun, expires=sun + 900, planned_exit_by=sun + 3600)
    assert "WEEKEND_POST_REOPEN" in G.pre_trade(guard(), p, mkt(quote_time=sun), XAU, [], INIT).reasons
    thu = tu.utc(2026, 12, 17, 14, 0)
    p = prop(time=thu, expires=thu + 900, planned_exit_by=thu + 40 * 3600)   # would hold over the weekend
    assert "WEEKEND_HOLD_GAP_UNKNOWN" in G.pre_trade(guard(), p, mkt(quote_time=thu), XAU, [], INIT).reasons


def test_us_dst_weekly_close():
    # summer: Friday 17:00 EDT = 21:00 UTC ; winter: 22:00 UTC
    assert tu.weekly_close_utc(tu.utc(2026, 7, 15)) == tu.utc(2026, 7, 17, 21, 0)
    assert tu.weekly_close_utc(tu.utc(2026, 12, 16)) == tu.utc(2026, 12, 18, 22, 0)
    # the EU/US mismatch week: 2027-03-19 (US already on summer time, Prague not)
    assert tu.weekly_close_utc(tu.utc(2027, 3, 17)) == tu.utc(2027, 3, 19, 21, 0)
    assert tu.prague_offset(tu.utc(2027, 3, 19, 12)) == 3600


# ---- states and latches ----------------------------------------------------------------------
def test_state_machine_levels():
    g = guard()
    assert g.on_equity(T, 99_500.0, INIT) == "NORMAL"
    assert g.on_equity(T, 98_000.0, INIT) == "RESTRICTED"
    assert g.on_equity(T, 97_000.0, INIT) == "HALTED_DAY"
    assert g.st.halted_day_until == tu.prague_day_end(T)
    nxt = tu.prague_day_end(T) + 60
    assert g.state(nxt) == "NORMAL"
    g2 = guard()
    assert g2.on_equity(T, 92_999.0, 94_000.0) == "HALTED_TOTAL"
    assert g2.state(T + 10 * 86400) == "HALTED_TOTAL"            # manual reset only
    with pytest.raises(ValueError):
        g2.reset_manual("", "x", T)
    g2.reset_manual("Omar", "test", T)
    assert g2.state(T) == "NORMAL"


def test_restricted_forces_minimum_risk():
    v = G.pre_trade(guard(), prop(risk_pct=0.2), mkt(equity=97_900.0), XAU, [], INIT)
    assert "RISK_PCT_INVALID" in v.reasons


def test_equity_minimum_logged_per_prague_day():
    g = guard()
    for e in (100_000, 99_100, 99_700):
        g.on_equity(T, float(e), INIT)
    assert g.st.equity_min_by_day[tu.prague_date(T)] == 99_100


def test_kill_switch_blocks_and_persists():
    g = guard()
    g.kill(T, "manual")
    s = g.st.dumps()
    g2 = G.Guardian(g.lim, G.GuardianState.loads(s))
    assert "KILLED" in G.pre_trade(g2, prop(), mkt(), XAU, [], INIT).reasons


def test_corrupt_state_is_detected_not_reset():
    g = guard()
    g.st.streak = 2
    s = json.loads(g.st.dumps())
    s["state"]["streak"] = 0
    with pytest.raises(ValueError):
        G.GuardianState.loads(json.dumps(s))


@pytest.mark.parametrize("field,value", [("halted_total", True), ("halted_day_until", T + 3600),
                                         ("streak_latch_until", T + 3600), ("manual_entry_block", True),
                                         ("killed", True)])
def test_every_latch_survives_restart(field, value):
    g = guard()
    setattr(g.st, field, value)
    g2 = G.Guardian(g.lim, G.GuardianState.loads(g.st.dumps()))
    assert not G.pre_trade(g2, prop(), mkt(), XAU, [], INIT).allowed


# ---- loss streak -----------------------------------------------------------------------------
def test_one_cent_loss_counts_breakeven_resets():
    assert G.is_loss(-0.01) and not G.is_loss(0.0) and not G.is_loss(-0.004)
    g = guard()
    g.on_position_completed(T, -0.01)
    g.on_position_completed(T + 60, 0.0)          # break-even ends the streak
    g.on_position_completed(T + 120, -5.0)
    assert g.st.streak == 1 and g.st.streak_latch_until == 0


def test_two_losses_latch_until_next_prague_day_even_after_a_win():
    g = guard()
    g.on_position_completed(T, -10.0)
    g.on_position_completed(T + 60, -10.0)
    assert g.st.streak_latch_until == tu.prague_day_end(T)
    g.on_position_completed(T + 120, +50.0)        # another position closes in profit
    assert "LOSS_STREAK_LATCH" in G.pre_trade(g, prop(time=T + 3600, expires=T + 4000), mkt(quote_time=T + 3600),
                                               XAU, [], INIT).reasons
    t2 = tu.prague_day_end(T) + 6 * 3600
    assert "LOSS_STREAK_LATCH" not in G.pre_trade(g, prop(time=t2, expires=t2 + 900, planned_exit_by=t2 + 3600),
                                                   mkt(quote_time=t2), XAU, [], INIT).reasons


def test_streak_carries_across_midnight_and_third_loss_reblocks():
    g = guard()
    late = tu.prague_day_end(T) - 600
    g.on_position_completed(late - 60, -1.0)
    g.on_position_completed(late, -1.0)              # latch for the rest of day 1
    nextday = tu.prague_day_end(T) + 3600
    assert g.st.streak_latch_until <= nextday
    g.on_position_completed(nextday, -1.0)           # third loss in a row, on day 2
    assert g.st.streak == 3 and g.st.streak_latch_until == tu.prague_day_end(nextday)


def test_partial_closes_grouped_exactly_once():
    led = G.PositionLedger()
    assert led.apply("d1", "P", T, 0.2, 0, -1.0) == (True, None)          # open + commission
    assert led.apply("d2", "P", T + 60, 0, 0.1, +3.0) == (True, None)     # partial close
    assert led.apply("d2", "P", T + 60, 0, 0.1, +3.0) == (False, None)    # duplicate event
    applied, net = led.apply("d3", "P", T + 120, 0, 0.1, -2.01)
    assert applied and net == -0.01                                      # one-cent net loss
    assert len(led.completed) == 1


def test_out_of_order_partial_close_events():
    led = G.PositionLedger()
    led.apply("d1", "P", T, 0.2, 0, -1.0)
    led.apply("d3", "P", T + 120, 0, 0.1, 2.0)
    _, net = led.apply("d2", "P", T + 60, 0, 0.1, 1.0)
    assert net == 2.0


# ---- ledger day-start balance --------------------------------------------------------------
def _ledger():
    d0 = tu.utc(2026, 12, 14, 9)
    return [G.LedgerDeal("dep", d0, INIT, kind="DEPOSIT"),
            G.LedgerDeal("a", d0 + 3600, -120.0, "P1"),
            G.LedgerDeal("b", tu.utc(2026, 12, 16, 10), 300.0, "P2")]


def test_day_start_restored_and_verified():
    v, why = G.day_start_balance(_ledger(), T, INIT + 180.0, INIT)
    assert why == "OK" and v == INIT - 120.0


def test_day_start_first_day_is_initial_capital():
    d0 = tu.utc(2026, 12, 14, 9)
    v, why = G.day_start_balance(_ledger()[:2], d0 + 7200, INIT - 120.0, INIT)
    assert v == INIT and why.startswith("OK")


@pytest.mark.parametrize("mutate,code", [
    (lambda l: l[:-1], "LEDGER_MISMATCH"),                     # missing history vs current balance
    (lambda l: l + [l[1]], "LEDGER_MISMATCH"),                 # duplicate deal
    (lambda l: [], "MISSING_FACT"),
    (lambda l: l[1:], "MISSING_FACT"),                         # no deposit
])
def test_day_start_fail_closed(mutate, code):
    v, why = G.day_start_balance(mutate(_ledger()), T, INIT + 180.0, INIT)
    assert v is None and why.startswith(code)


def test_day_start_dst_boundary():
    # Prague spring-forward 2027-03-28: day starts at 23:00 UTC on 27th, next at 22:00 UTC on 28th
    assert tu.prague_day_start(tu.utc(2027, 3, 28, 12)) == tu.utc(2027, 3, 27, 23)
    assert tu.prague_day_end(tu.utc(2027, 3, 28, 12)) == tu.utc(2027, 3, 28, 22)


# ---- alerts ------------------------------------------------------------------------------------
def test_alert_dedup_and_severity():
    g = guard()
    assert g.alert(T, "RISK", "x", 2, "a")
    assert not g.alert(T + 60, "RISK", "x", 2, "a")
    assert g.alert(T + 120, "RISK", "x", 3, "worse")
    assert g.alert(T + 2000, "RISK", "x", 3, "after cooldown")
