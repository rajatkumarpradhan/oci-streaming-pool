"""Command line entry point for the Streaming pool audit."""

from __future__ import annotations

import argparse
import json
import sys

from .audit import InventoryError, audit, load_inventory

SEVERITIES = ("high", "medium", "low")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="streamaudit", description="Audit an OCI Streaming pool inventory."
    )
    parser.add_argument("inventory", help="pool inventory JSON")
    parser.add_argument(
        "--fail-on",
        choices=("none",) + SEVERITIES,
        default="none",
        help="exit 2 when a finding at this severity or worse is present",
    )
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        pool = load_inventory(args.inventory)
    except InventoryError as exc:
        print(f"streamaudit: {exc}", file=sys.stderr)
        return 1

    findings = audit(pool)
    counts = {level: 0 for level in SEVERITIES}
    for finding in findings:
        counts[finding.severity] += 1

    if args.json:
        print(
            json.dumps(
                {
                    "pool": pool.name,
                    "is_private": pool.is_private,
                    "streams": len(pool.streams),
                    "counts": counts,
                    "findings": [finding.as_dict() for finding in findings],
                },
                indent=2,
            )
        )
    else:
        print(
            f"{pool.name}: {len(pool.streams)} streams, {len(findings)} findings "
            + " ".join(f"{level}={counts[level]}" for level in SEVERITIES if counts[level])
        )
        for finding in findings:
            print(f"  [{finding.severity}] {finding.code} {finding.target}: {finding.message}")
        if not findings:
            print("  no findings")

    if args.fail_on != "none":
        limit = SEVERITIES.index(args.fail_on)
        if any(SEVERITIES.index(f.severity) <= limit for f in findings):
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
