from __future__ import annotations

import hashlib
import csv
import json
import logging
import shutil
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from pypdf import PdfReader

from .analytics import build_roll_reports
from .bloomberg import (
    BloombergError,
    BloombergUnavailableError,
    pull_bloomberg_data,
    pull_bloomberg_roll_reference_snapshot,
)
from .charts import holdings_appendix_page_count, render_reports
from .config import REPO_ROOT, ReportSettings, Settings, default_runtime_root
from .demo import generate_demo_data
from .emailer import OutlookUnavailableError, deliver_outlook, read_recipients, write_html_preview
from .models import ProductRollReport
from .roll_pressure import ProductRollPressure, build_product_roll_pressure
from roll_tracking.pipeline import build as build_roll_tracking
from roll_tracking.public_sources import refresh_public_documents
from roll_tracking.reporting import RollIntelligenceReport, build_roll_intelligence


LOGGER = logging.getLogger(__name__)


class ReportFreshnessError(RuntimeError):
    """The report is too old or internally inconsistent to deliver."""


class ReportAssetError(RuntimeError):
    """The PDF or inline images failed the pre-delivery integrity checks."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_whole_lot_outputs(
    roll_report: RollIntelligenceReport,
    product_roll_pressure: list[ProductRollPressure],
) -> int:
    """Block delivery if any report/export lot field is fractional."""

    checked = 0

    def require_whole(value: int | float | None, label: str) -> None:
        nonlocal checked
        if value is None:
            return
        checked += 1
        if not float(value).is_integer():
            raise ReportAssetError(f"Fractional lot value is not allowed: {label}={value}")

    for window in roll_report.summary_windows:
        require_whole(window.outgoing_lots, f"summary_windows.{window.owner}.outgoing_lots")
        require_whole(
            window.estimated_lots_per_day,
            f"summary_windows.{window.owner}.estimated_lots_per_day",
        )
    for fund in roll_report.funds:
        for line in fund.mix:
            require_whole(line.contracts, f"funds.{fund.ticker}.{line.contract}.contracts")
    for projection_group_name, projections in (
        ("five_day", roll_report.five_day_lot_projections),
        ("thirty_day", roll_report.thirty_day_lot_projections),
        ("month_end", roll_report.month_end_lot_projections),
    ):
        for projection in projections:
            for day, value in projection.lots_by_date.items():
                require_whole(
                    value,
                    f"{projection_group_name}.{projection.fund_ticker}.{projection.product}.{day}",
                )
    for total_group_name, totals in (
        ("daily", roll_report.daily_product_roll_totals),
        ("month_end_daily", roll_report.month_end_daily_product_roll_totals),
    ):
        for total in totals:
            require_whole(total.announced_lots, f"{total_group_name}.{total.product}.announced_lots")
            require_whole(total.methodology_lots, f"{total_group_name}.{total.product}.methodology_lots")
            require_whole(total.total_lots, f"{total_group_name}.{total.product}.total_lots")
    for pressure in product_roll_pressure:
        for field_name in (
            "tracked_front_gross_lots",
            "tracked_front_signed_lots",
            "tracked_deferred_gross_lots",
            "tracked_deferred_signed_lots",
            "announced_lots_to_month_end",
            "methodology_lots_to_month_end",
            "scheduled_lots_to_month_end",
            "observed_unscheduled_lots_to_month_end",
            "total_needed_lots_to_month_end",
            "total_lots_to_month_end",
            "announced_lots_next_30_days",
            "methodology_lots_next_30_days",
            "scheduled_lots_next_30_days",
            "observed_unscheduled_lots_next_30_days",
            "total_needed_lots_next_30_days",
        ):
            require_whole(getattr(pressure, field_name), f"pressure.{pressure.product}.{field_name}")
        for contract in pressure.front_three_contracts:
            for field_name in (
                "tracked_gross_lots",
                "tracked_signed_lots",
                "announced_outflow_next_30_days",
                "methodology_outflow_next_30_days",
                "observed_unscheduled_outflow_next_30_days",
                "total_known_roll_need_next_30_days",
            ):
                require_whole(
                    getattr(contract, field_name),
                    f"pressure.{pressure.product}.{contract.contract}.{field_name}",
                )
        for detail in pressure.fund_roll_details:
            for field_name in (
                "announced_lots_next_30_days",
                "methodology_lots_next_30_days",
                "observed_unscheduled_lots_next_30_days",
                "total_known_lots_next_30_days",
            ):
                require_whole(
                    getattr(detail, field_name),
                    f"pressure.{pressure.product}.{detail.fund_ticker}.{field_name}",
                )
    return checked


def _run_directory(output_dir: Path | None, runtime_root: Path) -> Path:
    if output_dir is not None:
        result = output_dir.expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        result = runtime_root / "runs" / stamp
    result.mkdir(parents=True, exist_ok=True)
    return result


def _business_day_distance(start: date, end: date) -> int:
    if start <= end:
        return int(np.busday_count(np.datetime64(start), np.datetime64(end)))
    return -int(np.busday_count(np.datetime64(end), np.datetime64(start)))


def validate_report_freshness(
    reports: list[ProductRollReport],
    requested_as_of: date,
    report_settings: ReportSettings,
) -> dict[str, Any]:
    if not reports:
        raise ReportFreshnessError("No product reports were produced")
    products: dict[str, dict[str, Any]] = {}
    for report in reports:
        age = _business_day_distance(report.as_of, requested_as_of)
        if age < 0:
            raise ReportFreshnessError(
                f"{report.product.display_name}: Bloomberg OI date {report.as_of.isoformat()} "
                f"is later than requested as-of date {requested_as_of.isoformat()}"
            )
        if age > report_settings.max_data_age_business_days:
            raise ReportFreshnessError(
                f"{report.product.display_name}: latest common front/deferred OI is "
                f"{report.as_of.isoformat()} ({age} business days old); delivery is blocked above "
                f"{report_settings.max_data_age_business_days} business days"
            )
        products[report.product.key] = {
            "display_name": report.product.display_name,
            "data_through": report.as_of.isoformat(),
            "age_business_days": age,
        }
    oldest = min(report.as_of for report in reports)
    newest = max(report.as_of for report in reports)
    spread = _business_day_distance(oldest, newest)
    if spread > report_settings.max_product_date_spread_business_days:
        raise ReportFreshnessError(
            f"Product OI dates span {spread} business days ({oldest.isoformat()} through "
            f"{newest.isoformat()}); delivery is blocked above "
            f"{report_settings.max_product_date_spread_business_days} business days"
        )
    return {
        "passed": True,
        "requested_as_of": requested_as_of.isoformat(),
        "common_data_through": oldest.isoformat(),
        "newest_product_data": newest.isoformat(),
        "product_date_spread_business_days": spread,
        "limits": {
            "max_data_age_business_days": report_settings.max_data_age_business_days,
            "max_product_date_spread_business_days": report_settings.max_product_date_spread_business_days,
        },
        "products": products,
    }


def validate_report_assets(
    reports: list[ProductRollReport],
    roll_report: RollIntelligenceReport,
    product_roll_pressure: list[ProductRollPressure],
    pdf_path: Path,
    image_paths: dict[str, Path],
    run_dir: Path,
) -> dict[str, Any]:
    whole_lot_values_checked = _validate_whole_lot_outputs(
        roll_report,
        product_roll_pressure,
    )
    expected_keys = [report.product.key for report in reports]
    if list(image_paths) != expected_keys:
        raise ReportAssetError(
            f"Inline image order/coverage mismatch: expected {expected_keys}, got {list(image_paths)}"
        )
    pdf_files = sorted(run_dir.glob("*.pdf"))
    if len(pdf_files) != 1 or pdf_files[0].resolve() != pdf_path.resolve():
        raise ReportAssetError(
            f"Exactly one run PDF is required; found {[path.name for path in pdf_files]}"
        )
    try:
        reader = PdfReader(pdf_path)
    except Exception as exc:
        raise ReportAssetError(f"PDF could not be opened: {pdf_path}") from exc
    expected_pdf_pages = len(reports) + holdings_appendix_page_count(roll_report)
    if len(reader.pages) != expected_pdf_pages:
        raise ReportAssetError(
            f"PDF page count mismatch: expected {expected_pdf_pages}, found {len(reader.pages)}"
        )
    page_checks: list[dict[str, Any]] = []
    pressure_products = {row.product for row in product_roll_pressure}
    if pressure_products != set(expected_keys):
        raise ReportAssetError(
            f"Product roll-pressure coverage mismatch: expected {expected_keys}, got {sorted(pressure_products)}"
        )
    pressure_by_product = {row.product: row for row in product_roll_pressure}
    for report in reports:
        pressure_row = pressure_by_product[report.product.key]
        if len(report.front_three_contracts) != 3 or len(pressure_row.front_three_contracts) != 3:
            raise ReportAssetError(
                f"{report.product.display_name}: exactly three live contract identities are required"
            )
        for contract in pressure_row.front_three_contracts:
            expected_total = (
                contract.announced_outflow_next_30_days
                + contract.methodology_outflow_next_30_days
                + contract.observed_unscheduled_outflow_next_30_days
            )
            if abs(contract.total_known_roll_need_next_30_days - expected_total) > 1e-5:
                raise ReportAssetError(
                    f"{report.product.display_name}: contract roll-need total is inconsistent"
                )
        dated_total = sum(
            row.total_lots
            for row in roll_report.daily_product_roll_totals
            if row.product == pressure_row.roll_product
        )
        if abs(dated_total - pressure_row.scheduled_lots_next_30_days) > 1e-5:
            raise ReportAssetError(
                f"{report.product.display_name}: daily dated total does not match the 30-day A/M total"
            )
        if abs(
            pressure_row.total_needed_lots_next_30_days
            - pressure_row.scheduled_lots_next_30_days
            - pressure_row.observed_unscheduled_lots_next_30_days
        ) > 1e-5:
            raise ReportAssetError(
                f"{report.product.display_name}: 30-day all-in total does not equal A + M + U"
            )
        fund_rows = pressure_row.fund_roll_details
        fund_tickers = [row.fund_ticker for row in fund_rows]
        if not fund_rows or len(fund_tickers) != len(set(fund_tickers)):
            raise ReportAssetError(
                f"{report.product.display_name}: fund roll rows are missing or duplicated"
            )
        fund_totals = (
            sum(row.announced_lots_next_30_days for row in fund_rows),
            sum(row.methodology_lots_next_30_days for row in fund_rows),
            sum(row.observed_unscheduled_lots_next_30_days for row in fund_rows),
            sum(row.total_known_lots_next_30_days for row in fund_rows),
        )
        pressure_totals = (
            pressure_row.announced_lots_next_30_days,
            pressure_row.methodology_lots_next_30_days,
            pressure_row.observed_unscheduled_lots_next_30_days,
            pressure_row.total_needed_lots_next_30_days,
        )
        if any(abs(detail_total - product_total) > 1e-5 for detail_total, product_total in zip(fund_totals, pressure_totals, strict=True)):
            raise ReportAssetError(
                f"{report.product.display_name}: fund roll rows do not reconcile to product totals"
            )
    product_pages = reader.pages[: len(reports)]
    for page_number, (page, report) in enumerate(
        zip(product_pages, reports, strict=True),
        start=1,
    ):
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        page_text = page.extract_text() or ""
        if width <= height:
            raise ReportAssetError(f"PDF commodity page {page_number} is not landscape")
        # PDF text extraction can insert spaces at glyph/kerning boundaries
        # (for example, "Texas" may extract as "T exas"). Compare compacted
        # text so user-configured common names remain safe validation anchors.
        compact_page_text = "".join(page_text.split()).casefold()
        compact_common_name = "".join(report.product.common_name.split()).casefold()
        if compact_common_name not in compact_page_text:
            raise ReportAssetError(
                f"PDF page {page_number} does not contain the expected {report.product.common_name} heading"
            )
        for required_text in (
            "MARKET OPEN INTEREST - FRONT THREE",
            "FUNDS, HOLDINGS, AND ROLL TIMING",
            "DAILY KNOWN ROLL LOTS - NEXT 30 DAYS",
            "TOTAL KNOWN ROLL LOTS",
        ):
            if required_text not in page_text:
                raise ReportAssetError(
                    f"PDF page {page_number} is missing required heading {required_text!r}"
                )
        page_checks.append(
            {
                "page": page_number,
                "type": "commodity_fund_roll_detail",
                "product": report.product.key,
                "width_points": round(width, 2),
                "height_points": round(height, 2),
            }
        )
    appendix_pages = reader.pages[len(reports) :]
    appendix_text = "\n".join(page.extract_text() or "" for page in appendix_pages)
    if "Fund Holdings and Roll Detail" not in appendix_text:
        raise ReportAssetError("PDF appendix heading is missing")
    missing_funds = [fund.ticker for fund in roll_report.funds if fund.ticker not in appendix_text]
    if missing_funds:
        raise ReportAssetError(f"PDF appendix is missing fund ticker(s): {', '.join(missing_funds)}")
    for offset, page in enumerate(
        appendix_pages,
        start=1 + len(reports),
    ):
        page_checks.append(
            {
                "page": offset,
                "type": "fund_holdings_appendix",
                "width_points": round(float(page.mediabox.width), 2),
                "height_points": round(float(page.mediabox.height), 2),
            }
        )
    image_checks: list[dict[str, Any]] = []
    for report in reports:
        image_path = image_paths[report.product.key]
        if not image_path.exists():
            raise ReportAssetError(f"Inline image is missing: {image_path}")
        try:
            with Image.open(image_path) as image:
                image.verify()
            with Image.open(image_path) as image:
                width, height = image.size
                image_format = image.format
        except Exception as exc:
            raise ReportAssetError(f"Inline image is unreadable: {image_path}") from exc
        if image_format != "PNG" or width < 2000 or height < 1500 or width <= height:
            raise ReportAssetError(
                f"Inline image failed format/size checks: {image_path.name} is "
                f"{image_format} {width}x{height}"
            )
        image_checks.append(
            {
                "product": report.product.key,
                "file": image_path.relative_to(run_dir).as_posix(),
                "format": image_format,
                "width_pixels": width,
                "height_pixels": height,
            }
        )
    return {
        "passed": True,
        "whole_lot_values_checked": whole_lot_values_checked,
        "single_pdf": pdf_path.relative_to(run_dir).as_posix(),
        "pdf_pages": len(reader.pages),
        "pdf_page_checks": page_checks,
        "inline_images": image_checks,
    }


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _write_official_pull_copy(
    run_dir: Path,
    roll_output_dir: Path,
    *,
    as_of: date,
) -> tuple[dict[str, Any], list[Path]]:
    """Keep a stable, auditable copy of the official roll and holdings pull."""

    copy_dir = run_dir / "official_pull_copy"
    copy_dir.mkdir(parents=True, exist_ok=True)
    copy_specs = (
        (roll_output_dir / "holdings_latest.csv", copy_dir / "official_holdings.csv"),
        (roll_output_dir / "roll_schedule.csv", copy_dir / "official_roll_schedule.csv"),
        (
            roll_output_dir / "coverage_certification.csv",
            copy_dir / "coverage_certification.csv",
        ),
        (roll_output_dir / "source_manifest.json", copy_dir / "source_manifest.json"),
        (
            roll_output_dir / "public_sources" / "public_source_status.json",
            copy_dir / "public_source_status.json",
        ),
    )
    copied_paths: list[Path] = []
    for source, destination in copy_specs:
        if not source.exists():
            raise ReportAssetError(f"Official pull source is missing: {source}")
        shutil.copy2(source, destination)
        copied_paths.append(destination)

    with (copy_dir / "official_holdings.csv").open(
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        holding_rows = list(csv.DictReader(stream))
    with (copy_dir / "official_roll_schedule.csv").open(
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        roll_rows = list(csv.DictReader(stream))

    payload = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "label": "Official Pull Copy - Roll and Holdings",
        "description": (
            "Stable copies of the normalized dated official holdings, official/provider roll "
            "schedule evidence, coverage certification, and source-refresh audit used by this run."
        ),
        "lot_policy": (
            "Official source fields are preserved in official_holdings.csv. Reported and calculated "
            "lot fields elsewhere in the report are rounded to the nearest whole contract, with "
            "daily allocations reconciled to the rounded outgoing book."
        ),
        "holdings": {
            "file": "official_holdings.csv",
            "rows": len(holding_rows),
            "funds": len({row.get("fund_ticker", "") for row in holding_rows if row.get("fund_ticker")}),
            "source_urls": len({row.get("source_url", "") for row in holding_rows if row.get("source_url")}),
            "as_of_dates": sorted({row.get("as_of", "") for row in holding_rows if row.get("as_of")}),
        },
        "roll_schedule": {
            "file": "official_roll_schedule.csv",
            "rows": len(roll_rows),
            "provider_announced_rows": sum(
                str(row.get("status") or "").startswith("provider_announced")
                for row in roll_rows
            ),
            "published_methodology_rows": sum(
                not str(row.get("status") or "").startswith("provider_announced")
                for row in roll_rows
            ),
            "source_urls": len({row.get("source_url", "") for row in roll_rows if row.get("source_url")}),
        },
        "files": {
            path.name: {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in copied_paths
        },
    }
    manifest_path = copy_dir / "manifest.json"
    _write_manifest(manifest_path, payload)
    copied_paths.append(manifest_path)
    return payload, copied_paths


def _pull_with_retry(
    settings: Settings,
    as_of: date,
    *,
    retry_count: int,
    retry_seconds: int,
) -> tuple[Any, Any, list[str]]:
    for attempt in range(retry_count + 1):
        try:
            LOGGER.info(
                "Starting Bloomberg pull (attempt %s of %s)",
                attempt + 1,
                retry_count + 1,
            )
            return pull_bloomberg_data(settings, as_of)
        except BloombergUnavailableError:
            if attempt >= retry_count:
                raise
            LOGGER.warning(
                "Bloomberg is unavailable. Retrying in %s seconds (%s retries remain).",
                retry_seconds,
                retry_count - attempt,
            )
            time.sleep(retry_seconds)
    raise AssertionError("unreachable")


def _deliver_outlook_with_retry(
    *,
    retry_count: int,
    retry_seconds: int,
    **delivery_kwargs: Any,
) -> int:
    """Deliver once Outlook is available, without retrying an invoked Send()."""

    for attempt in range(retry_count + 1):
        try:
            LOGGER.info(
                "Checking Classic Outlook availability (attempt %s of %s)",
                attempt + 1,
                retry_count + 1,
            )
            deliver_outlook(**delivery_kwargs)
            return attempt + 1
        except OutlookUnavailableError as exc:
            if attempt >= retry_count:
                raise OutlookUnavailableError(
                    f"Classic Outlook remained unavailable after {attempt + 1} attempts",
                    attempts=attempt + 1,
                ) from exc
            LOGGER.warning(
                "Classic Outlook is unavailable. Retrying in %s seconds (%s retries remain).",
                retry_seconds,
                retry_count - attempt,
            )
            time.sleep(retry_seconds)
    raise AssertionError("unreachable")


def run_pipeline(
    settings: Settings,
    *,
    as_of: date,
    demo: bool,
    email_mode: str,
    output_dir: Path | None = None,
    retry_count: int | None = None,
    retry_seconds: int | None = None,
    refresh_public_in_demo: bool = False,
) -> dict[str, Any]:
    if email_mode not in {"send", "display", "none"}:
        raise ValueError("email_mode must be send, display, or none")
    runtime_root = default_runtime_root()
    run_dir = _run_directory(output_dir, runtime_root)
    data_dir = run_dir / "data"
    image_dir = run_dir / "images"
    data_dir.mkdir(parents=True, exist_ok=True)
    image_dir.mkdir(parents=True, exist_ok=True)
    if demo:
        contracts, observations, warnings = generate_demo_data(settings, as_of)
        source = "deterministic-demo"
    else:
        contracts, observations, warnings = _pull_with_retry(
            settings,
            as_of,
            retry_count=settings.bloomberg.retry_count if retry_count is None else retry_count,
            retry_seconds=settings.bloomberg.retry_seconds if retry_seconds is None else retry_seconds,
        )
        source = "Bloomberg Desktop API"
    contracts_path = data_dir / "contract_metadata.csv"
    observations_path = data_dir / "open_interest.csv"
    contracts.to_csv(contracts_path, index=False)
    observations.to_csv(observations_path, index=False)
    bloomberg_reference_path = data_dir / "bloomberg_roll_reference_snapshot.json"
    if demo:
        bloomberg_reference = {
            "status": "demo_skipped",
            "requested_as_of": as_of.isoformat(),
            "authoritative_public_fallback": True,
            "note": "Bloomberg reference enrichment is optional and is attempted during a live run only.",
        }
    else:
        try:
            bloomberg_reference = pull_bloomberg_roll_reference_snapshot(settings, as_of)
        except BloombergError as exc:
            bloomberg_reference = {
                "status": "unavailable_public_sources_used",
                "requested_as_of": as_of.isoformat(),
                "authoritative_public_fallback": True,
                "error": f"{type(exc).__name__}: {exc}",
            }
            warnings.append(
                "Optional Bloomberg index/fund reference enrichment was unavailable; official public sources were used."
            )
    _write_manifest(bloomberg_reference_path, bloomberg_reference)
    reports = build_roll_reports(contracts, observations, settings)
    freshness = validate_report_freshness(reports, as_of, settings.report)
    common_data_through = min(report.as_of for report in reports)
    roll_root = REPO_ROOT / "public_roll"
    roll_output_dir = run_dir / "roll_data"
    public_source_refresh = refresh_public_documents(
        roll_root,
        roll_output_dir / "public_sources",
        as_of=as_of,
        network_enabled=(not demo) or refresh_public_in_demo,
    )
    roll_build = build_roll_tracking(
        roll_root,
        as_of=as_of,
        months=6,
        output_dir=roll_output_dir,
        additional_holdings_paths=[
            roll_output_dir / path
            for path in public_source_refresh["normalized_holdings_files"]
        ],
        additional_roll_schedule_paths=[
            roll_output_dir / path
            for path in public_source_refresh["normalized_roll_schedule_files"]
        ],
    )
    warnings.extend(public_source_refresh["warnings"])
    roll_report = build_roll_intelligence(roll_output_dir, as_of=as_of, horizon_days=31)
    official_pull_copy, official_pull_paths = _write_official_pull_copy(
        run_dir,
        roll_output_dir,
        as_of=as_of,
    )
    product_roll_pressure = build_product_roll_pressure(reports, roll_report)
    pressure_payload = {
        "schema_version": 5,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "ranking_scope": "top_15_crude_exposed_commodity_funds_by_dated_official_usd_aum",
        "evidence_classes": {
            "A": "provider-announced schedule estimate",
            "M": "published-methodology projection tied to the fund",
            "U": (
                "dated direct fund inventory that must roll or exit by contract expiry; "
                "execution day unpublished"
            ),
        },
        "products": [row.as_dict() for row in product_roll_pressure],
    }
    pressure_json_path = data_dir / "product_roll_pressure.json"
    _write_manifest(pressure_json_path, pressure_payload)
    pressure_csv_path = data_dir / "product_roll_pressure.csv"
    pressure_rows = []
    for row in product_roll_pressure:
        payload = row.as_dict()
        for key in (
            "observed_unscheduled_positions_to_month_end",
            "observed_unscheduled_positions_next_30_days",
            "front_three_contracts",
            "fund_roll_details",
        ):
            payload[key] = json.dumps(payload[key], separators=(",", ":"))
        pressure_rows.append(payload)
    with pressure_csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=list(pressure_rows[0]) if pressure_rows else [],
            lineterminator="\n",
        )
        if pressure_rows:
            writer.writeheader()
            writer.writerows(pressure_rows)
    pdf_path = run_dir / f"complete_roll_pull_{common_data_through.isoformat()}.pdf"
    image_paths = render_reports(
        reports,
        settings.report,
        pdf_path,
        image_dir,
        demo=demo,
        roll_report=roll_report,
        product_roll_pressure=product_roll_pressure,
    )
    asset_validation = validate_report_assets(
        reports,
        roll_report,
        product_roll_pressure,
        pdf_path,
        image_paths,
        run_dir,
    )
    preview_path = run_dir / "email_preview.html"
    demo_prefix = "[DEMO] " if demo else ""
    subject = f"{demo_prefix}{settings.email.subject_prefix} - {common_data_through.isoformat()}"
    write_html_preview(
        reports,
        image_paths,
        preview_path,
        title=subject,
        roll_report=roll_report,
        product_roll_pressure=product_roll_pressure,
    )
    email_status = "not requested" if email_mode == "none" else f"ready to {email_mode}"
    recipients: list[str] = []
    if email_mode != "none":
        recipients = read_recipients(settings.email.recipients_file)
    roll_files = sorted(path for path in roll_output_dir.rglob("*") if path.is_file())
    files = [
        pdf_path,
        preview_path,
        contracts_path,
        observations_path,
        bloomberg_reference_path,
        pressure_json_path,
        pressure_csv_path,
        *image_paths.values(),
        *official_pull_paths,
        *roll_files,
    ]
    historical_reference = (
        f"Standard products use up to {settings.report.history_episodes} prior completed rolls "
        "with the same front/deferred contract-month pair. Incomplete paths are excluded; "
        "Type-7 quantiles are used."
    )
    if any(product.uses_recent_roll_history for product in settings.products):
        historical_reference = (
            f"Standard products use up to {settings.report.history_episodes} prior completed rolls "
            "with the same front/deferred contract-month pair. Enabled generic-pair products use "
            "their configured recent completed monthly roll episodes. Incomplete paths are excluded; "
            "Type-7 quantiles are used."
        )
    manifest = {
        "schema_version": 12,
        "built_at": datetime.now().astimezone().isoformat(),
        "requested_as_of": as_of.isoformat(),
        "common_data_through": common_data_through.isoformat(),
        "source": source,
        "demo": demo,
        "product_catalog": settings.product_catalog_path.name,
        "report_order": [report.product.key for report in reports],
        "products": [report.summary() for report in reports],
        "methodology": {
            "front_share": "100 * front OI / (front OI + deferred OI)",
            "percent_complete": "100 * deferred OI / (front OI + deferred OI)",
            "alignment": "Monday-Friday sessions to each exact front-contract last-trade date",
            "historical_reference": historical_reference,
            "fixed_front_profile": (
                "No fixed-front products are enabled in this report. Optional catalog definitions "
                "retain their profile-specific validation if deliberately re-enabled."
                if not any(product.expects_fixed_front_open_interest for product in settings.products)
                else (
                    "Enabled fixed-front products may retain stable front OI while deferred OI builds; "
                    "legitimate zero deferred OI is retained when total OI is positive."
                )
            ),
            "roll_volume_evidence": (
                "All-in needed lots equal dated provider-announced A plus published-methodology M "
                "plus residual observed-unscheduled U. U is de-duplicated against A/M by fund, "
                "product, and delivery month and remains on an expiry deadline rather than a guessed day. "
                "Every reported lot quantity is rounded to the nearest whole contract; daily rows use "
                "largest-remainder allocation so they reconcile to the rounded outgoing book."
            ),
            "front_three_contract_inventory": (
                "Each configured product carries the first three unexpired dated contracts, exact expiry, "
                "as-of open interest when returned, tracked top-15 fund lots, and contract-assigned A/M/U need."
            ),
            "report_structure": (
                "The report starts with WTI, followed by one landscape page per enabled commodity. Each page "
                "shows every relevant ranked fund, its current holdings, roll date or window and contract path, "
                "known 30-day lots, front-three market OI, and date-by-date A/M totals. Full fund holdings remain "
                "in the final appendix."
            ),
        },
        "freshness": freshness,
        "asset_validation": asset_validation,
        "warnings": warnings,
        "public_roll": {
            "official_pull_copy": {
                **official_pull_copy,
                "directory": "official_pull_copy",
                "manifest_path": "official_pull_copy/manifest.json",
            },
            "bloomberg_reference_enrichment": bloomberg_reference,
            "build": {
                "as_of": roll_build["as_of"],
                "configured_funds": roll_build["configured_funds"],
                "latest_holding_rows": roll_build["latest_holding_rows"],
                "index_weight_rows": roll_build["index_weight_rows"],
                "roll_schedule_rows": roll_build["roll_schedule_rows"],
                "imported_files": roll_build["imported_files"],
                "output_dir": roll_output_dir.relative_to(run_dir).as_posix(),
            },
            "summary": roll_report.as_dict(),
            "product_roll_pressure": pressure_payload,
            "source_refresh": {
                **{key: value for key, value in public_source_refresh.items() if key != "status_path"},
                "status_path": Path(public_source_refresh["status_path"]).relative_to(run_dir).as_posix(),
            },
        },
        "email": {
            "mode": email_mode,
            "status": email_status,
            "recipients": recipients,
            "subject": subject,
            "outlook_attempts": 0,
            "outlook_retry_policy": {
                "retry_count": settings.email.outlook_retry_count,
                "retry_seconds": settings.email.outlook_retry_seconds,
            },
        },
        "files": {
            path.relative_to(run_dir).as_posix(): {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in files
        },
    }
    manifest_path = run_dir / "manifest.json"
    _write_manifest(manifest_path, manifest)
    if email_mode != "none":
        try:
            outlook_attempts = _deliver_outlook_with_retry(
                retry_count=settings.email.outlook_retry_count,
                retry_seconds=settings.email.outlook_retry_seconds,
                reports=reports,
                image_paths=image_paths,
                pdf_path=pdf_path,
                recipients=recipients,
                subject=subject,
                account_hint=settings.email.outlook_account,
                mode=email_mode,
                roll_report=roll_report,
                product_roll_pressure=product_roll_pressure,
            )
        except Exception as exc:
            manifest["email"]["status"] = "failed or unconfirmed"
            manifest["email"]["error"] = f"{type(exc).__name__}: {exc}"
            manifest["email"]["outlook_attempts"] = int(getattr(exc, "attempts", 1))
            _write_manifest(manifest_path, manifest)
            raise
        manifest["email"]["outlook_attempts"] = outlook_attempts
        email_status = "draft displayed" if email_mode == "display" else "sent"
        manifest["email"]["status"] = email_status
        _write_manifest(manifest_path, manifest)
    if output_dir is None:
        runtime_root.mkdir(parents=True, exist_ok=True)
        (runtime_root / "latest_run.txt").write_text(str(run_dir), encoding="utf-8")
    LOGGER.info("Report complete: %s", pdf_path)
    LOGGER.info("Email status: %s", email_status)
    return {
        "run_dir": run_dir,
        "pdf_path": pdf_path,
        "preview_path": preview_path,
        "manifest_path": manifest_path,
        "image_paths": image_paths,
        "roll_output_dir": roll_output_dir,
        "official_pull_copy_dir": run_dir / "official_pull_copy",
        "email_status": email_status,
    }
