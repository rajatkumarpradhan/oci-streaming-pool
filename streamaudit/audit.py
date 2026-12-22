"""Reading a pool inventory and auditing it against the Streaming limits."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

MIN_PARTITIONS = 1
MAX_PARTITIONS = 5
MIN_RETENTION_HOURS = 24
MAX_RETENTION_HOURS = 168
PARTITION_MB_PER_SECOND = 1.0
ACTIVE_STATES = {"ACTIVE"}

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class InventoryError(ValueError):
    """The inventory is missing a field or carries an unusable value."""


@dataclass(frozen=True)
class Stream:
    name: str
    partitions: int
    retention_in_hours: int
    expected_mb_per_second: float = 0.0
    consumer_lag_hours: float = 0.0
    state: str = "ACTIVE"

    @property
    def mb_per_partition(self) -> float:
        if self.partitions <= 0:
            return float("inf")
        return round(self.expected_mb_per_second / self.partitions, 3)


@dataclass
class Pool:
    name: str
    is_private: bool
    streams: list[Stream] = field(default_factory=list)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    target: str
    message: str

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "target": self.target,
            "message": self.message,
        }


def _number(entry: dict, key: str, name: str, default: float | None = None) -> float:
    value = entry.get(key, default)
    if value is None:
        raise InventoryError(f"stream {name} needs {key}")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise InventoryError(f"stream {name} {key} must be a number")
    if value < 0:
        raise InventoryError(f"stream {name} {key} must not be negative")
    return float(value)


def _stream(entry: dict, index: int) -> Stream:
    if not isinstance(entry, dict):
        raise InventoryError(f"stream {index} is not an object")
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise InventoryError(f"stream {index} needs a name")
    partitions = _number(entry, "partitions", name)
    if partitions != int(partitions):
        raise InventoryError(f"stream {name} partitions must be a whole number")
    retention = _number(entry, "retention_in_hours", name)
    if retention != int(retention):
        raise InventoryError(f"stream {name} retention_in_hours must be a whole number")
    return Stream(
        name=name,
        partitions=int(partitions),
        retention_in_hours=int(retention),
        expected_mb_per_second=_number(entry, "expected_mb_per_second", name, 0.0),
        consumer_lag_hours=_number(entry, "consumer_lag_hours", name, 0.0),
        state=str(entry.get("state", "ACTIVE")),
    )


def load_inventory(path: str | Path) -> Pool:
    """Read a pool inventory."""
    try:
        raw = json.loads(Path(path).read_text())
    except OSError as exc:
        raise InventoryError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise InventoryError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise InventoryError(f"{path} must hold a JSON object")

    name = raw.get("name")
    if not isinstance(name, str) or not name:
        raise InventoryError("the pool needs a name")
    is_private = raw.get("is_private", True)
    if not isinstance(is_private, bool):
        raise InventoryError("is_private must be true or false")
    entries = raw.get("streams")
    if not isinstance(entries, list):
        raise InventoryError("streams must be a list")

    streams = [_stream(entry, index) for index, entry in enumerate(entries)]
    names = [stream.name for stream in streams]
    if len(set(names)) != len(names):
        duplicates = sorted({n for n in names if names.count(n) > 1})
        raise InventoryError(f"duplicate stream name: {', '.join(duplicates)}")
    return Pool(name=name, is_private=is_private, streams=streams)


def audit(pool: Pool) -> list[Finding]:
    """Every finding for this pool, worst first."""
    findings: list[Finding] = []

    if not pool.is_private:
        findings.append(
            Finding(
                "STREAM004",
                "high",
                pool.name,
                "the stream pool endpoint is public, so producer traffic leaves the VCN",
            )
        )
    if not pool.streams:
        findings.append(
            Finding("STREAM008", "medium", pool.name, "the pool has no streams")
        )

    for stream in pool.streams:
        if stream.partitions < MIN_PARTITIONS or stream.partitions > MAX_PARTITIONS:
            findings.append(
                Finding(
                    "STREAM001",
                    "high",
                    stream.name,
                    f"{stream.partitions} partitions is outside the "
                    f"{MIN_PARTITIONS}..{MAX_PARTITIONS} the service accepts",
                )
            )
        if (
            stream.retention_in_hours < MIN_RETENTION_HOURS
            or stream.retention_in_hours > MAX_RETENTION_HOURS
        ):
            findings.append(
                Finding(
                    "STREAM002",
                    "high",
                    stream.name,
                    f"{stream.retention_in_hours}h retention is outside "
                    f"{MIN_RETENTION_HOURS}..{MAX_RETENTION_HOURS}h",
                )
            )
        if stream.consumer_lag_hours >= stream.retention_in_hours:
            findings.append(
                Finding(
                    "STREAM003",
                    "high",
                    stream.name,
                    f"a consumer {stream.consumer_lag_hours:g}h behind loses data, "
                    f"because retention is {stream.retention_in_hours}h",
                )
            )
        if stream.state not in ACTIVE_STATES:
            findings.append(
                Finding(
                    "STREAM005",
                    "high",
                    stream.name,
                    f"stream state is {stream.state}, not ACTIVE",
                )
            )
        if stream.mb_per_partition > PARTITION_MB_PER_SECOND:
            findings.append(
                Finding(
                    "STREAM006",
                    "medium",
                    stream.name,
                    f"{stream.mb_per_partition:g} MB/s per partition is over the "
                    f"{PARTITION_MB_PER_SECOND:g} MB/s a partition carries",
                )
            )
        if (
            stream.retention_in_hours == MAX_RETENTION_HOURS
            and stream.expected_mb_per_second < PARTITION_MB_PER_SECOND
        ):
            findings.append(
                Finding(
                    "STREAM009",
                    "low",
                    stream.name,
                    "a week of retention on a stream under 1 MB/s is storage nobody reads",
                )
            )
        if stream.consumer_lag_hours > 0 and stream.expected_mb_per_second == 0:
            findings.append(
                Finding(
                    "STREAM010",
                    "medium",
                    stream.name,
                    f"{stream.consumer_lag_hours:g}h of consumer lag with no measured rate",
                )
            )

    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.code, f.target))
