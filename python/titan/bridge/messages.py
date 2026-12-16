"""File-based message bridge between the EA and Python (architecture D5).

Messages live in MT5's Common\\Files\\TITAN folder. Each message is a JSON
envelope with schema version, monotonically increasing sequence number, creation
time and TTL. Writers use write-temp-then-rename so readers never see a partial
file. Readers reject anything malformed, stale, from the future, or out of order:
an invalid message is treated as "no message" (fail closed).
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
MAX_CLOCK_SKEW_S = 5.0
VALID_SOURCES = {"ea", "python"}
MAX_TTL_S = 3600.0
MAX_MESSAGE_BYTES = 1_000_000
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class BridgeError(ValueError):
    pass


@dataclass(frozen=True)
class Envelope:
    schema_version: int
    kind: str
    source: str
    seq: int
    created_utc: datetime
    ttl_s: float
    payload: dict

    def to_json(self) -> str:
        return json.dumps({
            "schema_version": self.schema_version,
            "kind": self.kind,
            "source": self.source,
            "seq": self.seq,
            "created_utc": self.created_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ttl_s": self.ttl_s,
            "payload": self.payload,
        }, separators=(",", ":"))


def _reject_constant(name: str) -> None:
    raise BridgeError(f"non-finite number {name} not allowed")


def parse_envelope(text: str, now: datetime, last_seq: int | None = None) -> Envelope:
    if len(text) > MAX_MESSAGE_BYTES:
        raise BridgeError("message too large")
    try:
        raw = json.loads(text, parse_constant=_reject_constant)
    except (json.JSONDecodeError, BridgeError) as exc:
        raise BridgeError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise BridgeError("envelope must be an object")
    missing = {"schema_version", "kind", "source", "seq", "created_utc", "ttl_s", "payload"} - raw.keys()
    if missing:
        raise BridgeError(f"malformed envelope: missing {sorted(missing)}")
    # Strict types: no "1" for 1, no true for 1, no 5.7 truncated to 5.
    for key in ("schema_version", "seq"):
        if type(raw[key]) is not int:
            raise BridgeError(f"{key} must be an integer")
    if raw["seq"] < 0:
        raise BridgeError("seq must be >= 0")
    for key in ("kind", "source", "created_utc"):
        if not isinstance(raw[key], str):
            raise BridgeError(f"{key} must be a string")
    if not _KIND.match(raw["kind"]):
        raise BridgeError(f"invalid kind {raw['kind']!r}")
    if type(raw["ttl_s"]) not in (int, float) or not math.isfinite(raw["ttl_s"]):
        raise BridgeError("ttl_s must be a finite number")
    if not 0 < raw["ttl_s"] <= MAX_TTL_S:
        raise BridgeError(f"ttl_s must be in (0, {MAX_TTL_S:g}]")
    try:
        created = datetime.strptime(raw["created_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise BridgeError(f"malformed created_utc: {exc}") from exc
    env = Envelope(schema_version=raw["schema_version"], kind=raw["kind"], source=raw["source"],
                   seq=raw["seq"], created_utc=created, ttl_s=float(raw["ttl_s"]),
                   payload=raw["payload"])
    if env.schema_version != SCHEMA_VERSION:
        raise BridgeError(f"unsupported schema_version {env.schema_version}")
    if env.source not in VALID_SOURCES:
        raise BridgeError(f"unknown source {env.source!r}")
    if not isinstance(env.payload, dict):
        raise BridgeError("payload must be an object")
    age = (now - env.created_utc).total_seconds()
    if age < -MAX_CLOCK_SKEW_S:
        raise BridgeError(f"message from the future ({-age:.1f}s)")
    if age > env.ttl_s:
        raise BridgeError(f"stale message ({age:.1f}s > ttl {env.ttl_s}s)")
    if last_seq is not None and env.seq <= last_seq:
        raise BridgeError(f"out-of-order or replayed seq {env.seq} <= {last_seq}")
    return env


def atomic_write(path: str | Path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp name: two writers never share a temp file.
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    # On Windows os.replace fails while a reader holds the target open; retry briefly.
    for attempt in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def read_message(path: str | Path, now: datetime, last_seq: int | None = None) -> Envelope | None:
    """Read and validate a message file. Returns None (= nothing valid) on any problem."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")  # MQL5 may write a BOM
    except (OSError, UnicodeDecodeError):  # missing, locked, or not valid UTF-8
        return None
    try:
        return parse_envelope(text, now, last_seq)
    except BridgeError:
        return None


class BridgeReader:
    """Reads one channel with replay protection that survives restarts (DB table bridge_state).

    A message is new when its seq is above the last accepted seq. A lower seq is accepted only
    as a *sequence reset* (the EA's persisted counter was lost) when it is fresh (TTL) and was
    created strictly after the last accepted message; anything else is a replay and ignored.
    """

    def __init__(self, conn, channel: str, logger=None) -> None:
        import logging
        self.conn, self.channel = conn, channel
        self.log = logger or logging.getLogger("titan.bridge")

    def _state(self) -> tuple[int, datetime] | None:
        row = self.conn.execute("SELECT last_seq, last_created_utc FROM bridge_state WHERE channel=?",
                                (self.channel,)).fetchone()
        if row is None:
            return None
        return int(row[0]), datetime.fromisoformat(row[1])

    def read(self, path: str | Path, now: datetime) -> Envelope | None:
        env = read_message(path, now)          # format, freshness and type checks
        if env is None:
            return None
        state = self._state()
        if state is not None:
            last_seq, last_created = state
            if env.seq <= last_seq:
                if env.created_utc > last_created:
                    self.log.warning("bridge sequence reset accepted", extra={"data": {
                        "channel": self.channel, "seq": env.seq, "last_seq": last_seq}})
                else:
                    return None                # replay / already processed
            elif env.created_utc < last_created:
                self.log.warning("bridge message older than last accepted; ignored", extra={"data": {
                    "channel": self.channel, "seq": env.seq}})
                return None
        with self.conn:
            self.conn.execute(
                "INSERT INTO bridge_state(channel, last_seq, last_created_utc, updated_utc) VALUES (?,?,?,?)"
                " ON CONFLICT(channel) DO UPDATE SET last_seq=excluded.last_seq,"
                " last_created_utc=excluded.last_created_utc, updated_utc=excluded.updated_utc",
                (self.channel, env.seq, env.created_utc.isoformat(), now.isoformat()))
        return env
