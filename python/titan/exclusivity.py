"""Account exclusivity audit (Package 2, approved 2026-12-16). Read-only.

Omar's directive: TITAN gets exclusive use of the FTMO trial. Before any TITAN trading is enabled
TITAN must verify, not assume, that
  * no NasdaqDay (or any other) positions or pending orders remain,
  * NasdaqDay is detached from both charts and no other EA runs on any chart,
  * no manual or other-EA trading happened since Omar removed NasdaqDay.

This module only classifies what the terminal reports. It never closes, modifies or cancels
anything: foreign positions and orders are reported for Omar to handle himself.

Verdicts
  EXCLUSIVE      every check passed on fresh, matching data
  NOT_EXCLUSIVE  something else is (or was, since the removal time) on the account
  UNVERIFIED     a check could not be completed (no chart report, no removal time, stale or
                 mismatched data). Treated exactly like NOT_EXCLUSIVE for trading purposes.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from titan.common.records import Deal, OpenPosition, Owner, PendingOrder, owner

CHART_REPORT_KIND = "titan_account_audit"
CHART_REPORT_SCHEMA = 1
CHART_REPORT_MAX_AGE = timedelta(minutes=15)
TITAN_EXPERT_NAME = "TITAN"            # mql5/Experts/TITAN/TITAN.mq5


class Verdict(str, Enum):
    EXCLUSIVE = "EXCLUSIVE"
    NOT_EXCLUSIVE = "NOT_EXCLUSIVE"
    UNVERIFIED = "UNVERIFIED"


@dataclass(frozen=True)
class Chart:
    chart_id: int
    symbol: str
    period: str
    expert: str          # "" = no EA attached
    script: str = ""     # a script running at the time (the audit script itself is expected)


@dataclass(frozen=True)
class ChartReport:
    """What TITAN_AccountAudit.mq5 saw inside the terminal (charts are invisible to Python)."""
    written_utc: datetime
    server: str
    login: int
    terminal_path: str
    charts: tuple[Chart, ...]


class ChartReportError(ValueError):
    """The chart report is missing, malformed, stale or for another account."""


def parse_chart_report(raw: Any) -> ChartReport:
    try:
        if raw["kind"] != CHART_REPORT_KIND or raw["schema"] != CHART_REPORT_SCHEMA:
            raise ChartReportError("not a TITAN account-audit report (kind/schema)")
        written = datetime.strptime(raw["written_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        charts = tuple(Chart(chart_id=int(c["chart_id"]), symbol=str(c["symbol"]),
                             period=str(c["period"]), expert=str(c["expert"]),
                             script=str(c.get("script", ""))) for c in raw["charts"])
        if int(raw["chart_count"]) != len(charts):
            raise ChartReportError("chart_count does not match the charts listed (truncated report)")
        return ChartReport(written_utc=written, server=str(raw["server"]), login=int(raw["login"]),
                           terminal_path=str(raw.get("terminal_path", "")), charts=charts)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, ChartReportError):
            raise
        raise ChartReportError(f"malformed chart report: {exc!r}") from exc


def load_chart_report(path: str | Path) -> ChartReport:
    p = Path(path)
    if not p.exists():
        raise ChartReportError(f"no chart report at {p}: run the TITAN_AccountAudit script in the terminal")
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChartReportError(f"chart report unreadable: {exc}") from exc
    return parse_chart_report(raw)


@dataclass(frozen=True)
class Finding:
    severity: str        # BLOCK | INFO
    code: str
    message: str
    ticket: int | None = None


@dataclass
class ExclusivityResult:
    verdict: Verdict
    checked_utc: datetime
    since_utc: datetime | None
    server: str
    login: int
    findings: list[Finding] = field(default_factory=list)
    positions: list[dict] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    deals_since: list[dict] = field(default_factory=list)
    charts: list[dict] = field(default_factory=list)

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "BLOCK"]

    def to_json(self) -> dict:
        def conv(v: Any) -> Any:
            if isinstance(v, datetime):
                return v.isoformat().replace("+00:00", "Z")
            if isinstance(v, Enum):
                return v.value
            if isinstance(v, dict):
                return {k: conv(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [conv(x) for x in v]
            return v
        return conv({"kind": "titan_exclusivity_audit", "verdict": self.verdict,
                     "checked_utc": self.checked_utc, "since_utc": self.since_utc,
                     "server": self.server, "login": self.login,
                     "findings": [asdict(f) for f in self.findings],
                     "positions": self.positions, "orders": self.orders,
                     "deals_since": self.deals_since, "charts": self.charts,
                     "read_only": True,
                     "note": "Audit only: TITAN closed, modified or cancelled nothing."})


def _rec(obj: Any, own: Owner) -> dict:
    d = asdict(obj)
    d["owner"] = own.value
    return d


def assess_exclusivity(*, server: str, login: int, positions: list[OpenPosition],
                       orders: list[PendingOrder], deals: list[Deal], since_utc: datetime | None,
                       chart_report: ChartReport | None, chart_report_error: str | None,
                       now_utc: datetime, journal: frozenset[int] = frozenset(),
                       chart_report_max_age: timedelta = CHART_REPORT_MAX_AGE) -> ExclusivityResult:
    """Classify everything on the account. `deals` must cover since_utc..now_utc."""
    res = ExclusivityResult(verdict=Verdict.EXCLUSIVE, checked_utc=now_utc, since_utc=since_utc,
                            server=server, login=login)
    unverified = False

    def block(code: str, msg: str, ticket: int | None = None) -> None:
        res.findings.append(Finding("BLOCK", code, msg, ticket))

    def unknown(code: str, msg: str) -> None:
        nonlocal unverified
        unverified = True
        res.findings.append(Finding("BLOCK", code, msg))

    # --- open positions and pending orders: anything not proven TITAN's is someone else's ---
    for p in positions:
        own = owner(p.magic, p.identifier, journal)
        res.positions.append(_rec(p, own))
        if own is not Owner.TITAN:
            block("foreign_position" if own is Owner.FOREIGN else "unverified_titan_magic_position",
                  f"{own.value} position {p.ticket}: {p.side} {p.volume:g} {p.symbol} magic {p.magic}"
                  + (f" '{p.comment}'" if p.comment else "") + f" opened {p.time_utc:%Y-%m-%d %H:%M}Z",
                  p.ticket)
    for o in orders:
        own = owner(o.magic, o.ticket, journal)
        res.orders.append(_rec(o, own))
        if own is not Owner.TITAN:
            block("foreign_order" if own is Owner.FOREIGN else "unverified_titan_magic_order",
                  f"{own.value} pending order {o.ticket}: {o.kind} {o.volume:g} {o.symbol} "
                  f"magic {o.magic}", o.ticket)

    # --- trading by others since Omar removed NasdaqDay ---
    if since_utc is None:
        unknown("removal_time_missing",
                "NasdaqDay removal time not given: can't tell old trades from new ones (--since)")
    else:
        if since_utc > now_utc:
            unknown("removal_time_in_future", f"removal time {since_utc:%Y-%m-%d %H:%M}Z is in the future")
        for d in deals:
            if d.time_utc < since_utc:
                continue
            if d.kind == "TRADE":
                own = owner(d.magic, d.position_id, journal)
                res.deals_since.append(_rec(d, own))
                if own is not Owner.TITAN:
                    block("foreign_trading_since_removal",
                          f"{own.value} deal {d.ticket} at {d.time_utc:%Y-%m-%d %H:%M}Z: "
                          f"{d.entry} {d.volume:g} {d.symbol} magic {d.magic}", d.ticket)
            else:
                res.deals_since.append(_rec(d, Owner.FOREIGN))
                res.findings.append(Finding(
                    "INFO", f"{d.kind.lower()}_operation_since_removal",
                    f"{d.kind} operation {d.ticket} at {d.time_utc:%Y-%m-%d %H:%M}Z: {d.cash:+.2f}",
                    d.ticket))

    # --- charts (only the MQL5 audit script can see them) ---
    if chart_report is None:
        unknown("chart_report_missing", chart_report_error or "no chart report")
    else:
        rep = chart_report
        age = now_utc - rep.written_utc
        if rep.login != login or rep.server != server:
            unknown("chart_report_other_account",
                    f"chart report is for {rep.server}/{rep.login}, not {server}/{login}")
        elif age > chart_report_max_age or age < -timedelta(minutes=2):
            unknown("chart_report_stale",
                    f"chart report written {rep.written_utc:%Y-%m-%d %H:%M}Z, "
                    f"{age.total_seconds() / 60:.0f} min ago: run the audit script again")
        elif since_utc is not None and rep.written_utc < since_utc:
            unknown("chart_report_before_removal", "chart report predates the removal time")
        else:
            for c in rep.charts:
                res.charts.append(asdict(c))
                if c.expert and c.expert != TITAN_EXPERT_NAME:
                    block("foreign_expert_on_chart",
                          f"EA '{c.expert}' attached to {c.symbol} {c.period} (chart {c.chart_id})")

    if unverified:
        res.verdict = Verdict.UNVERIFIED
    elif res.blocking:
        res.verdict = Verdict.NOT_EXCLUSIVE
    return res


def render_markdown(res: ExclusivityResult) -> str:
    lines = [f"# TITAN account exclusivity audit: {res.verdict.value}", "",
             f"- Account: {res.server} / login {res.login}",
             f"- Checked: {res.checked_utc:%Y-%m-%d %H:%M:%S} UTC",
             f"- NasdaqDay removal time used: "
             f"{res.since_utc.strftime('%Y-%m-%d %H:%M UTC') if res.since_utc else 'not given'}",
             f"- Open positions: {len(res.positions)}; pending orders: {len(res.orders)}; "
             f"trade deals since removal: {sum(1 for d in res.deals_since if d['kind'] == 'TRADE')}; "
             f"charts checked: {len(res.charts)}",
             "- Read-only: TITAN closed, modified or cancelled nothing.", ""]
    if res.findings:
        lines += ["## Findings", ""]
        lines += [f"- **{f.severity}** `{f.code}`: {f.message}" for f in res.findings]
        lines.append("")
    if res.charts:
        lines += ["## Charts", "", "| Chart | Symbol | Period | EA |", "|---|---|---|---|"]
        lines += [f"| {c['chart_id']} | {c['symbol']} | {c['period']} | {c['expert'] or '(none)'} |"
                  for c in res.charts]
        lines.append("")
    verdict_text = {
        Verdict.EXCLUSIVE: "Nothing but TITAN is on this account. This alone does not enable trading.",
        Verdict.NOT_EXCLUSIVE: "Something else is on, or traded on, this account. TITAN must not trade it.",
        Verdict.UNVERIFIED: "Exclusivity could not be verified. TITAN treats this as not exclusive.",
    }[res.verdict]
    lines += ["## Verdict", "", verdict_text, ""]
    return "\n".join(lines)
