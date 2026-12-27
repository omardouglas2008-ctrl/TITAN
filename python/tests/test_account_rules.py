"""Account-size recognition and FTMO rule sets (shared cases with AccountRules.mqh)."""
import json
from pathlib import Path

import pytest

from titan.common.account_rules import (APPROVED_DAILY_RESTRICT_PCT, APPROVED_DAILY_STOP_PCT,
                                        RULE_SETS, LedgerEntry, recognise, rule_set)
from titan.engine.guardian import Limits

CASES = json.loads((Path(__file__).parent / "fixtures" / "account_cases.json").read_text("utf-8"))


@pytest.mark.parametrize("c", CASES["recognise"], ids=lambda c: c["label"])
def test_recognition(c):
    r = recognise([LedgerEntry(k, a) for k, a in c["entries"]], currency=c["currency"],
                  balance=c["balance"], profile_size=c["profile"])
    assert (r.size or 0, list(r.reasons)) == (c["size"] or 0, c["reasons"])


def test_every_ftmo_size_is_recognised_even_in_drawdown():
    for size in (10_000, 25_000, 50_000, 100_000, 200_000):
        r = recognise([LedgerEntry("BALANCE", size), LedgerEntry("TRADE", -0.06 * size)],
                      currency="USD", balance=0.94 * size, profile_size=size)
        assert r.ok and r.size == size


@pytest.mark.parametrize("rs", RULE_SETS.values(), ids=lambda r: r.name)
def test_own_daily_levels_never_exceed_the_approved_ones_and_stay_inside_ftmo(rs):
    assert rs.daily_restrict_pct <= APPROVED_DAILY_RESTRICT_PCT
    assert rs.daily_restrict_pct < rs.daily_stop_pct <= APPROVED_DAILY_STOP_PCT
    assert rs.daily_stop_pct <= 0.6 * rs.daily_loss_pct + 1e-9
    Limits(initial_capital=100_000, daily_restrict_pct=rs.daily_restrict_pct, daily_stop_pct=rs.daily_stop_pct,
           firm_daily_pct=rs.daily_loss_pct)


def test_unconfirmed_gets_the_strictest_set():
    for name in (None, "", "UNCONFIRMED", "standard", "SWING"):
        assert rule_set(name).daily_loss_pct == 3.0


def test_guardian_refuses_a_daily_stop_with_no_buffer():
    """TITAN's normal 3% stop equals FTMO's limit on a 3% account: it would be no protection."""
    with pytest.raises(ValueError):
        Limits(initial_capital=100_000, firm_daily_pct=3.0)
