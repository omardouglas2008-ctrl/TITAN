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

import math
import re
from typing import Any

from titan.common.models import AccountSnapshot, MarginMode, SymbolSpec, TickSnapshot


class MT5Unavailable(RuntimeError):
    """MT5 data could not be read or failed validation. Callers must fail closed."""


class AmbiguousSymbol(MT5Unavailable):
    """More than one symbol could be XAUUSD; the user must choose one explicitly."""


# Functions of the MetaTrader5 package the connector may call. Read-only by construction.
READ_ONLY_FUNCTIONS = frozenset({
    "initialize", "shutdown", "last_error", "version", "terminal_info", "account_info",
    "symbols_get", "symbol_info", "symbol_select", "symbol_info_tick",
})

# Base name plus an optional broker suffix such as ".r", "m", "-ECN", "_i", "+", "#".
_GOLD_NAME = re.compile(r"^XAUUSD(?:[._\-+#!]?[A-Z0-9]{0,8})?$", re.IGNORECASE)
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

    def find_gold_symbol(self, preferred: str | None = None) -> str:
        """Return the XAUUSD symbol name. Refuses to guess when several candidates exist.

        `preferred` (e.g. from config after Omar confirms it) must be one of the candidates.
        """
        cands = self.gold_candidates()
        if preferred is not None:
            if preferred not in cands:
                raise MT5Unavailable(f"configured symbol {preferred!r} not found among {cands}")
            return preferred
        if not cands:
            raise MT5Unavailable("no XAUUSD symbol found on this terminal")
        if len(cands) > 1:
            raise AmbiguousSymbol(f"several XAUUSD candidates {cands}; set the symbol explicitly")
        return cands[0]

    def symbol_spec(self, name: str) -> SymbolSpec:
        if not self._call("symbol_select", name, True):
            raise MT5Unavailable(f"cannot select {name} in Market Watch: {self._err()}")
        s = self._call("symbol_info", name)
        if s is None:
            raise MT5Unavailable(f"symbol_info({name}) unavailable: {self._err()}")
        if self._is_gold_usd(s) is False:
            raise MT5Unavailable(f"{name} is not XAU/USD (base {s.currency_base}, profit {s.currency_profit})")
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
                currency_base=str(getattr(s, "currency_base", "") or ""))
        except (AttributeError, TypeError, ValueError) as exc:
            raise MT5Unavailable(f"symbol_info({name}) incomplete: {exc}") from exc

    def validated_symbol_spec(self, name: str, account_currency: str | None = None) -> SymbolSpec:
        """Spec that passed every sanity check, or MT5Unavailable listing the problems."""
        spec = self.symbol_spec(name)
        problems = spec.problems(account_currency)
        if problems:
            raise MT5Unavailable(f"{name} specification invalid: " + "; ".join(problems))
        return spec

    # ---------- prices ----------

    def last_tick(self, name: str) -> TickSnapshot:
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

