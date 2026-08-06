from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .calendars import projected_us_energy_holidays


PRODUCT_LABELS = {
    "wti": "WTI Crude",
    "brent": "Brent Crude",
    "ulsd": "ULSD / Heating Oil",
    "rbob": "RBOB Gasoline",
    "gasoil": "Low Sulfur Gasoil",
    "natural_gas": "Natural Gas",
    "unknown": "Unspecified",
}


@dataclass(frozen=True)
class RollWindowSummary:
    owner: str
    index_id: str
    fund_ticker: str
    product: str
    product_label: str
    sleeve: str
    roll_start: str
    roll_end: str
    from_contract: str
    to_contract: str
    total_days: int | None
    daily_step_pct: float | None
    status: str
    source_url: str
    outgoing_lots: float | None = None
    estimated_lots_per_day: float | None = None
    lot_basis: str = ""

    @property
    def date_label(self) -> str:
        start = date.fromisoformat(self.roll_start)
        end = date.fromisoformat(self.roll_end)
        if start == end:
            return f"{start.strftime('%b')} {start.day}, {start.year}"
        if start.year == end.year and start.month == end.month:
            return f"{start.strftime('%b')} {start.day}-{end.day}, {start.year}"
        return (
            f"{start.strftime('%b')} {start.day} - "
            f"{end.strftime('%b')} {end.day}, {end.year}"
        )

    @property
    def contract_label(self) -> str:
        if self.from_contract and self.to_contract:
            if self.from_contract == self.to_contract:
                return f"{self.from_contract} unchanged"
            return f"{self.from_contract} -> {self.to_contract}"
        return "Current official contract file required"

    @property
    def evidence_label(self) -> str:
        labels = {
            "provider_announced": "Provider announced",
            "provider_announced_date_mapped_contract": "Provider date / mapped contract",
            "projected_methodology": "Projected methodology",
            "projected_no_contract_change": "Calculation window only",
        }
        return labels.get(self.status, self.status.replace("_", " ").title())

    @property
    def lot_label(self) -> str:
        if self.outgoing_lots is None:
            return "Lot estimate unavailable"
        qualifier = "remaining" if self.lot_basis == "remaining_current_book" else "current book"
        total = f"{self.outgoing_lots:,.0f} {qualifier}"
        if self.estimated_lots_per_day is not None and self.estimated_lots_per_day < self.outgoing_lots:
            return f"{total}; ~{self.estimated_lots_per_day:,.0f}/day"
        return total


@dataclass(frozen=True)
class HoldingMixLine:
    component: str
    product: str
    contract: str
    weight_pct: float | None
    weight_label: str
    basis: str
    next_roll: str
    book_value_label: str
    quantity_label: str
    roll_lots_label: str


@dataclass(frozen=True)
class FundHoldingDetail:
    ticker: str
    name: str
    provider: str
    benchmark_or_strategy: str
    holdings_status: str
    holdings_as_of: str
    roll_status: str
    evidence_note: str
    source_url: str
    mix: tuple[HoldingMixLine, ...]


@dataclass(frozen=True)
class RollIntelligenceReport:
    as_of: str
    horizon_end: str
    summary_windows: tuple[RollWindowSummary, ...]
    funds: tuple[FundHoldingDetail, ...]
    evidence_boundary: str
    warnings: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "as_of": self.as_of,
            "horizon_end": self.horizon_end,
            "summary_windows": [asdict(row) for row in self.summary_windows],
            "funds": [
                {
                    **{key: value for key, value in asdict(fund).items() if key != "mix"},
                    "mix": [asdict(line) for line in fund.mix],
                }
                for fund in self.funds
            ],
            "evidence_boundary": self.evidence_boundary,
            "warnings": list(self.warnings),
        }


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [dict(row) for row in csv.DictReader(stream)]


def _float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    numeric = _float(value)
    return int(numeric) if numeric is not None else None


def _window_rows(
    rows: list[dict[str, Any]],
    *,
    start: date,
    end: date,
) -> list[RollWindowSummary]:
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in rows:
        roll_start = str(row.get("roll_start") or row.get("roll_date") or row.get("roll_end") or "")
        roll_end = str(row.get("roll_end") or row.get("roll_date") or row.get("roll_start") or "")
        if not roll_start or not roll_end:
            continue
        try:
            start_day = date.fromisoformat(roll_start)
            end_day = date.fromisoformat(roll_end)
        except ValueError:
            continue
        if end_day < start or start_day > end:
            continue
        key = (
            str(row.get("fund_ticker") or ""),
            str(row.get("index_id") or ""),
            str(row.get("product") or "unknown"),
            str(row.get("calendar_month") or ""),
            str(row.get("sleeve") or "standard"),
            roll_start,
            roll_end,
            str(row.get("from_contract") or ""),
            str(row.get("to_contract") or ""),
            str(row.get("status") or ""),
            str(row.get("source_url") or ""),
        )
        grouped.setdefault(key, []).append(row)
    result: list[RollWindowSummary] = []
    for key, events in grouped.items():
        (
            fund_ticker,
            index_id,
            product,
            _calendar_month,
            sleeve,
            roll_start,
            roll_end,
            from_contract,
            to_contract,
            status,
            source_url,
        ) = key
        ordered_targets = [
            value
            for value in (_float(event.get("target_roll_in_pct")) for event in events)
            if value is not None
        ]
        daily_step = None
        if ordered_targets:
            targets = sorted(set(ordered_targets))
            increments = [targets[0], *[right - left for left, right in zip(targets, targets[1:])]]
            if increments and max(increments) - min(increments) < 0.0001:
                daily_step = increments[0]
        owner = fund_ticker or index_id or "Unspecified"
        result.append(
            RollWindowSummary(
                owner=owner,
                index_id=index_id,
                fund_ticker=fund_ticker,
                product=product,
                product_label=PRODUCT_LABELS.get(product, product.replace("_", " ").title()),
                sleeve=sleeve,
                roll_start=roll_start,
                roll_end=roll_end,
                from_contract=from_contract,
                to_contract=to_contract,
                total_days=max((_int(event.get("total_days")) or 0 for event in events), default=0) or None,
                daily_step_pct=daily_step,
                status=status,
                source_url=source_url,
            )
        )
    return sorted(result, key=lambda row: (row.roll_start, row.owner, row.product, row.sleeve))


def _nearest_window(
    windows: list[RollWindowSummary],
    *,
    product: str,
) -> RollWindowSummary | None:
    matching = [row for row in windows if row.product == product]
    if matching:
        return matching[0]
    return windows[0] if windows else None


def _roll_label(window: RollWindowSummary | None) -> str:
    if window is None:
        return "No unrestricted automatic schedule"
    return f"{window.date_label}; {window.contract_label} ({window.evidence_label})"


def _business_sessions(start: date, end: date, *, after: date | None = None) -> int:
    if end < start:
        return 0
    holidays: set[date] = set()
    for year in range(start.year, end.year + 1):
        holidays.update(projected_us_energy_holidays(year))
    count = 0
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5 and cursor not in holidays and (after is None or cursor > after):
            count += 1
        cursor += timedelta(days=1)
    return count


def _attach_lot_estimates(
    windows: list[RollWindowSummary],
    funds: list[dict[str, Any]],
) -> list[RollWindowSummary]:
    funds_by_ticker = {str(fund.get("ticker") or ""): fund for fund in funds}
    result: list[RollWindowSummary] = []
    for window in windows:
        fund = funds_by_ticker.get(window.fund_ticker)
        if fund is None or not window.from_contract:
            result.append(window)
            continue
        holdings = list(fund.get("latest_holdings") or [])
        holding = next(
            (
                row
                for row in holdings
                if str(row.get("contract_code") or "") == window.from_contract
                and str(row.get("product") or "") == window.product
            ),
            None,
        )
        lots = _float(holding.get("contracts")) if holding else None
        if lots is None:
            result.append(window)
            continue
        lots = abs(lots)
        try:
            holdings_as_of = date.fromisoformat(str(holding.get("as_of") or ""))
            roll_start = date.fromisoformat(window.roll_start)
            roll_end = date.fromisoformat(window.roll_end)
        except ValueError:
            result.append(window)
            continue
        in_progress = roll_start <= holdings_as_of <= roll_end
        sessions = _business_sessions(
            roll_start,
            roll_end,
            after=holdings_as_of if in_progress else None,
        )
        per_day = lots / sessions if sessions > 0 else None
        result.append(
            replace(
                window,
                outgoing_lots=lots,
                estimated_lots_per_day=per_day,
                lot_basis="remaining_current_book" if in_progress else "current_book_indicative_total",
            )
        )
    return result


def _currency_label(value: float | None) -> str:
    if value is None:
        return "Book value not reported"
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.0f} book value"


def _quantity_label(value: float | None, *, description: str) -> str:
    if value is None:
        return "Quantity not reported"
    unit = "swap units" if "SWAP" in description.upper() else "lots"
    return f"{value:,.0f} {unit}"


def _fund_windows(
    rows: list[dict[str, Any]],
    fund: dict[str, Any],
    *,
    start: date,
) -> list[RollWindowSummary]:
    ticker = str(fund.get("ticker") or "")
    index_id = str(fund.get("evidence", {}).get("index_id") or "")
    relevant = [
        row
        for row in rows
        if (ticker and str(row.get("fund_ticker") or "") == ticker)
        or (index_id and str(row.get("index_id") or "") == index_id)
    ]
    return _window_rows(relevant, start=start, end=start + timedelta(days=120))


def _fund_detail(
    fund: dict[str, Any],
    schedule_rows: list[dict[str, Any]],
    *,
    as_of: date,
) -> FundHoldingDetail:
    evidence = dict(fund.get("evidence") or {})
    windows = _attach_lot_estimates(
        _fund_windows(schedule_rows, fund, start=as_of),
        [fund],
    )
    observed = list(fund.get("latest_holdings") or [])
    target_weights = list(fund.get("index_target_weights") or [])
    mix: list[HoldingMixLine] = []
    if observed:
        for row in observed:
            product = str(row.get("product") or "unknown")
            weight = _float(row.get("provider_weight_pct"))
            if weight is None:
                weight = _float(row.get("futures_basket_weight_pct"))
            description = str(row.get("description") or "")
            contract = str(row.get("contract_code") or "")
            if not contract:
                contract = "Index swap exposure" if "SWAP" in description.upper() else "Unparsed contract"
            window = _nearest_window(windows, product=product)
            book_value = _float(row.get("exposure_value"))
            if book_value is None:
                book_value = _float(row.get("market_value"))
            contracts = _float(row.get("contracts"))
            mix.append(
                HoldingMixLine(
                    component=PRODUCT_LABELS.get(product, product.replace("_", " ").title()),
                    product=product,
                    contract=contract,
                    weight_pct=weight,
                    weight_label=f"{weight:.2f}%" if weight is not None else "Weight not reported",
                    basis="Reported fund holding",
                    next_roll=_roll_label(window),
                    book_value_label=_currency_label(book_value),
                    quantity_label=_quantity_label(contracts, description=description),
                    roll_lots_label=(
                        window.lot_label
                        if window is not None and contract == window.from_contract
                        else ""
                    ),
                )
            )
    elif target_weights:
        for row in target_weights:
            product = str(row.get("product") or "unknown")
            weight = _float(row.get("target_weight_pct"))
            window = _nearest_window(windows, product=product)
            mix.append(
                HoldingMixLine(
                    component=str(row.get("component_name") or PRODUCT_LABELS.get(product, product)),
                    product=product,
                    contract=(window.from_contract if window and window.from_contract else "See current index calendar"),
                    weight_pct=weight,
                    weight_label=f"{weight:.4f}%" if weight is not None else "Weight unavailable",
                    basis=f"{row.get('weight_year') or ''} official index target".strip(),
                    next_roll=_roll_label(window),
                    book_value_label="Fund book value not reported",
                    quantity_label="Fund lots not reported",
                    roll_lots_label="",
                )
            )
    elif str(evidence.get("index_id") or "") == "BCBCLI":
        for sleeve in ("Monthly sleeve", "June annual sleeve", "December annual sleeve"):
            mix.append(
                HoldingMixLine(
                    component=f"WTI - {sleeve}",
                    product="wti",
                    contract="Current official holdings required",
                    weight_pct=33.333333,
                    weight_label="33.3333% index sleeve",
                    basis="Public benchmark construction",
                    next_roll=_roll_label(_nearest_window(windows, product="wti")),
                    book_value_label="Fund book value not reported",
                    quantity_label="Fund lots not reported",
                    roll_lots_label="",
                )
            )
    else:
        for product in list(fund.get("exposure") or ["unknown"]):
            product = str(product)
            mix.append(
                HoldingMixLine(
                    component=PRODUCT_LABELS.get(product, product.replace("_", " ").title()),
                    product=product,
                    contract="Current official holdings required",
                    weight_pct=None,
                    weight_label="Not available from unrestricted automatic source",
                    basis="Fund holding not inferred",
                    next_roll=_roll_label(_nearest_window(windows, product=product)),
                    book_value_label="Fund book value not reported",
                    quantity_label="Fund lots not reported",
                    roll_lots_label="",
                )
            )
    source_url = ""
    if observed:
        source_url = str(observed[0].get("source_url") or "")
    elif target_weights:
        source_url = str(target_weights[0].get("source_url") or "")
    if not source_url:
        source_url = str(fund.get("holdings_source_url") or "")
    status = str(evidence.get("holdings_status") or "unknown")
    evidence_note = {
        "observed_holdings": "Dated official fund holdings",
        "manual_download_required": "No unrestricted daily holding feed; index targets or explicit gaps shown",
    }.get(status, status.replace("_", " ").title())
    return FundHoldingDetail(
        ticker=str(fund.get("ticker") or ""),
        name=str(fund.get("name") or ""),
        provider=str(fund.get("provider") or ""),
        benchmark_or_strategy=str(fund.get("benchmark_or_strategy") or ""),
        holdings_status=status,
        holdings_as_of=str(evidence.get("holdings_as_of") or ""),
        roll_status=str(evidence.get("roll_status") or "unknown"),
        evidence_note=evidence_note,
        source_url=source_url,
        mix=tuple(mix),
    )


def build_roll_intelligence(
    roll_output_dir: Path,
    *,
    as_of: date,
    horizon_days: int = 31,
) -> RollIntelligenceReport:
    if horizon_days <= 0 or horizon_days > 366:
        raise ValueError("horizon_days must be between 1 and 366")
    schedule_rows: list[dict[str, Any]] = _read_csv(roll_output_dir / "roll_schedule.csv")
    with (roll_output_dir / "pace_of_roll_index_feed.json").open(encoding="utf-8") as stream:
        feed = json.load(stream)
    horizon_end = as_of + timedelta(days=horizon_days)
    feed_funds = list(feed.get("funds") or [])
    summary_windows = _attach_lot_estimates(
        _window_rows(schedule_rows, start=as_of, end=horizon_end),
        feed_funds,
    )
    funds = tuple(
        _fund_detail(fund, schedule_rows, as_of=as_of)
        for fund in feed_funds
    )
    report = RollIntelligenceReport(
        as_of=as_of.isoformat(),
        horizon_end=horizon_end.isoformat(),
        summary_windows=tuple(summary_windows),
        funds=funds,
        evidence_boundary=str(feed.get("evidence_boundary") or ""),
        warnings=tuple(
            [
                "Daily fund holdings are shown only when a dated official file is available.",
                "Methodology dates are projected schedules, not proof of fund execution.",
                "Roll lots are indicative calculations from the latest reported outgoing-contract quantity, not provider order instructions.",
            ]
        ),
    )
    output_path = roll_output_dir / "roll_intelligence_report.json"
    output_path.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
    return report
