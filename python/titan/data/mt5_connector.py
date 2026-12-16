"""Read-only access to a running, already logged-in MetaTrader 5 terminal.

What it reads: account login/server/company/currency/margin mode, the XAUUSD
symbol (including broker suffixes), its contract specification and the latest
tick. What it can never do: place, modify or close orders or positions.

Safety design
- The connector only talks to MT5 through `_ReadOnlyMT5`, which exposes an
  explicit allow-list of read functions. `order_send`, `order_check`,
  `positions_*`, `orders_*` etc. are not reachable through it.
- It never logs in: no login/password parameters exist. The terminal must
  already be logged in by Omar; credentials never pass through Python or git.
- Every failure (package missing, terminal not running, disconnected, missing
  or invalid data, ambiguous symbol) raises `MT5Unavailable`, so callers fail
  closed instead of working with partial data.

Tick time: the MetaTrader5 Python package reports tick times in the trade
server's clock, not real UTC (widely reported behaviour; confirm on Omar's PC
with `python -m titan.detect`, which prints both). Tick age must therefore be
measured with the server's UTC offset: see `estimate_server_utc_offset_s` and
`tick_age_s`.
"""
from __future__ import annotations

import logging
import math
import re
import time
from datetime import datetime
from dataclasses import asdict
from typing import Any

from titan.common.models import (_GOLD_NAME_RE, AccountSnapshot, MarginInfo, MarginMode,
                                 SymbolSpec, TickSnapshot)
from titan.common.records import (Deal, OpenPosition, PendingOrder, deal_from_mt5, order_from_mt5,
                                  position_from_mt5, sort_deals, utc_to_server_epoch_s)


log = logging.getLogger("titan.data.mt5")


class MT5Unavailable(RuntimeError):
    """MT5 data could not be read or failed validation. Callers must fail closed."""


class AmbiguousSymbol(MT5Unavailable):
    """More than one symbol could be XAUUSD; the user must choose one explicitly."""


# Functions of the MetaTrader5 package the connector may call. Read-only by construction.
# positions_get / orders_get / history_deals_get only read (Package 2, approved 2026-12-16: the
# exclusivity audit and the evaluation reports need them). Nothing here can send, modify or
# close an order or position.
# order_calc_margin only computes the margin a hypothetical order would need; it sends nothing
# and changes nothing (Omar 2026-12-16: verify the new account's margin requirements from the
# terminal). order_send and order_check stay unreachable.
READ_ONLY_FUNCTIONS = frozenset({
    "initialize", "shutdown", "last_error", "version", "terminal_info", "account_info",
    "symbols_get", "symbol_info", "symbol_select", "symbol_info_tick",
    "positions_get", "orders_get", "history_deals_get", "order_calc_margin",
})
ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1   # MT5 constants, used only for margin calculation
STOP_OUT_MODES = {0: "percent", 1: "money"}
RES_S_OK = 1          # MT5 last_error() code for "no error" (an empty result, not a failure)
# Margin around a history window: MT5 filters by server-clock seconds; TITAN re-filters in UTC.
HISTORY_MARGIN_S = 2 * 86400

# Base name plus an optional broker suffix such as ".r", "m", "-ECN", "_i", "+", "#". One
# definition (models.is_gold_name), mirrored by the EA's TitanIsGoldName (parity tests).
_GOLD_NAME = _GOLD_NAME_RE
_GOLD_ALIASES = re.compile(r"^GOLD(?:[._\-+#!]?[A-Z0-9]{0,8})?$", re.IGNORECASE)

SECONDS_PER_OFFSET_STEP = 900          # real server offsets are whole quarter-hours
MAX_SERVER_OFFSET_S = 14 * 3600


class _ReadOnlyMT5:
    """Wraps the MetaTrader5 module and refuses every attribute not in READ_ONLY_FUNCTIONS."""

    def __init__(self, module: Any) -> None:
        object.__setattr__(self, "_module", module)

    def __getattr__(self, name: str) -> Any:
        if name not in READ_ONLY_FUNCTIONS:
            raise PermissionError(f"MT5 function {name!r} is not allowed (TITAN connector is read-only)")
        return getattr(object.__getattribute__(self, "_module"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise PermissionError("read-only MT5 wrapper")


def _import_mt5() -> Any:
    try:
        import MetaTrader5  # type: ignore[import-not-found]
    except ImportError as exc:  # not installed, or not Windows
        raise MT5Unavailable(
            "MetaTrader5 Python package not available (Windows only: pip install MetaTrader5)") from exc
    return MetaTrader5


def _finite_pos(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


class MT5Connector:
    def __init__(self, mt5_module: Any | None = None) -> None:
        self._raw = mt5_module
        self._mt5: _ReadOnlyMT5 | None = _ReadOnlyMT5(mt5_module) if mt5_module is not None else None
        self._initialized = False
        # Symbols Omar named explicitly whose broker reports base currency USD instead of XAU
        # (e.g. OANDA/FTMO trial "XAUUSD.sim"). Decision 2026-12-15: accepted only when named.
        self._usd_base_allowed: set[str] = set()

    # ---------- connection ----------

    @property
    def mt5(self) -> _ReadOnlyMT5:
        if self._mt5 is None:
            self._raw = _import_mt5()
            self._mt5 = _ReadOnlyMT5(self._raw)
        return self._mt5

    def _err(self) -> str:
        try:
            return str(self.mt5.last_error())
        except Exception:  # noqa: BLE001 - diagnostics only
            return "unknown"

    def connect(self, terminal_path: str | None = None, timeout_ms: int = 10_000) -> None:
        """Attach to the terminal. Never logs in; the terminal must already be logged in."""
        try:
            ok = (self.mt5.initialize(terminal_path, timeout=timeout_ms) if terminal_path
                  else self.mt5.initialize(timeout=timeout_ms))
        except MT5Unavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - the package raises assorted errors
            raise MT5Unavailable(f"MT5 initialize raised {exc!r}") from exc
        if not ok:
            raise MT5Unavailable(f"MT5 initialize failed: {self._err()}")
        self._initialized = True

    def shutdown(self) -> None:
        if self._initialized:
            try:
                self.mt5.shutdown()
            finally:
                self._initialized = False

    def _call(self, fn: str, *args: Any, **kwargs: Any) -> Any:
        try:
            return getattr(self.mt5, fn)(*args, **kwargs)
        except (MT5Unavailable, PermissionError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise MT5Unavailable(f"MT5 {fn} raised {exc!r}") from exc

    def terminal_connected(self) -> bool:
        """True only if the terminal reports a live connection to the trade server."""
        info = self._call("terminal_info")
        return bool(info is not None and getattr(info, "connected", False))

    # ---------- account ----------

    def account(self) -> AccountSnapshot:
        info = self._call("account_info")
        if info is None:
            raise MT5Unavailable(f"account_info unavailable (not logged in or disconnected): {self._err()}")
        login = getattr(info, "login", 0)
        server = str(getattr(info, "server", "") or "").strip()
        currency = str(getattr(info, "currency", "") or "").strip()
        problems = []
        if not isinstance(login, int) or isinstance(login, bool) or login <= 0:
            problems.append(f"invalid login {login!r}")
        if not server:
            problems.append("empty server name")
        if not re.fullmatch(r"[A-Z]{3}", currency):
            problems.append(f"invalid account currency {currency!r}")
        for f in ("balance", "equity"):
            v = getattr(info, f, None)
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                problems.append(f"invalid {f} {v!r}")
        if problems:
            raise MT5Unavailable("account data invalid: " + "; ".join(problems))
        return AccountSnapshot(
            login=login, server=server, company=str(getattr(info, "company", "") or ""),
            currency=currency, margin_mode=MarginMode.from_mt5(getattr(info, "margin_mode", None)),
            leverage=int(getattr(info, "leverage", 0) or 0),
            balance=float(info.balance), equity=float(info.equity),
            trade_allowed=bool(getattr(info, "trade_allowed", False)),
            trade_expert=bool(getattr(info, "trade_expert", False)))

    # ---------- symbol ----------

    @staticmethod
    def _is_gold_usd(sym: Any) -> bool | None:
        """True/False when the symbol reports its currencies, None when it doesn't."""
        base = getattr(sym, "currency_base", None)
        profit = getattr(sym, "currency_profit", None)
        if not base or not profit:
            return None
        return str(base).upper() == "XAU" and str(profit).upper() == "USD"

    def gold_candidates(self) -> list[str]:
        """All symbols that look like spot gold vs USD (XAUUSD + suffix, or GOLD aliases)."""
        syms = self._call("symbols_get")
        if syms is None:
            raise MT5Unavailable(f"symbols_get failed: {self._err()}")
        by_name = [s for s in syms if _GOLD_NAME.match(str(getattr(s, "name", "")))]
        aliases = [s for s in syms if _GOLD_ALIASES.match(str(getattr(s, "name", "")))]
        out = []
        for s in by_name:
            if self._is_gold_usd(s) is not False:      # unknown currencies: keep, checked later
                out.append(s.name)
        if not out:                                     # only then consider names like "GOLD"
            out = [s.name for s in aliases if self._is_gold_usd(s) is True]
        return sorted(set(out))

    def find_gold_symbol(self, preferred: str | None = None, allow_usd_base: bool = False) -> str:
        """Return the XAUUSD symbol name. Refuses to guess when several candidates exist.

        `preferred` (from config after Omar confirms it, or --symbol) must be one of the
        candidates, or (decision 2026-12-15) an XAUUSD-named symbol whose broker reports base
        currency USD instead of XAU, e.g. "XAUUSD.sim". That exception needs BOTH the explicit
        name and `allow_usd_base` (config `instrument.allow_usd_base_currency`, set only by
        Omar); the spec must then also match the identity pinned in config
        (`SymbolSpec.problems(expected=...)`). Auto-detection never picks such a symbol.
        """
        cands = self.gold_candidates()
        if preferred is not None:
            if preferred in cands:
                log.info("gold symbol %s selected (explicit, standard XAU/USD)" % preferred,
                         extra={"data": {"candidates": cands}})
                return preferred
            if self._usd_base_gold(preferred) and not allow_usd_base:
                log.error("symbol %s reports base currency USD; rejected because the USD-base "
                          "exception is not enabled in config" % preferred)
                raise MT5Unavailable(
                    f"{preferred!r} reports base currency USD, not XAU: accepted only when config "
                    "instrument.symbol names it, allow_usd_base_currency is true and its identity "
                    "is pinned (see docs/ACCOUNT_VERIFICATION.md); inspect it with --inspect-symbol")
            if self._usd_base_gold(preferred):
                self._usd_base_allowed.add(preferred)
                log.warning("gold symbol %s selected under USD-base compatibility exception "
                            "(explicit name only; spec checks still apply)" % preferred,
                            extra={"data": {"candidates": cands}})
                return preferred
            log.error("configured symbol %r rejected" % preferred, extra={"data": {"candidates": cands}})
            raise MT5Unavailable(f"configured symbol {preferred!r} not found among {cands}")
        if not cands:
            log.error("no XAUUSD symbol found")
            raise MT5Unavailable("no XAUUSD symbol found on this terminal")
        if len(cands) > 1:
            log.error("ambiguous gold symbols", extra={"data": {"candidates": cands}})
            raise AmbiguousSymbol(f"several XAUUSD candidates {cands}; set the symbol explicitly")
        log.info("gold symbol %s auto-detected" % cands[0], extra={"data": {"candidates": cands}})
        return cands[0]

    def gold_named_symbols(self) -> list[str]:
        """Every symbol whose NAME looks like gold vs USD, whatever currencies it reports.
        For verification output only (Omar picks what to inspect); never an acceptance."""
        syms = self._call("symbols_get")
        if syms is None:
            raise MT5Unavailable(f"symbols_get failed: {self._err()}")
        names = {str(getattr(s, "name", "")) for s in syms}
        return sorted(n for n in names if _GOLD_NAME.match(n) or _GOLD_ALIASES.match(n))

    def margin_info(self, name: str, wait_s: float = 0.0) -> MarginInfo:
        """Margin for 1.00 lot buy and sell at the current quote, plus the account's leverage and
        stop-out levels. Read-only: order_calc_margin only calculates. Anything missing or
        non-finite raises MT5Unavailable (nothing is guessed)."""
        info = self._call("account_info")
        if info is None:
            raise MT5Unavailable(f"account_info unavailable: {self._err()}")
        if not self._call("symbol_select", name, True):
            raise MT5Unavailable(f"cannot select {name} in Market Watch: {self._err()}")
        s = self._call("symbol_info", name)
        if s is None:
            raise MT5Unavailable(f"symbol_info({name}) unavailable: {self._err()}")
        tick = self.last_tick(name, wait_s=wait_s)
        leverage = getattr(info, "leverage", None)
        mode = STOP_OUT_MODES.get(getattr(info, "margin_so_mode", None))
        call_lvl, so_lvl = getattr(info, "margin_so_call", None), getattr(info, "margin_so_so", None)
        contract = getattr(s, "trade_contract_size", None)
        problems = []
        if not isinstance(leverage, int) or isinstance(leverage, bool) or leverage <= 0:
            problems.append(f"account leverage {leverage!r}")
        if mode is None:
            problems.append(f"stop-out mode {getattr(info, 'margin_so_mode', None)!r}")
        for label, v in (("margin call level", call_lvl), ("stop-out level", so_lvl)):
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0:
                problems.append(f"{label} {v!r}")
        if not _finite_pos(contract):
            problems.append(f"contract size {contract!r}")
        margins = {}
        for side, otype, price in (("buy", ORDER_TYPE_BUY, tick.ask), ("sell", ORDER_TYPE_SELL, tick.bid)):
            m = self._call("order_calc_margin", otype, name, 1.0, price)
            if not _finite_pos(m):
                problems.append(f"{side} margin {m!r} ({self._err()})")
            margins[side] = m
        sym_margins = {}
        for f in ("margin_initial", "margin_maintenance", "margin_hedged"):
            v = getattr(s, f, None)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0:
                problems.append(f"{f} {v!r}")
            sym_margins[f] = v
        if problems:
            raise MT5Unavailable(f"margin data for {name} unusable: " + "; ".join(problems))
        acct_ccy = str(getattr(info, "currency", "") or "")
        same_ccy = str(getattr(s, "currency_profit", "")).upper() == acct_ccy.upper() != ""
        notional_buy = float(contract) * tick.ask if same_ccy else None
        notional_sell = float(contract) * tick.bid if same_ccy else None
        return MarginInfo(
            symbol=name, account_currency=acct_ccy, account_leverage=leverage,
            stop_out_mode=mode, margin_call_level=float(call_lvl), stop_out_level=float(so_lvl),
            contract_size=float(contract), price_buy=tick.ask, price_sell=tick.bid,
            margin_buy_1lot=float(margins["buy"]), margin_sell_1lot=float(margins["sell"]),
            notional_buy_1lot=notional_buy,
            implied_leverage_buy=(notional_buy / margins["buy"] if same_ccy else None),
            implied_leverage_sell=(notional_sell / margins["sell"] if same_ccy else None),
            margin_initial=float(sym_margins["margin_initial"]),
            margin_maintenance=float(sym_margins["margin_maintenance"]),
            margin_hedged=float(sym_margins["margin_hedged"]))

    def _usd_base_gold(self, name: str) -> bool:
        if not _GOLD_NAME.match(name):
            return False
        syms = self._call("symbols_get")
        sym = next((x for x in (syms or []) if getattr(x, "name", None) == name), None)
        return (sym is not None and str(getattr(sym, "currency_base", "")).upper() == "USD"
                and str(getattr(sym, "currency_profit", "")).upper() == "USD")

    def symbol_spec(self, name: str) -> SymbolSpec:
        if not self._call("symbol_select", name, True):
            raise MT5Unavailable(f"cannot select {name} in Market Watch: {self._err()}")
        s = self._call("symbol_info", name)
        if s is None:
            raise MT5Unavailable(f"symbol_info({name}) unavailable: {self._err()}")
        usd_base_ok = (name in self._usd_base_allowed
                       and str(getattr(s, "currency_base", "")).upper() == "USD"
                       and str(getattr(s, "currency_profit", "")).upper() == "USD")
        if self._is_gold_usd(s) is False and not usd_base_ok:
            raise MT5Unavailable(f"{name} is not XAU/USD (base {s.currency_base}, profit {s.currency_profit})")
        return self._to_spec(s, usd_base_ok)

    @staticmethod
    def _to_spec(s: Any, usd_base_ok: bool) -> SymbolSpec:
        name = getattr(s, "name", "?")
        try:
            return SymbolSpec(
                name=s.name, digits=int(s.digits), point=float(s.point),
                tick_size=float(s.trade_tick_size), tick_value=float(s.trade_tick_value),
                tick_value_loss=float(s.trade_tick_value_loss),
                contract_size=float(s.trade_contract_size), volume_min=float(s.volume_min),
                volume_step=float(s.volume_step), volume_max=float(s.volume_max),
                stops_level=int(s.trade_stops_level), freeze_level=int(s.trade_freeze_level),
                trade_mode=int(s.trade_mode), filling_mode=int(s.filling_mode),
                currency_profit=str(s.currency_profit),
                currency_base=str(getattr(s, "currency_base", "") or ""),
                usd_base_explicit=usd_base_ok,
                calc_mode=(int(s.trade_calc_mode) if getattr(s, "trade_calc_mode", None) is not None
                           else None),
                currency_margin=str(getattr(s, "currency_margin", "") or ""),
                description=str(getattr(s, "description", "") or ""),
                path=str(getattr(s, "path", "") or ""))
        except (AttributeError, TypeError, ValueError) as exc:
            raise MT5Unavailable(f"symbol_info({name}) incomplete: {exc}") from exc

    def inspect_symbol(self, name: str) -> SymbolSpec:
        """Read a symbol's spec for display only (no acceptance; USD-base flag never set)."""
        if not self._call("symbol_select", name, True):
            raise MT5Unavailable(f"cannot select {name} in Market Watch: {self._err()}")
        s = self._call("symbol_info", name)
        if s is None:
            raise MT5Unavailable(f"symbol_info({name}) unavailable: {self._err()}")
        return self._to_spec(s, usd_base_ok=False)

    @staticmethod
    def assess_symbol(spec: SymbolSpec, account_currency: str | None = None,
                      expected: dict | None = None) -> list[str]:
        """Validate and log the exact spec with the accept/reject verdict and its reasons."""
        problems = spec.problems(account_currency, expected)
        how = ("explicit name, USD-base compatibility exception" if spec.usd_base_explicit
               else "standard XAU/USD")
        log.log(logging.WARNING if problems else logging.INFO,
                "symbol %s %s" % (spec.name, "REJECTED" if problems else "ACCEPTED"),
                extra={"data": {"symbol": spec.name, "verdict": "REJECTED" if problems else "ACCEPTED",
                                "basis": how, "reasons": problems, "spec": asdict(spec),
                                "account_currency": account_currency}})
        return problems

    def validated_symbol_spec(self, name: str, account_currency: str | None = None,
                              expected: dict | None = None) -> SymbolSpec:
        """Spec that passed every sanity check, or MT5Unavailable listing the problems."""
        spec = self.symbol_spec(name)
        problems = self.assess_symbol(spec, account_currency, expected)
        if problems:
            raise MT5Unavailable(f"{name} specification invalid: " + "; ".join(problems))
        return spec

    # ---------- positions, orders, deals (read-only) ----------

    def _records(self, fn: str, *args: Any) -> tuple:
        """Every record the terminal returns, or MT5Unavailable. None counts as empty only when
        MT5 itself reports no error; anything else fails closed."""
        out = self._call(fn, *args)
        if out is None:
            code = self.mt5.last_error()
            if not (isinstance(code, tuple) and code and code[0] == RES_S_OK):
                raise MT5Unavailable(f"{fn} failed: {code}")
            return ()
        return tuple(out)

    def _convert(self, fn: str, conv: Any, recs: tuple, offset_s: int) -> list:
        try:
            return [conv(r, offset_s) for r in recs]
        except (AttributeError, TypeError, ValueError) as exc:
            raise MT5Unavailable(f"{fn} returned an incomplete record: {exc}") from exc

    def open_positions(self, server_utc_offset_s: int) -> list[OpenPosition]:
        """All open positions on the account, every symbol and every owner."""
        return self._convert("positions_get", position_from_mt5, self._records("positions_get"),
                             server_utc_offset_s)

    def pending_orders(self, server_utc_offset_s: int) -> list[PendingOrder]:
        """All pending orders on the account, every symbol and every owner."""
        return self._convert("orders_get", order_from_mt5, self._records("orders_get"),
                             server_utc_offset_s)

    def deals_between(self, from_utc: datetime, to_utc: datetime,
                      server_utc_offset_s: int) -> list[Deal]:
        """Deals with from_utc <= time < to_utc, oldest first (all symbols, all owners)."""
        if from_utc.tzinfo is None or to_utc.tzinfo is None:
            raise ValueError("deals_between needs timezone-aware UTC datetimes")
        lo = utc_to_server_epoch_s(from_utc, server_utc_offset_s) - HISTORY_MARGIN_S
        hi = utc_to_server_epoch_s(to_utc, server_utc_offset_s) + HISTORY_MARGIN_S
        deals = self._convert("history_deals_get", deal_from_mt5,
                              self._records("history_deals_get", lo, hi), server_utc_offset_s)
        return sort_deals(d for d in deals if from_utc <= d.time_utc < to_utc)

    def contract_values(self, name: str) -> tuple[float, float] | None:
        """(tick_size, tick_value_loss) of any symbol, for risk-to-stop figures in reports, or None
        when the terminal doesn't report usable values (the risk is then shown as unbounded)."""
        s = self._call("symbol_info", name)
        if s is None:
            return None
        ts, tvl = getattr(s, "trade_tick_size", None), getattr(s, "trade_tick_value_loss", None)
        return (float(ts), float(tvl)) if _finite_pos(ts) and _finite_pos(tvl) else None

    # ---------- prices ----------

    def last_tick(self, name: str, wait_s: float = 0.0, poll_s: float = 0.5) -> TickSnapshot:
        """Latest tick. A symbol just added to Market Watch has bid/ask 0 until its first quote
        arrives, so `wait_s` lets callers wait for it; still invalid afterwards = refused."""
        deadline = time.monotonic() + max(0.0, wait_s)
        while True:
            try:
                return self._last_tick_once(name)
            except MT5Unavailable:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(poll_s)

    def _last_tick_once(self, name: str) -> TickSnapshot:
        t = self._call("symbol_info_tick", name)
        if t is None:
            raise MT5Unavailable(f"no tick for {name}: {self._err()}")
        bid, ask, tms = getattr(t, "bid", None), getattr(t, "ask", None), getattr(t, "time_msc", None)
        if not (_finite_pos(bid) and _finite_pos(ask)):
            raise MT5Unavailable(f"{name} bid/ask invalid ({bid!r}/{ask!r})")
        if ask < bid:
            raise MT5Unavailable(f"{name} crossed quote: ask {ask} < bid {bid}")
        if not isinstance(tms, int) or isinstance(tms, bool) or tms <= 0:
            raise MT5Unavailable(f"{name} tick time invalid ({tms!r})")
        return TickSnapshot(time_msc=tms, bid=float(bid), ask=float(ask))


# ---------- tick freshness (server clock aware) ----------

def estimate_server_utc_offset_s(tick_time_msc: int, now_utc_ms: int) -> int:
    """Estimate server clock - UTC from a *recent* tick, rounded to a quarter-hour.

    Only valid while the market is active (a tick older than ~7 minutes can round to the
    wrong step). It's an estimate for Omar to confirm, never a trusted value.
    """
    diff_s = (tick_time_msc - now_utc_ms) / 1000
    off = int(round(diff_s / SECONDS_PER_OFFSET_STEP) * SECONDS_PER_OFFSET_STEP)
    if abs(off) > MAX_SERVER_OFFSET_S:
        raise MT5Unavailable(f"implausible server offset {off}s")
    return off


def tick_age_s(tick: TickSnapshot, now_utc_ms: int, server_utc_offset_s: int) -> float:
    """Seconds since the tick, after converting the server-clock tick time to UTC."""
    return (now_utc_ms - (tick.time_msc - server_utc_offset_s * 1000)) / 1000

