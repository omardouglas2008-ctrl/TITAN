"""$10k FTMO US Free Trial profile (Omar 2026-12-15) and the git-ignored account identity file."""
import copy
import json
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5, deal
from test_instrument_identity import PIN, SIM_INFO, T0
from titan.common.config import (ACCOUNT_KEYS, ConfigError, apply_account_file, default_account_file,
                                 load_risk_config, parse_risk_config)
from titan.common.health import evaluate_health
from titan.common.models import HealthState
from titan.data.mt5_connector import MT5Connector

CONFIG = Path(__file__).resolve().parents[2] / "config"
TRIAL = CONFIG / "ftmo_us_free_trial_2step_swing_10k.json"
BIG = CONFIG / "ftmo_2step_swing_100k.json"
RAW = json.loads(TRIAL.read_text(encoding="utf-8"))
IDENTITY = {"expected_server": "OANDA-Demo-1", "expected_login": 123456,
            "identity_verified_by": "Omar", "identity_source": "fixture",
            "server_utc_offset_s": 7200}


def acct_file(**over):
    return {"profile": RAW["profile"], "account": {**IDENTITY, **over}}


def write_pair(tmp_path, override=None):
    cfg = tmp_path / TRIAL.name
    cfg.write_text(TRIAL.read_text(encoding="utf-8"), encoding="utf-8")
    acc = default_account_file(cfg)
    acc.parent.mkdir()
    acc.write_text(json.dumps(override or acct_file()), encoding="utf-8")
    return cfg, acc


# ---------- the profile itself ----------

def test_trial_profile_loads_with_10k_floors():
    cfg = load_risk_config(TRIAL)
    assert cfg.initial_capital == 10000.0
    assert cfg.total_loss_floor == pytest.approx(9000.0)        # FTMO static Max Loss
    assert cfg.internal_total_floor == pytest.approx(9300.0)    # TITAN stops 3% earlier
    assert cfg.daily_floor(10000.0) == pytest.approx(9500.0)
    assert cfg.internal_daily_floor(10000.0) == pytest.approx(9700.0)
    assert cfg.live_trading_enabled is False and not cfg.account_confirmed


def test_trial_profile_keeps_every_approved_limit():
    big = json.loads(BIG.read_text(encoding="utf-8"))
    assert RAW["internal"] == big["internal"]
    for k in ("max_daily_loss_pct_of_initial", "max_loss_pct_of_initial", "max_loss_type",
              "daily_reset_timezone", "daily_reset_basis", "currency"):
        assert RAW["ftmo"][k] == big["ftmo"][k], k
    assert RAW["payout_planning"]["influences_trading"] is False
    assert RAW["payout_planning"]["challenge_reserve"]["auto_purchase"] is False


def test_trial_profile_commits_no_identity():
    assert all(RAW["account"][k] is None for k in ACCOUNT_KEYS)


def test_trial_profile_pins_the_real_xauusd_sim():
    inst = RAW["instrument"]
    assert inst["symbol"] == "XAUUSD.sim" and inst["allow_usd_base_currency"] is True
    assert inst["expected_spec"] == PIN                       # values read from Omar's terminal
    terms = inst["broker_terms"]                                # FTMO's own card, 2026-12-16
    assert inst["expected_spec"]["volume_max"] == terms["max_volume_per_trade_lots"]


def test_trial_product_confirmed_by_omar():
    prod = RAW["product"]
    assert prod["type"] == "FREE_TRIAL" and prod["challenge"] == "2-Step"
    assert prod["challenge_status"] == "CONFIRMED" and prod["confirmed_by"] == "Omar"


def test_trial_objectives_match_ftmo_us_2step_free_trial():
    """ftmo.oanda.com, 2026-12-16: Challenge objectives with target 5% and 2 minimum days."""
    f = RAW["ftmo"]
    assert f["initial_capital"] == 10000.0 and f["currency"] == "USD"
    assert f["profit_target_pct"]["free_trial"] == 5.0
    assert f["max_daily_loss_pct_of_initial"] == 5.0
    assert f["daily_reset_timezone"] == "Europe/Prague"
    assert f["daily_reset_basis"] == "balance_at_midnight"
    assert f["daily_loss_first_day_basis"] == "initial_capital"
    assert f["max_loss_pct_of_initial"] == 10.0 and f["max_loss_type"] == "static"
    assert set(f["equity_includes"]) == {"floating_pl", "swaps", "commissions"}
    assert f["min_trading_days"] == 2
    assert RAW["product"]["duration_days"] == 14


def test_trial_and_100k_profiles_stay_separate():
    big = json.loads(BIG.read_text(encoding="utf-8"))
    assert big["profile"] == "FTMO_2STEP_SWING_100K" and big["ftmo"]["initial_capital"] == 100000.0
    assert big["ftmo"]["profit_target_pct"] == {"challenge": 10.0, "verification": 5.0}
    assert big["ftmo"]["min_trading_days"] == 4
    assert RAW["profile"] != big["profile"]
    assert default_account_file(TRIAL) != default_account_file(BIG)


def test_shared_account_policy_is_recorded_and_not_yet_approved():
    shared = RAW["shared_account"]
    assert any("NasdaqDay" in e for e in shared["other_eas_on_account"])
    assert shared["policy_status"] == "PROPOSED"
    assert (CONFIG.parent / shared["policy"]).is_file()
    assert RAW["live_trading_enabled"] is False


# ---------- account identity file ----------

def test_default_account_file_location():
    assert default_account_file(TRIAL) == CONFIG / "local" / (
        "ftmo_us_free_trial_2step_swing_10k.account.json")


def test_account_file_confirms_identity(tmp_path):
    cfg_path, acc = write_pair(tmp_path)
    cfg = load_risk_config(cfg_path, acc)
    assert cfg.account_confirmed and cfg.expected_login == 123456
    assert cfg.identity_verified_by == "Omar" and cfg.server_utc_offset_s == 7200
    assert cfg.instrument_symbol == "XAUUSD.sim"               # instrument still from the profile


@pytest.mark.parametrize("override,msg", [
    ({"profile": RAW["profile"], "account": IDENTITY, "internal": {"daily_loss_stop_pct": 4.9}},
     "only 'profile' and 'account'"),
    ({"profile": RAW["profile"], "account": IDENTITY, "live_trading_enabled": True},
     "only 'profile' and 'account'"),
    ({"profile": RAW["profile"], "account": IDENTITY, "instrument": {"symbol": "XAUUSD"}},
     "only 'profile' and 'account'"),
    ({"profile": "FTMO_2STEP_SWING_100K", "account": IDENTITY}, "is for profile"),
    ({"profile": RAW["profile"], "account": {**IDENTITY, "expected_spec": {}}}, "unknown account fields"),
    ({"profile": RAW["profile"], "account": {k: v for k, v in IDENTITY.items()
                                              if k != "identity_source"}}, "missing account fields"),
    ([IDENTITY], "must be a JSON object"),
])
def test_account_file_cannot_change_anything_else(override, msg):
    with pytest.raises(ConfigError, match=msg):
        apply_account_file(RAW, override)


@pytest.mark.parametrize("over,msg", [
    ({"expected_login": "123456"}, "positive integer"),
    ({"expected_login": 0}, "positive integer"),
    ({"identity_verified_by": None}, "identity_verified_by"),
    ({"identity_source": ""}, "identity_source"),
    ({"server_utc_offset_s": 3600 * 2 + 1}, "quarter-hours"),
    ({"expected_server": None}, "set together"),
])
def test_account_file_values_still_validated(over, msg):
    with pytest.raises(ConfigError, match=msg):
        parse_risk_config(apply_account_file(RAW, acct_file(**over)))


def test_identity_in_two_places_is_refused():
    raw = copy.deepcopy(RAW)
    raw["account"]["expected_login"] = 999
    with pytest.raises(ConfigError, match="both the profile and"):
        apply_account_file(raw, acct_file())


def test_account_file_does_not_mutate_profile():
    before = copy.deepcopy(RAW)
    apply_account_file(RAW, acct_file())
    assert RAW == before


# ---------- health on the 10k profile ----------

def _sim_fake(balance):
    names = ("XAUUSD.sim", "US100.sim")
    return FakeMT5(symbols=names, symbol_currencies={n: ("USD", "USD") for n in names},
                   spec_overrides=SIM_INFO, server="OANDA-Demo-1", tick_time_msc=T0 + 7200_000,
                   balance=balance, equity=balance)


def _health(balance):
    cfg = parse_risk_config(apply_account_file(RAW, acct_file()))
    c = MT5Connector(_sim_fake(balance))
    c.connect()
    acc = c.account()
    spec = c.validated_symbol_spec(c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True), "USD",
                                   cfg.instrument_expected_spec)
    return evaluate_health(cfg=cfg, terminal_connected=True, account=acc, spec=spec,
                           tick=c.last_tick("XAUUSD.sim"), now_ms=T0 + 2000, db_ok=True)


def test_health_ok_on_trial_sized_balance():
    rep = _health(9578.04)                                   # balance seen 2026-12-15
    assert rep.state is HealthState.OK, rep.reasons


@pytest.mark.parametrize("balance", [100000.0, 9000.0, 8500.0, 15000.01])
def test_health_blocks_wrong_account_size(balance):
    rep = _health(balance)
    assert rep.state is HealthState.BLOCKED and rep.checks["account_size_matches"] is False


# ---------- titan.detect picks up the local file ----------

def _fresh(**kw):
    import time
    names = ("XAUUSD.sim", "US100.sim")
    return FakeMT5(symbols=names, symbol_currencies={n: ("USD", "USD") for n in names},
                   spec_overrides=SIM_INFO, server="OANDA-Demo-1",
                   balance=9578.04, equity=9578.04,
                   tick_time_msc=int(time.time() * 1000) + 7200_000, **kw)


def test_detect_uses_local_account_file(monkeypatch, tmp_path, capsys):
    from titan import detect
    cfg_path, acc = write_pair(tmp_path)
    fake = _fresh(deals=[deal(1, 0, 1_765_000_000, type=2, profit=10000.0),
                         deal(2, 5, 1_765_100_000, entry=1, profit=-421.96)])
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    assert detect.main(["--config", str(cfg_path), "--db", str(tmp_path / "t.db")]) == 0
    out = capsys.readouterr().out
    assert f"Account identity file: {acc}" in out
    assert "matches the account confirmed by Omar" in out and "Symbol verdict: ACCEPTED" in out
    from titan import codegen        # same fingerprint the EA compiles in (Package 1)
    assert f"Instrument pin: XAUUSD.sim sha256 {codegen.pin_sha256(codegen.profile_pin())}" in out
    assert fake.trading_calls == []


def test_detect_without_local_file_stays_blocked(monkeypatch, tmp_path, capsys):
    from titan import detect
    cfg_path = tmp_path / TRIAL.name
    cfg_path.write_text(TRIAL.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(_fresh()))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    assert detect.main(["--config", str(cfg_path), "--db", str(tmp_path / "t.db")]) == 1
    out = capsys.readouterr().out
    assert "none (identity unverified)" in out and "Account identity: UNVERIFIED" in out


def test_detect_refuses_a_bad_local_file(monkeypatch, tmp_path):
    from titan import detect
    cfg_path, _ = write_pair(tmp_path, {"profile": RAW["profile"], "account": IDENTITY,
                                        "internal": {"daily_loss_stop_pct": 4.9}})
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(_fresh()))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    assert detect.main(["--config", str(cfg_path), "--db", str(tmp_path / "t.db")]) == 3


def test_detect_wrong_login_is_blocked(monkeypatch, tmp_path, capsys):
    from titan import detect
    cfg_path, _ = write_pair(tmp_path, acct_file(expected_login=654321))   # e.g. a new trial
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(_fresh()))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    assert detect.main(["--config", str(cfg_path), "--db", str(tmp_path / "t.db")]) == 1
    assert "DIFFERENT from the confirmed FTMO account" in capsys.readouterr().out
