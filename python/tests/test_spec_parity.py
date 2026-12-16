"""Package 1 (approved 2026-12-16): XAUUSD.sim parity between Python and the MQL5 EA.

The shared cases live in tests/fixtures/spec_parity_cases.json. Python must return exactly the
expected codes here; `python -m titan.codegen` compiles the same cases and the profile's pin into
mql5/Include/TITAN/Generated/, and TITAN_UnitTests.mq5 checks the EA against them on Omar's PC.
"""
from __future__ import annotations

import inspect
import json
import re

import pytest

from titan import codegen
from titan.common.config import load_risk_config
from titan.common.models import (PINNED_SPEC_KEYS, SymbolSpec, instrument_pin_sha256, is_gold_name,
                                 usd_base_exception_applies)
from titan.data.mt5_connector import _GOLD_NAME

CASES = codegen.load_parity_cases()
SYMBOLSPEC_MQH = codegen.REPO / "mql5" / "Include" / "TITAN" / "Core" / "SymbolSpec.mqh"
# Codes only Python can produce: MT5 always reports a calc mode, and codegen refuses to compile
# an incomplete or unknown-field pin, so the EA never sees these states.
PYTHON_ONLY_CODES = {"calc_mode_missing", "pin_incomplete", "pin_unknown_field"}


@pytest.mark.parametrize("case", CASES, ids=[c["label"] for c in CASES])
def test_python_returns_exactly_the_shared_expected_codes(case):
    spec, expected = codegen.spec_for_case(case)
    assert spec.problem_codes(case["account_currency"], expected) == case["expect"]
    # Human-readable reasons stay one-to-one with the codes.
    assert len(spec.problems(case["account_currency"], expected)) == len(case["expect"])


def test_fixture_covers_every_pinned_field_and_both_outcomes():
    labels = " ".join(c["label"] for c in CASES)
    mismatch_codes = {code for c in CASES for code in c["expect"] if code.startswith("pin_mismatch_")}
    assert mismatch_codes == {f"pin_mismatch_{k}" for k in PINNED_SPEC_KEYS - {"name"}}
    assert any(c["expect"] == [] and c["pin"] for c in CASES)          # pinned sim accepted
    assert any(c["expect"] == ["base_currency_not_xau"] and c["pin"] is None for c in CASES)
    assert "silver" in labels


def test_profile_case_uses_the_real_trial_pin():
    pin = codegen.profile_pin()
    assert pin["profile"] == "FTMO_US_FREE_TRIAL_2STEP_SWING_10K"
    assert pin["symbol"] == "XAUUSD.sim" and pin["allow_usd_base_currency"] is True
    assert set(pin["expected_spec"]) == PINNED_SPEC_KEYS
    first = CASES[0]
    assert first["pin"]["expected_spec"] == pin["expected_spec"] and first["expect"] == []


@pytest.mark.parametrize("name,want", list(codegen.load_gold_names().items()))
def test_gold_names_shared_with_the_ea(name, want):
    assert is_gold_name(name) is want
    assert bool(_GOLD_NAME.match(name)) is want          # the connector uses the same rule


def test_gold_name_is_ascii_and_whole_string():
    assert not is_gold_name("XAUUSD\n")
    assert not is_gold_name("XAUUSD.K")             # Kelvin sign is not ASCII K
    assert not is_gold_name("XAUUSD.sim\n")


def test_usd_base_exception_needs_name_pin_and_flag():
    assert usd_base_exception_applies("XAUUSD.sim", "USD", "USD", "XAUUSD.sim", True)
    assert not usd_base_exception_applies("XAUUSD.sim", "USD", "USD", "XAUUSD.sim", False)
    assert not usd_base_exception_applies("XAUUSD.sim", "USD", "USD", None, True)
    assert not usd_base_exception_applies("XAUUSD.sim", "USD", "USD", "XAUUSD.r", True)
    assert not usd_base_exception_applies("XAUUSD.sim", "XAU", "USD", "XAUUSD.sim", True)
    assert not usd_base_exception_applies("XAUUSD.sim", "USD", "EUR", "XAUUSD.sim", True)
    assert not usd_base_exception_applies("GOLD.sim", "USD", "USD", "GOLD.sim", True)


# ---------- generated MQL5 files ----------

def test_generated_mql5_files_are_up_to_date():
    stale = [p.relative_to(codegen.REPO).as_posix() for p in codegen.stale_files()]
    assert stale == [], f"run `python -m titan.codegen` and commit: {stale}"


def _parse_pin_mqh(text: str) -> dict:
    out = {}
    for key, lit in re.findall(r"^\s*p\.(\w+)\s*=\s*(.+);$", text, re.MULTILINE):
        if lit.startswith('"'):
            out[key] = json.loads(lit)                  # MQL5 and JSON escape \\ and \" alike
        elif lit in ("true", "false"):
            out[key] = lit == "true"
        else:
            out[key] = float(lit) if any(ch in lit for ch in ".e") else int(lit)
    return out


def test_compiled_pin_holds_exactly_the_profile_pin():
    """Read the generated MQL5 back (not codegen's own data) and compare field by field."""
    parsed = _parse_pin_mqh(codegen.PIN_FILE.read_text(encoding="utf-8"))
    pin = codegen.profile_pin()
    spec = pin["expected_spec"]
    assert parsed.pop("enabled") is True
    assert parsed.pop("allow_usd_base") is pin["allow_usd_base_currency"]
    assert parsed.pop("profile") == pin["profile"]
    assert parsed.pop("sha256") == codegen.pin_sha256(pin)
    assert set(parsed) == PINNED_SPEC_KEYS
    for key in PINNED_SPEC_KEYS:
        assert parsed[key] == spec[key] and type(parsed[key]) is type(spec[key]), key


def test_pin_fingerprint_matches_the_loaded_config():
    cfg = load_risk_config(codegen.DEFAULT_PROFILE)
    assert cfg.profile == "FTMO_US_FREE_TRIAL_2STEP_SWING_10K"
    assert cfg.instrument_pin_sha256 == codegen.pin_sha256(codegen.profile_pin())
    text = codegen.PIN_FILE.read_text(encoding="utf-8")
    assert f'#define TITAN_PIN_SHA256  "{cfg.instrument_pin_sha256}"' in text


def test_pin_fingerprint_changes_with_any_pinned_field():
    pin = codegen.profile_pin()
    base = codegen.pin_sha256(pin)
    for key, value in pin["expected_spec"].items():
        changed = dict(pin["expected_spec"])
        changed[key] = value + "x" if isinstance(value, str) else value * 2 + 1
        assert instrument_pin_sha256(pin["profile"], pin["symbol"], True, changed) != base, key
    assert instrument_pin_sha256(pin["profile"], pin["symbol"], False, pin["expected_spec"]) != base


def test_every_python_code_exists_in_the_ea():
    """Static guard: a new Python code without an MQL5 twin fails here before it reaches the PC."""
    src = inspect.getsource(SymbolSpec.findings) + inspect.getsource(SymbolSpec.mismatch_findings)
    codes = set(re.findall(r'out\.append\(\("([a-z_]+)"', src))
    codes |= {f"{n}_invalid" for n in ("point", "tick_size", "tick_value", "tick_value_loss",
                                       "contract_size", "volume_min", "volume_step", "volume_max")}
    codes |= {"tick_value_mismatch", "tick_value_loss_mismatch"}
    codes |= {f"pin_mismatch_{k}" for k in PINNED_SPEC_KEYS}
    mqh = SYMBOLSPEC_MQH.read_text(encoding="utf-8")
    missing = sorted(c for c in codes - PYTHON_ONLY_CODES if f'"{c};"' not in mqh)
    assert missing == []
    assert len(codes) >= 35


# ---------- codegen guards ----------

def test_mql_double_round_trips():
    for v in (0.001, 0.01, 100.0, 10.0, 1e-05, 2.5e-07, 123456.789, 0.1009):
        text = codegen.mql_double(v)
        assert float(text) == v
        assert "." in text.split("e")[0]


@pytest.mark.parametrize("bad", ["café", "line\nbreak", 5])
def test_mql_str_refuses_non_ascii_and_non_strings(bad):
    with pytest.raises(codegen.CodegenError):
        codegen.mql_str(bad)


def test_mql_str_escapes():
    assert codegen.mql_str('a\\b"c') == '"a\\\\b\\"c"'


def test_codegen_refuses_incomplete_pin_and_null_calc_mode(tmp_path):
    raw = json.loads(codegen.PARITY_FIXTURE.read_text(encoding="utf-8"))
    bad = json.loads(json.dumps(raw))
    del bad["pins"]["not_gold_name"]["expected_spec"]["volume_max"]
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(codegen.CodegenError, match="exactly"):
        codegen.load_parity_cases(f)
    bad = json.loads(json.dumps(raw))
    bad["cases"][0]["spec"] = {"calc_mode": None}
    f.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(codegen.CodegenError, match="calc_mode"):
        codegen.load_parity_cases(f)


def test_check_mode_reports_stale_file(tmp_path, monkeypatch, capsys):
    stale = tmp_path / "InstrumentPin.mqh"
    stale.write_text("// old\n", encoding="utf-8")
    cases = tmp_path / "SpecParityCases.mqh"                     # missing counts as stale
    monkeypatch.setattr(codegen, "PIN_FILE", stale)
    rules = tmp_path / "EntryRuleCases.mqh"
    monkeypatch.setattr(codegen, "CASES_FILE", cases)
    monkeypatch.setattr(codegen, "ENTRY_RULE_FILE", rules)
    assert codegen.stale_files() == [stale, cases, rules]
    assert codegen.main(["--check"]) == 1
    assert "stale:" in capsys.readouterr().out
    assert stale.read_text(encoding="utf-8") == "// old\n"         # --check never writes
    assert codegen.main([]) == 0
    assert codegen.main(["--check"]) == 0
    assert stale.read_text(encoding="utf-8") == codegen.render_pin()
