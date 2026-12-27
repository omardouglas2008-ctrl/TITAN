"""Automatic account recognition: which FTMO account size is this, and which rule set applies?

Size comes from the account's own deal history (its first deposit), never from today's balance: a
$100k account that is down 6% must not look like another size. Everything has to add up, or the
account is not recognised and nothing may trade:
  - the account currency is USD;
  - the first balance operation is a deposit of exactly one FTMO account size;
  - there is no other deposit, withdrawal, credit or unexplained entry;
  - the history sums to the balance the terminal shows;
  - the size equals the size the profile was written for.

The rule set can't be read from the terminal. FTMO applies a 3% daily limit and a 6% Verification
target to 2-Step Swing accounts bought from 17 December 2026 by traders from selected countries,
"as shown in the order form at checkout" (https://ftmo.com/en/trading-objectives/, read
2026-12-27). Omar confirms it for each account; until then TITAN shows the stricter set and blocks.

Mirrored by mql5/Include/TITAN/Core/AccountRules.mqh (shared cases:
tests/fixtures/account_cases.json).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

ACCOUNT_SIZES = (10_000.0, 25_000.0, 50_000.0, 100_000.0, 200_000.0)
HALF_CENT = 0.005
UNCONFIRMED = "UNCONFIRMED"
# TITAN's approved daily levels (Omar 2026-12-13) as shares of FTMO's standard 5% limit: restrict
# at 2% = 40% of it, stop at 3% = 60%. A stricter FTMO limit scales both down, never up.
APPROVED_DAILY_RESTRICT_PCT, APPROVED_DAILY_STOP_PCT = 2.0, 3.0
RESTRICT_SHARE, STOP_SHARE = 0.40, 0.60


@dataclass(frozen=True)
class RuleSet:
    name: str
    daily_loss_pct: float
    max_loss_pct: float
    challenge_target_pct: float
    verification_target_pct: float

    @property
    def daily_restrict_pct(self) -> float:
        return round(min(APPROVED_DAILY_RESTRICT_PCT, RESTRICT_SHARE * self.daily_loss_pct), 6)

    @property
    def daily_stop_pct(self) -> float:
        return round(min(APPROVED_DAILY_STOP_PCT, STOP_SHARE * self.daily_loss_pct), 6)


RULE_SETS = {r.name: r for r in (RuleSet("STANDARD", 5.0, 10.0, 10.0, 5.0),
                                 RuleSet("SWING_3PCT", 3.0, 10.0, 10.0, 6.0))}
STRICTEST = RULE_SETS["SWING_3PCT"]


def rule_set(name: str | None) -> RuleSet:
    """The named set; anything unknown or unconfirmed gets the strictest one."""
    return RULE_SETS.get(name or "", STRICTEST)


@dataclass(frozen=True)
class LedgerEntry:
    """One deal that changed the balance, oldest first. kind: BALANCE | TRADE | CREDIT | OTHER."""
    kind: str
    amount: float


@dataclass(frozen=True)
class Recognition:
    size: float | None              # recognised account size, None when it can't be established
    reasons: tuple[str, ...]        # empty = recognised and matching the profile

    @property
    def ok(self) -> bool:
        return not self.reasons


def recognise(entries: Iterable[LedgerEntry], *, currency: str, balance: float,
              profile_size: float) -> Recognition:
    es = list(entries)
    if not math.isfinite(balance) or not all(math.isfinite(e.amount) for e in es):
        return Recognition(None, ("NONFINITE_INPUT",))
    reasons: list[str] = []
    if currency != "USD":
        reasons.append("CURRENCY_NOT_USD")
    size = None
    if not es:
        reasons.append("NO_HISTORY")
    elif es[0].kind != "BALANCE" or es[0].amount <= 0:
        reasons.append("FIRST_ENTRY_NOT_DEPOSIT")
    else:
        size = next((s for s in ACCOUNT_SIZES if abs(s - es[0].amount) <= HALF_CENT), None)
        if size is None:
            reasons.append("DEPOSIT_NOT_AN_FTMO_SIZE")
    if any(e.kind == "BALANCE" for e in es[1:]):
        reasons.append("EXTRA_BALANCE_OPERATION")
    if any(e.kind not in ("BALANCE", "TRADE") for e in es):
        reasons.append("UNKNOWN_ENTRY")
    if es and abs(sum(e.amount for e in es if e.kind != "CREDIT") - balance) > HALF_CENT:
        reasons.append("LEDGER_MISMATCH")
    if size is not None and abs(size - profile_size) > HALF_CENT:
        reasons.append("SIZE_DIFFERS_FROM_PROFILE")
    return Recognition(size, tuple(reasons))
