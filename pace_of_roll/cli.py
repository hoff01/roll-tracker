from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from .config import DEFAULT_SETTINGS_PATH, default_runtime_root, load_settings
from .pipeline import run_pipeline


def _date_argument(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build and email the Complete Roll Pull report."
    )
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS_PATH)
    parser.add_argument("--as-of", type=_date_argument, default=date.today())
    parser.add_argument("--email-mode", choices=("send", "display", "none"), default="send")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use deterministic synthetic data. No Bloomberg connection is attempted.",
    )
    parser.add_argument(
        "--refresh-public-in-demo",
        action="store_true",
        help="Refresh official public holdings and roll files while using synthetic Bloomberg OI data.",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--retry-count", type=int)
    parser.add_argument("--retry-seconds", type=int)
    parser.add_argument(
        "--list-products",
        action="store_true",
        help="Validate the product catalog and print the exact PDF/email order without using Bloomberg or Outlook.",
    )
    return parser


def _configure_logging() -> Path:
    log_dir = default_runtime_root() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"complete_roll_pull_{datetime.now():%Y%m%d_%H%M%S}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )
    return log_path


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.retry_count is not None and args.retry_count < 0:
        raise SystemExit("--retry-count cannot be negative")
    if args.retry_seconds is not None and args.retry_seconds < 0:
        raise SystemExit("--retry-seconds cannot be negative")
    log_path = _configure_logging()
    try:
        settings = load_settings(args.settings)
        if args.list_products:
            print(f"\nProduct catalog: {settings.product_catalog_path}")
            print("PDF/email order:")
            for position, product in enumerate(settings.products, start=1):
                generics = list(product.generic_tickers) + list(
                    product.deferred_generic_tickers
                )
                print(
                    f"  {position}. {product.common_name} [{product.key}] | "
                    f"generics: {', '.join(generics)} | "
                    f"roots: {', '.join(product.contract_roots)} | "
                    f"OI profile: {product.open_interest_profile} | "
                    f"history: {product.history_selection}/{product.history_data_source} "
                    f"({product.effective_history_episodes(settings.report)} rolls)"
                )
            print(f"\nCatalog valid: {len(settings.products)} product(s) enabled.")
            return 0
        result = run_pipeline(
            settings,
            as_of=args.as_of,
            demo=args.demo,
            email_mode=args.email_mode,
            output_dir=args.output_dir,
            retry_count=args.retry_count,
            retry_seconds=args.retry_seconds,
            refresh_public_in_demo=args.refresh_public_in_demo,
        )
    except Exception:
        logging.getLogger(__name__).exception("Complete Roll Pull run failed")
        print(f"\nFAILED. Full log: {log_path}", file=sys.stderr)
        return 1
    print(f"\nPDF: {result['pdf_path']}")
    print(f"Email preview: {result['preview_path']}")
    print(f"Manifest: {result['manifest_path']}")
    print(f"Email status: {result['email_status']}")
    print(f"Log: {log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
