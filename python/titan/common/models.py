"""Typed data models shared across TITAN's Python layer."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from enum import Enum


# SYMBOL_TRADE_CALC_MODE values TITAN can size with: FOREX, CFD, CFDLEVERAGE, FOREX_NO_LEVERAGE.
SUPPORTED_CALC_MODES = frozenset({0, 2, 4, 5})
GOLD_CONTRACT_OZ = 100.0
# Fields Omar pins in config (instrument.expected_spec) to fix a symbol's identity.
PINNED_SPEC_KEYS = frozenset({
    "name", "description", "path", "currency_base", "currency_profit", "currency_margin",
    "calc_mode", "contract_size", "digits", "point", "tick_size", "volume_min", "volume_step",
    "volume_max"})


class MarginMode(str, Enum):
    """MT5 ACCOUNT_MARGIN_MODE values (0 netting, 1 exchange, 2 hedging)."""
    NETTING = "NETTING"
    EXCHANGE = "EXCHANGE"
    HEDGING = "HEDGING"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def from_mt5(cls, value: int | None) -> "MarginMode":
        return {0: cls.NETTING, 1: cls.EXCHANGE, 2: cls.HEDGING}.get(value, cls.UNKNOWN)


class ExecutionMode(str, Enum):
    """How TITAN may run strategies on the detected account (architecture D8)."""
    MULTI_STRATEGY = "MULTI_STRATEGY"      # hedging: one position per strategy, own magic
    SINGLE_OWNER = "SINGLE_OWNER"          # netting: one strategy owns the net position
    BLOCKED = "BLOCKED"                    # exchange/unknown: no trading


class HealthState(str, Enum):
    OK = "OK"              # all checks pass (trading still subject to the Risk Guardian)
    BLOCKED = "BLOCKED"    # at least one critical check failed: no new entries


@dataclass(frozen=True)
class AccountSnapshot:
    login: int
    server: str
    company: str
    currency: str
    margin_mode: MarginMode
    leverage: int
    balance: float
    equity: float
    trade_allowed: bool
    trade_expert: bool


@dataclass(frozen=True)
class SymbolSpec:
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float
    tick_value_loss: float
    contract_size: float
    volume_min: float
    volume_step: float
    volume_max: float
    stops_level: int
    freeze_level: int
    trade_mode: int
    filling_mode: int
    currency_profit: str
    currency_base: str = ""
    # True only when Omar named the symbol explicitly and its broker reports base USD (not XAU).
    usd_base_explicit: bool = False
    calc_mode: int | None = None       # SYMBOL_TRADE_CALC_MODE; None = not reported = invalid
    currency_margin: str = ""
    description: str = ""
    path: str = ""

    def problems(self, account_currency: str | None = None,
                 expected: dict | None = None) -> list[str]:
        """Return reasons the spec can't be trusted for sizing (empty list = usable).

        With `account_currency`, also cross-checks tick value against contract size x tick
        size when the profit currency equals the account currency (then they must agree).
        """
        return [msg for _, msg in self.findings(account_currency, expected)]

    def problem_codes(self, account_currency: str | None = None,
                      expected: dict | None = None) -> list[str]:
        """Same checks as `problems`, as stable codes. The MQL5 EA (SymbolSpec.mqh
        TitanSpecProblems) must return exactly these codes in this order (parity tests)."""
        return [code for code, _ in self.findings(account_currency, expected)]

    def findings(self, account_currency: str | None = None,
                 expected: dict | None = None) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for name in ("point", "tick_size", "tick_value", "tick_value_loss", "contract_size",
                     "volume_min", "volume_step", "volume_max"):
            v = getattr(self, name)
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
                out.append((f"{name}_invalid", f"{name} is missing, not finite or not positive"))
        if out:
            return out  # the relations below are meaningless with bad inputs
        if self.digits < 0 or self.digits > 8:
            out.append(("digits_out_of_range", f"digits {self.digits} out of range"))
        elif not math.isclose(self.point, 10.0 ** -self.digits, rel_tol=1e-6):
            out.append(("point_digits_mismatch", f"point {self.point} inconsistent with digits {self.digits}"))
        if self.tick_size + 1e-12 < self.point:
            out.append(("tick_size_below_point", f"tick_size {self.tick_size} smaller than point {self.point}"))
        if self.volume_max < self.volume_min:
            out.append(("volume_max_below_min", "volume_max < volume_min"))
        if self.volume_step > self.volume_max:
            out.append(("volume_step_above_max", "volume_step > volume_max"))
        ratio = self.volume_min / self.volume_step
        if abs(ratio - round(ratio)) > 1e-6:
            out.append(("volume_min_not_step_multiple",
                        f"volume_min {self.volume_min} not a multiple of volume_step {self.volume_step}"))
        if self.stops_level < 0 or self.freeze_level < 0:
            out.append(("negative_stops_or_freeze_level", "negative stops/freeze level"))
        if self.trade_mode == 0:  # SYMBOL_TRADE_MODE_DISABLED
            out.append(("trading_disabled", "trading disabled for symbol"))
        if (self.currency_base and self.currency_base.upper() != "XAU"
                and not (self.usd_base_explicit and self.currency_base.upper() == "USD")):
            out.append(("base_currency_not_xau", f"base currency {self.currency_base} is not XAU"))
        if self.currency_profit.upper() != "USD":
            out.append(("profit_currency_not_usd", f"profit currency {self.currency_profit} is not USD"))
        if self.calc_mode is None:
            out.append(("calc_mode_missing", "calculation mode not reported"))
        elif self.calc_mode not in SUPPORTED_CALC_MODES:
            out.append(("calc_mode_unsupported", f"unsupported calculation mode {self.calc_mode}"))
        if not self.currency_margin:
            out.append(("margin_currency_missing", "margin currency not reported"))
        elif self.currency_margin.upper() not in ("XAU", "USD"):
            out.append(("margin_currency_invalid",
                        f"margin currency {self.currency_margin} is neither XAU nor USD"))
        if account_currency and account_currency.upper() == self.currency_profit.upper():
            tv_expected = self.contract_size * self.tick_size
            for name in ("tick_value", "tick_value_loss"):
                v = getattr(self, name)
                if not math.isclose(v, tv_expected, rel_tol=0.01):
                    out.append((f"{name}_mismatch",
                                f"{name} {v} != contract_size x tick_size {tv_expected:g}"))
        if self.usd_base_explicit:
            # Compatibility exception (Omar 2026-12-15): base currency doesn't prove it's gold,
            # so the broker's own description/path must say gold, and the contract must be the
            # standard 100 troy ounces.
            text = f"{self.description} {self.path}".lower()
            if "gold" not in text and "xau" not in text:
                out.append(("not_identified_as_gold", "description/path don't identify the symbol as gold"))
            if not math.isclose(self.contract_size, GOLD_CONTRACT_OZ):
                out.append(("contract_not_100oz",
                            f"contract_size {self.contract_size} is not {GOLD_CONTRACT_OZ:g} oz"))
            if expected is None:
                out.append(("identity_not_pinned",
                            "identity not pinned: config instrument.expected_spec is required for a "
                            "USD-base symbol (Omar confirms it against the broker's metadata)"))
        if expected is not None:
            out.extend(self.mismatch_findings(expected))
        return out

    def mismatches(self, expected: dict) -> list[str]:
        """Differences from the identity Omar pinned in config (`instrument.expected_spec`)."""
        return [msg for _, msg in self.mismatch_findings(expected)]

    def mismatch_findings(self, expected: dict) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        missing = sorted(PINNED_SPEC_KEYS - expected.keys())
        if missing:
            out.append(("pin_incomplete", f"pinned spec incomplete, missing {missing}"))
        for key in sorted(expected.keys()):
            if key not in PINNED_SPEC_KEYS:
                out.append(("pin_unknown_field", f"pinned spec has unknown field {key!r}"))
                continue
            want, have = expected[key], getattr(self, key)
            if isinstance(want, bool) or want is None:
                ok = want == have
            elif isinstance(want, (int, float)) and isinstance(have, (int, float)):
                ok = math.isclose(float(want), float(have), rel_tol=1e-9, abs_tol=1e-12)
            else:
                ok = str(want) == str(have)
            if not ok:
                out.append((f"pin_mismatch_{key}", f"{key} {have!r} differs from pinned {want!r}"))
        return out


# ASCII-only and \Z (not $, which also matches before a trailing newline): exactly what the
# EA's TitanIsGoldName accepts.
_GOLD_NAME_RE = re.compile(r"^XAUUSD(?:[._\-+#!]?[A-Z0-9]{0,8})?\Z", re.IGNORECASE | re.ASCII)


def is_gold_name(name: str) -> bool:
    """XAUUSD plus an optional broker suffix (".r", "m", "-ECN", ".sim", ...). Name only, never identity."""
    return bool(_GOLD_NAME_RE.match(name))


def usd_base_exception_applies(name: str, currency_base: str, currency_profit: str,
                               pin_symbol: str | None, allow_usd_base: bool) -> bool:
    """Decision 2026-12-15: a USD-base gold symbol only when the profile names it and allows it.
    The EA's TitanUsdBaseExceptionApplies must agree (parity tests)."""
    return (allow_usd_base and pin_symbol is not None and name == pin_symbol and is_gold_name(name)
            and currency_base.upper() == "USD" and currency_profit.upper() == "USD")


def instrument_pin_sha256(profile: str, symbol: str | None, allow_usd_base: bool,
                          expected_spec: dict | None) -> str:
    """Fingerprint of a profile's instrument pin. `python -m titan.codegen` compiles the same
    value into the EA (TITAN_PIN_SHA256), so the EA's log and `titan.detect` can be compared."""
    canonical = json.dumps({"profile": profile, "symbol": symbol,
                            "allow_usd_base_currency": allow_usd_base,
                            "expected_spec": expected_spec},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class MarginInfo:
    """What the terminal says one lot of a symbol costs in margin, read-only (new-account
    verification, Omar 2026-12-16). Prices are the quote used for the calculation; implied
    leverage = notional / margin, None when the notional isn't in the account currency."""
    symbol: str
    account_currency: str
    account_leverage: int
    stop_out_mode: str              # "percent" or "money", as MT5 reports it
    margin_call_level: float
    stop_out_level: float
    contract_size: float
    price_buy: float
    price_sell: float
    margin_buy_1lot: float
    margin_sell_1lot: float
    notional_buy_1lot: float | None
    implied_leverage_buy: float | None
    implied_leverage_sell: float | None
    margin_initial: float           # symbol_info fields, often 0 when the broker uses rates
    margin_maintenance: float
    margin_hedged: float


@dataclass(frozen=True)
class TickSnapshot:
    time_msc: int
    bid: float
    ask: float


@dataclass
class HealthReport:
    state: HealthState
    execution_mode: ExecutionMode
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)
