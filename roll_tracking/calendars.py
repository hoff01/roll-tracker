from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import pandas_market_calendars as market_calendars

from .contracts import format_contract
from .models import RollEvent


ENERGY_PRODUCTS = ("wti", "brent", "ulsd", "rbob", "gasoil", "natural_gas")
BEMEW_ENERGY_PRODUCTS = ("wti", "brent", "gasoil", "natural_gas")

BCOM_ENERGY_LEADS = {
    1: (3, 0),
    2: (3, 0),
    3: (5, 0),
    4: (5, 0),
    5: (7, 0),
    6: (7, 0),
    7: (9, 0),
    8: (9, 0),
    9: (11, 0),
    10: (11, 0),
    11: (1, 1),
    12: (1, 1),
}
BCOM_BRENT_LEADS = {
    1: (3, 0),
    2: (5, 0),
    3: (5, 0),
    4: (7, 0),
    5: (7, 0),
    6: (9, 0),
    7: (9, 0),
    8: (11, 0),
    9: (11, 0),
    10: (1, 1),
    11: (1, 1),
    12: (3, 1),
}

# Bloomberg Multi-Tenor Table 5. Each tuple is the three WTI contract months
# held at the beginning of the named calendar month.
MULTI_TENOR_WTI_LEADS = {
    1: (3, 4, 5),
    2: (4, 5, 6),
    3: (5, 6, 7),
    4: (6, 7, 8),
    5: (7, 8, 9),
    6: (8, 9, 10),
    7: (9, 10, 11),
    8: (10, 11, 12),
    9: (11, 12, 1),
    10: (12, 1, 2),
    11: (1, 2, 3),
    12: (2, 3, 4),
}

# Bloomberg Commodity Balanced WTI Table 3. The monthly tuple is the WTI
# contract held at the start of each named calculation month. The annual
# sleeves roll once per year and remain explicit no-change rows in every other
# monthly calculation window.
BCBCLI_MONTHLY_LEADS = (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2)
BCBCLI_JUNE_ROLL_MONTH = 3
# Table 3 shows December as the lead through September and December+1 from
# October onward, so the effective Z -> Z+1 roll occurs in September.
BCBCLI_DECEMBER_ROLL_MONTH = 9

BCOM_SINGLE_COMPONENT_INDEXES = {
    "BCOMCO4T": ("brent", "brent_subindex"),
    "BCOMHO4T": ("ulsd", "heating_oil_subindex"),
    "BCOMRB4T": ("rbob", "gasoline_subindex"),
}
BCOM_BASKET_INDEXES = {"BCOMEN4T", "BCOMPE4T"}

# S&P GSCI designated contract expirations at the beginning of each calendar
# month, from Table 1 of the July 2026 public S&P GSCI methodology. Keep these
# year-keyed: the annual table must not be silently carried into a later year.
SPGSCI_ENERGY_LEADS_BY_YEAR = {
    2026: {
        "wti": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "ulsd": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "rbob": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "brent": (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2),
        "gasoil": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "natural_gas": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    }
}

# Bloomberg Energy and Metals Equal-Weighted Table 3 is a standing contract
# calendar, not the year-specific S&P GSCI Table 1 above.
BEMEW_ENERGY_LEADS = {
    "wti": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "brent": (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2),
    "gasoil": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "natural_gas": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
}

MARKET_CALENDAR_NAMES = {
    "us_energy_projected": "CMEGlobex_EnergyAndMetals",
    "cme_group_energy_projected": "CMEGlobex_EnergyAndMetals",
    "nymex_projected": "CMEGlobex_EnergyAndMetals",
    "nyse_projected": "NYSE",
}


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, ordinal: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (ordinal - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _easter_sunday(year: int) -> date:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def projected_us_energy_holidays(year: int) -> set[date]:
    candidates = {
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _easter_sunday(year) - timedelta(days=2),
        _last_weekday(year, 5, 0),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
        _observed(date(year + 1, 1, 1)),
    }
    if year >= 2022:
        candidates.add(_observed(date(year, 6, 19)))
    return {day for day in candidates if day.year == year}


def projected_business_days(
    year: int,
    month: int,
    *,
    calendar_id: str = "us_energy_projected",
) -> list[date]:
    """Return a projected business-day baseline for a named methodology calendar.

    The identifier is retained in configuration so CME-, NYSE-, Bloomberg-, and
    DBIQ-based methodologies cannot silently be treated as the same authority.
    Their normal full-day closures align for the dates modeled here; official
    provider calendars and disruption notices remain controlling evidence.
    """
    supported = {
        "us_energy_projected",
        "cme_group_energy_projected",
        "nymex_projected",
        "nyse_projected",
        "bcom_business_days_projected",
        "bloomberg_business_days_projected",
        "dbiq_business_days_projected",
        "nymex_lme_intersection_projected",
    }
    if calendar_id not in supported:
        raise ValueError(f"Unsupported projected calendar: {calendar_id}")
    market_calendar_name = MARKET_CALENDAR_NAMES.get(calendar_id)
    if market_calendar_name:
        return list(_market_calendar_days(market_calendar_name, year, month))
    if calendar_id == "nymex_lme_intersection_projected":
        return list(_intersection_market_calendar_days(year, month))
    holidays = projected_us_energy_holidays(year)
    return [
        date(year, month, day)
        for day in range(1, calendar.monthrange(year, month)[1] + 1)
        if date(year, month, day).weekday() < 5 and date(year, month, day) not in holidays
    ]


@lru_cache(maxsize=None)
def _market_calendar_days(name: str, year: int, month: int) -> tuple[date, ...]:
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    schedule = market_calendars.get_calendar(name).schedule(
        start_date=first.isoformat(),
        end_date=last.isoformat(),
    )
    return tuple(timestamp.date() for timestamp in schedule.index)


@lru_cache(maxsize=None)
def _intersection_market_calendar_days(year: int, month: int) -> tuple[date, ...]:
    nymex = set(_market_calendar_days("CMEGlobex_EnergyAndMetals", year, month))
    # LSE full-day holidays align with the public LME closure calendar used by
    # BEMEW; the official LME 2025-2035 PDF remains the controlling source.
    lme = set(_market_calendar_days("LSE", year, month))
    return tuple(sorted(nymex & lme))


def _month_at_offset(start: date, offset: int) -> tuple[int, int]:
    serial = start.year * 12 + start.month - 1 + offset
    year, month0 = divmod(serial, 12)
    return year, month0 + 1


def _bcom_forward_contract_pair(
    product: str,
    year: int,
    month: int,
    *,
    forward_months: int,
) -> tuple[str, str, bool]:
    forward_year, forward_month = _month_at_offset(date(year, month, 1), forward_months)
    return _bcom_contract_pair(product, forward_year, forward_month)


def _multi_tenor_wti_contract_pairs(
    year: int,
    month: int,
) -> tuple[tuple[str, str], ...]:
    next_year, next_month = _month_at_offset(date(year, month, 1), 1)
    current_months = MULTI_TENOR_WTI_LEADS[month]
    following_months = MULTI_TENOR_WTI_LEADS[next_month]
    result: list[tuple[str, str]] = []
    for from_month, to_month in zip(current_months, following_months, strict=True):
        from_year = year + (1 if from_month <= month else 0)
        to_year = next_year + (1 if to_month <= next_month else 0)
        result.append(
            (
                format_contract("wti", from_year, from_month),
                format_contract("wti", to_year, to_month),
            )
        )
    return tuple(result)


def _bcom_contract_pair(product: str, year: int, month: int) -> tuple[str, str, bool]:
    table = BCOM_BRENT_LEADS if product == "brent" else BCOM_ENERGY_LEADS
    lead_month, lead_shift = table[month]
    next_calendar_month = 1 if month == 12 else month + 1
    next_calendar_year = year + (1 if month == 12 else 0)
    next_month, next_shift = table[next_calendar_month]
    lead_year = year + lead_shift
    next_year = next_calendar_year + next_shift
    lead = format_contract(product, lead_year, lead_month)
    following = format_contract(product, next_year, next_month)
    return lead, following, lead != following


def _spgsci_contract_pair(product: str, year: int, month: int) -> tuple[str, str, bool]:
    annual_table = SPGSCI_ENERGY_LEADS_BY_YEAR.get(year)
    if annual_table is None:
        return "", "", False
    months = annual_table[product]
    from_month = months[month - 1]
    from_year = year + (1 if from_month < month else 0)
    from_contract = format_contract(product, from_year, from_month)
    if month == 12:
        return from_contract, "", False
    next_calendar_year, next_calendar_month = year, month + 1
    to_month = months[next_calendar_month - 1]
    to_year = next_calendar_year + (1 if to_month < next_calendar_month else 0)
    return from_contract, format_contract(product, to_year, to_month), True


def _bemew_contract_pair(product: str, year: int, month: int) -> tuple[str, str]:
    months = BEMEW_ENERGY_LEADS[product]
    from_month = months[month - 1]
    next_calendar_year, next_calendar_month = _month_at_offset(date(year, month, 1), 1)
    to_month = months[next_calendar_month - 1]
    from_year = year + (1 if from_month < month else 0)
    to_year = next_calendar_year + (1 if to_month < next_calendar_month else 0)
    return (
        format_contract(product, from_year, from_month),
        format_contract(product, to_year, to_month),
    )


def _bcbcli_contract_pairs(
    year: int,
    month: int,
) -> tuple[tuple[str, str, str, bool], ...]:
    """Return the three Table 3 WTI sleeve paths for a calculation month.

    No-change annual sleeves are deliberately returned rather than omitted:
    the methodology still runs its two-day calculation window, but there is no
    effective futures roll for that sleeve.
    """
    next_year, next_month = _month_at_offset(date(year, month, 1), 1)
    monthly_from_month = BCBCLI_MONTHLY_LEADS[month - 1]
    monthly_to_month = BCBCLI_MONTHLY_LEADS[next_month - 1]
    monthly_from_year = year + (1 if monthly_from_month < month else 0)
    monthly_to_year = next_year + (1 if monthly_to_month < next_month else 0)

    june_from_year = year if month <= BCBCLI_JUNE_ROLL_MONTH else year + 1
    june_to_year = (
        june_from_year + 1 if month == BCBCLI_JUNE_ROLL_MONTH else june_from_year
    )
    december_from_year = year if month <= BCBCLI_DECEMBER_ROLL_MONTH else year + 1
    december_to_year = (
        december_from_year + 1
        if month == BCBCLI_DECEMBER_ROLL_MONTH
        else december_from_year
    )

    monthly_from = format_contract("wti", monthly_from_year, monthly_from_month)
    monthly_to = format_contract("wti", monthly_to_year, monthly_to_month)
    june_from = format_contract("wti", june_from_year, 6)
    june_to = format_contract("wti", june_to_year, 6)
    december_from = format_contract("wti", december_from_year, 12)
    december_to = format_contract("wti", december_to_year, 12)
    return (
        ("monthly", monthly_from, monthly_to, monthly_from != monthly_to),
        ("june_annual", june_from, june_to, june_from != june_to),
        (
            "december_annual",
            december_from,
            december_to,
            december_from != december_to,
        ),
    )


def _event_rows(
    *,
    index: dict[str, Any],
    product: str,
    calendar_month: str,
    dates: list[date],
    sleeve: str,
    sleeve_weight_pct: float | None,
    from_contract: str = "",
    to_contract: str = "",
    status: str | None = None,
    notes: str = "",
) -> list[RollEvent]:
    weights = list(index.get("cumulative_roll_in_pct") or [])
    start = dates[0].isoformat()
    end = dates[-1].isoformat()
    events: list[RollEvent] = []
    for sequence, day in enumerate(dates, start=1):
        target = weights[sequence - 1] if sequence <= len(weights) else None
        events.append(
            RollEvent(
                fund_ticker="",
                index_id=str(index["id"]),
                product=product,
                calendar_month=calendar_month,
                roll_date=day.isoformat(),
                roll_start=start,
                roll_end=end,
                sequence=sequence,
                total_days=len(dates),
                sleeve=sleeve,
                sleeve_weight_pct=sleeve_weight_pct,
                from_contract=from_contract,
                to_contract=to_contract,
                target_roll_in_pct=target,
                status=status or str(index["status"]),
                source_url=str(index["source_url"]),
                notes=notes or str(index["contract_rule"]),
            )
        )
    return events


def generate_methodology_events(
    indexes: list[dict[str, Any]],
    *,
    as_of: date,
    months: int,
) -> list[RollEvent]:
    result: list[RollEvent] = []
    start = date(as_of.year, as_of.month, 1)
    for offset in range(months):
        year, month = _month_at_offset(start, offset)
        calendar_month = f"{year:04d}-{month:02d}"
        for index in indexes:
            if index.get("calendar_type") != "monthly_business_days":
                continue
            business_days = projected_business_days(
                year,
                month,
                calendar_id=str(index.get("calendar_id") or "us_energy_projected"),
            )
            positions = [int(value) for value in index.get("roll_business_days", [])]
            if not positions or max(positions) > len(business_days):
                continue
            dates = [business_days[position - 1] for position in positions]
            index_id = str(index["id"])
            if index_id == "BCOM":
                for product in ENERGY_PRODUCTS:
                    lead, following, active = _bcom_contract_pair(product, year, month)
                    status = "projected_methodology" if active else "projected_no_contract_change"
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="standard",
                            sleeve_weight_pct=None,
                            from_contract=lead,
                            to_contract=following,
                            status=status,
                            notes=(
                                "Projected BCOM energy contract transition."
                                if active
                                else "Projected calculation window; the designated energy contract is unchanged."
                            ),
                        )
                    )
            elif index_id == "BCLMT4T":
                for sleeve_number, (lead, following) in enumerate(
                    _multi_tenor_wti_contract_pairs(year, month),
                    start=1,
                ):
                    result.extend(
                        _event_rows(
                            index=index,
                            product="wti",
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve=f"wti_tenor_{sleeve_number}",
                            sleeve_weight_pct=33.333333,
                            from_contract=lead,
                            to_contract=following,
                            notes=(
                                "Projected Bloomberg WTI Multi-Tenor transition. Table 1 and "
                                "the worked example use business days 5-9; nearby prose says "
                                "sixth-through-tenth business days."
                            ),
                        )
                    )
            elif index_id in BCOM_SINGLE_COMPONENT_INDEXES:
                product, sleeve = BCOM_SINGLE_COMPONENT_INDEXES[index_id]
                lead, following, active = _bcom_contract_pair(product, year, month)
                result.extend(
                    _event_rows(
                        index=index,
                        product=product,
                        calendar_month=calendar_month,
                        dates=dates,
                        sleeve=sleeve,
                        sleeve_weight_pct=100.0,
                        from_contract=lead,
                        to_contract=following,
                        status="projected_methodology" if active else "projected_no_contract_change",
                        notes=(
                            f"Projected BCOM {product} subindex contract transition."
                            if active
                            else f"Projected calculation window; the BCOM {product} designated contract is unchanged."
                        ),
                    )
                )
            elif index_id in BCOM_BASKET_INDEXES:
                for product in tuple(str(value) for value in index.get("products") or ENERGY_PRODUCTS):
                    lead, following, active = _bcom_contract_pair(product, year, month)
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve=str(index.get("sleeves", ["standard"])[0]),
                            sleeve_weight_pct=None,
                            from_contract=lead,
                            to_contract=following,
                            status="projected_methodology" if active else "projected_no_contract_change",
                            notes=(
                                f"Projected {index_id} {product} contract transition."
                                if active
                                else f"Projected calculation window; the {product} designated contract is unchanged."
                            ),
                        )
                    )
            elif index_id == "BCOMF3":
                for product in ENERGY_PRODUCTS:
                    lead, following, active = _bcom_forward_contract_pair(
                        product,
                        year,
                        month,
                        forward_months=3,
                    )
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="three_month_forward",
                            sleeve_weight_pct=None,
                            from_contract=lead,
                            to_contract=following,
                            status="projected_methodology" if active else "projected_no_contract_change",
                            notes=(
                                "Projected BCOM 3 Month Forward energy contract transition."
                                if active
                                else "Projected calculation window; the three-month-forward designated contract is unchanged."
                            ),
                        )
                    )
            elif index_id == "SPGSCI":
                for product in ENERGY_PRODUCTS:
                    lead, following, table_complete = _spgsci_contract_pair(
                        product, year, month
                    )
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="standard",
                            sleeve_weight_pct=None,
                            from_contract=lead,
                            to_contract=following,
                            status=(
                                "projected_methodology"
                                if table_complete
                                else "projected_calendar_only_annual_contract_table_pending"
                            ),
                            notes=(
                                f"Projected S&P GSCI transition using the published {year} designated-contract table."
                                if table_complete
                                else "Projected roll dates only; the next annual S&P GSCI designated-contract table is not yet configured."
                            ),
                        )
                    )
            elif index_id == "SPGSCI_DR":
                for product in ENERGY_PRODUCTS:
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="dynamic",
                            sleeve_weight_pct=None,
                            notes=(
                                "Projected S&P GSCI Dynamic Roll window; destination is selected "
                                "under the current methodology and is not inferred here."
                            ),
                        )
                    )
            elif index_id == "BEMEWTR":
                for product in BEMEW_ENERGY_PRODUCTS:
                    lead, following = _bemew_contract_pair(product, year, month)
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="equal_weighted",
                            sleeve_weight_pct=8.333333,
                            from_contract=lead,
                            to_contract=following,
                            notes=(
                                "Projected Bloomberg Energy and Metals Equal-Weighted transition; "
                                "25 percent rolls on each of the first four Business Days using "
                                "the standing methodology contract table."
                            ),
                        )
                    )
            elif index_id in {
                "DBIQ_OY_CRUDE",
                "DBIQ_OY_ENERGY",
                "DBIQ_OY_DIVERSIFIED",
            }:
                products = ("wti",) if index_id == "DBIQ_OY_CRUDE" else ENERGY_PRODUCTS
                for product in products:
                    result.extend(
                        _event_rows(
                            index=index,
                            product=product,
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve="dynamic_modified_optimum_yield",
                            sleeve_weight_pct=None,
                            notes=(
                                "Projected DBIQ replacement window if the first-business-day test "
                                "requires a roll; the destination contract is selected dynamically."
                            ),
                        )
                    )
            elif index_id == "BCBCLI":
                for sleeve, lead, following, active in _bcbcli_contract_pairs(year, month):
                    result.extend(
                        _event_rows(
                            index=index,
                            product="wti",
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve=sleeve,
                            sleeve_weight_pct=float(index["sleeve_weight_pct"]),
                            from_contract=lead,
                            to_contract=following,
                            status=(
                                "projected_methodology"
                                if active
                                else "projected_no_contract_change"
                            ),
                            notes=(
                                f"Projected Bloomberg Commodity Balanced WTI {sleeve.replace('_', ' ')} "
                                "transition from the published Table 3 contract calendar."
                                if active
                                else f"Projected calculation window; the Bloomberg Commodity Balanced WTI "
                                f"{sleeve.replace('_', ' ')} contract is unchanged."
                            ),
                        )
                    )
            else:
                result.extend(
                    _event_rows(
                        index=index,
                        product="unknown",
                        calendar_month=calendar_month,
                        dates=dates,
                        sleeve="standard",
                        sleeve_weight_pct=None,
                    )
                )
    return result
