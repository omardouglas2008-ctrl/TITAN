"""Generate MQL5 includes from TITAN's Python source of truth: `python -m titan.codegen`.

    python -m titan.codegen            write the files
    python -m titan.codegen --check    exit 1 if a committed file is stale (CI runs this as a test)

Writes
  mql5/Include/TITAN/Generated/InstrumentPin.mqh
      TitanLoadPin(): the profile's 14-field instrument pin (config instrument.expected_spec),
      its allow_usd_base_currency flag and a SHA-256 fingerprint that `titan.detect` prints too.
      The EA validates the chart symbol against exactly these values.
  mql5/Include/TITAN/Generated/SpecParityCases.mqh
      The shared spec-check cases of python/tests/fixtures/spec_parity_cases.json, so the MQL5
      unit-test script checks the EA against the same expectations the Python tests use.
  mql5/Include/TITAN/Generated/EntryRuleCases.mqh
      The shared cases of the two entry rules (python/tests/fixtures/entry_rule_cases.json).
  mql5/Include/TITAN/Generated/AccountProfile.mqh
      The profile's account size, FTMO rule set and TITAN's daily levels for it.
  mql5/Include/TITAN/Generated/AccountCases.mqh
      The shared account-recognition cases (python/tests/fixtures/account_cases.json).

Approved 2026-12-16 (Package 1): "The MQL5 validation must use the same verified specification
and reject any mismatch."
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import fields
from pathlib import Path

from titan.common.account_rules import ACCOUNT_SIZES, RULE_SETS
from titan.common.models import PINNED_SPEC_KEYS, SymbolSpec, instrument_pin_sha256

REPO = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = REPO / "config" / "ftmo_us_free_trial_2step_swing_10k.json"
PARITY_FIXTURE = REPO / "python" / "tests" / "fixtures" / "spec_parity_cases.json"
GENERATED_DIR = REPO / "mql5" / "Include" / "TITAN" / "Generated"
PIN_FILE = GENERATED_DIR / "InstrumentPin.mqh"
CASES_FILE = GENERATED_DIR / "SpecParityCases.mqh"
ENTRY_RULE_FIXTURE = REPO / "python" / "tests" / "fixtures" / "entry_rule_cases.json"
ENTRY_RULE_FILE = GENERATED_DIR / "EntryRuleCases.mqh"
ACCOUNT_FIXTURE = REPO / "python" / "tests" / "fixtures" / "account_cases.json"
ACCOUNT_FILE = GENERATED_DIR / "AccountCases.mqh"
PROFILE_FILE = GENERATED_DIR / "AccountProfile.mqh"

# SymbolSpec fields a parity case must give (usd_base_explicit is derived from the pin).
SPEC_FIELDS = tuple(f.name for f in fields(SymbolSpec) if f.name != "usd_base_explicit")
_STRING_FIELDS = {"name", "currency_profit", "currency_base", "currency_margin", "description", "path"}
_INT_FIELDS = {"digits", "stops_level", "freeze_level", "trade_mode", "filling_mode", "calc_mode"}
_PIN_INT_FIELDS = {"calc_mode", "digits"}


class CodegenError(ValueError):
    """The source data can't be represented faithfully in MQL5."""


# ---------- MQL5 literals ----------

def mql_str(value: object) -> str:
    if not isinstance(value, str):
        raise CodegenError(f"expected a string, got {value!r}")
    if not value.isascii() or any(ord(c) < 32 for c in value):
        # MetaEditor reads BOM-less files as ANSI: keep generated literals plain ASCII.
        raise CodegenError(f"non-ASCII or control character in {value!r}")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mql_double(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CodegenError(f"expected a number, got {value!r}")
    v = float(value)
    if not math.isfinite(v):
        raise CodegenError(f"non-finite number {value!r}")
    text = repr(v)                     # shortest text that round-trips to the same double
    if "e" in text and "." not in text.split("e")[0]:
        mant, exp = text.split("e")
        text = f"{mant}.0e{exp}"
    return text


def mql_int(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CodegenError(f"expected an integer, got {value!r}")
    return str(value)


def mql_bool(value: object) -> str:
    if not isinstance(value, bool):
        raise CodegenError(f"expected true/false, got {value!r}")
    return "true" if value else "false"


# ---------- pins ----------

def profile_pin(profile_path: Path = DEFAULT_PROFILE) -> dict:
    """The instrument pin of a profile: {profile, symbol, allow_usd_base_currency, expected_spec}."""
    raw = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    block = raw.get("verification")
    status = block.get("status") if isinstance(block, dict) else None
    if "verification" in raw and status != "VERIFIED":
        # A new account's profile builds no EA until Omar has verified it on that terminal.
        raise CodegenError(f"{Path(profile_path).name}: verification status is {status!r}, not "
                           "VERIFIED; the EA can't be generated from an unverified account profile")
    inst = raw["instrument"]
    return {"profile": raw["profile"], "symbol": inst["symbol"],
            "allow_usd_base_currency": inst["allow_usd_base_currency"],
            "expected_spec": inst["expected_spec"]}


def _check_pin(pin: dict, where: str) -> None:
    if set(pin) != {"profile", "symbol", "allow_usd_base_currency", "expected_spec"}:
        raise CodegenError(f"{where}: pin needs exactly profile, symbol, allow_usd_base_currency, expected_spec")
    spec = pin["expected_spec"]
    if spec is None:
        if pin["allow_usd_base_currency"]:
            raise CodegenError(f"{where}: allow_usd_base_currency needs a pinned expected_spec")
        return
    if set(spec) != PINNED_SPEC_KEYS:
        # The EA's pin has all 14 fields; an incomplete pin can't be mirrored, so refuse it.
        raise CodegenError(f"{where}: expected_spec must contain exactly {sorted(PINNED_SPEC_KEYS)}")
    if spec["name"] != pin["symbol"]:
        raise CodegenError(f"{where}: expected_spec.name must equal symbol")


def pin_sha256(pin: dict) -> str:
    return instrument_pin_sha256(pin["profile"], pin["symbol"], pin["allow_usd_base_currency"],
                                 pin["expected_spec"])


def _pin_assignments(pin: dict, var: str, indent: str) -> list[str]:
    spec = pin["expected_spec"]
    lines = [f"{indent}ZeroMemory({var});",
             f"{indent}{var}.enabled         = {mql_bool(spec is not None)};",
             f"{indent}{var}.allow_usd_base  = {mql_bool(pin['allow_usd_base_currency'])};",
             f"{indent}{var}.profile         = {mql_str(pin['profile'])};",
             f"{indent}{var}.sha256          = {mql_str(pin_sha256(pin))};",
             f"{indent}{var}.name            = {mql_str(pin['symbol'] or '')};"]
    if spec is not None:
        for key in sorted(PINNED_SPEC_KEYS - {"name"}):
            v = spec[key]
            lit = (mql_str(v) if key in _STRING_FIELDS else
                   mql_int(v) if key in _PIN_INT_FIELDS else mql_double(v))
            lines.append(f"{indent}{var}.{key:<15} = {lit};")
    return lines


_HEADER = "// GENERATED by `python -m titan.codegen` from {src}. DO NOT EDIT.\n" \
          "// CI fails when this file differs from its source (python/tests/test_spec_parity.py).\n"


def render_pin(profile_path: Path = DEFAULT_PROFILE) -> str:
    pin = profile_pin(profile_path)
    _check_pin(pin, str(profile_path))
    rel = _rel(Path(profile_path))
    body = "\n".join(_pin_assignments(pin, "p", "   "))
    return (_HEADER.format(src=rel) +
            "#ifndef TITAN_GENERATED_INSTRUMENT_PIN_MQH\n"
            "#define TITAN_GENERATED_INSTRUMENT_PIN_MQH\n\n"
            "#include <TITAN/Core/SymbolSpec.mqh>\n\n"
            f"#define TITAN_PIN_PROFILE {mql_str(pin['profile'])}\n"
            f"#define TITAN_PIN_SHA256  {mql_str(pin_sha256(pin))}\n\n"
            "// The instrument identity TITAN was built for. A chart symbol is accepted only if\n"
            "// TitanSpecProblems(spec, account_currency, pin) returns \"\".\n"
            "void TitanLoadPin(TitanPin &p)\n"
            "  {\n"
            f"{body}\n"
            "  }\n\n"
            "#endif\n")


# ---------- parity cases ----------

def load_parity_cases(path: Path = PARITY_FIXTURE, profile_path: Path = DEFAULT_PROFILE) -> list[dict]:
    """Expand the fixture into full cases: {label, spec (SPEC_FIELDS), pin (or None), account_currency, expect}."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema") != 1:
        raise CodegenError("parity fixture schema must be 1")
    pins = {"@profile": profile_pin(profile_path), **raw.get("pins", {})}
    for name, pin in pins.items():
        _check_pin(pin, f"pin {name}")

    def base_spec(name: str) -> dict:
        b = dict(raw["bases"][name])
        src = b.pop("from_pin", None)
        if src is not None:
            b = {**pins[src]["expected_spec"], **b}
        return b

    out = []
    for i, c in enumerate(raw["cases"]):
        where = f"case {i} ({c.get('label')!r})"
        unknown = set(c) - {"label", "base", "spec", "pin", "pin_override", "account_currency", "expect"}
        if unknown:
            raise CodegenError(f"{where}: unknown keys {sorted(unknown)}")
        spec = {**base_spec(c["base"]), **c.get("spec", {})}
        if set(spec) != set(SPEC_FIELDS):
            raise CodegenError(f"{where}: spec fields differ from SymbolSpec: "
                               f"missing {sorted(set(SPEC_FIELDS) - set(spec))}, "
                               f"unknown {sorted(set(spec) - set(SPEC_FIELDS))}")
        if spec["calc_mode"] is None:
            raise CodegenError(f"{where}: calc_mode null can't be expressed in MQL5 (MT5 always reports one)")
        pin = None
        if c["pin"] is not None:
            pin = {**pins[c["pin"]], **c.get("pin_override", {})}
            _check_pin(pin, where)
        if not isinstance(c["expect"], list) or not all(isinstance(x, str) for x in c["expect"]):
            raise CodegenError(f"{where}: expect must be a list of codes")
        out.append({"label": c["label"], "spec": spec, "pin": pin,
                    "account_currency": c["account_currency"], "expect": c["expect"]})
    return out


def load_gold_names(path: Path = PARITY_FIXTURE) -> dict[str, bool]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    names = raw["gold_names"]
    if not all(isinstance(k, str) and isinstance(v, bool) for k, v in names.items()):
        raise CodegenError("gold_names must map names to true/false")
    return names


def spec_for_case(case: dict) -> tuple[SymbolSpec, dict | None]:
    """Python side of a case, exactly as the live path builds it: the USD-base flag only via the
    explicit-name rule, and the pin compared only when the symbol is the pinned one."""
    from titan.common.models import usd_base_exception_applies
    spec, pin = case["spec"], case["pin"]
    usd_base = usd_base_exception_applies(
        spec["name"], spec["currency_base"], spec["currency_profit"],
        pin["symbol"] if pin else None, bool(pin and pin["allow_usd_base_currency"]))
    expected = (pin["expected_spec"] if pin and pin["expected_spec"] is not None
                and spec["name"] == pin["symbol"] else None)
    return SymbolSpec(**spec, usd_base_explicit=usd_base), expected


def render_cases(path: Path = PARITY_FIXTURE, profile_path: Path = DEFAULT_PROFILE) -> str:
    cases = load_parity_cases(path, profile_path)
    rel = _rel(Path(path))
    blocks = []
    for i, c in enumerate(cases):
        s = c["spec"]
        lines = [f"      case {i}:",
                 f"         label = {mql_str(c['label'])};"]
        for key in SPEC_FIELDS:
            v = s[key]
            lit = (mql_str(v) if key in _STRING_FIELDS else
                   mql_int(v) if key in _INT_FIELDS else mql_double(v))
            lines.append(f"         s.{key} = {lit};")
        if c["pin"] is not None:
            lines += _pin_assignments(c["pin"], "p", "         ")
        lines.append(f"         acct = {mql_str(c['account_currency'])};")
        lines.append(f"         expect = {mql_str(''.join(code + ';' for code in c['expect']))};")
        lines.append("         return(true);")
        blocks.append("\n".join(lines))
    names = load_gold_names(path)
    name_lines = "\n".join(f"      case {i}: name = {mql_str(n)}; expect = {mql_bool(v)}; return(true);"
                           for i, (n, v) in enumerate(names.items()))
    return (_HEADER.format(src=rel) +
            "#ifndef TITAN_GENERATED_SPEC_PARITY_CASES_MQH\n"
            "#define TITAN_GENERATED_SPEC_PARITY_CASES_MQH\n\n"
            "#include <TITAN/Core/SymbolSpec.mqh>\n\n"
            f"int TitanParityCaseCount(void) {{ return({len(cases)}); }}\n\n"
            "// Fills case i; `expect` is what TitanSpecProblems(s, acct, p) must return exactly.\n"
            "bool TitanParityCase(const int i, string &label, TitanSymbolSpec &s, TitanPin &p,\n"
            "                     string &acct, string &expect)\n"
            "  {\n"
            "   ZeroMemory(s);\n"
            "   ZeroMemory(p);\n"
            "   label = \"\";\n"
            "   acct = \"\";\n"
            "   expect = \"\";\n"
            "   switch(i)\n"
            "     {\n"
            + "\n".join(blocks) + "\n"
            "     }\n"
            "   return(false);\n"
            "  }\n\n"
            f"int TitanGoldNameCaseCount(void) {{ return({len(names)}); }}\n\n"
            "// Fills case i; `expect` is what TitanIsGoldName(name) must return.\n"
            "bool TitanGoldNameCase(const int i, string &name, bool &expect)\n"
            "  {\n"
            "   name = \"\";\n"
            "   expect = false;\n"
            "   switch(i)\n"
            "     {\n"
            + name_lines + "\n"
            "     }\n"
            "   return(false);\n"
            "  }\n\n"
            "#endif\n")


# ---------- entry-rule cases (Omar 2026-12-16: loss streak, no adding to a loser) ----------

def mql_datetime(text: object) -> str:
    from datetime import datetime, timezone
    if not isinstance(text, str) or not text.endswith("Z"):
        raise CodegenError(f"expected a UTC time ending in Z, got {text!r}")
    t = datetime.fromisoformat(text[:-1] + "+00:00").astimezone(timezone.utc)
    if t.microsecond:
        raise CodegenError(f"sub-second time {text!r} can't be an MQL5 datetime")
    return f"D'{t:%Y.%m.%d %H:%M:%S}'"


def load_entry_rule_cases(path: Path = ENTRY_RULE_FIXTURE) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema") != 1:
        raise CodegenError("entry-rule fixture schema must be 1")
    for c in raw["loss_streak"]:
        if not c["allowed"] and "until_utc" not in c:
            raise CodegenError(f"blocked case {c['label']!r} needs until_utc")
    return raw


def render_entry_rule_cases(path: Path = ENTRY_RULE_FIXTURE) -> str:
    raw = load_entry_rule_cases(path)
    streak, loser = raw["loss_streak"], raw["add_to_loser"]
    sb = []
    for i, c in enumerate(streak):
        n = len(c["closed"])
        lines = [f"      case {i}:",
                 f"         label = {mql_str(c['label'])};",
                 f"         now_utc = {mql_datetime(c['now_utc'])};",
                 f"         allowed = {mql_bool(c['allowed'])};",
                 f"         until_utc = {mql_datetime(c['until_utc']) if 'until_utc' in c else '0'};",
                 f"         ArrayResize(close_utc, {n});",
                 f"         ArrayResize(net, {n});"]
        for k, (t, v) in enumerate(c["closed"]):
            lines.append(f"         close_utc[{k}] = {mql_datetime(t)}; net[{k}] = {mql_double(v)};")
        lines.append("         return(true);")
        sb.append("\n".join(lines))
    lb = []
    for i, c in enumerate(loser):
        n = len(c["open"])
        lines = [f"      case {i}:",
                 f"         label = {mql_str(c['label'])};",
                 f"         symbol = {mql_str(c['symbol'])};",
                 f"         side = {mql_str(c['side'])};",
                 f"         allowed = {mql_bool(c['allowed'])};"]
        for arr in ("syms", "sides", "opens", "currents", "floats"):
            lines.append(f"         ArrayResize({arr}, {n});")
        for k, o in enumerate(c["open"]):
            lines.append(f"         syms[{k}] = {mql_str(o['symbol'])}; sides[{k}] = {mql_str(o['side'])}; "
                         f"opens[{k}] = {mql_double(o['price_open'])}; "
                         f"currents[{k}] = {mql_double(o['price_current'])}; "
                         f"floats[{k}] = {mql_double(o['floating'])};")
        lines.append("         return(true);")
        lb.append("\n".join(lines))
    rel = _rel(Path(path))
    return (_HEADER.format(src=rel) +
            "#ifndef TITAN_GENERATED_ENTRY_RULE_CASES_MQH\n"
            "#define TITAN_GENERATED_ENTRY_RULE_CASES_MQH\n\n"
            f"int TitanStreakCaseCount(void) {{ return({len(streak)}); }}\n\n"
            "// Loss-streak case i: TitanLossStreakBlocks must return !allowed (and until_utc when blocked).\n"
            "bool TitanStreakCase(const int i, string &label, datetime &now_utc, datetime &close_utc[],\n"
            "                     double &net[], bool &allowed, datetime &until_utc)\n"
            "  {\n"
            "   label = \"\";\n   now_utc = 0;\n   allowed = false;\n   until_utc = 0;\n"
            "   ArrayResize(close_utc, 0);\n   ArrayResize(net, 0);\n"
            "   switch(i)\n     {\n" + "\n".join(sb) + "\n     }\n   return(false);\n  }\n\n"
            f"int TitanLoserCaseCount(void) {{ return({len(loser)}); }}\n\n"
            "// Add-to-loser case i: TitanAddsToLoser must return !allowed.\n"
            "bool TitanLoserCase(const int i, string &label, string &symbol, string &side, string &syms[],\n"
            "                    string &sides[], double &opens[], double &currents[], double &floats[],\n"
            "                    bool &allowed)\n"
            "  {\n"
            "   label = \"\";\n   symbol = \"\";\n   side = \"\";\n   allowed = false;\n"
            "   ArrayResize(syms, 0);\n   ArrayResize(sides, 0);\n   ArrayResize(opens, 0);\n"
            "   ArrayResize(currents, 0);\n   ArrayResize(floats, 0);\n"
            "   switch(i)\n     {\n" + "\n".join(lb) + "\n     }\n   return(false);\n  }\n\n"
            "#endif\n")


# ---------- account profile and recognition cases ----------

def render_account_profile(profile_path: Path = DEFAULT_PROFILE) -> str:
    profile_pin(profile_path)                      # refuses an unverified account profile
    raw = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    f = raw["ftmo"]
    size, name = float(f["initial_capital"]), f.get("rule_set")
    if size not in ACCOUNT_SIZES:
        raise CodegenError(f"{Path(profile_path).name}: {size:g} is not an FTMO account size")
    if name not in RULE_SETS:
        raise CodegenError(f"{Path(profile_path).name}: ftmo.rule_set {name!r} is not confirmed")
    r = RULE_SETS[name]
    if (f["max_daily_loss_pct_of_initial"], f["max_loss_pct_of_initial"]) != (r.daily_loss_pct,
                                                                             r.max_loss_pct):
        raise CodegenError(f"{Path(profile_path).name}: loss limits don't match rule set {name}")
    return (_HEADER.format(src=_rel(Path(profile_path))) +
            "#ifndef TITAN_GENERATED_ACCOUNT_PROFILE_MQH\n"
            "#define TITAN_GENERATED_ACCOUNT_PROFILE_MQH\n\n"
            f"#define TITAN_PROFILE_SIZE     {mql_double(size)}\n"
            f"#define TITAN_PROFILE_RULE_SET {mql_str(name)}\n\n"
            "#endif\n")


def load_account_cases(path: Path = ACCOUNT_FIXTURE) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema") != 1:
        raise CodegenError("account fixture schema must be 1")
    return raw


def render_account_cases(path: Path = ACCOUNT_FIXTURE) -> str:
    raw = load_account_cases(path)
    rec, sets = raw["recognise"], raw["rule_sets"]
    rb = []
    for i, c in enumerate(rec):
        lines = [f"      case {i}:",
                 f"         label = {mql_str(c['label'])};",
                 f"         currency = {mql_str(c['currency'])};",
                 f"         balance = {mql_double(c['balance'])};",
                 f"         profile = {mql_double(c['profile'])};",
                 f"         size = {mql_double(c['size'] or 0)};",
                 f"         reasons = {mql_str(''.join(r + ';' for r in c['reasons']))};",
                 f"         ArrayResize(kinds, {len(c['entries'])});",
                 f"         ArrayResize(amounts, {len(c['entries'])});"]
        lines += [f"         kinds[{k}] = {mql_str(kind)}; amounts[{k}] = {mql_double(a)};"
                  for k, (kind, a) in enumerate(c["entries"])]
        rb.append("\n".join(lines + ["         return(true);"]))
    sb = []
    for i, c in enumerate(sets):
        vals = "; ".join(f"v[{k}] = {mql_double(c[key])}" for k, key in enumerate(
            ("daily", "max", "restrict", "stop", "challenge", "verification")))
        sb.append(f"      case {i}:\n         name = {mql_str(c['name'])};\n         {vals};\n"
                  "         return(true);")
    return (_HEADER.format(src=_rel(Path(path))) +
            "#ifndef TITAN_GENERATED_ACCOUNT_CASES_MQH\n"
            "#define TITAN_GENERATED_ACCOUNT_CASES_MQH\n\n"
            f"int TitanAccountCaseCount(void) {{ return({len(rec)}); }}\n\n"
            "// Recognition case i: TitanRecognise must return `reasons` and set the size (0 = unknown).\n"
            "bool TitanAccountCase(const int i, string &label, string &currency, double &balance,\n"
            "                      double &profile, string &kinds[], double &amounts[], double &size,\n"
            "                      string &reasons)\n"
            "  {\n"
            "   label = \"\";\n   currency = \"\";\n   balance = 0;\n   profile = 0;\n   size = 0;\n"
            "   reasons = \"\";\n   ArrayResize(kinds, 0);\n   ArrayResize(amounts, 0);\n"
            "   switch(i)\n     {\n" + "\n".join(rb) + "\n     }\n   return(false);\n  }\n\n"
            f"int TitanRuleSetCaseCount(void) {{ return({len(sets)}); }}\n\n"
            "// v = daily, max, restrict, stop, challenge target, verification target (all %).\n"
            "bool TitanRuleSetCase(const int i, string &name, double &v[])\n"
            "  {\n   name = \"\";\n   ArrayResize(v, 6);\n"
            "   switch(i)\n     {\n" + "\n".join(sb) + "\n     }\n   return(false);\n  }\n\n"
            "#endif\n")


# ---------- CLI ----------

def outputs(profile_path: Path = DEFAULT_PROFILE) -> dict[Path, str]:
    return {PIN_FILE: render_pin(profile_path), CASES_FILE: render_cases(profile_path=profile_path),
            ENTRY_RULE_FILE: render_entry_rule_cases(),
            PROFILE_FILE: render_account_profile(profile_path), ACCOUNT_FILE: render_account_cases()}


def stale_files(profile_path: Path = DEFAULT_PROFILE) -> list[Path]:
    stale = []
    for path, text in outputs(profile_path).items():
        # Text mode: a CRLF checkout on Windows compares equal.
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != text:
            stale.append(path)
    return stale


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m titan.codegen", description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="only report stale files (exit 1 if any)")
    ap.add_argument("--profile", default=str(DEFAULT_PROFILE), help="profile whose pin the EA compiles in")
    args = ap.parse_args(argv)
    profile = Path(args.profile)
    try:
        if args.check:
            stale = stale_files(profile)
            for p in stale:
                print(f"stale: {_rel(p)} (run python -m titan.codegen)")
            return 1 if stale else 0
        for path, text in outputs(profile).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            print(f"wrote {_rel(path)}")
        return 0
    except (CodegenError, KeyError, OSError, ValueError) as exc:
        print(f"codegen failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
