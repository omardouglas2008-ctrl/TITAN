import copy
import json
import sqlite3
from pathlib import Path

import pytest

from titan.common.config import ConfigError, parse_risk_config
from titan.research.reserve import ApprovalRequired, ReservePolicy, contribution, withdrawal
from titan.storage import db as dbmod

CFG = json.loads((Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json")
                 .read_text(encoding="utf-8"))
P = ReservePolicy(challenge_fee=600.0)        # example fee only; real fee entered by Omar


def test_target_is_fee_plus_25_percent():
    assert P.target == 750.0
    assert ReservePolicy().target is None


def test_fifty_percent_below_target():
    assert contribution(P, 1000, reserve_balance=0) == 500.0


def test_payout_crossing_target_is_split():
    # needs 250 to reach 750: uses 500 of payout at 50%, remaining 500 at 25% = 125
    assert contribution(P, 1000, reserve_balance=500) == 375.0


def test_twenty_five_percent_after_target():
    assert contribution(P, 1000, reserve_balance=750) == 250.0
    assert contribution(P, 1000, reserve_balance=900) == 250.0


def test_unknown_fee_keeps_fifty_percent():
    assert contribution(ReservePolicy(), 1000, reserve_balance=5000) == 500.0


def test_back_to_fifty_after_fee_rise():
    # fee rises to 800 -> target 1000; balance 750 is below it again, so 50% applies until 1000
    assert contribution(ReservePolicy(challenge_fee=800.0), 400, reserve_balance=750) == 200.0
    assert contribution(ReservePolicy(challenge_fee=800.0), 1000, reserve_balance=750) == 375.0


def test_zero_payout_contributes_nothing_and_negative_rejected():
    assert contribution(P, 0, 0) == 0.0
    with pytest.raises(ValueError):
        contribution(P, -10, 0)


def test_withdrawal_needs_omar():
    with pytest.raises(ApprovalRequired):
        withdrawal(600, 900, approved_by=None)
    with pytest.raises(ApprovalRequired):
        withdrawal(600, 900, approved_by="claude")
    assert withdrawal(600, 900, approved_by="Omar") == 300.0
    with pytest.raises(ValueError):
        withdrawal(1000, 900, approved_by="Omar")


def test_config_forbids_auto_purchase():
    bad = copy.deepcopy(CFG)
    bad["payout_planning"]["challenge_reserve"]["auto_purchase"] = True
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


def test_ledger_rejects_unpaid_or_simulated_money(tmp_path):
    conn = dbmod.connect(tmp_path / "t.db")
    with conn:
        conn.execute("INSERT INTO reward_periods(id, account_login, period_start_utc, gross_profit_usd,"
                     " estimated_payout_usd, actual_payout_usd, status) VALUES"
                     " (1, 1, '2027-01-01', 1300, 1040, NULL, 'OPEN'),"
                     " (2, 1, '2027-01-15', 1300, 1040, 1040, 'PAID')")
    ins = "INSERT INTO reserve_ledger(ts_utc, kind, amount_usd, reward_period_id, approved_by) VALUES (?,?,?,?,?)"
    with pytest.raises(sqlite3.IntegrityError):          # estimated only, not paid
        with conn:
            conn.execute(ins, ("t", "CONTRIBUTION", 520, 1, None))
    with pytest.raises(sqlite3.IntegrityError):          # withdrawal without approval
        with conn:
            conn.execute(ins, ("t", "WITHDRAWAL", 100, None, None))
    with conn:
        conn.execute(ins, ("t", "CONTRIBUTION", 520, 2, None))
        conn.execute(ins, ("t", "WITHDRAWAL", 100, None, "Omar"))
    assert conn.execute("SELECT COUNT(*) FROM reserve_ledger").fetchone()[0] == 2


def test_configured_provisional_fee_gives_omars_target():
    r = CFG["payout_planning"]["challenge_reserve"]
    assert (r["challenge_fee_amount"], r["challenge_fee_currency"], r["challenge_fee_status"]) == \
        (619.0, "USD", "PROVISIONAL")
    pol = ReservePolicy(initial_rate=r["initial_rate"], reduced_rate=r["reduced_rate"],
                        target_buffer=r["target_buffer"], challenge_fee=r["challenge_fee_amount"])
    assert pol.target == 773.75
