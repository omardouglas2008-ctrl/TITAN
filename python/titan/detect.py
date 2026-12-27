"""Phase 1 account-setup check: `python -m titan.detect`.

Run on the PC where MT5 is installed and logged in. It reads (never trades, never logs in):
server, login, margin mode, the gold symbol's contract specification and the latest tick,
evaluates health against the config, stores the snapshot in the local database and prints a
report so Omar can confirm the account and instrument identity before anything else happens.

Exit codes
  0  everything read and health OK
  1  everything read, but health BLOCKED (e.g. account not yet confirmed) - expected in Phase 1
  2  MT5 data could not be read (package missing, terminal down, symbol rejected, no tick ...)
  3  configuration invalid
  4  database unavailable
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from titan.common.account_rules import LedgerEntry, Recognition, recognise, rule_set
from titan.common.config import ConfigError, RiskConfig, default_account_file, load_risk_config
from titan.common.health import evaluate_health
from titan.common.logging_setup import setup_logging
from titan.common.models import HealthState, SymbolSpec, instrument_pin_sha256
from titan.data.mt5_connector import MT5Connector, MT5Unavailable, estimate_server_utc_offset_s
from titan.storage import db as dbmod

REPO = Path(__file__).resolve().parents[2]
EXIT_OK, EXIT_BLOCKED, EXIT_MT5, EXIT_CONFIG, EXIT_DB = 0, 1, 2, 3, 4
TICK_WAIT_S = 10.0  # a symbol just added to Market Watch has no quote for a few seconds
# Omar 2026-12-15: TITAN targets the $10k FTMO US Free Trial ("the 100k is passed").
DEFAULT_CONFIG = REPO / "config" / "ftmo_us_free_trial_2step_swing_10k.json"


def _pin_snippet(spec: SymbolSpec) -> dict:
    """The `instrument.expected_spec` block Omar would paste into config after verifying it."""
    from titan.common.models import PINNED_SPEC_KEYS
    return {k: getattr(spec, k) for k in sorted(PINNED_SPEC_KEYS)}


def _print_margin(m) -> None:
    lev = lambda x: "n/a (quote not in account currency)" if x is None else f"1:{x:.2f}"
    print(f"=== Margin (read-only calculation, nothing sent): {m.symbol} ===")
    print(f"Account leverage: 1:{m.account_leverage}  Stop-out: margin call {m.margin_call_level:g}, "
          f"stop-out {m.stop_out_level:g} ({m.stop_out_mode})")
    print(f"1.00 lot buy  @ {m.price_buy}: margin {m.margin_buy_1lot:.2f} {m.account_currency} "
          f"-> leverage on this symbol {lev(m.implied_leverage_buy)}")
    print(f"1.00 lot sell @ {m.price_sell}: margin {m.margin_sell_1lot:.2f} {m.account_currency} "
          f"-> leverage on this symbol {lev(m.implied_leverage_sell)}")
    print(f"Symbol margin fields: initial {m.margin_initial:g}, maintenance {m.margin_maintenance:g}, "
          f"hedged {m.margin_hedged:g} (0 = the broker uses margin rates instead)")


def _inspect(mt5: MT5Connector, name: str, cfg: RiskConfig, account_currency: str | None) -> int:
    spec = mt5.inspect_symbol(name)
    expected = cfg.instrument_expected_spec if name == cfg.instrument_symbol else None
    problems = mt5.assess_symbol(spec, account_currency, expected)
    print(f"=== Symbol inspection (read-only, NOT an acceptance): {name} ===")
    print(json.dumps(asdict(spec), indent=2))
    print("Standard XAU/USD checks:", "pass" if not problems else "; ".join(problems))
    print("If Omar verifies this against the broker/FTMO instrument list, this is the block to pin "
          "as instrument.expected_spec:")
    print(json.dumps(_pin_snippet(spec), indent=2))
    print(f"Pin fingerprint if pinned unchanged in this profile: "
          f"{instrument_pin_sha256(cfg.profile, name, spec.currency_base.upper() == 'USD', _pin_snippet(spec))}")
    try:
        _print_margin(mt5.margin_info(name, wait_s=TICK_WAIT_S))
    except MT5Unavailable as exc:
        print(f"Margin: UNAVAILABLE ({exc}); can't be verified from this run")
        return EXIT_MT5
    return EXIT_OK


def _recognise(mt5: MT5Connector, account, cfg: RiskConfig) -> Recognition:
    """Account size from the full deal history. Order matters here, exact times don't, so an
    unconfirmed server offset (read as 0) can't change the answer."""
    deals = mt5.deals_between(datetime(2015, 1, 1, tzinfo=timezone.utc),
                              datetime.now(timezone.utc) + timedelta(days=2), cfg.server_utc_offset_s or 0)
    entries = [LedgerEntry(d.kind, d.profit if d.kind == "CREDIT" else d.cash) for d in deals]
    return recognise(entries, currency=account.currency, balance=account.balance,
                     profile_size=cfg.initial_capital)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--account-file", default=None, metavar="PATH",
                    help="Omar's confirmed account identity (git-ignored). Default: "
                         "config/local/<profile file name>.account.json next to --config, if present")
    ap.add_argument("--db", default=str(REPO / "data" / "titan.db"))
    ap.add_argument("--terminal-path", default=None, help="path to terminal64.exe (optional)")
    ap.add_argument("--symbol", default=None,
                    help="exact gold symbol when the terminal offers several standard XAU/USD ones. "
                         "A USD-base symbol (e.g. XAUUSD.sim) is accepted only via config.")
    ap.add_argument("--inspect-symbol", default=None, metavar="NAME",
                    help="print a symbol's full spec read-only (for verification), accept nothing")
    args = ap.parse_args(argv)

    log = setup_logging(REPO / "logs")
    account_file = args.account_file
    if account_file is None and default_account_file(args.config).is_file():
        account_file = str(default_account_file(args.config))
    try:
        cfg = load_risk_config(args.config, account_file)
    except (ConfigError, OSError, ValueError) as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        conn = dbmod.connect(args.db)
    except (dbmod.MigrationError, sqlite3.Error, OSError) as exc:
        print(f"DATABASE ERROR: {exc}", file=sys.stderr)
        return EXIT_DB

    mt5 = MT5Connector()
    account = spec = tick = est_offset_s = gold_named = recognition = None
    connected = False
    errors: list[str] = []
    now_ms = int(time.time() * 1000)
    try:
        mt5.connect(args.terminal_path)
        connected = mt5.terminal_connected()
        account = mt5.account()
        if args.inspect_symbol:
            return _inspect(mt5, args.inspect_symbol, cfg, account.currency)
        recognition = _recognise(mt5, account, cfg)
        wanted = args.symbol or cfg.instrument_symbol
        configured = wanted is not None and wanted == cfg.instrument_symbol
        symbol = mt5.find_gold_symbol(wanted, allow_usd_base=configured and cfg.instrument_allow_usd_base)
        spec = mt5.symbol_spec(symbol)
        mt5.assess_symbol(spec, account.currency,
                          cfg.instrument_expected_spec if configured else None)
        tick = mt5.last_tick(symbol, wait_s=TICK_WAIT_S)
        now_ms = int(time.time() * 1000)
        est_offset_s = estimate_server_utc_offset_s(tick.time_msc, now_ms)
    except MT5Unavailable as exc:
        errors.append(str(exc))
        log.error("mt5 detection failed", extra={"data": {"error": str(exc)}})
        if spec is None:
            try:
                gold_named = mt5.gold_named_symbols()
            except MT5Unavailable:
                gold_named = None
    finally:
        mt5.shutdown()

    # Health uses only the offset Omar confirmed in config. The estimate is derived from the
    # same tick, so using it for freshness would be circular (a stale tick could "prove" itself).
    report = evaluate_health(cfg=cfg, terminal_connected=connected, account=account, spec=spec,
                             tick=tick, now_ms=now_ms, db_ok=True,
                             server_utc_offset_s=cfg.server_utc_offset_s,
                             recognition=recognition)
    now = dbmod._now()
    with conn:
        if account is not None:
            conn.execute(
                "INSERT INTO account_snapshots(ts_utc, login, server, company, currency, margin_mode,"
                " leverage, balance, equity) VALUES (?,?,?,?,?,?,?,?,?)",
                (now, account.login, account.server, account.company, account.currency,
                 account.margin_mode.value, account.leverage, account.balance, account.equity))
        if spec is not None and account is not None:
            conn.execute("INSERT INTO symbol_specs(ts_utc, server, symbol, spec_json) VALUES (?,?,?,?)",
                         (now, account.server, spec.name, json.dumps(asdict(spec))))
        conn.execute("INSERT INTO health_checks(ts_utc, state, execution_mode, reasons_json, checks_json)"
                     " VALUES (?,?,?,?,?)", (now, report.state.value, report.execution_mode.value,
                                            json.dumps(report.reasons), json.dumps(report.checks)))

    print("=== TITAN account detection (read-only) ===")
    print(f"Profile: {Path(args.config).name}")
    print(f"Account identity file: {account_file or 'none (identity unverified)'}")
    print(f"Instrument pin: {cfg.instrument_symbol or 'none'} sha256 {cfg.instrument_pin_sha256} "
          "(the EA logs the same value at start if it was built from this profile)")
    if cfg.verification_status is not None:
        print(f"New-account verification: {cfg.verification_status}"
              + (f" (pending: {', '.join(cfg.verification_pending)})" if cfg.verification_pending else ""))
    for e in errors:
        print(f"ERROR: {e}")
    if gold_named is not None:
        print("Gold-named symbols on this terminal (inspect each with --inspect-symbol NAME): "
              + (", ".join(gold_named) or "none"))
    if account is not None:
        print(f"Server: {account.server}\nLogin: {account.login}\nCompany: {account.company}")
        print(f"Margin mode: {account.margin_mode.value} -> {report.execution_mode.value}")
        print(f"Currency: {account.currency}  Leverage: 1:{account.leverage}"
              + ("" if cfg.expected_leverage is None else
                 f" (expected 1:{cfg.expected_leverage} -> "
                 f"{'MATCH' if account.leverage == cfg.expected_leverage else 'MISMATCH'})"))
        print(f"Balance: {account.balance:.2f}  Equity: {account.equity:.2f}")
        if recognition is not None:
            size = "unknown" if recognition.size is None else f"${recognition.size:,.0f}"
            print(f"Account size from its own history: {size} (profile ${cfg.initial_capital:,.0f}) -> "
                  + ("RECOGNISED" if recognition.ok else "BLOCKED: " + ", ".join(recognition.reasons)))
        r = rule_set(cfg.ftmo_rule_set)
        print(f"FTMO rule set: {cfg.ftmo_rule_set or 'not set'} -> daily loss {r.daily_loss_pct:g}%, "
              f"TITAN restricts at {r.daily_restrict_pct:g}% and stops at {r.daily_stop_pct:g}%"
              + ("" if cfg.ftmo_rule_set == r.name else
                 " (strictest set, shown until Omar confirms the order form)"))
        if not cfg.account_confirmed:
            print("Account identity: UNVERIFIED - not treated as the FTMO account "
                  "(see docs/ACCOUNT_VERIFICATION.md)")
        elif report.checks.get("server_matches"):
            print(f"Account identity: matches the account confirmed by {cfg.identity_verified_by}")
        else:
            print("Account identity: DIFFERENT from the confirmed FTMO account")
    if spec is not None:
        expected = cfg.instrument_expected_spec if spec.name == cfg.instrument_symbol else None
        spec_problems = spec.problems(account.currency if account else None, expected)
        print("Gold spec:", json.dumps(asdict(spec), indent=2))
        print(f"Symbol verdict: {'REJECTED' if spec_problems else 'ACCEPTED'}"
              + (f" ({'; '.join(spec_problems)})" if spec_problems else ""))
        if spec.usd_base_explicit:
            print(f"NOTE: {spec.name} reports base currency USD instead of XAU; accepted only because "
                  "config names it, allows it and pins its identity (decision 2026-12-15).")
    if tick is not None:
        print(f"Last tick (server clock): {datetime.fromtimestamp(tick.time_msc / 1000, timezone.utc):%Y-%m-%d %H:%M:%S.%f}")
        print(f"PC clock (UTC):           {datetime.fromtimestamp(now_ms / 1000, timezone.utc):%Y-%m-%d %H:%M:%S.%f}")
        print(f"Bid/Ask: {tick.bid} / {tick.ask}")
    if est_offset_s is not None:
        conf = cfg.server_utc_offset_s
        print(f"Estimated server UTC offset: {est_offset_s / 3600:+.2f} h (estimate; wrong if market closed). "
              + ("Not confirmed in config." if conf is None else
                 f"Confirmed: {conf / 3600:+.2f} h -> {'MATCH' if conf == est_offset_s else 'MISMATCH (DST change?)'}"))
    print(f"Health: {report.state.value}")
    for r in report.reasons:
        print(f"  - {r}")
    print(f"Live trading enabled in config: {cfg.live_trading_enabled}")
    if errors or account is None or spec is None or tick is None:
        return EXIT_MT5
    return EXIT_OK if report.state is HealthState.OK else EXIT_BLOCKED


if __name__ == "__main__":
    raise SystemExit(main())
