"""Load and validate TITAN risk configuration.

The loader refuses any config where TITAN's internal limits are looser than the
FTMO limits, or where the per-trade risk range leaves 0.10%-0.50%.
Failing loudly here is deliberate: a bad risk config must never reach the EA.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

RISK_FLOOR_PCT = 0.10
RISK_CEIL_PCT = 0.50
OPEN_RISK_ABS_CEIL_PCT = 1.00  # Omar 2026-12-13: absolute ceiling, raising to it needs approval
VALID_WEEKEND_POLICIES = {"NEVER", "STRATEGY_OPT_IN"}
VALID_AI_POLICIES = {"FAIL_CLOSED"}  # directive 2: no trade-without-AI mode
# New-account verification (Omar 2026-12-16, $100k account): every item is checked on the new
# terminal and confirmed by Omar before the profile may be marked VERIFIED. Until then health
# is BLOCKED and the EA can't be generated from the profile.
VERIFICATION_ITEMS = ("account_identity", "server_utc_offset", "leverage", "gold_symbol_spec",
                      "margin", "exclusivity_audit", "ftmo_rule_set")
VERIFICATION_STATES = {"PENDING", "VERIFIED"}
MAX_LEVERAGE = 1000


class ConfigError(ValueError):
    """Raised when a configuration is unsafe or malformed."""


@dataclass(frozen=True)
class RiskConfig:
    initial_capital: float
    ftmo_daily_loss_pct: float
    ftmo_total_loss_pct: float
    daily_reset_timezone: str
    daily_loss_stop_pct: float
    daily_loss_restrict_pct: float
    total_loss_stop_pct: float
    total_loss_restrict_pct: float
    risk_min_pct: float
    risk_max_pct: float
    risk_validated_max_pct: float
    max_open_risk_pct: float
    max_open_risk_ceiling_pct: float
    max_open_positions: int
    max_trades_per_day: int
    ai_outage_policy: str
    weekend_holding: str
    weekend_gap_allowance_points: float | None
    weekend_no_entry_before_close_min: int
    weekend_reopen_no_entry_min: int
    expected_server: str | None
    expected_login: int | None
    live_trading_enabled: bool
    # Account identity (Omar confirms against FTMO's credentials; see docs/ACCOUNT_VERIFICATION.md)
    identity_verified_by: str | None = None
    identity_source: str | None = None
    server_utc_offset_s: int | None = None
    # Instrument identity (decision 2026-12-15: XAUUSD.sim only when explicitly configured)
    instrument_symbol: str | None = None
    instrument_allow_usd_base: bool = False
    instrument_expected_spec: dict | None = None
    profile: str = ""
    # Account leverage Omar expects (e.g. 30 for a Swing account); checked against the terminal
    expected_leverage: int | None = None
    # None = profile has no verification block (no gate); else PENDING/VERIFIED
    verification_status: str | None = None
    verification_pending: tuple[str, ...] = ()
    # FTMO rule set for this account (titan.common.account_rules); None = profile predates it
    ftmo_rule_set: str | None = None

    @property
    def instrument_pin_sha256(self) -> str:
        """Same value the EA logs as its compiled pin (see python -m titan.codegen)."""
        from titan.common.models import instrument_pin_sha256  # models has no config deps
        return instrument_pin_sha256(self.profile, self.instrument_symbol,
                                     self.instrument_allow_usd_base, self.instrument_expected_spec)

    @property
    def account_confirmed(self) -> bool:
        return (self.expected_server is not None and self.expected_login is not None
                and self.identity_verified_by is not None)

    @property
    def weekend_holding_possible(self) -> bool:
        """Weekend holding needs a measured gap allowance; unknown gap risk = no holding."""
        return (self.weekend_holding == "STRATEGY_OPT_IN"
                and self.weekend_gap_allowance_points is not None)

    def risk_cap_pct(self, strategy_validated: bool) -> float:
        """Per-trade risk ceiling: 0.50% is reachable only by a validated strategy."""
        return self.risk_validated_max_pct if strategy_validated else self.risk_max_pct

    @property
    def total_loss_floor(self) -> float:
        """Equity level FTMO treats as a Maximum Loss breach (static)."""
        return self.initial_capital * (1 - self.ftmo_total_loss_pct / 100)

    @property
    def internal_total_floor(self) -> float:
        return self.initial_capital * (1 - self.total_loss_stop_pct / 100)

    def daily_floor(self, balance_at_day_start: float) -> float:
        """FTMO daily floor: day-start balance minus x% of INITIAL capital."""
        return balance_at_day_start - self.initial_capital * self.ftmo_daily_loss_pct / 100

    def internal_daily_floor(self, balance_at_day_start: float) -> float:
        return balance_at_day_start - self.initial_capital * self.daily_loss_stop_pct / 100


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def parse_risk_config(raw: dict) -> RiskConfig:
    try:
        f, i = raw["ftmo"], raw["internal"]
        cfg = RiskConfig(
            initial_capital=float(f["initial_capital"]),
            ftmo_daily_loss_pct=float(f["max_daily_loss_pct_of_initial"]),
            ftmo_total_loss_pct=float(f["max_loss_pct_of_initial"]),
            daily_reset_timezone=str(f["daily_reset_timezone"]),
            daily_loss_stop_pct=float(i["daily_loss_stop_pct"]),
            daily_loss_restrict_pct=float(i["daily_loss_restrict_pct"]),
            total_loss_stop_pct=float(i["total_loss_stop_pct"]),
            total_loss_restrict_pct=float(i["total_loss_restrict_pct"]),
            risk_min_pct=float(i["risk_per_trade_min_pct"]),
            risk_max_pct=float(i["risk_per_trade_max_pct"]),
            risk_validated_max_pct=float(i["risk_per_trade_validated_max_pct"]),
            max_open_risk_pct=float(i["max_open_risk_pct"]),
            max_open_risk_ceiling_pct=float(i["max_open_risk_ceiling_pct"]),
            max_open_positions=int(i["max_open_positions"]),
            max_trades_per_day=int(i["max_trades_per_day"]),
            ai_outage_policy=str(i["ai_outage_policy"]),
            weekend_holding=str(i["weekend_holding"]),
            weekend_gap_allowance_points=(None if i["weekend_gap_allowance_points"] is None
                                          else float(i["weekend_gap_allowance_points"])),
            weekend_no_entry_before_close_min=int(i["weekend_no_new_entries_minutes_before_close"]),
            weekend_reopen_no_entry_min=int(i["weekend_reopen_no_entries_minutes"]),
            expected_server=raw["account"]["expected_server"],
            expected_login=raw["account"]["expected_login"],
            live_trading_enabled=raw["live_trading_enabled"],
            identity_verified_by=raw["account"]["identity_verified_by"],
            identity_source=raw["account"]["identity_source"],
            server_utc_offset_s=raw["account"]["server_utc_offset_s"],
            instrument_symbol=raw["instrument"]["symbol"],
            instrument_allow_usd_base=raw["instrument"]["allow_usd_base_currency"],
            instrument_expected_spec=raw["instrument"]["expected_spec"],
            profile=str(raw.get("profile", "")),
            expected_leverage=raw["account"].get("expected_leverage"),
            ftmo_rule_set=f.get("rule_set"),
            **_parse_verification(raw.get("verification")),
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise ConfigError(f"missing or malformed field: {exc}") from exc

    _require(cfg.initial_capital > 0, "initial_capital must be positive")
    _require(0 < cfg.ftmo_daily_loss_pct < cfg.ftmo_total_loss_pct < 100,
             "FTMO limits must satisfy 0 < daily < total < 100")
    _require(0 < cfg.daily_loss_restrict_pct < cfg.daily_loss_stop_pct < cfg.ftmo_daily_loss_pct,
             "internal daily limits must be stricter than FTMO (restrict < stop < FTMO)")
    _require(0 < cfg.total_loss_restrict_pct < cfg.total_loss_stop_pct < cfg.ftmo_total_loss_pct,
             "internal total limits must be stricter than FTMO (restrict < stop < FTMO)")
    _require(RISK_FLOOR_PCT <= cfg.risk_min_pct <= cfg.risk_max_pct
             <= cfg.risk_validated_max_pct <= RISK_CEIL_PCT,
             "per-trade risk must satisfy 0.10 <= min <= max <= validated max <= 0.50")
    _require(cfg.risk_max_pct <= cfg.max_open_risk_pct <= cfg.max_open_risk_ceiling_pct
             <= OPEN_RISK_ABS_CEIL_PCT,
             "open risk must cover one max-risk trade and stay within the 1.00% absolute ceiling")
    _require(cfg.max_open_risk_ceiling_pct < cfg.daily_loss_stop_pct,
             "open-risk ceiling must stay below the internal daily stop")
    _require(cfg.weekend_holding in VALID_WEEKEND_POLICIES,
             f"weekend_holding must be one of {sorted(VALID_WEEKEND_POLICIES)}")
    _require(cfg.weekend_gap_allowance_points is None or cfg.weekend_gap_allowance_points > 0,
             "weekend_gap_allowance_points must be positive or null (unknown)")
    _require(cfg.max_open_positions >= 1, "max_open_positions must be >= 1")
    _require(cfg.max_trades_per_day >= 1, "max_trades_per_day must be >= 1")
    _require(cfg.ai_outage_policy in VALID_AI_POLICIES,
             f"ai_outage_policy must be one of {sorted(VALID_AI_POLICIES)}")
    _require(cfg.weekend_no_entry_before_close_min >= 0 and cfg.weekend_reopen_no_entry_min >= 0,
             "weekend entry blackout minutes must be >= 0")
    _require(isinstance(cfg.live_trading_enabled, bool), "live_trading_enabled must be true/false")
    _require(cfg.live_trading_enabled is False,
             "live_trading_enabled must stay false until Phase 11 approval (no order code exists)")
    _validate_identity(cfg)
    _validate_rule_set(cfg, f.get("profit_target_pct"))
    payout = raw.get("payout_planning")
    _require(isinstance(payout, dict), "payout_planning section missing")
    _require(payout.get("influences_trading") is False,
             "payout_planning.influences_trading must be false: the payout target may never drive risk or trading")
    evaluation = raw.get("evaluation")
    _require(evaluation is None or (isinstance(evaluation, dict)
                                    and evaluation.get("influences_trading") is False),
             "evaluation.influences_trading must be false: trial/shadow objectives may never drive "
             "risk, entries, strategy choice or position sizing")
    reserve = payout.get("challenge_reserve")
    _require(isinstance(reserve, dict), "payout_planning.challenge_reserve missing")
    _require(reserve.get("auto_purchase") is False,
             "challenge_reserve.auto_purchase must be false: purchases need Omar's approval")
    return cfg


def _validate_rule_set(cfg: RiskConfig, targets: object) -> None:
    """The profile's FTMO numbers must be exactly those of the rule set Omar confirmed."""
    from titan.common.account_rules import RULE_SETS, UNCONFIRMED
    name = cfg.ftmo_rule_set
    _require(name is None or name == UNCONFIRMED or name in RULE_SETS,
             f"ftmo.rule_set must be {UNCONFIRMED} or one of {sorted(RULE_SETS)}")
    if name is None or name == UNCONFIRMED:
        _require(cfg.verification_status != "VERIFIED",
                 "a VERIFIED profile needs a confirmed ftmo.rule_set")
        return
    r = RULE_SETS[name]
    _require((cfg.ftmo_daily_loss_pct, cfg.ftmo_total_loss_pct) == (r.daily_loss_pct, r.max_loss_pct),
             f"ftmo loss limits don't match rule set {name}")
    _require(cfg.daily_loss_restrict_pct <= r.daily_restrict_pct
             and cfg.daily_loss_stop_pct <= r.daily_stop_pct,
             f"internal daily limits are looser than rule set {name} allows "
             f"(restrict {r.daily_restrict_pct:g}%, stop {r.daily_stop_pct:g}%)")
    for key, want in (("challenge", r.challenge_target_pct),
                      ("verification", r.verification_target_pct)):
        got = targets.get(key) if isinstance(targets, dict) else None
        _require(got is None or got == want, f"ftmo {key} target doesn't match rule set {name}")


def _parse_verification(block: object) -> dict:
    """Profile `verification` block -> RiskConfig fields. Absent = no gate (older profiles)."""
    if block is None:
        return {}
    _require(isinstance(block, dict), "verification must be an object")
    status, items = block.get("status"), block.get("items")
    _require(status in VERIFICATION_STATES,
             f"verification.status must be one of {sorted(VERIFICATION_STATES)}")
    _require(isinstance(items, dict) and set(items) == set(VERIFICATION_ITEMS),
             f"verification.items must list exactly {list(VERIFICATION_ITEMS)}")
    bad = sorted(k for k, v in items.items() if v not in VERIFICATION_STATES)
    _require(not bad, f"verification.items {bad} must be PENDING or VERIFIED")
    pending = tuple(k for k in VERIFICATION_ITEMS if items[k] != "VERIFIED")
    _require(status == "PENDING" or not pending,
             f"verification.status VERIFIED while items are pending: {list(pending)}")
    return {"verification_status": status, "verification_pending": pending}


def _validate_identity(cfg: RiskConfig) -> None:
    """Account/instrument identity fields: all-or-nothing, typed, and never self-confirmed."""
    from titan.common.models import PINNED_SPEC_KEYS  # local import: models has no config deps
    srv, login = cfg.expected_server, cfg.expected_login
    _require((srv is None) == (login is None), "expected_server and expected_login must be set together")
    if srv is not None:
        _require(isinstance(srv, str) and srv.strip() == srv and srv != "",
                 "expected_server must be a non-empty string")
        _require(type(login) is int and login > 0, "expected_login must be a positive integer")
        _require(isinstance(cfg.identity_verified_by, str) and cfg.identity_verified_by != "",
                 "account identity needs identity_verified_by (who confirmed it against FTMO)")
        _require(isinstance(cfg.identity_source, str) and cfg.identity_source != "",
                 "account identity needs identity_source (where it was confirmed)")
    else:
        _require(cfg.identity_verified_by is None,
                 "identity_verified_by set without expected_server/login")
    lev = cfg.expected_leverage
    _require(lev is None or (type(lev) is int and 1 <= lev <= MAX_LEVERAGE),
             f"account.expected_leverage must be null or a whole number 1-{MAX_LEVERAGE} (1:N)")
    if cfg.verification_status == "VERIFIED":
        # Identity and offset live in Omar's local identity file and are checked by health;
        # the committed parts of a verified account must be complete here.
        _require(lev is not None, "a VERIFIED profile needs account.expected_leverage")
        _require(cfg.instrument_symbol is not None and cfg.instrument_expected_spec is not None,
                 "a VERIFIED profile needs a pinned instrument (symbol + expected_spec)")
    off = cfg.server_utc_offset_s
    _require(off is None or (type(off) is int and off % 900 == 0 and abs(off) <= 14 * 3600),
             "server_utc_offset_s must be null or whole quarter-hours within +-14h")
    _require(isinstance(cfg.instrument_allow_usd_base, bool), "allow_usd_base_currency must be true/false")
    sym, spec = cfg.instrument_symbol, cfg.instrument_expected_spec
    _require(sym is None or (isinstance(sym, str) and sym != ""), "instrument.symbol must be null or a name")
    _require(spec is None or isinstance(spec, dict), "instrument.expected_spec must be null or an object")
    if spec is not None:
        _require(sym is not None and spec.get("name") == sym,
                 "instrument.expected_spec.name must equal instrument.symbol")
        _require(set(spec) == set(PINNED_SPEC_KEYS),
                 f"instrument.expected_spec must contain exactly {sorted(PINNED_SPEC_KEYS)}")
    if cfg.instrument_allow_usd_base:
        _require(sym is not None and spec is not None,
                 "allow_usd_base_currency needs instrument.symbol and a pinned expected_spec")
        _require(sym.upper().startswith("XAUUSD"), "USD-base exception only for XAUUSD-named symbols")
        _require(str(spec.get("currency_base", "")).upper() == "USD"
                 and str(spec.get("currency_profit", "")).upper() == "USD",
                 "USD-base exception: pinned base/profit currencies must be USD")


ACCOUNT_KEYS = frozenset({"expected_server", "expected_login", "identity_verified_by",
                          "identity_source", "server_utc_offset_s"})
ACCOUNT_FILE_SUFFIX = ".account.json"


def default_account_file(config_path: str | Path) -> Path:
    """Where Omar's confirmed identity for a profile lives on his PC: config/local/ is git-ignored,
    so the login never reaches GitHub."""
    p = Path(config_path)
    return p.parent / "local" / f"{p.stem}{ACCOUNT_FILE_SUFFIX}"


def apply_account_file(raw: dict, override: object, origin: str = "account file") -> dict:
    """Return a copy of `raw` whose account section comes from a local identity file.

    The file may hold only the profile name and the account identity fields, so it can never
    change a risk limit, the instrument pin or live_trading_enabled. Identity set in both the
    profile and the file is refused: two sources of truth fail closed.
    """
    _require(isinstance(override, dict), f"{origin} must be a JSON object")
    _require(set(override) == {"profile", "account"},
             f"{origin} may contain only 'profile' and 'account' (it cannot change limits)")
    _require(override["profile"] == raw.get("profile"),
             f"{origin} is for profile {override['profile']!r}, not {raw.get('profile')!r}")
    acc = override["account"]
    _require(isinstance(acc, dict), f"{origin}: account must be an object")
    extra = set(acc) - ACCOUNT_KEYS - {"note"}
    _require(not extra, f"{origin}: unknown account fields {sorted(extra)}")
    missing = ACCOUNT_KEYS - set(acc)
    _require(not missing, f"{origin}: missing account fields {sorted(missing)}")
    base = raw.get("account")
    _require(isinstance(base, dict), "account section missing")
    clash = sorted(k for k in ACCOUNT_KEYS if base.get(k) is not None)
    _require(not clash, f"account identity is set in both the profile and {origin}: {clash}")
    out = dict(raw)
    out["account"] = {**base, **{k: acc[k] for k in ACCOUNT_KEYS}}
    return out


def load_risk_config(path: str | Path, account_file: str | Path | None = None) -> RiskConfig:
    """Load a profile; `account_file` (optional) supplies Omar's confirmed identity."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if account_file is not None:
        with open(account_file, encoding="utf-8") as fh:
            raw = apply_account_file(raw, json.load(fh), origin=str(account_file))
    return parse_risk_config(raw)
