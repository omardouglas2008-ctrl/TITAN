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

from titan.common.models import PINNED_SPEC_KEYS, SymbolSpec, instrument_pin_sha256

REPO = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = REPO / "config" / "ftmo_us_free_trial_2step_swing_10k.json"
PARITY_FIXTURE = REPO / "python" / "tests" / "fixtures" / "spec_parity_cases.json"
GENERATED_DIR = REPO / "mql5" / "Include" / "TITAN" / "Generated"
PIN_FILE = GENERATED_DIR / "InstrumentPin.mqh"
CASES_FILE = GENERATED_DIR / "SpecParityCases.mqh"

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


# ---------- CLI ----------

def outputs(profile_path: Path = DEFAULT_PROFILE) -> dict[Path, str]:
    return {PIN_FILE: render_pin(profile_path), CASES_FILE: render_cases(profile_path=profile_path)}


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
