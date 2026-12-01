from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Sequence

from .pipeline import build, load_catalog, validate_inputs


DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "public_roll"


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Normalize oil-index fund holdings and roll schedules.",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="Roll Tracking project root")
    subparsers = parser.add_subparsers(dest="command", required=True)

    build_parser = subparsers.add_parser("build", help="Validate inputs and rebuild normalized outputs")
    build_parser.add_argument("--as-of", type=_iso_date, default=date.today())
    build_parser.add_argument("--months", type=int, default=18)

    positions = subparsers.add_parser("positions", help="Refresh public fund positions and index rolls")
    positions.add_argument("--as-of", type=_iso_date, default=date.today())
    positions.add_argument("--output-dir", type=Path, help="Parent directory for timestamped runs")

    subparsers.add_parser("validate-inputs", help="Validate provider files without writing outputs")
    subparsers.add_parser("list-funds", help="Print configured fund coverage")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.root.expanduser().resolve()
    try:
        if args.command == "positions":
            from .position_view import refresh_positions

            parent = args.output_dir or root / "outputs"
            run_dir = parent / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            print(refresh_positions(root, as_of=args.as_of, run_dir=run_dir.resolve()))
            return 0
        if args.command == "build":
            payload = build(root, as_of=args.as_of, months=args.months)
            print(json.dumps(payload, indent=2))
            return 0
        if args.command == "validate-inputs":
            print(json.dumps(validate_inputs(root), indent=2))
            return 0
        if args.command == "list-funds":
            funds, _indexes = load_catalog(root)
            print("Ticker  Provider    Tier               Holdings mode             Roll mode")
            print("------  ----------  -----------------  ------------------------  --------------------------------")
            for fund in funds:
                print(
                    f"{str(fund['ticker']):<6}  {str(fund['provider']):<10}  "
                    f"{str(fund['coverage_tier']):<17}  {str(fund['holdings_acquisition']):<24}  "
                    f"{fund['roll_acquisition']}"
                )
            return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Roll Tracking error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
