from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

from roll_tracking.lots import nearest_lot
from roll_tracking.reporting import RollIntelligenceReport, aggregate_product_roll_horizon

from .models import ProductRollReport


MONTH_CODES = "FGHJKMNQUVXZ"
ROLL_PRODUCT_BY_REPORT_KEY = {
    "heating_oil": "ulsd",
    "gasoil": "gasoil",
    "brent": "brent",
    "rbob": "rbob",
    "wti": "wti",
    "natural_gas": "natural_gas",
}
DIRECT_HOLDING_STATUSES = {
    "observed_holdings",
    "observed_holdings_calculated_weight",
    "observed_holdings_reported_notional",
    "observed_lookthrough_holding",
}
NOT_APPLICABLE_HOLDING_STATUSES = {
    "overlay_or_swap_equivalent",
    "benchmark_component_weight_synthetic_replication",
    "observed_index_future_overlay",
}
UNKNOWN_HOLDING_STATUSES = {"unavailable"}


@dataclass(frozen=True)
class ObservedUnscheduledRollNeed:
    fund_ticker: str
    product: str
    contract: str
    contract_month: str
    contract_expiry: str
    observed_gross_lots: float
    scheduled_gross_lots: float
    residual_lots: float
    fund_roll_status: str
    evidence_class: str = "observed_unscheduled_expiry_need"
    timing_basis: str = "must_roll_or_exit_by_contract_expiry; execution_day_unpublished"


@dataclass(frozen=True)
class ContractRollPosition:
    rank: int
    contract: str
    contract_month: str
    contract_expiry: str
    open_interest: int | None
    tracked_gross_lots: float
    tracked_signed_lots: float
    announced_outflow_next_30_days: float
    methodology_outflow_next_30_days: float
    observed_unscheduled_outflow_next_30_days: float
    total_known_roll_need_next_30_days: float


@dataclass(frozen=True)
class CommodityFundRollDetail:
    fund_ticker: str
    fund_name: str
    management_style: str
    holdings_as_of: str
    holdings_status: str
    roll_status: str
    holding_lines: tuple[str, ...]
    roll_lines: tuple[str, ...]
    announced_lots_next_30_days: float
    methodology_lots_next_30_days: float
    observed_unscheduled_lots_next_30_days: float
    total_known_lots_next_30_days: float
    known_lots_label: str


@dataclass(frozen=True)
class ProductRollPressure:
    product: str
    roll_product: str
    display_name: str
    oi_as_of: str
    front_contract: str
    front_contract_month: str
    front_expiry: str
    front_oi: int
    tracked_front_gross_lots: float
    tracked_front_signed_lots: float
    deferred_contract: str
    deferred_contract_month: str
    deferred_expiry: str
    deferred_oi: int
    tracked_deferred_gross_lots: float
    tracked_deferred_signed_lots: float
    nearby_oi: int
    front_oi_share_pct: float
    announced_lots_to_month_end: float
    methodology_lots_to_month_end: float
    scheduled_lots_to_month_end: float
    observed_unscheduled_lots_to_month_end: float
    observed_unscheduled_fund_count_to_month_end: int
    observed_unscheduled_positions_to_month_end: tuple[ObservedUnscheduledRollNeed, ...]
    total_needed_lots_to_month_end: float
    total_lots_to_month_end: float
    total_lots_pct_front_oi: float | None
    announced_lots_next_30_days: float
    methodology_lots_next_30_days: float
    scheduled_lots_next_30_days: float
    observed_unscheduled_lots_next_30_days: float
    observed_unscheduled_fund_count_next_30_days: int
    observed_unscheduled_positions_next_30_days: tuple[ObservedUnscheduledRollNeed, ...]
    total_needed_lots_next_30_days: float
    front_three_contracts: tuple[ContractRollPosition, ...]
    fund_roll_details: tuple[CommodityFundRollDetail, ...]
    unknown_fund_count: int
    not_applicable_fund_count: int
    unknown_fund_count_next_30_days: int
    not_applicable_fund_count_next_30_days: int
    ranking_scope_fund_count: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _contract_code(security: str) -> str:
    parts = str(security or "").strip().split()
    return parts[0] if parts else ""


def _contract_month(security: str, *, reference_year: int) -> str:
    code = _contract_code(security)
    match = re.search(rf"([{MONTH_CODES}])(\d{{1,2}})$", code)
    if not match:
        return ""
    month = MONTH_CODES.index(match.group(1)) + 1
    year_text = match.group(2)
    if len(year_text) == 2:
        year = 2000 + int(year_text)
    else:
        year = (reference_year // 10) * 10 + int(year_text)
        if year < reference_year - 5:
            year += 10
        elif year > reference_year + 5:
            year -= 10
    return f"{year:04d}-{month:02d}"


def _tracked_contract_lots(
    roll_report: RollIntelligenceReport,
    *,
    product: str,
    contract_month: str,
) -> tuple[float, float]:
    if not product or not contract_month:
        return 0.0, 0.0
    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    gross = 0.0
    signed = 0.0
    for fund in roll_report.funds:
        if fund.ticker not in ranked_tickers:
            continue
        for line in fund.mix:
            if (
                line.product != product
                or line.contract_month != contract_month
                or line.contracts is None
                or line.holding_status not in DIRECT_HOLDING_STATUSES
            ):
                continue
            value = float(line.contracts)
            gross += abs(value)
            signed += value
    return nearest_lot(gross), nearest_lot(signed)


def _unquantified_counts(
    roll_report: RollIntelligenceReport,
    *,
    product: str,
    through: date,
    projections: tuple[Any, ...],
) -> tuple[int, int]:
    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    unknown: set[str] = set()
    not_applicable: set[str] = set()
    projected_funds: set[str] = set()
    for projection in projections:
        if projection.fund_ticker not in ranked_tickers or projection.product != product:
            continue
        active_dates = [
            date.fromisoformat(day)
            for day in projection.lots_by_date
            if date.fromisoformat(day) <= through
        ]
        if not active_dates:
            continue
        projected_funds.add(projection.fund_ticker)
        if projection.lot_basis.startswith("not_applicable_"):
            not_applicable.add(projection.fund_ticker)
        elif not any(
            projection.lots_by_date[day.isoformat()] is not None
            for day in active_dates
        ):
            unknown.add(projection.fund_ticker)
    # Some active funds have no methodology projection at all. Keep them
    # visible in the evidence gaps instead of letting an absent projection row
    # make the fund disappear from the product total. Direct books with dated
    # contracts remain neither unknown nor N/A; they are handled by U when an
    # exact front-three contract expires inside the horizon.
    for fund in roll_report.funds:
        if fund.ticker not in ranked_tickers or fund.ticker in projected_funds:
            continue
        matching_lines = [line for line in fund.mix if line.product == product]
        if not matching_lines:
            continue
        if any(
            line.holding_status in NOT_APPLICABLE_HOLDING_STATUSES
            for line in matching_lines
        ):
            not_applicable.add(fund.ticker)
            unknown.discard(fund.ticker)
        elif all(
            line.holding_status in UNKNOWN_HOLDING_STATUSES
            for line in matching_lines
        ):
            unknown.add(fund.ticker)
    return len(unknown), len(not_applicable)


def _scheduled_lots_for_observed_contract(
    projections: tuple[Any, ...],
    *,
    fund_ticker: str,
    product: str,
    contract: str,
    contract_month: str,
    as_of: date,
    through: date,
) -> float:
    """Return already-quantified A/M lots for one observed outgoing book.

    Contract month is the stable join key across provider aliases (for example
    CO/LCO, XB/RB, and QS/LGO). A blank methodology source contract is never
    treated as a match because that would manufacture a path for a dynamic book.
    """

    scheduled = 0.0
    observed_code = _contract_code(contract)
    for projection in projections:
        if projection.fund_ticker != fund_ticker or projection.product != product:
            continue
        projected_code = _contract_code(projection.from_contract)
        if not projected_code:
            continue
        projected_month = _contract_month(
            projection.from_contract,
            reference_year=as_of.year,
        )
        if projected_code != observed_code and projected_month != contract_month:
            continue
        for day_text, raw_lots in projection.lots_by_date.items():
            day = date.fromisoformat(day_text)
            if raw_lots is not None and as_of <= day <= through:
                scheduled += abs(float(raw_lots))
    return nearest_lot(scheduled)


def _observed_unscheduled_roll_needs(
    reports: list[ProductRollReport],
    roll_report: RollIntelligenceReport,
    *,
    through: date,
    projections: tuple[Any, ...],
) -> dict[str, tuple[ObservedUnscheduledRollNeed, ...]]:
    """Find dated direct fund books that must move by expiry but lack a full schedule.

    The result is an expiry-bounded inventory, not a daily execution forecast.
    Scheduled A/M lots are deducted contract by contract to avoid double counting.
    """

    as_of = date.fromisoformat(roll_report.as_of)
    expiries: dict[tuple[str, str], tuple[str, date]] = {}
    for report in reports:
        product = ROLL_PRODUCT_BY_REPORT_KEY.get(report.product.key, "")
        if not product:
            continue
        for contract in report.front_three_contracts:
            contract_month = contract.contract_month or _contract_month(
                contract.security,
                reference_year=as_of.year,
            )
            if contract_month:
                expiries[(product, contract_month)] = (
                    _contract_code(contract.security),
                    contract.expiry,
                )

    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    needs: dict[str, list[ObservedUnscheduledRollNeed]] = {}
    for fund in roll_report.funds:
        if fund.ticker not in ranked_tickers:
            continue
        observed_books: dict[tuple[str, str], dict[str, Any]] = {}
        for line in fund.mix:
            if (
                line.product not in ROLL_PRODUCT_BY_REPORT_KEY.values()
                or not line.contract_month
                or line.contracts is None
                or line.holding_status not in DIRECT_HOLDING_STATUSES
            ):
                continue
            contract_deadline = expiries.get((line.product, line.contract_month))
            if contract_deadline is None:
                continue
            market_contract, market_expiry = contract_deadline
            expiry = market_expiry
            if line.contract_expiry:
                try:
                    holding_expiry = date.fromisoformat(line.contract_expiry)
                except ValueError:
                    holding_expiry = None
                if holding_expiry is not None:
                    expiry = min(market_expiry, holding_expiry)
            if expiry < as_of or expiry > through:
                continue
            observed = abs(float(line.contracts))
            if observed <= 0:
                continue
            key = (line.product, line.contract_month)
            book = observed_books.setdefault(
                key,
                {
                    "product": line.product,
                    "contract_month": line.contract_month,
                    "market_contract": market_contract,
                    "expiry": expiry,
                    "observed": 0.0,
                },
            )
            if expiry < book["expiry"]:
                book["expiry"] = expiry
            book["observed"] += observed

        for book in observed_books.values():
            product = str(book["product"])
            contract_month = str(book["contract_month"])
            market_contract = str(book["market_contract"])
            expiry = book["expiry"]
            observed = nearest_lot(book["observed"])
            scheduled = _scheduled_lots_for_observed_contract(
                projections,
                fund_ticker=fund.ticker,
                product=product,
                contract=market_contract,
                contract_month=contract_month,
                as_of=as_of,
                through=min(through, expiry),
            )
            residual = max(observed - scheduled, 0)
            if residual <= 0:
                continue
            needs.setdefault(product, []).append(
                ObservedUnscheduledRollNeed(
                    fund_ticker=fund.ticker,
                    product=product,
                    contract=market_contract,
                    contract_month=contract_month,
                    contract_expiry=expiry.isoformat(),
                    observed_gross_lots=observed,
                    scheduled_gross_lots=scheduled,
                    residual_lots=residual,
                    fund_roll_status=fund.roll_status,
                )
            )
    return {
        product: tuple(
            sorted(rows, key=lambda row: (row.contract_expiry, row.fund_ticker, row.contract))
        )
        for product, rows in needs.items()
    }


def _scheduled_contract_outflow(
    roll_report: RollIntelligenceReport,
    *,
    product: str,
    contract: str,
    contract_month: str,
    through: date,
) -> tuple[float, float]:
    """Return top-15 dated A/M outflow assigned to one outgoing contract."""

    if not product or not contract_month:
        return 0.0, 0.0
    as_of = date.fromisoformat(roll_report.as_of)
    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    observed_code = _contract_code(contract)
    announced = 0.0
    methodology = 0.0
    for projection in roll_report.thirty_day_lot_projections:
        if projection.fund_ticker not in ranked_tickers or projection.product != product:
            continue
        projected_code = _contract_code(projection.from_contract)
        if not projected_code:
            continue
        projected_month = _contract_month(
            projection.from_contract,
            reference_year=as_of.year,
        )
        if projected_code != observed_code and projected_month != contract_month:
            continue
        lots = sum(
            abs(float(raw_lots))
            for day_text, raw_lots in projection.lots_by_date.items()
            if raw_lots is not None and as_of <= date.fromisoformat(day_text) <= through
        )
        if projection.status.startswith("provider_announced"):
            announced += lots
        else:
            methodology += lots
    return nearest_lot(announced), nearest_lot(methodology)


def _roll_date_label(day_texts: list[str]) -> str:
    if not day_texts:
        return "Date not published"
    days = sorted(date.fromisoformat(day_text) for day_text in day_texts)
    first = days[0]
    last = days[-1]
    if first == last:
        return f"{first.strftime('%b')} {first.day}, {first.year}"
    if first.year == last.year and first.month == last.month:
        return f"{first.strftime('%b')} {first.day}-{last.day}, {first.year}"
    return (
        f"{first.strftime('%b')} {first.day} - "
        f"{last.strftime('%b')} {last.day}, {last.year}"
    )


def _holding_summary_lines(fund: Any, *, product: str) -> tuple[str, ...]:
    direct: list[str] = []
    other: list[str] = []
    swap_count = 0
    for line in fund.mix:
        if line.product != product:
            continue
        if line.holding_status in DIRECT_HOLDING_STATUSES and line.contracts is not None:
            quantity = line.quantity_label or f"{float(line.contracts):,.0f} lots"
            weight = (
                f" ({line.weight_label})"
                if line.weight_label and "not available" not in line.weight_label.lower()
                else ""
            )
            direct.append(f"{line.contract}: {quantity}{weight}")
            continue
        if line.holding_status == "observed_swap_holding":
            swap_count += 1
            continue
        if line.holding_status == "official_index_target_weight":
            weight = f" {line.weight_label}" if line.weight_label else ""
            other.append(f"{line.contract}: index target{weight}; direct lots N/A")
            continue
        if line.holding_status in NOT_APPLICABLE_HOLDING_STATUSES:
            other.append("Swap, overlay, or synthetic exposure; direct lots N/A")
            continue
        if line.holding_status in UNKNOWN_HOLDING_STATUSES:
            other.append("Holdings unavailable; lots not inferred")
            continue
        quantity = line.quantity_label or "Lots not reported"
        other.append(f"{line.contract}: {quantity}")
    if swap_count:
        other.append(f"{swap_count} reported swap position{'s' if swap_count != 1 else ''}; not direct futures lots")
    return tuple(dict.fromkeys([*direct, *other])) or ("No product holding is reported",)


def _projection_roll_line(projection: Any) -> tuple[str, float, float, str]:
    values = [
        abs(float(value))
        for value in projection.lots_by_date.values()
        if value is not None
    ]
    positive_lots = nearest_lot(sum(value for value in values if value > 0))
    date_label = _roll_date_label(list(projection.lots_by_date))
    if projection.to_contract:
        path = f"{projection.from_contract or 'Current'} > {projection.to_contract}"
    else:
        path = f"{projection.from_contract or 'Current'} > destination TBD"
    if positive_lots > 0:
        if projection.status.startswith("provider_announced"):
            return (
                f"{date_label} | {path} | announced {positive_lots:,.0f} lots",
                positive_lots,
                0.0,
                "quantified",
            )
        return (
            f"{date_label} | {path} | methodology {positive_lots:,.0f} lots",
            0.0,
            positive_lots,
            "quantified",
        )
    if projection.lot_basis == "zero_no_effective_contract_change":
        return f"{date_label} | {path} | no contract change", 0.0, 0.0, "zero"
    if projection.lot_basis.startswith("not_applicable_"):
        return f"{date_label} | {path} | direct lots N/A", 0.0, 0.0, "not_applicable"
    return f"{date_label} | {path} | lots not quantified", 0.0, 0.0, "unknown"


def _fund_roll_details(
    roll_report: RollIntelligenceReport,
    *,
    product: str,
    unscheduled_needs: tuple[ObservedUnscheduledRollNeed, ...],
) -> tuple[CommodityFundRollDetail, ...]:
    fund_by_ticker = {fund.ticker: fund for fund in roll_report.funds}
    projections_by_ticker: dict[str, list[Any]] = {}
    for projection in roll_report.thirty_day_lot_projections:
        if projection.product == product:
            projections_by_ticker.setdefault(projection.fund_ticker, []).append(projection)
    needs_by_ticker: dict[str, list[ObservedUnscheduledRollNeed]] = {}
    for need in unscheduled_needs:
        needs_by_ticker.setdefault(need.fund_ticker, []).append(need)

    result: list[CommodityFundRollDetail] = []
    for ranked in roll_report.top_crude_funds:
        fund = fund_by_ticker.get(ranked.ticker)
        if fund is None:
            continue
        matching_holdings = [line for line in fund.mix if line.product == product]
        projections = projections_by_ticker.get(fund.ticker, [])
        fund_needs = needs_by_ticker.get(fund.ticker, [])
        if not matching_holdings and not projections and not fund_needs:
            continue

        roll_lines: list[str] = []
        announced = 0.0
        methodology = 0.0
        evidence_states: set[str] = set()
        for projection in projections:
            line, projection_announced, projection_methodology, evidence_state = (
                _projection_roll_line(projection)
            )
            roll_lines.append(line)
            announced += projection_announced
            methodology += projection_methodology
            evidence_states.add(evidence_state)
        unscheduled = nearest_lot(sum(need.residual_lots for need in fund_needs))
        for need in fund_needs:
            roll_lines.append(
                f"By {need.contract_expiry} | {need.contract} | {need.residual_lots:,.0f} lots; day not published"
            )
        if not projections:
            roll_lines.extend(
                line.next_roll
                for line in matching_holdings
                if line.next_roll
            )
        roll_lines = list(dict.fromkeys(roll_lines)) or ["Roll timing not published"]
        announced = nearest_lot(announced)
        methodology = nearest_lot(methodology)
        total = announced + methodology + unscheduled
        if total > 0:
            pieces = []
            if announced:
                pieces.append(f"announced {announced:,.0f}")
            if methodology:
                pieces.append(f"method {methodology:,.0f}")
            if unscheduled:
                pieces.append(f"by expiry {unscheduled:,.0f}")
            known_lots_label = f"{total:,.0f}\n" + " | ".join(pieces)
        elif evidence_states and evidence_states <= {"zero"}:
            known_lots_label = "0\nno change"
        elif "not_applicable" in evidence_states or any(
            line.holding_status in NOT_APPLICABLE_HOLDING_STATUSES
            for line in matching_holdings
        ):
            known_lots_label = "N/A\ndirect lots"
        else:
            known_lots_label = "Not quantified"
        result.append(
            CommodityFundRollDetail(
                fund_ticker=fund.ticker,
                fund_name=fund.name,
                management_style=fund.management_style,
                holdings_as_of=fund.holdings_as_of,
                holdings_status=fund.holdings_status,
                roll_status=fund.roll_status,
                holding_lines=_holding_summary_lines(fund, product=product),
                roll_lines=tuple(roll_lines),
                announced_lots_next_30_days=announced,
                methodology_lots_next_30_days=methodology,
                observed_unscheduled_lots_next_30_days=unscheduled,
                total_known_lots_next_30_days=total,
                known_lots_label=known_lots_label,
            )
        )
    return tuple(result)


def build_product_roll_pressure(
    reports: list[ProductRollReport],
    roll_report: RollIntelligenceReport,
) -> list[ProductRollPressure]:
    as_of = date.fromisoformat(roll_report.as_of)
    month_end = date(as_of.year, as_of.month, calendar.monthrange(as_of.year, as_of.month)[1])
    next_30_end = as_of + timedelta(days=29)
    month_end_totals = aggregate_product_roll_horizon(
        roll_report,
        through=month_end,
        totals=roll_report.month_end_daily_product_roll_totals,
    )
    next_30_totals = aggregate_product_roll_horizon(
        roll_report,
        through=next_30_end,
        totals=roll_report.daily_product_roll_totals,
    )
    month_end_unscheduled = _observed_unscheduled_roll_needs(
        reports,
        roll_report,
        through=month_end,
        projections=roll_report.month_end_lot_projections,
    )
    next_30_unscheduled = _observed_unscheduled_roll_needs(
        reports,
        roll_report,
        through=next_30_end,
        projections=roll_report.thirty_day_lot_projections,
    )
    result: list[ProductRollPressure] = []
    for report in reports:
        roll_product = ROLL_PRODUCT_BY_REPORT_KEY.get(report.product.key, "")
        front_month = report.front_contract_month or _contract_month(
            report.front_security,
            reference_year=as_of.year,
        )
        deferred_month = report.deferred_contract_month or _contract_month(
            report.deferred_security,
            reference_year=as_of.year,
        )
        front_gross, front_signed = _tracked_contract_lots(
            roll_report,
            product=roll_product,
            contract_month=front_month,
        )
        deferred_gross, deferred_signed = _tracked_contract_lots(
            roll_report,
            product=roll_product,
            contract_month=deferred_month,
        )
        totals = month_end_totals.get(
            roll_product,
            {"announced_lots": 0.0, "methodology_lots": 0.0, "total_lots": 0.0},
        )
        thirty_day_totals = next_30_totals.get(
            roll_product,
            {"announced_lots": 0.0, "methodology_lots": 0.0, "total_lots": 0.0},
        )
        month_end_needs = month_end_unscheduled.get(roll_product, ())
        next_30_needs = next_30_unscheduled.get(roll_product, ())
        unknown_count, not_applicable_count = _unquantified_counts(
            roll_report,
            product=roll_product,
            through=month_end,
            projections=roll_report.month_end_lot_projections,
        )
        thirty_day_unknown_count, thirty_day_not_applicable_count = _unquantified_counts(
            roll_report,
            product=roll_product,
            through=next_30_end,
            projections=roll_report.thirty_day_lot_projections,
        )
        front_oi = int(report.latest["front_oi"])
        deferred_oi = int(report.latest["deferred_oi"])
        announced_lots = nearest_lot(totals["announced_lots"])
        methodology_lots = nearest_lot(totals["methodology_lots"])
        scheduled_lots = announced_lots + methodology_lots
        unscheduled_lots = nearest_lot(sum(row.residual_lots for row in month_end_needs))
        total_needed_lots = scheduled_lots + unscheduled_lots
        thirty_day_announced = nearest_lot(thirty_day_totals["announced_lots"])
        thirty_day_methodology = nearest_lot(thirty_day_totals["methodology_lots"])
        thirty_day_scheduled = thirty_day_announced + thirty_day_methodology
        thirty_day_unscheduled = nearest_lot(sum(row.residual_lots for row in next_30_needs))
        thirty_day_total_needed = thirty_day_scheduled + thirty_day_unscheduled
        front_three_positions: list[ContractRollPosition] = []
        for contract in report.front_three_contracts:
            contract_code = _contract_code(contract.security)
            contract_month = contract.contract_month or _contract_month(
                contract.security,
                reference_year=as_of.year,
            )
            tracked_gross, tracked_signed = _tracked_contract_lots(
                roll_report,
                product=roll_product,
                contract_month=contract_month,
            )
            contract_announced, contract_methodology = _scheduled_contract_outflow(
                roll_report,
                product=roll_product,
                contract=contract_code,
                contract_month=contract_month,
                through=next_30_end,
            )
            contract_unscheduled = nearest_lot(
                sum(
                    row.residual_lots
                    for row in next_30_needs
                    if row.contract_month == contract_month
                    or _contract_code(row.contract) == contract_code
                ),
            )
            front_three_positions.append(
                ContractRollPosition(
                    rank=contract.rank,
                    contract=contract_code,
                    contract_month=contract_month,
                    contract_expiry=contract.expiry.isoformat(),
                    open_interest=contract.open_interest,
                    tracked_gross_lots=tracked_gross,
                    tracked_signed_lots=tracked_signed,
                    announced_outflow_next_30_days=contract_announced,
                    methodology_outflow_next_30_days=contract_methodology,
                    observed_unscheduled_outflow_next_30_days=contract_unscheduled,
                    total_known_roll_need_next_30_days=(
                        contract_announced + contract_methodology + contract_unscheduled
                    ),
                )
            )
        fund_roll_details = _fund_roll_details(
            roll_report,
            product=roll_product,
            unscheduled_needs=next_30_needs,
        )
        result.append(
            ProductRollPressure(
                product=report.product.key,
                roll_product=roll_product,
                display_name=report.product.display_name,
                oi_as_of=str(report.latest["trade_date"]),
                front_contract=_contract_code(report.front_security),
                front_contract_month=front_month,
                front_expiry=report.front_expiry.isoformat(),
                front_oi=front_oi,
                tracked_front_gross_lots=front_gross,
                tracked_front_signed_lots=front_signed,
                deferred_contract=_contract_code(report.deferred_security),
                deferred_contract_month=deferred_month,
                deferred_expiry=report.deferred_expiry.isoformat(),
                deferred_oi=deferred_oi,
                tracked_deferred_gross_lots=deferred_gross,
                tracked_deferred_signed_lots=deferred_signed,
                nearby_oi=front_oi + deferred_oi,
                front_oi_share_pct=float(report.latest["front_share"]),
                announced_lots_to_month_end=announced_lots,
                methodology_lots_to_month_end=methodology_lots,
                scheduled_lots_to_month_end=scheduled_lots,
                observed_unscheduled_lots_to_month_end=unscheduled_lots,
                observed_unscheduled_fund_count_to_month_end=len(
                    {row.fund_ticker for row in month_end_needs}
                ),
                observed_unscheduled_positions_to_month_end=month_end_needs,
                total_needed_lots_to_month_end=total_needed_lots,
                # Backward-compatible field name; schema v2 defines it as the
                # all-in A + M + U expiry-bounded need.
                total_lots_to_month_end=total_needed_lots,
                total_lots_pct_front_oi=(
                    100.0 * total_needed_lots / front_oi if front_oi > 0 else None
                ),
                announced_lots_next_30_days=thirty_day_announced,
                methodology_lots_next_30_days=thirty_day_methodology,
                scheduled_lots_next_30_days=thirty_day_scheduled,
                observed_unscheduled_lots_next_30_days=thirty_day_unscheduled,
                observed_unscheduled_fund_count_next_30_days=len(
                    {row.fund_ticker for row in next_30_needs}
                ),
                observed_unscheduled_positions_next_30_days=next_30_needs,
                total_needed_lots_next_30_days=thirty_day_total_needed,
                front_three_contracts=tuple(front_three_positions),
                fund_roll_details=fund_roll_details,
                unknown_fund_count=unknown_count,
                not_applicable_fund_count=not_applicable_count,
                unknown_fund_count_next_30_days=thirty_day_unknown_count,
                not_applicable_fund_count_next_30_days=thirty_day_not_applicable_count,
                ranking_scope_fund_count=len(roll_report.top_crude_funds),
            )
        )
    return result
