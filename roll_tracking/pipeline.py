from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .calendars import generate_methodology_events
from .contracts import shift_contract_code
from .ingest import ImportAudit, ingest_holdings, ingest_roll_schedule, sha256_file
from .models import HoldingRecord, IndexWeightRecord, RollEvent


HOLDING_FIELDS = list(HoldingRecord.__annotations__)
ROLL_FIELDS = list(RollEvent.__annotations__)
INDEX_WEIGHT_FIELDS = list(IndexWeightRecord.__annotations__)
CATALOG_FIELDS = [
    "ticker",
    "name",
    "provider",
    "coverage_tier",
    "vehicle_type",
    "position_structure",
    "management_style",
    "quantity_disclosure",
    "exposure",
    "benchmark_or_strategy",
    "holdings_acquisition",
    "roll_acquisition",
    "index_id",
    "cusip",
    "isin",
    "bloomberg_security",
    "holdings_source_url",
    "holdings_data_url",
    "holdings_data_url_templates",
    "holdings_filter_mode",
    "holding_status",
    "weight_basis",
    "roll_source_url",
    "roll_policy",
    "notes",
]
COVERAGE_FIELDS = [
    "ticker",
    "name",
    "provider",
    "coverage_tier",
    "management_style",
    "certification_code",
    "certification_label",
    "quantity_disclosure",
    "holdings_status",
    "holdings_as_of",
    "futures_holding_rows",
    "unparsed_contract_rows",
    "roll_status",
    "announced_roll_rows",
    "index_id",
    "index_weight_status",
    "index_weight_year",
    "index_weight_rows",
    "next_action",
]


def _load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def load_catalog(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    funds_payload = _load_json(root / "config" / "funds.json")
    indexes_payload = _load_json(root / "config" / "index_methodologies.json")
    funds = list(funds_payload.get("funds") or [])
    indexes = list(indexes_payload.get("indexes") or [])
    tickers = [str(fund.get("ticker") or "").upper() for fund in funds]
    index_ids = [str(index.get("id") or "") for index in indexes]
    if not tickers or any(not ticker for ticker in tickers):
        raise ValueError("Every fund must have a ticker")
    if len(tickers) != len(set(tickers)):
        raise ValueError("Fund tickers must be unique")
    if not index_ids or any(not index_id for index_id in index_ids):
        raise ValueError("Every index methodology must have an id")
    if len(index_ids) != len(set(index_ids)):
        raise ValueError("Index methodology ids must be unique")
    known_indexes = set(index_ids)
    for fund in funds:
        index_id = str(fund.get("index_id") or "")
        if index_id and index_id not in known_indexes:
            raise ValueError(f"{fund['ticker']} references unknown index {index_id}")
    return funds, indexes


def load_index_weights(root: Path, indexes: list[dict[str, Any]] | None = None) -> list[IndexWeightRecord]:
    if indexes is None:
        _funds, indexes = load_catalog(root)
    payload = _load_json(root / "config" / "index_weights.json")
    weight_sets = list(payload.get("weight_sets") or [])
    known_indexes = {str(index.get("id") or "") for index in indexes}
    records: list[IndexWeightRecord] = []
    seen: set[tuple[str, int, str]] = set()
    for weight_set in weight_sets:
        index_id = str(weight_set.get("index_id") or "")
        if index_id not in known_indexes:
            raise ValueError(f"Index weights reference unknown index {index_id or '<blank>'}")
        try:
            weight_year = int(weight_set["weight_year"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{index_id} has an invalid weight_year") from exc
        components = list(weight_set.get("components") or [])
        if not components:
            raise ValueError(f"{index_id} {weight_year} has no weight components")
        calculated_total = 0.0
        for component in components:
            product = str(component.get("product") or "")
            if not product:
                raise ValueError(f"{index_id} {weight_year} has a component without a product")
            try:
                target_weight = float(component["target_weight_pct"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{index_id} {weight_year} {product} has an invalid target weight") from exc
            if target_weight <= 0 or target_weight > 100:
                raise ValueError(f"{index_id} {weight_year} {product} weight must be above 0 and at most 100")
            key = (index_id, weight_year, product)
            if key in seen:
                raise ValueError(f"Duplicate index weight: {index_id} {weight_year} {product}")
            seen.add(key)
            calculated_total += target_weight
            records.append(
                IndexWeightRecord(
                    index_id=index_id,
                    index_name=str(weight_set.get("index_name") or index_id),
                    weight_year=weight_year,
                    effective_date=str(weight_set.get("effective_date") or ""),
                    effective_period=str(weight_set.get("effective_period") or ""),
                    sector=str(component.get("sector") or ""),
                    product=product,
                    component_name=str(component.get("component_name") or product),
                    target_weight_pct=target_weight,
                    weight_measure=str(weight_set.get("weight_measure") or ""),
                    status=str(weight_set.get("status") or ""),
                    source_url=str(weight_set.get("source_url") or ""),
                    notes=str(weight_set.get("notes") or ""),
                )
            )
        published_total = weight_set.get("published_energy_total_pct")
        if published_total is not None and abs(calculated_total - float(published_total)) > 0.0001:
            raise ValueError(
                f"{index_id} {weight_year} component sum {calculated_total:.6f} does not match "
                f"published energy total {float(published_total):.6f}"
            )
    return sorted(records, key=lambda row: (row.index_id, row.weight_year, row.sector, row.product))


def _latest_index_weights(records: list[IndexWeightRecord], as_of: date) -> list[IndexWeightRecord]:
    # Annual targets are not silently carried into a later year. If a new
    # official file has not been configured, the report shows a coverage gap
    # rather than relabeling last year's weights as current.
    return [record for record in records if record.weight_year == as_of.year]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "" if value is None else value for key, value in row.items()})
    temp.replace(path)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=False, ensure_ascii=False)
        stream.write("\n")
    temp.replace(path)


def _latest_holdings(records: list[HoldingRecord]) -> list[HoldingRecord]:
    latest_dates: dict[str, str] = {}
    for record in records:
        latest_dates[record.fund_ticker] = max(latest_dates.get(record.fund_ticker, ""), record.as_of)
    result = [record for record in records if record.as_of == latest_dates[record.fund_ticker]]
    return sorted(result, key=lambda row: (row.fund_ticker, row.product, row.contract_month, row.contract_code))


def _event_bounds(event: RollEvent) -> tuple[date, date] | None:
    start_text = event.roll_start or event.roll_date or event.roll_end
    end_text = event.roll_end or event.roll_date or event.roll_start
    if not start_text or not end_text:
        return None
    try:
        return date.fromisoformat(start_text), date.fromisoformat(end_text)
    except ValueError:
        return None


def _enrich_provider_contract_paths(
    events: list[RollEvent],
    holdings: list[HoldingRecord],
    *,
    as_of: date,
) -> None:
    """Map broad contract paths from dated holdings without relabeling them as provider-announced contracts."""
    holdings_by_key: dict[tuple[str, str], list[HoldingRecord]] = {}
    for holding in holdings:
        if holding.contract_code and holding.contract_month:
            holdings_by_key.setdefault((holding.fund_ticker, holding.product), []).append(holding)
    for key, group in holdings_by_key.items():
        ticker, product = key
        ordered_holdings = sorted(
            {holding.contract_month: holding for holding in group}.values(),
            key=lambda row: (row.contract_month, row.contract_code),
        )
        relevant = [
            event
            for event in events
            if event.fund_ticker == ticker
            and event.product == product
            and event.status == "provider_announced"
            and not event.from_contract
            and not event.to_contract
            and _event_bounds(event) is not None
            and _event_bounds(event)[1] >= as_of
        ]
        relevant.sort(key=lambda event: _event_bounds(event)[0])
        fund_windows = [
            event
            for event in events
            if event.fund_ticker == ticker
            and event.product == product
            and event.status == "provider_announced_fund_window"
            and not event.from_contract
            and not event.to_contract
            and _event_bounds(event) is not None
            and _event_bounds(event)[1] >= as_of
        ]
        for event in fund_windows:
            event.from_contract = ordered_holdings[0].contract_code
            event.notes = (
                f"{event.notes} Current contract identified from the dated official fund book; "
                "the destination contract remains unannounced."
            ).strip()
        if not relevant:
            continue
        note = "Contract path mapped from dated official holdings and benchmark cadence; provider CSV announces dates."
        if ticker in {"USL", "UNL"}:
            for event, holding in zip(relevant, ordered_holdings):
                event.from_contract = holding.contract_code
                event.to_contract = shift_contract_code(
                    holding.contract_code,
                    12,
                    reference_year=as_of.year,
                )
                event.status = "provider_announced_date_mapped_contract"
                event.notes = f"{event.notes} {note}".strip()
            continue

        current_code = ordered_holdings[0].contract_code
        for event in relevant:
            bounds = _event_bounds(event)
            if bounds is None:
                continue
            event_start, event_end = bounds
            if event_start <= as_of <= event_end and len(ordered_holdings) >= 2:
                from_code = ordered_holdings[0].contract_code
                to_code = ordered_holdings[1].contract_code
            else:
                from_code = current_code
                to_code = shift_contract_code(from_code, 1, reference_year=as_of.year)
            if not to_code:
                continue
            event.from_contract = from_code
            event.to_contract = to_code
            event.status = "provider_announced_date_mapped_contract"
            event.notes = f"{event.notes} {note}".strip()
            current_code = to_code


def _catalog_rows(funds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for fund in funds:
        row = dict(fund)
        row["exposure"] = ",".join(str(value) for value in fund.get("exposure") or [])
        row.setdefault("index_id", "")
        result.append(row)
    return sorted(result, key=lambda row: (str(row["coverage_tier"]), str(row["ticker"])))


def _audit_payload(audits: list[ImportAudit], root: Path) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": [
            {
                "file": "config/funds.json",
                "sha256": sha256_file(root / "config" / "funds.json"),
            },
            {
                "file": "config/index_methodologies.json",
                "sha256": sha256_file(root / "config" / "index_methodologies.json"),
            },
            {
                "file": "config/index_weights.json",
                "sha256": sha256_file(root / "config" / "index_weights.json"),
            },
        ],
        "imports": [audit.as_dict() for audit in audits],
    }


def _fund_coverage(
    fund: dict[str, Any],
    holdings: list[HoldingRecord],
    manual_rolls: list[RollEvent],
    index_weights: list[IndexWeightRecord],
) -> dict[str, Any]:
    ticker = str(fund["ticker"])
    fund_holdings = [record for record in holdings if record.fund_ticker == ticker]
    exact_rolls = [event for event in manual_rolls if event.fund_ticker == ticker]
    acquisition = str(fund["roll_acquisition"])
    index_id = str(fund.get("index_id") or "")
    fund_index_weights = [record for record in index_weights if record.index_id == index_id]
    if exact_rolls:
        roll_status = "provider_announced"
        next_action = "Refresh the provider schedule when a newer official file is published."
    elif acquisition == "manual_current_selection_report":
        roll_status = "manual_current_selection_report_required"
        next_action = "Download and import the current DBIQ selection report."
    elif acquisition == "observed_from_holdings":
        roll_status = (
            "observed_from_holdings"
            if fund_holdings
            else "dynamic_holdings_history_required"
        )
        next_action = "Add the next dated holdings snapshot to measure contract changes."
    elif acquisition == "published_methodology_swap_equivalent":
        roll_status = "projected_methodology"
        next_action = (
            "Apply the published benchmark calendar only to the disclosed swap-equivalent "
            "exposure; do not infer direct commodity futures lots."
        )
    elif acquisition == "published_methodology_dynamic_destination":
        roll_status = "published_methodology_dynamic_destination"
        next_action = (
            "Use the published methodology window only after current official holdings or a "
            "provider notice confirms the outgoing and destination contracts."
        )
    elif acquisition in {
        "observed_only_subsidiary_lookthrough_unavailable",
        "observed_from_lagged_regulatory_filing_only",
        "observed_only_no_live_connector",
    }:
        roll_status = "observed_holdings_only"
        next_action = (
            "Obtain a newer dated official position file before quantifying current or future "
            "roll lots."
        )
    elif fund.get("index_id"):
        roll_status = "projected_methodology"
        next_action = "Confirm projected dates and destination contracts with current official holdings or index files."
    else:
        roll_status = "manual_provider_schedule_required"
        next_action = "Download and import the provider's announced roll schedule."
    unparsed = sum(
        1
        for record in fund_holdings
        if not record.contract_code
        and record.status != "benchmark_component_weight_synthetic_replication"
    )
    holding_statuses = {record.status for record in fund_holdings}
    if (
        str(fund.get("position_structure") or "") == "index_swap_overlay"
        or str(fund.get("quantity_disclosure") or "") == "overlay_or_swap_equivalent"
    ):
        holdings_status = "overlay_or_swap_equivalent"
        next_action = (
            "Refresh the official swap exposure and benchmark calendar; direct futures lots "
            "are not attributed to the fund."
        )
    elif "benchmark_component_weight_synthetic_replication" in holding_statuses:
        holdings_status = "benchmark_component_weight_synthetic_replication"
        next_action = "Refresh the next official monthly factsheet; direct futures lots do not apply to synthetic replication."
    elif "observed_index_future_overlay" in holding_statuses:
        holdings_status = "observed_index_future_overlay"
    elif "observed_holdings_calculated_weight" in holding_statuses:
        holdings_status = "observed_holdings_calculated_weight"
    elif "observed_holdings_reported_notional" in holding_statuses:
        holdings_status = "observed_holdings_reported_notional"
    elif "observed_lookthrough_holding" in holding_statuses:
        holdings_status = "observed_lookthrough_holding"
    elif fund_holdings:
        holdings_status = "observed_holdings"
    else:
        holdings_status = "manual_download_required"
    direct_holding_statuses = {
        "observed_holdings",
        "observed_holdings_calculated_weight",
        "observed_holdings_reported_notional",
        "observed_lookthrough_holding",
    }
    if holdings_status in direct_holding_statuses and roll_status == "provider_announced":
        certification_code = "A"
        certification_label = "Direct dated futures lots plus provider-announced roll dates"
        quantity_disclosure = "direct_futures_lots"
    elif holdings_status in direct_holding_statuses and roll_status == "observed_from_holdings":
        certification_code = "B-DYNAMIC"
        certification_label = "Direct dated futures lots; dynamic roll timing is observed from successive holdings"
        quantity_disclosure = "direct_futures_lots"
    elif holdings_status in direct_holding_statuses:
        certification_code = "B"
        certification_label = "Direct dated futures lots plus published methodology dates"
        quantity_disclosure = "direct_futures_lots"
    elif holdings_status == "observed_index_future_overlay":
        certification_code = "C-OVERLAY"
        certification_label = "Official index-future overlay; component lots are not applicable"
        quantity_disclosure = "index_future_overlay_lots_only"
    elif holdings_status == "overlay_or_swap_equivalent":
        certification_code = "C-SWAP"
        certification_label = "Official swap/index-equivalent exposure; direct component lots are not applicable"
        quantity_disclosure = "overlay_or_swap_equivalent"
    elif holdings_status == "benchmark_component_weight_synthetic_replication":
        certification_code = "C-SYNTH"
        certification_label = "Official synthetic benchmark exposure; direct lots are not disclosed"
        quantity_disclosure = "not_applicable_synthetic_replication"
    else:
        certification_code = "GAP"
        certification_label = "Current public holdings evidence is unavailable"
        quantity_disclosure = "unavailable"
    return {
        "ticker": ticker,
        "name": fund["name"],
        "provider": fund["provider"],
        "coverage_tier": fund["coverage_tier"],
        "management_style": fund.get("management_style", "rules_based_or_index_tracking"),
        "certification_code": certification_code,
        "certification_label": certification_label,
        "quantity_disclosure": fund.get("quantity_disclosure", quantity_disclosure),
        "holdings_status": holdings_status,
        "holdings_as_of": max((record.as_of for record in fund_holdings), default=None),
        "futures_holding_rows": len(fund_holdings),
        "unparsed_contract_rows": unparsed,
        "roll_status": roll_status,
        "announced_roll_rows": len(exact_rolls),
        "index_id": fund.get("index_id"),
        "index_weight_status": (
            fund_index_weights[0].status if fund_index_weights else ("not_configured" if index_id else "not_applicable")
        ),
        "index_weight_year": max((record.weight_year for record in fund_index_weights), default=None),
        "index_weight_rows": len(fund_index_weights),
        "next_action": next_action,
    }


def _build_feed(
    *,
    as_of: date,
    funds: list[dict[str, Any]],
    holdings: list[HoldingRecord],
    manual_rolls: list[RollEvent],
    methodology_rolls: list[RollEvent],
    index_weights: list[IndexWeightRecord],
    coverage: list[dict[str, Any]],
) -> dict[str, Any]:
    coverage_by_ticker = {row["ticker"]: row for row in coverage}
    horizon = (as_of + timedelta(days=120)).isoformat()
    fund_payloads: list[dict[str, Any]] = []
    for fund in funds:
        ticker = str(fund["ticker"])
        index_id = str(fund.get("index_id") or "")
        fund_holdings = [record.as_dict() for record in holdings if record.fund_ticker == ticker]
        fund_index_weights = [record.as_dict() for record in index_weights if record.index_id == index_id]
        roll_events = [event for event in manual_rolls if event.fund_ticker == ticker]
        if index_id:
            roll_events.extend(event for event in methodology_rolls if event.index_id == index_id)
        upcoming = [
            event.as_dict()
            for event in roll_events
            if (event.roll_date or event.roll_start or event.roll_end) >= as_of.isoformat()
            and (event.roll_date or event.roll_start or event.roll_end) <= horizon
        ]
        upcoming.sort(
            key=lambda row: (
                row["roll_date"] or row["roll_start"] or row["roll_end"],
                row["product"],
                row["sleeve"],
                row["sequence"] or 0,
            )
        )
        fund_payloads.append(
            {
                "ticker": ticker,
                "name": fund["name"],
                "provider": fund["provider"],
                "coverage_tier": fund["coverage_tier"],
                "vehicle_type": fund.get("vehicle_type"),
                "aum_ranking_eligible": fund.get("aum_ranking_eligible", True),
                "aum_ranking_scope": fund.get("aum_ranking_scope"),
                "listing_country": fund.get("listing_country"),
                "position_structure": fund.get("position_structure"),
                "management_style": fund.get("management_style", "rules_based_or_index_tracking"),
                "quantity_disclosure": coverage_by_ticker[ticker]["quantity_disclosure"],
                "benchmark_or_strategy": fund["benchmark_or_strategy"],
                "exposure": list(fund.get("exposure") or []),
                "isin": fund.get("isin"),
                "bloomberg_security": fund.get("bloomberg_security"),
                "holdings_source_url": fund.get("holdings_source_url"),
                "roll_source_url": fund.get("roll_source_url"),
                "roll_policy": fund.get("roll_policy"),
                "last_verified_fund_assets": fund.get("last_verified_fund_assets"),
                "last_verified_fund_assets_currency": fund.get(
                    "last_verified_fund_assets_currency"
                ),
                "last_verified_fund_assets_as_of": fund.get(
                    "last_verified_fund_assets_as_of"
                ),
                "last_verified_fund_assets_source_url": fund.get(
                    "last_verified_fund_assets_source_url"
                ),
                "evidence": coverage_by_ticker[ticker],
                "latest_holdings": fund_holdings,
                "index_target_weights": fund_index_weights,
                "upcoming_roll_events_120d": upcoming,
            }
        )
    return {
        "schema_version": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "purpose": "Public roll-date and holdings context for Complete Roll Pull.",
        "evidence_boundary": (
            "Observed holdings, provider-announced schedules, and projected methodology calendars are separate. "
            "A projected date is not proof that a fund executed."
        ),
        "funds": fund_payloads,
    }


def validate_inputs(root: Path) -> dict[str, Any]:
    funds, indexes = load_catalog(root)
    index_weights = load_index_weights(root, indexes)
    fund_map = {str(fund["ticker"]): fund for fund in funds}
    audits: list[ImportAudit] = []
    holding_rows = 0
    roll_rows = 0
    for path in sorted((root / "inputs" / "holdings").glob("*.csv")):
        records, audit = ingest_holdings(path, fund_catalog=fund_map)
        holding_rows += len(records)
        audits.append(audit)
    for path in sorted((root / "inputs" / "roll_schedules").glob("*.csv")):
        records, audit = ingest_roll_schedule(path)
        roll_rows += len(records)
        audits.append(audit)
    return {
        "valid": True,
        "holdings_rows": holding_rows,
        "roll_rows": roll_rows,
        "index_weight_rows": len(index_weights),
        "files": [audit.as_dict() for audit in audits],
    }


def build(
    root: Path,
    *,
    as_of: date,
    months: int = 18,
    output_dir: Path | None = None,
    additional_holdings_paths: list[Path] | None = None,
    additional_roll_schedule_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if months <= 0 or months > 60:
        raise ValueError("months must be between 1 and 60")
    funds, indexes = load_catalog(root)
    all_index_weights = load_index_weights(root, indexes)
    index_weights = _latest_index_weights(all_index_weights, as_of)
    fund_map = {str(fund["ticker"]): fund for fund in funds}
    all_holdings: list[HoldingRecord] = []
    manual_rolls: list[RollEvent] = []
    audits: list[ImportAudit] = []
    holding_paths = [
        *(root / "inputs" / "holdings").glob("*.csv"),
        *(additional_holdings_paths or []),
    ]
    roll_schedule_paths = [
        *(root / "inputs" / "roll_schedules").glob("*.csv"),
        *(additional_roll_schedule_paths or []),
    ]
    holding_paths = sorted({path.expanduser().resolve() for path in holding_paths})
    roll_schedule_paths = sorted({path.expanduser().resolve() for path in roll_schedule_paths})
    for path in holding_paths:
        records, audit = ingest_holdings(path, fund_catalog=fund_map)
        all_holdings.extend(records)
        audits.append(audit)
    for path in roll_schedule_paths:
        records, audit = ingest_roll_schedule(path)
        unknown = sorted({event.fund_ticker for event in records if event.fund_ticker and event.fund_ticker not in fund_map})
        if unknown:
            raise ValueError(f"Unknown fund tickers in {path.name}: {', '.join(unknown)}")
        manual_rolls.extend(records)
        audits.append(audit)

    holdings = _latest_holdings([record for record in all_holdings if record.as_of <= as_of.isoformat()])
    _enrich_provider_contract_paths(manual_rolls, holdings, as_of=as_of)
    methodology_rolls = generate_methodology_events(indexes, as_of=as_of, months=months)
    roll_events = sorted(
        [*manual_rolls, *methodology_rolls],
        key=lambda event: (
            event.roll_date or event.roll_start or event.roll_end,
            event.fund_ticker,
            event.index_id,
            event.product,
            event.sleeve,
            event.sequence or 0,
        ),
    )
    coverage = [_fund_coverage(fund, holdings, manual_rolls, index_weights) for fund in funds]
    coverage.sort(key=lambda row: (str(row["coverage_tier"]), str(row["ticker"])))
    coverage_report = {
        "schema_version": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "summary": {
            "configured_funds": len(funds),
            "funds_with_observed_holdings": sum(
                str(row["holdings_status"]).startswith("observed_") for row in coverage
            ),
            "funds_with_synthetic_benchmark_weights": sum(
                row["holdings_status"] == "benchmark_component_weight_synthetic_replication"
                for row in coverage
            ),
            "funds_with_provider_announced_rolls": sum(row["roll_status"] == "provider_announced" for row in coverage),
            "funds_with_methodology_projection": sum(row["roll_status"] == "projected_methodology" for row in coverage),
            "funds_with_dynamic_roll_observation": sum(
                row["roll_status"] == "observed_from_holdings" for row in coverage
            ),
            "funds_with_official_index_target_weights": sum(
                str(row["index_weight_status"]).startswith("official_") for row in coverage
            ),
            "certification_counts": {
                code: sum(row["certification_code"] == code for row in coverage)
                for code in ("A", "B", "B-DYNAMIC", "C-OVERLAY", "C-SYNTH", "GAP")
            },
            "normalized_latest_holding_rows": len(holdings),
            "index_target_weight_rows": len(index_weights),
            "roll_schedule_rows": len(roll_events),
        },
        "funds": coverage,
    }
    feed = _build_feed(
        as_of=as_of,
        funds=funds,
        holdings=holdings,
        manual_rolls=manual_rolls,
        methodology_rolls=methodology_rolls,
        index_weights=index_weights,
        coverage=coverage,
    )

    output_dir = (output_dir or (root / "outputs")).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(output_dir / "fund_catalog.csv", CATALOG_FIELDS, _catalog_rows(funds))
    _write_csv(output_dir / "coverage_certification.csv", COVERAGE_FIELDS, coverage)
    _write_csv(output_dir / "holdings_latest.csv", HOLDING_FIELDS, [record.as_dict() for record in holdings])
    _write_csv(
        output_dir / "index_weights.csv",
        INDEX_WEIGHT_FIELDS,
        [record.as_dict() for record in all_index_weights],
    )
    _write_csv(output_dir / "roll_schedule.csv", ROLL_FIELDS, [event.as_dict() for event in roll_events])
    _write_json(output_dir / "coverage_report.json", coverage_report)
    _write_json(output_dir / "source_manifest.json", _audit_payload(audits, root))
    _write_json(output_dir / "pace_of_roll_index_feed.json", feed)
    return {
        "as_of": as_of.isoformat(),
        "configured_funds": len(funds),
        "latest_holding_rows": len(holdings),
        "index_weight_rows": len(index_weights),
        "roll_schedule_rows": len(roll_events),
        "imported_files": len(audits),
        "output_dir": str(output_dir),
        "feed_path": str(output_dir / "pace_of_roll_index_feed.json"),
        "coverage_path": str(output_dir / "coverage_report.json"),
        "coverage_certification_path": str(output_dir / "coverage_certification.csv"),
        "roll_schedule_path": str(output_dir / "roll_schedule.csv"),
        "holdings_path": str(output_dir / "holdings_latest.csv"),
        "index_weights_path": str(output_dir / "index_weights.csv"),
    }
