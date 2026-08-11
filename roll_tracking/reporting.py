from __future__ import annotations

import calendar
import csv
import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .calendars import projected_business_days
from .lots import allocate_nearest_lots, nearest_lot


PRODUCT_LABELS = {
    "wti": "WTI Crude",
    "brent": "Brent Crude",
    "ulsd": "ULSD / Heating Oil",
    "rbob": "RBOB Gasoline",
    "gasoil": "Low Sulfur Gasoil",
    "natural_gas": "Natural Gas",
    "unknown": "Unspecified",
}
ROLL_FOCUS_PRODUCTS = ("wti", "brent", "ulsd", "gasoil", "rbob", "natural_gas")
ROLL_FOCUS_LABELS = {
    "wti": "WTI",
    "brent": "Brent",
    "ulsd": "HO / ULSD",
    "gasoil": "Gasoil",
    "rbob": "RBOB",
    "natural_gas": "Natural Gas",
}
ROLL_FOCUS_SHORT_LABELS = {
    "wti": "WTI",
    "brent": "Brent",
    "ulsd": "HO",
    "gasoil": "GO",
    "rbob": "RB",
    "natural_gas": "NG",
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
        if self.from_contract:
            return (
                f"{self.from_contract} current; change/destination unconfirmed "
                "(contract may remain unchanged)"
            )
        return "Current official contract file required"

    @property
    def evidence_label(self) -> str:
        labels = {
            "provider_announced": "Provider announced",
            "provider_announced_fund_window": "Provider fund window",
            "provider_announced_date_mapped_contract": "Provider date / mapped contract",
            "projected_methodology": "Projected methodology",
            "projected_no_contract_change": "Calculation window only",
            "projected_calendar_only_annual_contract_table_pending": (
                "Projected calendar; annual contract table pending"
            ),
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
    contract_month: str
    contracts: float | None
    holding_status: str
    weight_pct: float | None
    weight_label: str
    basis: str
    next_roll: str
    book_value_label: str
    quantity_label: str
    roll_lots_label: str
    contract_expiry: str = ""


@dataclass(frozen=True)
class RollFocusSummary:
    owner: str
    product_label: str
    date_label: str
    contract_label: str
    lot_label: str
    evidence_label: str
    status: str


@dataclass(frozen=True)
class FiveDayLotProjection:
    owner: str
    index_id: str
    fund_ticker: str
    product: str
    product_label: str
    from_contract: str
    to_contract: str
    status: str
    lot_basis: str
    note: str
    lots_by_date: dict[str, float | None]


@dataclass(frozen=True)
class FiveDayFundSummary:
    owner: str
    product_label: str
    daily_labels: tuple[str, ...]
    basis_label: str
    status: str


@dataclass(frozen=True)
class FundHoldingDetail:
    ticker: str
    name: str
    provider: str
    management_style: str
    benchmark_or_strategy: str
    holdings_status: str
    holdings_as_of: str
    roll_status: str
    certification_code: str
    certification_label: str
    evidence_note: str
    fund_assets: float | None
    fund_assets_currency: str
    fund_assets_as_of: str
    fund_assets_source_url: str
    fund_assets_label: str
    roll_policy: str
    source_url: str
    mix: tuple[HoldingMixLine, ...]


@dataclass(frozen=True)
class TopCrudeFundSummary:
    rank: int
    ticker: str
    name: str
    provider: str
    management_style: str
    fund_assets: float
    fund_assets_currency: str
    fund_assets_as_of: str
    fund_assets_source_url: str
    crude_products: tuple[str, ...]
    certification_code: str
    holdings_status: str
    roll_status: str
    roll_policy: str
    source_url: str


@dataclass(frozen=True)
class DailyProductRollTotal:
    roll_date: str
    product: str
    product_label: str
    announced_lots: float
    methodology_lots: float
    total_lots: float
    contributing_funds: tuple[str, ...]


@dataclass(frozen=True)
class RollIntelligenceReport:
    generated_at: str
    as_of: str
    horizon_end: str
    next_trading_days: tuple[str, ...]
    projection_dates: tuple[str, ...]
    five_day_lot_projections: tuple[FiveDayLotProjection, ...]
    thirty_day_projection_dates: tuple[str, ...]
    thirty_day_lot_projections: tuple[FiveDayLotProjection, ...]
    daily_product_roll_totals: tuple[DailyProductRollTotal, ...]
    month_end_projection_dates: tuple[str, ...]
    month_end_lot_projections: tuple[FiveDayLotProjection, ...]
    month_end_daily_product_roll_totals: tuple[DailyProductRollTotal, ...]
    summary_windows: tuple[RollWindowSummary, ...]
    funds: tuple[FundHoldingDetail, ...]
    top_crude_funds: tuple[TopCrudeFundSummary, ...]
    top_crude_fund_target: int
    top_crude_fund_coverage: int
    evidence_boundary: str
    warnings: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 7,
            "generated_at": self.generated_at,
            "as_of": self.as_of,
            "horizon_end": self.horizon_end,
            "next_trading_days": list(self.next_trading_days),
            "projection_dates": list(self.projection_dates),
            "five_day_lot_projections": [asdict(row) for row in self.five_day_lot_projections],
            "thirty_day_projection_dates": list(self.thirty_day_projection_dates),
            "thirty_day_lot_projections": [
                asdict(row) for row in self.thirty_day_lot_projections
            ],
            "daily_product_roll_totals": [
                asdict(row) for row in self.daily_product_roll_totals
            ],
            "month_end_projection_dates": list(self.month_end_projection_dates),
            "month_end_lot_projections": [
                asdict(row) for row in self.month_end_lot_projections
            ],
            "month_end_daily_product_roll_totals": [
                asdict(row) for row in self.month_end_daily_product_roll_totals
            ],
            "summary_windows": [asdict(row) for row in self.summary_windows],
            "funds": [
                {
                    **{key: value for key, value in asdict(fund).items() if key != "mix"},
                    "mix": [asdict(line) for line in fund.mix],
                }
                for fund in self.funds
            ],
            "top_crude_funds": [asdict(row) for row in self.top_crude_funds],
            "top_crude_fund_target": self.top_crude_fund_target,
            "top_crude_fund_coverage": self.top_crude_fund_coverage,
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
    description: str = "",
) -> RollWindowSummary | None:
    matching = [row for row in windows if row.product == product]
    sleeve_match = re.search(r"\bsleeve\s+(\d+)\b", description, flags=re.IGNORECASE)
    if sleeve_match:
        sleeve_number = sleeve_match.group(1)
        sleeve_window = next(
            (
                row
                for row in matching
                if row.sleeve.lower().endswith(f"_{sleeve_number}")
                or row.sleeve.lower().endswith(f" {sleeve_number}")
            ),
            None,
        )
        if sleeve_window is not None:
            return sleeve_window
    if matching:
        return matching[0]
    return windows[0] if windows else None


def _roll_label(window: RollWindowSummary | None, *, contract_expiry: str = "") -> str:
    if window is None:
        try:
            expiry = date.fromisoformat(contract_expiry)
        except ValueError:
            expiry = None
        if expiry is not None:
            return f"No public roll schedule; contract expires {expiry.strftime('%b')} {expiry.day}, {expiry.year}"
        return "No unrestricted automatic schedule"
    return f"{window.date_label}; {window.contract_label} ({window.evidence_label})"


def _business_sessions(
    start: date,
    end: date,
    *,
    after: date | None = None,
    fund_business_days: bool = False,
) -> int:
    if end < start:
        return 0
    count = 0
    cursor = start
    while cursor <= end:
        is_session = (
            _is_projected_fund_business_session(cursor)
            if fund_business_days
            else _is_projected_energy_session(cursor)
        )
        if is_session and (after is None or cursor > after):
            count += 1
        cursor += timedelta(days=1)
    return count


def _is_projected_energy_session(day: date) -> bool:
    return day in projected_business_days(
        day.year,
        day.month,
        calendar_id="cme_group_energy_projected",
    )


def _is_projected_fund_business_session(day: date) -> bool:
    """Return full U.S. fund business days, excluding holidays such as Labor Day.

    CME energy futures can have a shortened Globex session on a U.S. business
    holiday. Provider-announced fund roll windows are operational business-day
    windows, so they use the full-day NYSE calendar rather than treating that
    shortened futures session as an allocation day.
    """

    return day in projected_business_days(
        day.year,
        day.month,
        calendar_id="nyse_projected",
    )


def _attach_lot_estimates(
    windows: list[RollWindowSummary],
    funds: list[dict[str, Any]],
) -> list[RollWindowSummary]:
    funds_by_ticker = {str(fund.get("ticker") or ""): fund for fund in funds}
    funds_by_index: dict[str, list[dict[str, Any]]] = {}
    for candidate in funds:
        index_id = str(candidate.get("evidence", {}).get("index_id") or "")
        if index_id:
            funds_by_index.setdefault(index_id, []).append(candidate)
    result: list[RollWindowSummary] = []
    for window in windows:
        fund = funds_by_ticker.get(window.fund_ticker)
        mapped_window = window
        if fund is None and window.index_id:
            candidates = funds_by_index.get(window.index_id, [])
            if len(candidates) == 1:
                candidate = candidates[0]
                if (
                    str(candidate.get("evidence", {}).get("holdings_status") or "")
                    == "observed_index_future_overlay"
                    or str(candidate.get("position_structure") or "") == "index_future_overlay"
                ):
                    mapped_window = replace(
                        window,
                        owner="S&P GSCI / GSG look-through",
                    )
                else:
                    fund = candidate
                    mapped_window = replace(
                        window,
                        owner=str(fund.get("ticker") or window.owner),
                        fund_ticker=str(fund.get("ticker") or window.fund_ticker),
                    )
        if fund is None:
            result.append(mapped_window)
            continue
        if window.status == "projected_no_contract_change" or (
            window.from_contract
            and window.to_contract
            and window.from_contract == window.to_contract
        ):
            result.append(mapped_window)
            continue
        holdings = list(fund.get("latest_holdings") or [])
        evidence = dict(fund.get("evidence") or {})
        is_overlay = (
            str(evidence.get("holdings_status") or "") == "observed_index_future_overlay"
            or str(fund.get("position_structure") or "") == "index_future_overlay"
        )
        is_synthetic = (
            str(evidence.get("holdings_status") or "")
            == "benchmark_component_weight_synthetic_replication"
            or str(fund.get("position_structure") or "") == "synthetic_replication"
        )
        if window.from_contract:
            holding = next(
                (
                    row
                    for row in holdings
                    if str(row.get("contract_code") or "") == window.from_contract
                    and str(row.get("product") or "") == window.product
                ),
                None,
            )
        else:
            candidates = [row for row in holdings if str(row.get("product") or "") == window.product]
            holding = max(candidates, key=lambda row: abs(_float(row.get("contracts")) or 0.0), default=None)
        if not window.from_contract or not window.to_contract:
            result.append(
                replace(
                    mapped_window,
                    from_contract=(
                        window.from_contract
                        or (
                            str(holding.get("contract_code") or "")
                            if holding and not is_overlay and not is_synthetic
                            else ""
                        )
                    ),
                )
            )
            continue
        lots = _float(holding.get("contracts")) if holding else None
        if lots is None:
            result.append(mapped_window)
            continue
        lots = abs(nearest_lot(lots))
        try:
            holdings_as_of = date.fromisoformat(str(holding.get("as_of") or ""))
            roll_start = date.fromisoformat(window.roll_start)
            roll_end = date.fromisoformat(window.roll_end)
        except ValueError:
            result.append(mapped_window)
            continue
        in_progress = roll_start <= holdings_as_of <= roll_end
        sessions = _business_sessions(
            roll_start,
            roll_end,
            after=holdings_as_of if in_progress else None,
            fund_business_days=window.status.startswith("provider_announced"),
        )
        per_day = nearest_lot(lots / sessions) if sessions > 0 else None
        result.append(
            replace(
                mapped_window,
                owner=str(fund.get("ticker") or window.owner),
                fund_ticker=str(fund.get("ticker") or window.fund_ticker),
                from_contract=(window.from_contract or str(holding.get("contract_code") or "")),
                outgoing_lots=lots,
                estimated_lots_per_day=per_day,
                lot_basis="remaining_current_book" if in_progress else "current_book_indicative_total",
            )
        )
    return result


def next_projected_trading_days(as_of: date, *, count: int = 5) -> tuple[date, ...]:
    if count <= 0:
        raise ValueError("count must be positive")
    sessions: list[date] = []
    cursor = as_of + timedelta(days=1)
    while len(sessions) < count:
        if _is_projected_energy_session(cursor):
            sessions.append(cursor)
        cursor += timedelta(days=1)
    return tuple(sessions)


def today_and_next_projected_trading_days(
    as_of: date,
    *,
    future_count: int = 5,
) -> tuple[date, ...]:
    """Return the requested as-of date plus the next projected energy sessions.

    The as-of date is retained even when it is not an exchange session so the
    user-facing table always includes an explicit TODAY column. In that case,
    the column remains blank because no methodology event is scheduled there.
    """
    return (as_of, *next_projected_trading_days(as_of, count=future_count))


def _business_dates(
    start: date,
    end: date,
    *,
    fund_business_days: bool = False,
) -> list[date]:
    if end < start:
        return []
    dates: list[date] = []
    cursor = start
    while cursor <= end:
        is_session = (
            _is_projected_fund_business_session(cursor)
            if fund_business_days
            else _is_projected_energy_session(cursor)
        )
        if is_session:
            dates.append(cursor)
        cursor += timedelta(days=1)
    return dates


def _lot_projections_for_dates(
    schedule_rows: list[dict[str, Any]],
    funds: list[dict[str, Any]],
    *,
    as_of: date,
    projection_days: tuple[date, ...],
) -> tuple[tuple[str, ...], list[FiveDayLotProjection]]:
    session_days = projection_days
    session_set = set(session_days)
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in schedule_rows:
        product = str(row.get("product") or "unknown")
        if product not in ROLL_FOCUS_PRODUCTS:
            continue
        roll_start = str(row.get("roll_start") or row.get("roll_date") or "")
        roll_end = str(row.get("roll_end") or row.get("roll_date") or "")
        if not roll_start or not roll_end:
            continue
        key = (
            str(row.get("fund_ticker") or ""),
            str(row.get("index_id") or ""),
            product,
            str(row.get("sleeve") or "standard"),
            roll_start,
            roll_end,
            str(row.get("from_contract") or ""),
            str(row.get("to_contract") or ""),
            str(row.get("status") or ""),
        )
        grouped.setdefault(key, []).append(row)

    funds_by_ticker = {str(fund.get("ticker") or ""): fund for fund in funds}
    funds_by_index: dict[str, list[dict[str, Any]]] = {}
    for fund in funds:
        index_id = str(fund.get("evidence", {}).get("index_id") or "")
        if index_id:
            funds_by_index.setdefault(index_id, []).append(fund)

    result: list[FiveDayLotProjection] = []
    for key, events in grouped.items():
        (
            fund_ticker,
            index_id,
            product,
            _sleeve,
            roll_start_text,
            roll_end_text,
            from_contract,
            to_contract,
            status,
        ) = key
        try:
            roll_start = date.fromisoformat(roll_start_text)
            roll_end = date.fromisoformat(roll_end_text)
        except ValueError:
            continue
        dated_events: list[tuple[date, dict[str, Any]]] = []
        for event in events:
            try:
                event_day = date.fromisoformat(str(event.get("roll_date") or ""))
            except ValueError:
                continue
            dated_events.append((event_day, event))
        all_active_dates = (
            sorted({day for day, _event in dated_events})
            if dated_events
            else _business_dates(
                roll_start,
                roll_end,
                fund_business_days=status.startswith("provider_announced"),
            )
        )
        table_active_dates = [day for day in all_active_dates if day in session_set]
        if not table_active_dates:
            continue
        candidates: list[dict[str, Any]] = []
        if fund_ticker and fund_ticker in funds_by_ticker:
            candidates = [funds_by_ticker[fund_ticker]]
        elif index_id:
            candidates = list(funds_by_index.get(index_id, []))
        if not candidates:
            continue

        increments: dict[date, float] = {}
        prior_target = 0.0
        for event_day, event in sorted(dated_events, key=lambda item: item[0]):
            target = _float(event.get("target_roll_in_pct"))
            if target is None:
                increments = {}
                break
            increments[event_day] = max(0.0, target - prior_target)
            prior_target = target

        for fund in candidates:
            associated_ticker = str(fund.get("ticker") or "")
            owner = associated_ticker or index_id or "Unspecified"
            evidence = dict(fund.get("evidence") or {})
            holdings_status = str(evidence.get("holdings_status") or "")
            is_overlay = (
                holdings_status == "observed_index_future_overlay"
                or str(fund.get("position_structure") or "") == "index_future_overlay"
            )
            is_synthetic = (
                holdings_status == "benchmark_component_weight_synthetic_replication"
                or str(fund.get("position_structure") or "") == "synthetic_replication"
            )
            is_swap_equivalent = (
                holdings_status == "overlay_or_swap_equivalent"
                or str(fund.get("position_structure") or "") == "index_swap_overlay"
                or str(fund.get("quantity_disclosure") or "")
                == "overlay_or_swap_equivalent"
            )
            if is_overlay and associated_ticker == "GSG":
                owner = "S&P GSCI / GSG look-through"
            lots_by_date: dict[str, float | None] = {
                day.isoformat(): None for day in table_active_dates
            }
            lot_basis = "not_projected_missing_outgoing_book"
            note = "No dated outgoing-contract quantity was available."
            resolved_from = from_contract

            no_contract_change = status == "projected_no_contract_change" or (
                from_contract and to_contract and from_contract == to_contract
            )
            if is_swap_equivalent:
                lot_basis = "not_applicable_swap_or_index_equivalent"
                note = (
                    "The fund discloses swap/index-equivalent exposure; direct component "
                    "futures lots are not attributed to the fund."
                )
            elif is_overlay:
                lot_basis = "not_applicable_index_future_overlay"
                note = (
                    "Underlying S&P GSCI calculation only; GSG holds an index future and no "
                    "component commodity lots directly."
                )
            elif is_synthetic:
                if no_contract_change:
                    lot_basis = "not_applicable_synthetic_no_contract_change"
                    note = (
                        "No effective benchmark contract change; direct vehicle and counterparty "
                        "hedge lots are not disclosed."
                    )
                else:
                    lot_basis = "not_applicable_synthetic_replication"
                    note = "Synthetic exposure; direct fund and counterparty hedge lots are not disclosed."
            elif no_contract_change:
                lots_by_date = {day.isoformat(): 0 for day in table_active_dates}
                lot_basis = "zero_no_effective_contract_change"
                note = "The published calculation window has no effective contract change."
            else:
                product_holdings = [
                    row
                    for row in list(fund.get("latest_holdings") or [])
                    if str(row.get("product") or "") == product
                ]
                holding = None
                if from_contract:
                    holding = next(
                        (
                            row
                            for row in product_holdings
                            if str(row.get("contract_code") or "") == from_contract
                        ),
                        None,
                    )
                elif product_holdings:
                    holding = max(
                        product_holdings,
                        key=lambda row: abs(_float(row.get("contracts")) or 0.0),
                    )
                    resolved_from = str(holding.get("contract_code") or "")

                dynamic_unconfirmed = not from_contract or not to_contract
                if dynamic_unconfirmed:
                    lot_basis = "not_projected_dynamic_destination_unconfirmed"
                    note = (
                        "The contract change and destination are not yet confirmed; the current "
                        "contract may remain unchanged."
                    )
                elif holding is not None and _float(holding.get("contracts")) is not None:
                    lots = abs(nearest_lot(holding["contracts"]))
                    try:
                        holdings_as_of = date.fromisoformat(str(holding.get("as_of") or ""))
                    except ValueError:
                        holdings_as_of = as_of
                    eligible_dates = (
                        [day for day in all_active_dates if day > holdings_as_of]
                        if roll_start <= holdings_as_of <= roll_end
                        else list(all_active_dates)
                    )
                    if eligible_dates:
                        if increments:
                            remaining_step = sum(increments.get(day, 0.0) for day in eligible_dates)
                            allocations = allocate_nearest_lots(
                                lots,
                                [
                                    (day, increments.get(day, 0.0))
                                    for day in eligible_dates
                                ],
                            ) if remaining_step > 0 else {}
                            lot_basis = (
                                "reported_remaining_book_by_remaining_published_steps"
                                if holdings_as_of >= roll_start
                                else "reported_outgoing_book_by_published_step"
                            )
                        else:
                            allocations = allocate_nearest_lots(
                                lots,
                                [(day, 1) for day in eligible_dates],
                            )
                            lot_basis = "reported_remaining_book_equal_remaining_sessions"
                        lots_by_date = {
                            day.isoformat(): allocations.get(day)
                            for day in table_active_dates
                        }
                        note = (
                            "Indicative outgoing lots calculated from the latest dated official book; "
                            "not a provider order instruction."
                        )
                    else:
                        lot_basis = "awaiting_post_roll_holdings"
                        note = (
                            "The latest holding is dated on or after the final scheduled roll session; "
                            "a later official book is required to confirm completion."
                        )
                elif holding is None and from_contract:
                    lot_basis = "not_projected_outgoing_contract_not_in_current_book"
                    note = "The published outgoing contract was not present in the latest official fund book."

            result.append(
                FiveDayLotProjection(
                    owner=owner,
                    index_id=index_id,
                    fund_ticker=associated_ticker,
                    product=product,
                    product_label=PRODUCT_LABELS.get(product, product.replace("_", " ").title()),
                    from_contract=resolved_from,
                    to_contract=to_contract,
                    status=status,
                    lot_basis=lot_basis,
                    note=note,
                    lots_by_date=lots_by_date,
                )
            )
    result.sort(key=lambda row: (row.owner, row.product, row.from_contract, row.to_contract))
    return tuple(day.isoformat() for day in session_days), result


def _five_day_lot_projections(
    schedule_rows: list[dict[str, Any]],
    funds: list[dict[str, Any]],
    *,
    as_of: date,
) -> tuple[tuple[str, ...], list[FiveDayLotProjection]]:
    return _lot_projections_for_dates(
        schedule_rows,
        funds,
        as_of=as_of,
        projection_days=today_and_next_projected_trading_days(as_of),
    )


def _thirty_day_lot_projections(
    schedule_rows: list[dict[str, Any]],
    funds: list[dict[str, Any]],
    *,
    as_of: date,
) -> tuple[tuple[str, ...], list[FiveDayLotProjection]]:
    """Return roll projections for the 30-calendar-day window beginning as_of."""

    final_day = as_of + timedelta(days=29)
    projection_days = tuple(_business_dates(as_of, final_day))
    return _lot_projections_for_dates(
        schedule_rows,
        funds,
        as_of=as_of,
        projection_days=projection_days,
    )


def _month_end_lot_projections(
    schedule_rows: list[dict[str, Any]],
    funds: list[dict[str, Any]],
    *,
    as_of: date,
) -> tuple[tuple[str, ...], list[FiveDayLotProjection]]:
    """Return a separate as-of-through-calendar-month-end projection window."""

    final_day = date(
        as_of.year,
        as_of.month,
        calendar.monthrange(as_of.year, as_of.month)[1],
    )
    return _lot_projections_for_dates(
        schedule_rows,
        funds,
        as_of=as_of,
        projection_days=tuple(_business_dates(as_of, final_day)),
    )


def aggregate_five_day_lot_projections(
    report: RollIntelligenceReport,
) -> list[FiveDayFundSummary]:
    grouped: dict[str, list[FiveDayLotProjection]] = {}
    for row in report.five_day_lot_projections:
        grouped.setdefault(row.owner, []).append(row)
    summaries: list[FiveDayFundSummary] = []
    basis_labels = {
        "zero_no_effective_contract_change": "No contract change",
        "not_applicable_index_future_overlay": "Benchmark look-through; no direct lots",
        "not_applicable_synthetic_replication": "Synthetic; lots not disclosed",
        "not_applicable_synthetic_no_contract_change": (
            "No effective benchmark roll; direct lots N/A"
        ),
        "not_projected_dynamic_destination_unconfirmed": "Change/destination unconfirmed",
        "not_projected_outgoing_contract_not_in_current_book": "Outgoing contract not in current book",
        "not_projected_missing_outgoing_book": "No current outgoing book",
        "awaiting_post_roll_holdings": "Awaiting post-roll official holdings",
        "reported_outgoing_book_by_published_step": "Current book x published step",
        "reported_remaining_book_by_remaining_published_steps": "Remaining book x remaining steps",
        "reported_remaining_book_equal_remaining_sessions": "Remaining book / remaining sessions",
    }
    for owner, grouped_rows in sorted(grouped.items()):
        if all(row.lot_basis == "zero_no_effective_contract_change" for row in grouped_rows):
            continue
        rows = (
            [row for row in grouped_rows if row.lot_basis != "zero_no_effective_contract_change"]
            if any(row.lot_basis != "zero_no_effective_contract_change" for row in grouped_rows)
            else grouped_rows
        )
        paths: list[str] = []
        for row in rows:
            short = ROLL_FOCUS_SHORT_LABELS[row.product]
            if row.from_contract and row.to_contract:
                path = (
                    f"{row.from_contract} unchanged"
                    if row.from_contract == row.to_contract
                    else f"{row.from_contract}>{row.to_contract}"
                )
            elif row.from_contract:
                path = f"{row.from_contract}>TBD"
            else:
                path = "change TBD"
            paths.append(f"{short} {path}")
        daily_labels: list[str] = []
        for session in report.projection_dates:
            active = [row for row in rows if session in row.lots_by_date]
            if not active:
                daily_labels.append("-")
                continue
            values: list[str] = []
            for row in active:
                value = row.lots_by_date[session]
                short = ROLL_FOCUS_SHORT_LABELS[row.product]
                if value is not None:
                    values.append(f"{short} {value:,.0f}")
                elif row.lot_basis == "not_applicable_index_future_overlay":
                    values.append("N/A")
                elif row.lot_basis in {
                    "not_applicable_synthetic_replication",
                    "not_applicable_synthetic_no_contract_change",
                }:
                    values.append("N/A")
                else:
                    values.append("TBD")
            daily_labels.append("\n".join(dict.fromkeys(values)))
        bases = list(dict.fromkeys(basis_labels.get(row.lot_basis, row.lot_basis) for row in rows))
        display_owner = "GSG benchmark" if any(
            row.lot_basis == "not_applicable_index_future_overlay" for row in rows
        ) else owner
        status = (
            "provider_announced"
            if any(row.status.startswith("provider_announced") for row in rows)
            else rows[0].status
        )
        summaries.append(
            FiveDayFundSummary(
                owner=display_owner,
                product_label="; ".join(paths),
                daily_labels=tuple(daily_labels),
                basis_label="; ".join(bases),
                status=status,
            )
        )
    def priority(summary: FiveDayFundSummary) -> tuple[int, str]:
        today_value = summary.daily_labels[0] if summary.daily_labels else "-"
        active_today = today_value != "-"
        provider_announced = summary.status.startswith("provider_announced")
        has_numeric_lots = any(
            any(character.isdigit() for character in label)
            for label in summary.daily_labels
        )
        if active_today and provider_announced and has_numeric_lots:
            tier = 0
        elif active_today and has_numeric_lots:
            tier = 1
        elif has_numeric_lots:
            tier = 2
        elif active_today and provider_announced:
            tier = 3
        elif provider_announced:
            tier = 4
        elif active_today:
            tier = 5
        else:
            tier = 6
        return tier, summary.owner

    return sorted(summaries, key=priority)


def aggregate_daily_product_roll_totals(
    projections: list[FiveDayLotProjection] | tuple[FiveDayLotProjection, ...],
    *,
    allowed_funds: set[str] | None = None,
) -> list[DailyProductRollTotal]:
    """Aggregate gross indicative lots without netting long and inverse books.

    Provider-announced schedules and published-methodology projections remain
    separate fields. Rows without a numeric, confirmed outgoing book are not
    converted into zero and therefore do not dilute the totals.
    """

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for projection in projections:
        if allowed_funds is not None and projection.fund_ticker not in allowed_funds:
            continue
        for roll_date, raw_lots in projection.lots_by_date.items():
            if raw_lots is None:
                continue
            lots = abs(nearest_lot(raw_lots))
            if lots <= 0:
                continue
            key = (roll_date, projection.product)
            bucket = grouped.setdefault(
                key,
                {
                    "announced_lots": 0.0,
                    "methodology_lots": 0.0,
                    "funds": set(),
                },
            )
            if projection.status.startswith("provider_announced"):
                bucket["announced_lots"] += lots
            else:
                bucket["methodology_lots"] += lots
            bucket["funds"].add(projection.fund_ticker or projection.owner)
    rows: list[DailyProductRollTotal] = []
    product_order = {product: index for index, product in enumerate(ROLL_FOCUS_PRODUCTS)}
    for (roll_date, product), bucket in grouped.items():
        announced_lots = nearest_lot(bucket["announced_lots"])
        methodology_lots = nearest_lot(bucket["methodology_lots"])
        rows.append(
            DailyProductRollTotal(
                roll_date=roll_date,
                product=product,
                product_label=PRODUCT_LABELS.get(
                    product,
                    product.replace("_", " ").title(),
                ),
                announced_lots=announced_lots,
                methodology_lots=methodology_lots,
                total_lots=announced_lots + methodology_lots,
                contributing_funds=tuple(sorted(bucket["funds"])),
            )
        )
    return sorted(
        rows,
        key=lambda row: (
            row.roll_date,
            product_order.get(row.product, len(product_order)),
            row.product,
        ),
    )


def aggregate_product_roll_horizon(
    report: RollIntelligenceReport,
    *,
    through: date | None = None,
    totals: list[DailyProductRollTotal] | tuple[DailyProductRollTotal, ...] | None = None,
) -> dict[str, dict[str, float]]:
    """Return per-product gross lots over the requested inclusive horizon."""

    start = date.fromisoformat(report.as_of)
    result: dict[str, dict[str, float]] = {}
    for row in totals if totals is not None else report.daily_product_roll_totals:
        roll_day = date.fromisoformat(row.roll_date)
        if roll_day < start or (through is not None and roll_day > through):
            continue
        bucket = result.setdefault(
            row.product,
            {"announced_lots": 0.0, "methodology_lots": 0.0, "total_lots": 0.0},
        )
        bucket["announced_lots"] += row.announced_lots
        bucket["methodology_lots"] += row.methodology_lots
        bucket["total_lots"] += row.total_lots
    return result


def aggregate_crude_distillate_windows(
    windows: list[RollWindowSummary] | tuple[RollWindowSummary, ...],
) -> list[RollFocusSummary]:
    """Condense the front-page/email view while retaining detailed windows in the report JSON."""
    groups: dict[tuple[str, str, str, str], list[RollWindowSummary]] = {}
    for window in windows:
        if window.product not in ROLL_FOCUS_PRODUCTS:
            continue
        key = (window.owner, window.roll_start, window.roll_end, window.status)
        groups.setdefault(key, []).append(window)
    result: list[tuple[str, RollFocusSummary]] = []
    order = {product: index for index, product in enumerate(ROLL_FOCUS_PRODUCTS)}
    for (_owner, _start, _end, _status), group in groups.items():
        rows = sorted(group, key=lambda row: order[row.product])
        first = rows[0]
        product_names = [ROLL_FOCUS_LABELS[row.product] for row in rows]
        products = ", ".join(product_names[:2])
        if len(product_names) > 2:
            products += "\n" + ", ".join(product_names[2:])
        contracts: list[str] = []
        lots: list[str] = []
        for row in rows:
            short = ROLL_FOCUS_SHORT_LABELS[row.product]
            if row.from_contract and row.to_contract:
                path = (
                    f"{row.from_contract} unchanged"
                    if row.from_contract == row.to_contract
                    else f"{row.from_contract}>{row.to_contract}"
                )
            elif row.from_contract:
                path = f"{row.from_contract}>dyn"
            else:
                path = "current file needed"
            contracts.append(f"{short} {path}")
            if row.outgoing_lots is not None:
                quantity = f"{row.outgoing_lots:,.0f}"
                if row.estimated_lots_per_day is not None and row.estimated_lots_per_day < row.outgoing_lots:
                    quantity += f"/{row.estimated_lots_per_day:,.0f}d"
                lots.append(f"{short} {quantity}")
        contract_label = "; ".join(contracts[:2])
        lot_label = "; ".join(lots[:2])
        if len(contracts) > 2:
            contract_label += "\n" + "; ".join(contracts[2:])
        if len(lots) > 2:
            lot_label += "\n" + "; ".join(lots[2:])
        result.append(
            (
                first.roll_start,
                RollFocusSummary(
                    owner=first.owner,
                    product_label=products,
                    date_label=first.date_label,
                    contract_label=contract_label,
                    lot_label=lot_label if lots else "Not available",
                    evidence_label=first.evidence_label,
                    status=first.status,
                ),
            )
        )
    return [summary for _start, summary in sorted(result, key=lambda item: (item[0], item[1].owner))]


def _currency_label(value: float | None, *, qualifier: str = "book value") -> str:
    if value is None:
        return f"{qualifier.title()} not reported"
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.0f} {qualifier}"


def _fund_assets_label(value: float | None, currency: str, as_of: str) -> str:
    if value is None:
        return "Fund AUM not reported"
    absolute = abs(value)
    if absolute >= 1_000_000_000:
        amount = f"{absolute / 1_000_000_000:.2f}bn"
    elif absolute >= 1_000_000:
        amount = f"{absolute / 1_000_000:.2f}m"
    else:
        amount = f"{absolute:,.0f}"
    currency = currency.strip().upper()
    prefix = "$" if currency == "USD" else (f"{currency} " if currency else "")
    date_suffix = f" as of {as_of}" if as_of else ""
    return f"Fund AUM: {prefix}{amount}{date_suffix}"


def _quantity_label(value: float | None, *, description: str, status: str) -> str:
    if value is None:
        return "Quantity not reported"
    rounded_value = nearest_lot(value)
    if "SWAP" in description.upper():
        return f"{rounded_value:,} swap units"
    if status == "observed_lookthrough_holding":
        return f"{rounded_value:,} contract equivalents"
    return f"{rounded_value:,} lots"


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
    assets_value = _float(fund.get("last_verified_fund_assets"))
    assets_currency = str(fund.get("last_verified_fund_assets_currency") or "")
    assets_as_of = str(fund.get("last_verified_fund_assets_as_of") or "")
    assets_source_url = str(fund.get("last_verified_fund_assets_source_url") or "")
    try:
        fallback_assets_date = date.fromisoformat(assets_as_of)
    except ValueError:
        fallback_assets_date = None
    if fallback_assets_date is None or fallback_assets_date > as_of:
        assets_value = None
        assets_currency = ""
        assets_as_of = ""
        assets_source_url = ""
    for holding in observed:
        holding_assets = _float(holding.get("fund_assets"))
        if holding_assets is None:
            continue
        holding_assets_as_of = str(holding.get("fund_assets_as_of") or "")
        try:
            parsed_holding_assets_as_of = date.fromisoformat(holding_assets_as_of)
        except ValueError:
            continue
        if parsed_holding_assets_as_of > as_of:
            continue
        assets_value = holding_assets
        assets_currency = str(holding.get("fund_assets_currency") or "")
        assets_as_of = holding_assets_as_of
        assets_source_url = str(holding.get("source_url") or assets_source_url)
        break
    if observed:
        for row in observed:
            product = str(row.get("product") or "unknown")
            weight = _float(row.get("provider_weight_pct"))
            if weight is None:
                weight = _float(row.get("futures_basket_weight_pct"))
            description = str(row.get("description") or "")
            holding_status = str(row.get("status") or "observed_holdings")
            contract = str(row.get("contract_code") or "")
            if not contract:
                if holding_status == "benchmark_component_weight_synthetic_replication":
                    contract = "Synthetic index exposure"
                else:
                    contract = "Index swap exposure" if "SWAP" in description.upper() else "Unparsed contract"
            window = _nearest_window(windows, product=product, description=description)
            book_value = _float(row.get("exposure_value"))
            if book_value is None:
                book_value = _float(row.get("market_value"))
            contracts_raw = _float(row.get("contracts"))
            contracts = nearest_lot(contracts_raw) if contracts_raw is not None else None
            value_qualifier = (
                "reported notional"
                if holding_status in {
                    "observed_holdings_calculated_weight",
                    "observed_holdings_reported_notional",
                    "observed_index_future_overlay",
                }
                or str(fund.get("provider") or "") == "First Trust"
                else "book value"
            )
            component = PRODUCT_LABELS.get(product, product.replace("_", " ").title())
            synthetic_sleeve = re.search(
                r"\b(WTI\s+Multi-Tenor\s+Sleeve\s+\d+)\b",
                description,
                flags=re.IGNORECASE,
            )
            if holding_status == "benchmark_component_weight_synthetic_replication" and synthetic_sleeve:
                component = synthetic_sleeve.group(1)
            if holding_status == "observed_index_future_overlay" and product == "unknown":
                component = (
                    "S&P GSCI Index Future Overlay"
                    if str(fund.get("ticker") or "") == "GSG"
                    else f"{fund.get('ticker') or 'Fund'} Index Future Overlay"
                )
            if holding_status == "benchmark_component_weight_synthetic_replication":
                book_value_label = "No direct futures book value"
                quantity_label = "No direct vehicle futures lots (synthetic exposure)"
            else:
                book_value_label = _currency_label(book_value, qualifier=value_qualifier)
                quantity_label = _quantity_label(
                    contracts,
                    description=description,
                    status=holding_status,
                )
            next_roll = _roll_label(
                window,
                contract_expiry=str(row.get("contract_expiry") or ""),
            )
            if window is None and str(evidence.get("roll_status") or "") == "observed_from_holdings":
                next_roll = "Dynamic roll; timing and destination observed from successive official holdings"
            if (
                window is not None
                and window.status.startswith("provider_announced")
                and window.from_contract
                and contract
                and contract != window.from_contract
            ):
                next_roll = (
                    f"Not outgoing this cycle; {window.date_label} rolls "
                    f"{window.from_contract} -> {window.to_contract or 'destination unconfirmed'}"
                )
            if holding_status == "observed_index_future_overlay":
                expiry = str(row.get("contract_expiry") or "")
                expiry_note = ""
                try:
                    expiry_day = date.fromisoformat(expiry)
                    expiry_note = f"; expires {expiry_day.strftime('%b')} {expiry_day.day}, {expiry_day.year}"
                except ValueError:
                    pass
                next_roll = (
                    f"Fund index-future roll is sponsor-determined{expiry_note}"
                    + ("; benchmark look-through rows below" if target_weights else "")
                )
            mix.append(
                HoldingMixLine(
                    component=component,
                    product=product,
                    contract=contract,
                    contract_month=str(row.get("contract_month") or ""),
                    contracts=contracts,
                    holding_status=holding_status,
                    weight_pct=weight,
                    weight_label=f"{weight:.2f}%" if weight is not None else "Weight not reported",
                    basis={
                        "observed_lookthrough_holding": "Official subsidiary look-through holding",
                        "observed_holdings_calculated_weight": (
                            "Official holding; weight calculated from disclosed official values"
                        ),
                        "observed_holdings_reported_notional": (
                            "Official direct holding; provider-reported notional and weight"
                        ),
                        "observed_index_future_overlay": (
                            "Official index-future overlay; component lots are not disclosed"
                        ),
                        "benchmark_component_weight_synthetic_replication": (
                            "Current benchmark weight; fund uses synthetic replication"
                        ),
                    }.get(holding_status, "Reported fund holding"),
                    next_roll=next_roll,
                    book_value_label=book_value_label,
                    quantity_label=quantity_label,
                    roll_lots_label=(
                        window.lot_label
                        if (
                            window is not None
                            and window.status != "projected_no_contract_change"
                            and window.from_contract != window.to_contract
                            and contract == window.from_contract
                        )
                        else ""
                    ),
                    contract_expiry=str(row.get("contract_expiry") or ""),
                )
            )
        if any(str(row.get("status") or "") == "observed_index_future_overlay" for row in observed):
            for row in target_weights:
                product = str(row.get("product") or "unknown")
                weight = _float(row.get("target_weight_pct"))
                window = _nearest_window(windows, product=product)
                mix.append(
                    HoldingMixLine(
                        component=str(row.get("component_name") or PRODUCT_LABELS.get(product, product)),
                        product=product,
                        contract=(window.from_contract if window and window.from_contract else "See index calendar"),
                        contract_month="",
                        contracts=None,
                        holding_status="official_index_target_weight",
                        weight_pct=weight,
                        weight_label=f"{weight:.4f}%" if weight is not None else "Weight unavailable",
                        basis=f"{row.get('weight_year') or ''} official index component target".strip(),
                        next_roll=_roll_label(window),
                        book_value_label="Not a direct GSG position",
                        quantity_label="Component lots not held directly",
                        roll_lots_label="",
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
                    contract_month="",
                    contracts=None,
                    holding_status="official_index_target_weight",
                    weight_pct=weight,
                    weight_label=f"{weight:.4f}%" if weight is not None else "Weight unavailable",
                    basis=f"{row.get('weight_year') or ''} official index target".strip(),
                    next_roll=_roll_label(window),
                    book_value_label="Fund value not reported",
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
                    contract_month="",
                    contracts=None,
                    holding_status="published_index_structure",
                    weight_pct=33.333333,
                    weight_label="33.3333% index sleeve",
                    basis="Public benchmark construction",
                    next_roll=_roll_label(_nearest_window(windows, product="wti")),
                    book_value_label="Fund value not reported",
                    quantity_label="Fund lots not reported",
                    roll_lots_label="",
                )
            )
    else:
        swap_equivalent = (
            str(evidence.get("holdings_status") or "") == "overlay_or_swap_equivalent"
            or str(fund.get("position_structure") or "") == "index_swap_overlay"
        )
        for product in list(fund.get("exposure") or ["unknown"]):
            product = str(product)
            mix.append(
                HoldingMixLine(
                    component=PRODUCT_LABELS.get(product, product.replace("_", " ").title()),
                    product=product,
                    contract=(
                        "Published benchmark swap exposure"
                        if swap_equivalent
                        else "Current official holdings required"
                    ),
                    contract_month="",
                    contracts=None,
                    holding_status=("overlay_or_swap_equivalent" if swap_equivalent else "unavailable"),
                    weight_pct=None,
                    weight_label=(
                        "Direct futures weight not applicable"
                        if swap_equivalent
                        else "Not available from unrestricted automatic source"
                    ),
                    basis=(
                        "Official swap/index-equivalent structure; direct lots not inferred"
                        if swap_equivalent
                        else "Fund holding not inferred"
                    ),
                    next_roll=_roll_label(_nearest_window(windows, product=product)),
                    book_value_label="Fund value not reported",
                    quantity_label=(
                        "N/A - no direct fund futures lots"
                        if swap_equivalent
                        else "Fund lots not reported"
                    ),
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
    certification_code = str(evidence.get("certification_code") or "GAP")
    certification_label = str(
        evidence.get("certification_label")
        or "Public-source coverage gap; no current evidence certification"
    )
    evidence_note = {
        "observed_holdings": "Dated official fund holdings",
        "observed_lookthrough_holding": "Dated official subsidiary look-through holdings",
        "observed_holdings_calculated_weight": (
            "Dated official holdings; derivative weights calculated from disclosed official values"
        ),
        "observed_holdings_reported_notional": (
            "Dated official direct holdings with provider-reported notional and weight"
        ),
        "observed_index_future_overlay": (
            "Dated official index future; components are benchmark look-through"
        ),
        "benchmark_component_weight_synthetic_replication": (
            "Official benchmark exposure; synthetic vehicle has no direct futures lots"
        ),
        "overlay_or_swap_equivalent": (
            "Official swap/index-equivalent exposure; direct component futures lots do not apply"
        ),
        "manual_download_required": "No unrestricted daily holding feed; index targets or explicit gaps shown",
    }.get(status, status.replace("_", " ").title())
    return FundHoldingDetail(
        ticker=str(fund.get("ticker") or ""),
        name=str(fund.get("name") or ""),
        provider=str(fund.get("provider") or ""),
        management_style=str(
            fund.get("management_style") or "rules_based_or_index_tracking"
        ),
        benchmark_or_strategy=str(fund.get("benchmark_or_strategy") or ""),
        holdings_status=status,
        holdings_as_of=str(evidence.get("holdings_as_of") or ""),
        roll_status=str(evidence.get("roll_status") or "unknown"),
        certification_code=certification_code,
        certification_label=certification_label,
        evidence_note=evidence_note,
        fund_assets=assets_value,
        fund_assets_currency=assets_currency,
        fund_assets_as_of=assets_as_of,
        fund_assets_source_url=assets_source_url,
        fund_assets_label=_fund_assets_label(assets_value, assets_currency, assets_as_of),
        roll_policy=str(fund.get("roll_policy") or ""),
        source_url=source_url,
        mix=tuple(mix),
    )


def _top_crude_funds(
    feed_funds: list[dict[str, Any]],
    fund_details: tuple[FundHoldingDetail, ...],
    *,
    target: int,
) -> tuple[tuple[TopCrudeFundSummary, ...], int]:
    details_by_ticker = {fund.ticker: fund for fund in fund_details}
    candidates: list[tuple[FundHoldingDetail, tuple[str, ...]]] = []
    for feed_fund in feed_funds:
        if feed_fund.get("aum_ranking_eligible") is not True:
            continue
        if str(feed_fund.get("listing_country") or "").upper() != "US":
            continue
        if (
            str(feed_fund.get("aum_ranking_scope") or "")
            != "us_listed_commodity_focused_crude_exposure"
        ):
            continue
        ticker = str(feed_fund.get("ticker") or "")
        detail = details_by_ticker.get(ticker)
        if detail is None or detail.fund_assets is None:
            continue
        # The ranking is intentionally USD-only. Non-US vehicles remain in
        # the wider evidence universe and appendix without a silent FX guess.
        if detail.fund_assets_currency.strip().upper() != "USD":
            continue
        crude_products = {
            str(product)
            for product in list(feed_fund.get("exposure") or [])
            if str(product) in {"wti", "brent"}
        }
        crude_products.update(
            str(row.get("product") or "")
            for row in list(feed_fund.get("latest_holdings") or [])
            if str(row.get("product") or "") in {"wti", "brent"}
        )
        crude_products.update(
            str(row.get("product") or "")
            for row in list(feed_fund.get("index_target_weights") or [])
            if str(row.get("product") or "") in {"wti", "brent"}
        )
        if not crude_products:
            continue
        candidates.append((detail, tuple(sorted(crude_products))))
    candidates.sort(key=lambda item: (-float(item[0].fund_assets or 0.0), item[0].ticker))
    ranked = tuple(
        TopCrudeFundSummary(
            rank=rank,
            ticker=detail.ticker,
            name=detail.name,
            provider=detail.provider,
            management_style=detail.management_style,
            fund_assets=float(detail.fund_assets or 0.0),
            fund_assets_currency=detail.fund_assets_currency,
            fund_assets_as_of=detail.fund_assets_as_of,
            fund_assets_source_url=detail.fund_assets_source_url,
            crude_products=crude_products,
            certification_code=detail.certification_code,
            holdings_status=detail.holdings_status,
            roll_status=detail.roll_status,
            roll_policy=detail.roll_policy,
            source_url=detail.source_url,
        )
        for rank, (detail, crude_products) in enumerate(candidates[:target], start=1)
    )
    return ranked, len(ranked)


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
    projection_dates, five_day_lot_projections = _five_day_lot_projections(
        schedule_rows,
        feed_funds,
        as_of=as_of,
    )
    thirty_day_projection_dates, thirty_day_lot_projections = _thirty_day_lot_projections(
        schedule_rows,
        feed_funds,
        as_of=as_of,
    )
    month_end_projection_dates, month_end_lot_projections = _month_end_lot_projections(
        schedule_rows,
        feed_funds,
        as_of=as_of,
    )
    next_trading_days = tuple(day.isoformat() for day in next_projected_trading_days(as_of))
    funds = tuple(
        _fund_detail(fund, schedule_rows, as_of=as_of)
        for fund in feed_funds
    )
    top_crude_fund_target = 15
    top_crude_funds, top_crude_fund_coverage = _top_crude_funds(
        feed_funds,
        funds,
        target=top_crude_fund_target,
    )
    top_crude_tickers = {fund.ticker for fund in top_crude_funds}
    daily_product_roll_totals = aggregate_daily_product_roll_totals(
        thirty_day_lot_projections,
        allowed_funds=top_crude_tickers,
    )
    month_end_daily_product_roll_totals = aggregate_daily_product_roll_totals(
        month_end_lot_projections,
        allowed_funds=top_crude_tickers,
    )
    report_warnings = [
        "Daily fund holdings are shown only when a dated official file is available.",
        "Methodology dates are projected schedules, not proof of fund execution.",
        "Roll lots are indicative calculations from the latest reported outgoing-contract quantity, not provider order instructions.",
        "All reported lot quantities are rounded to the nearest whole contract; daily allocations use largest-remainder reconciliation so their sum equals the rounded outgoing book.",
        "Thirty-day product totals are gross outgoing lots; long and inverse books are not netted.",
        "Dynamic-selection windows receive no daily lot projection until an outgoing and destination contract change is confirmed.",
        "Bloomberg's WTI multi-tenor methodology Table 1 and worked example use business days 5-9, while nearby prose says sixth-through-tenth; this report follows the explicit table and example.",
        "GSG component dates are S&P GSCI benchmark look-through; GSG's observed BBU index-future lots are never allocated across commodities.",
        "Synthetic vehicles show benchmark exposure and dated AUM where available, but no direct futures lots.",
        "The top-fund ranking uses dated official USD AUM only; non-US vehicles remain in the appendix without an inferred FX conversion.",
        "Source certification is an evidence classification, not a legal, accounting, or investment certification.",
    ]
    if len(top_crude_funds) < top_crude_fund_target:
        report_warnings.append(
            f"Only {len(top_crude_funds)} of the requested {top_crude_fund_target} crude-exposed funds had comparable dated official USD AUM; missing-AUM vehicles were not ranked."
        )
    stale_aum = []
    for fund in top_crude_funds:
        try:
            age_days = (as_of - date.fromisoformat(fund.fund_assets_as_of)).days
        except ValueError:
            continue
        if age_days > 45:
            stale_aum.append(f"{fund.ticker} ({age_days} days)")
    if stale_aum:
        report_warnings.append(
            "Top-fund rank includes dated official AUM older than 45 calendar days: "
            + ", ".join(stale_aum)
            + ". The as-of date remains visible and the rank edge should be refreshed."
        )
    report = RollIntelligenceReport(
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        as_of=as_of.isoformat(),
        horizon_end=horizon_end.isoformat(),
        next_trading_days=next_trading_days,
        projection_dates=projection_dates,
        five_day_lot_projections=tuple(five_day_lot_projections),
        thirty_day_projection_dates=thirty_day_projection_dates,
        thirty_day_lot_projections=tuple(thirty_day_lot_projections),
        daily_product_roll_totals=tuple(daily_product_roll_totals),
        month_end_projection_dates=month_end_projection_dates,
        month_end_lot_projections=tuple(month_end_lot_projections),
        month_end_daily_product_roll_totals=tuple(month_end_daily_product_roll_totals),
        summary_windows=tuple(summary_windows),
        funds=funds,
        top_crude_funds=top_crude_funds,
        top_crude_fund_target=top_crude_fund_target,
        top_crude_fund_coverage=top_crude_fund_coverage,
        evidence_boundary=str(feed.get("evidence_boundary") or ""),
        warnings=tuple(report_warnings),
    )
    output_path = roll_output_dir / "roll_intelligence_report.json"
    output_path.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
    return report
