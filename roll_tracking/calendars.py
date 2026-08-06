from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any

from .contracts import format_contract
from .models import RollEvent


ENERGY_PRODUCTS = ("wti", "brent", "ulsd", "rbob", "gasoil", "natural_gas")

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

# S&P GSCI designated contract expirations at the beginning of each calendar
# month, from Table 1 of the April 2026 public S&P GSCI methodology.  The
# standard energy products use the next monthly contract; Brent begins one
# additional month forward.
SPGSCI_ENERGY_LEADS = {
    "wti": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "ulsd": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "rbob": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "brent": (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2),
    "gasoil": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    "natural_gas": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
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


def projected_business_days(year: int, month: int) -> list[date]:
    holidays = projected_us_energy_holidays(year)
    return [
        date(year, month, day)
        for day in range(1, calendar.monthrange(year, month)[1] + 1)
        if date(year, month, day).weekday() < 5 and date(year, month, day) not in holidays
    ]


def _month_at_offset(start: date, offset: int) -> tuple[int, int]:
    serial = start.year * 12 + start.month - 1 + offset
    year, month0 = divmod(serial, 12)
    return year, month0 + 1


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


def _spgsci_contract_pair(product: str, year: int, month: int) -> tuple[str, str]:
    months = SPGSCI_ENERGY_LEADS[product]
    from_month = months[month - 1]
    next_calendar_year, next_calendar_month = _month_at_offset(date(year, month, 1), 1)
    to_month = months[next_calendar_month - 1]
    from_year = year + (1 if from_month < month else 0)
    to_year = next_calendar_year + (1 if to_month < next_calendar_month else 0)
    return (
        format_contract(product, from_year, from_month),
        format_contract(product, to_year, to_month),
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
        business_days = projected_business_days(year, month)
        calendar_month = f"{year:04d}-{month:02d}"
        for index in indexes:
            if index.get("calendar_type") != "monthly_business_days":
                continue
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
            elif index_id == "SPGSCI":
                for product in ENERGY_PRODUCTS:
                    lead, following = _spgsci_contract_pair(product, year, month)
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
                            notes="Projected S&P GSCI transition using the current public designated-contract calendar.",
                        )
                    )
            elif index_id == "BCBCLI":
                sleeves = ["monthly"]
                if month == 6:
                    sleeves.append("june_annual")
                if month == 12:
                    sleeves.append("december_annual")
                for sleeve in sleeves:
                    result.extend(
                        _event_rows(
                            index=index,
                            product="wti",
                            calendar_month=calendar_month,
                            dates=dates,
                            sleeve=sleeve,
                            sleeve_weight_pct=float(index["sleeve_weight_pct"]),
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
