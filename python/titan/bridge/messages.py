"""File-based message bridge between the EA and Python (architecture D5).

Messages live in MT5's Common\\Files\\TITAN folder. Each message is a JSON
envelope with schema version, monotonically increasing sequence number, creation
time and TTL. Writers use write-temp-then-rename so readers never see a partial
file. Readers reject anything malformed, stale, from the future, or out of order:
an invalid message is treated as "no message" (fail closed).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
MAX_CLOCK_SKEW_S = 5.0
VALID_SOURCES = {"ea", "python"}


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


def parse_envelope(text: str, now: datetime, last_seq: int | None = None) -> Envelope:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BridgeError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise BridgeError("envelope must be an object")
    try:
        env = Envelope(
            schema_version=int(raw["schema_version"]),
            kind=str(raw["kind"]),
            source=str(raw["source"]),
            seq=int(raw["seq"]),
            created_utc=datetime.strptime(raw["created_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc),
            ttl_s=float(raw["ttl_s"]),
            payload=raw["payload"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise BridgeError(f"malformed envelope: {exc}") from exc
    if env.schema_version != SCHEMA_VERSION:
        raise BridgeError(f"unsupported schema_version {env.schema_version}")
    if env.source not in VALID_SOURCES:
        raise BridgeError(f"unknown source {env.source!r}")
    if not isinstance(env.payload, dict):
        raise BridgeError("payload must be an object")
    if env.ttl_s <= 0:
        raise BridgeError("ttl_s must be positive")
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
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


def read_message(path: str | Path, now: datetime, last_seq: int | None = None) -> Envelope | None:
    """Read and validate a message file. Returns None (= nothing valid) on any problem."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")  # MQL5 may write a BOM
    except (FileNotFoundError, OSError):
        return None
    try:
        return parse_envelope(text, now, last_seq)
    except BridgeError:
        return None
