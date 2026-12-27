"""$100k FTMO 2-Step Swing profile, prepared for verification (Omar 2026-12-16).

Omar's conditions: verify the actual gold symbol, leverage, margin and every broker spec on the
new terminal; never reuse the trial's identity or its XAUUSD.sim spec; keep the profile separate
from the trial's; fresh identity verification and exclusivity audit; limits unchanged; live off.
"""
import copy
import json
import time
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5
from test_instrument_identity import PIN, SIM_INFO
from titan.common.config import (ACCOUNT_KEYS, VERIFICATION_ITEMS, ConfigError, apply_account_file,
                                 default_account_file, load_risk_config, parse_risk_config)
from titan.common.health import evaluate_health
from titan.common.models import HealthState
from titan.data.mt5_connector import MT5Connector, MT5Unavailable

CONFIG = Path(__file__).resolve().parents[2] / "config"
BIG = CONFIG / "ftmo_2step_swing_100k.json"
TRIAL = CONFIG / "ftmo_us_free_trial_2step_swing_10k.json"
RAW = json.loads(BIG.read_text(encoding="utf-8"))
TRIAL_RAW = json.loads(TRIAL.read_text(encoding="utf-8"))
IDENTITY = {"expected_server": "FTMO-Demo", "expected_login": 123456,
            "identity_verified_by": "Omar", "identity_source": "fixture",
            "server_utc_offset_s": 7200}
# A standard gold symbol as a new broker might list it (values are a fixture, not a real broker's).
STD_PIN = {"name": "XAUUSD", "description": "Gold vs US Dollar", "path": "Metals\\XAUUSD",
           "currency_base": "XAU", "currency_profit": "USD", "currency_margin": "XAU",
           "calc_mode": 2, "contract_size": 100.0, "digits": 2, "point": 0.01, "tick_size": 0.01,
           "volume_min": 0.01, "volume_step": 0.01, "volume_max": 50.0}


def verified_raw(**inst):
    """What the profile would look like once Omar has confirmed every item (fixture only)."""
    raw = copy.deepcopy(RAW)
    raw["instrument"].update({"symbol": "XAUUSD", "expected_spec": STD_PIN, **inst})
    raw["verification"]["items"] = {k: "VERIFIED" for k in VERIFICATION_ITEMS}
    raw["verification"]["status"] = "VERIFIED"
    raw["ftmo"]["rule_set"] = "STANDARD"
    return raw


def with_identity(raw, **over):
    return apply_account_file(raw, {"profile": raw["profile"], "account": {**IDENTITY, **over}})


def fresh_terminal(**kw):
    kw.setdefault("tick_time_msc", int(time.time() * 1000) + 7200_000)
    return FakeMT5(**kw)


def health(raw, fake=None):
    cfg = parse_risk_config(raw)
    c = MT5Connector(fake or fresh_terminal())
    c.connect()
    sym = c.find_gold_symbol(cfg.instrument_symbol)
    spec = c.symbol_spec(sym)
    return evaluate_health(cfg=cfg, terminal_connected=True, account=c.account(), spec=spec,
                           tick=c.last_tick(sym), now_ms=int(time.time() * 1000), db_ok=True)


# ---------- the profile as committed ----------

def test_profile_is_the_100k_2step_swing_challenge():
    """ftmo.com / ftmo.oanda.com 2-Step objectives, re-read 2026-12-16."""
    cfg = load_risk_config(BIG)
    assert cfg.profile == "FTMO_2STEP_SWING_100K" and cfg.initial_capital == 100000.0
    f = RAW["ftmo"]
    assert f["profit_target_pct"] == {"challenge": 10.0, "verification": 5.0}
    assert f["max_daily_loss_pct_of_initial"] == 5.0 and f["daily_reset_timezone"] == "Europe/Prague"
    assert f["max_loss_pct_of_initial"] == 10.0 and f["max_loss_type"] == "static"
    assert f["min_trading_days"] == 4 and f["time_limit"] is None
    assert cfg.total_loss_floor == pytest.approx(90000.0)
    assert cfg.daily_floor(100000.0) == pytest.approx(95000.0)
    p = RAW["product"]
    assert (p["challenge"], p["account_type"], p["status"]) == ("2-Step", "Swing", "AWAITING_ACCOUNT")
    assert p["provider"] is None                              # read from the new account, not assumed


def test_limits_are_the_approved_ones_and_live_is_off():
    assert RAW["internal"] == TRIAL_RAW["internal"]           # same approved percentages
    cfg = load_risk_config(BIG)
    assert (cfg.daily_loss_restrict_pct, cfg.daily_loss_stop_pct) == (2.0, 3.0)
    assert (cfg.total_loss_restrict_pct, cfg.total_loss_stop_pct) == (5.0, 7.0)
    assert (cfg.risk_min_pct, cfg.risk_max_pct, cfg.risk_validated_max_pct) == (0.1, 0.25, 0.5)
    assert (cfg.max_open_risk_pct, cfg.max_open_risk_ceiling_pct, cfg.max_open_positions) == (0.5, 1.0, 2)
    assert cfg.live_trading_enabled is False and RAW["live_trading_enabled"] is False


def test_nothing_is_carried_over_from_the_trial():
    assert all(RAW["account"][k] is None for k in ACCOUNT_KEYS)          # fresh identity
    inst = RAW["instrument"]
    assert inst["symbol"] is None and inst["expected_spec"] is None      # no XAUUSD.sim pin
    assert inst["allow_usd_base_currency"] is False
    assert "evaluation" not in RAW and "shared_account" not in RAW
    assert default_account_file(BIG) != default_account_file(TRIAL)
    assert default_account_file(BIG).name == "ftmo_2step_swing_100k.account.json"


def test_expected_leverage_is_omars_nominal_1_to_30():
    assert load_risk_config(BIG).expected_leverage == 30


def test_verification_starts_pending_for_every_item():
    cfg = load_risk_config(BIG)
    assert cfg.verification_status == "PENDING"
    assert cfg.verification_pending == VERIFICATION_ITEMS
    assert set(RAW["verification"]["items"]) == {"account_identity", "server_utc_offset", "leverage",
                                                 "gold_symbol_spec", "margin", "exclusivity_audit",
                                                 "ftmo_rule_set"}


def test_trial_identity_file_is_refused_for_the_100k_profile():
    trial_file = {"profile": TRIAL_RAW["profile"], "account": IDENTITY}
    with pytest.raises(ConfigError, match="is for profile"):
        apply_account_file(RAW, trial_file)


# ---------- config validation ----------

@pytest.mark.parametrize("bad", [True, 0, -30, 1001, 30.0, "30"])
def test_expected_leverage_must_be_a_whole_ratio(bad):
    raw = copy.deepcopy(RAW)
    raw["account"]["expected_leverage"] = bad
    with pytest.raises(ConfigError, match="expected_leverage"):
        parse_risk_config(raw)


def test_verified_status_needs_every_item_verified():
    raw = verified_raw()
    raw["verification"]["items"]["margin"] = "PENDING"
    with pytest.raises(ConfigError, match="pending"):
        parse_risk_config(raw)


@pytest.mark.parametrize("mutate", [
    lambda v: v.update(status="DONE"),
    lambda v: v["items"].pop("exclusivity_audit"),
    lambda v: v["items"].update(extra="PENDING"),
    lambda v: v["items"].update(margin="OK"),
    lambda v: v.update(items=None),
])
def test_malformed_verification_block_is_refused(mutate):
    raw = copy.deepcopy(RAW)
    mutate(raw["verification"])
    with pytest.raises(ConfigError, match="verification"):
        parse_risk_config(raw)


def test_verified_profile_needs_a_pin_and_a_leverage():
    raw = verified_raw(symbol=None, expected_spec=None)
    with pytest.raises(ConfigError, match="pinned instrument"):
        parse_risk_config(raw)
    raw = verified_raw()
    raw["account"]["expected_leverage"] = None
    with pytest.raises(ConfigError, match="expected_leverage"):
        parse_risk_config(raw)


def test_profiles_without_a_verification_block_have_no_gate():
    cfg = load_risk_config(TRIAL)
    assert cfg.verification_status is None and cfg.expected_leverage is None


# ---------- health: fail closed until Omar has verified everything ----------

def test_pending_profile_blocks_even_with_identity_and_a_clean_terminal():
    raw = with_identity(copy.deepcopy(RAW))
    raw["instrument"].update({"symbol": "XAUUSD", "expected_spec": STD_PIN})  # pinned, not signed off
    rep = health(raw)
    assert rep.state is HealthState.BLOCKED
    assert rep.checks["account_verified"] is False
    assert any("verification not finished" in r and "exclusivity_audit" in r for r in rep.reasons)
    others = {k: v for k, v in rep.checks.items() if k != "account_verified"}
    assert all(others.values()), others                       # only the sign-off is missing


def test_fully_verified_profile_is_healthy():
    rep = health(with_identity(verified_raw()))
    assert rep.state is HealthState.OK, rep.reasons
    assert rep.checks["leverage_matches"] is True and rep.checks["account_verified"] is True


@pytest.mark.parametrize("leverage", [20, 100])
def test_other_leverage_than_expected_blocks(leverage):
    rep = health(with_identity(verified_raw()), fresh_terminal(leverage=leverage))
    assert rep.state is HealthState.BLOCKED and rep.checks["leverage_matches"] is False
    assert any(f"1:{leverage} differs from the expected 1:30" in r for r in rep.reasons)


def test_100k_profile_on_the_10k_trial_account_blocks():
    rep = health(with_identity(verified_raw()), fresh_terminal(balance=9578.04, equity=9578.04))
    assert rep.state is HealthState.BLOCKED and rep.checks["account_size_matches"] is False


def test_trial_xauusd_sim_is_not_accepted_without_a_pin_in_this_profile():
    names = ("XAUUSD.sim",)
    fake = fresh_terminal(symbols=names, symbol_currencies={n: ("USD", "USD") for n in names},
                          spec_overrides=SIM_INFO)
    c = MT5Connector(fake)
    c.connect()
    cfg = load_risk_config(BIG)
    with pytest.raises(MT5Unavailable):                       # nothing standard to auto-detect
        c.find_gold_symbol(cfg.instrument_symbol, allow_usd_base=cfg.instrument_allow_usd_base)
    with pytest.raises(MT5Unavailable, match="base currency USD"):
        c.find_gold_symbol("XAUUSD.sim", allow_usd_base=cfg.instrument_allow_usd_base)
    assert c.gold_named_symbols() == ["XAUUSD.sim"]


# ---------- codegen: no EA from an unverified account ----------

def test_codegen_refuses_the_pending_profile(tmp_path):
    from titan import codegen
    with pytest.raises(codegen.CodegenError, match="not VERIFIED"):
        codegen.profile_pin(BIG)
    assert codegen.main(["--profile", str(BIG), "--check"]) == 2


def test_codegen_builds_from_a_verified_profile(tmp_path):
    from titan import codegen
    p = tmp_path / "verified.json"
    p.write_text(json.dumps(verified_raw()), encoding="utf-8")
    pin = codegen.profile_pin(p)
    assert pin["symbol"] == "XAUUSD" and pin["profile"] == "FTMO_2STEP_SWING_100K"
    assert "TITAN_PIN_PROFILE \"FTMO_2STEP_SWING_100K\"" in codegen.render_pin(p)


def test_committed_ea_pin_is_still_the_trial_profile():
    from titan import codegen
    assert codegen.profile_pin()["profile"] == TRIAL_RAW["profile"]


# ---------- margin: read from the terminal, calculation only ----------

def test_margin_info_reads_leverage_stop_out_and_one_lot_margin():
    fake = fresh_terminal()                                   # 1:30 account, gold margin rate 1.5
    c = MT5Connector(fake)
    c.connect()
    m = c.margin_info("XAUUSD")
    assert m.account_leverage == 30 and m.stop_out_mode == "percent"
    assert (m.margin_call_level, m.stop_out_level) == (100.0, 50.0)
    assert m.margin_buy_1lot == pytest.approx(100 * 2650.35 / 30 * 1.5, abs=0.01)
    assert m.implied_leverage_buy == pytest.approx(20.0, rel=1e-3)
    assert m.implied_leverage_sell == pytest.approx(20.0, rel=1e-3)
    assert [r[:3] for r in fake.margin_requests] == [(0, "XAUUSD", 1.0), (1, "XAUUSD", 1.0)]
    assert fake.trading_calls == []


@pytest.mark.parametrize("fake_kw", [
    {"none_for": {"order_calc_margin"}},
    {"account_overrides": {"margin_so_mode": 7}},
    {"account_overrides": {"margin_so_so": float("nan")}},
    {"account_overrides": {"leverage": 0}},
    {"spec_overrides": {"margin_initial": -1.0}},
])
def test_unusable_margin_data_fails_closed(fake_kw):
    c = MT5Connector(fresh_terminal(**fake_kw))
    c.connect()
    with pytest.raises(MT5Unavailable, match="margin data"):
        c.margin_info("XAUUSD")


def test_order_send_and_order_check_stay_unreachable():
    c = MT5Connector(FakeMT5())
    for fn in ("order_send", "order_check", "order_send_async", "position_close"):
        with pytest.raises(PermissionError):
            getattr(c.mt5, fn)


# ---------- titan.detect against a new terminal ----------

def _detect(monkeypatch, tmp_path, fake, *args):
    from titan import detect
    cfg = tmp_path / BIG.name
    cfg.write_text(BIG.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    return detect.main(["--config", str(cfg), "--db", str(tmp_path / "t.db"), *args])


def test_detect_on_a_new_terminal_is_blocked_and_says_why(monkeypatch, tmp_path, capsys):
    fake = fresh_terminal()
    assert _detect(monkeypatch, tmp_path, fake) == 1
    out = capsys.readouterr().out
    assert "New-account verification: PENDING (pending: account_identity" in out
    assert "Leverage: 1:30 (expected 1:30 -> MATCH)" in out
    assert "Account identity: UNVERIFIED" in out and "Health: BLOCKED" in out
    assert fake.trading_calls == []


def test_detect_reports_a_leverage_mismatch(monkeypatch, tmp_path, capsys):
    assert _detect(monkeypatch, tmp_path, fresh_terminal(leverage=100)) == 1
    assert "Leverage: 1:100 (expected 1:30 -> MISMATCH)" in capsys.readouterr().out


def test_detect_lists_gold_named_symbols_when_none_is_standard(monkeypatch, tmp_path, capsys):
    names = ("XAUUSD.sim", "US100.sim")
    fake = fresh_terminal(symbols=names, symbol_currencies={n: ("USD", "USD") for n in names},
                          spec_overrides=SIM_INFO)
    assert _detect(monkeypatch, tmp_path, fake) == 2
    out = capsys.readouterr().out
    assert "Gold-named symbols on this terminal (inspect each with --inspect-symbol NAME): XAUUSD.sim" in out


def test_inspect_prints_spec_pin_block_and_margin(monkeypatch, tmp_path, capsys):
    fake = fresh_terminal()
    assert _detect(monkeypatch, tmp_path, fake, "--inspect-symbol", "XAUUSD") == 0
    out = capsys.readouterr().out
    assert "NOT an acceptance" in out and '"volume_max": 50.0' in out
    assert "=== Margin (read-only calculation, nothing sent): XAUUSD ===" in out
    assert "Account leverage: 1:30" in out and "leverage on this symbol 1:20.00" in out
    assert "Pin fingerprint if pinned unchanged in this profile:" in out
    assert fake.trading_calls == []


def test_inspect_without_margin_data_is_an_error(monkeypatch, tmp_path, capsys):
    fake = fresh_terminal(none_for={"order_calc_margin"})
    assert _detect(monkeypatch, tmp_path, fake, "--inspect-symbol", "XAUUSD") == 2
    assert "Margin: UNAVAILABLE" in capsys.readouterr().out


def test_inspect_sim_symbol_shows_usd_base_and_its_margin(monkeypatch, tmp_path, capsys):
    names = ("XAUUSD.sim",)
    fake = fresh_terminal(symbols=names, symbol_currencies={n: ("USD", "USD") for n in names},
                          spec_overrides=SIM_INFO)
    assert _detect(monkeypatch, tmp_path, fake, "--inspect-symbol", "XAUUSD.sim") == 0
    out = capsys.readouterr().out
    assert '"currency_base": "USD"' in out and json.dumps(PIN["path"])[1:-1] in out
    assert "=== Margin (read-only calculation, nothing sent): XAUUSD.sim ===" in out
    assert "leverage on this symbol 1:20.00" in out
