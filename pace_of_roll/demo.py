from __future__ import annotations

import calendar
import math
import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import ProductSettings, Settings


MONTH_CODES = "FGHJKMNQUVXZ"


def _business_day_on_or_before(value: date) -> date:
    while value.weekday() >= 5:
        value -= timedelta(days=1)
    return value


def _shift_business_days(value: date, count: int) -> date:
    shifted = np.busday_offset(np.datetime64(value), count, roll="backward")
    return pd.Timestamp(shifted).date()


def _month_add(year: int, month: int, offset: int) -> tuple[int, int]:
    ordinal = year * 12 + month - 1 + offset
    return ordinal // 12, ordinal % 12 + 1


def _last_business_day(year: int, month: int) -> date:
    return _business_day_on_or_before(date(year, month, calendar.monthrange(year, month)[1]))


def _expiry(product: ProductSettings, delivery_year: int, delivery_month: int) -> date:
    if product.demo_expiry_rule == "same_month_14_minus_2bd":
        return _shift_business_days(date(delivery_year, delivery_month, 14), -2)
    if product.demo_expiry_rule == "same_month_end":
        return _last_business_day(delivery_year, delivery_month)
    if product.demo_expiry_rule == "previous_month_end":
        year, month = _month_add(delivery_year, delivery_month, -1)
        return _last_business_day(year, month)
    if product.demo_expiry_rule == "two_months_prior_end":
        year, month = _month_add(delivery_year, delivery_month, -2)
        return _last_business_day(year, month)
    if product.demo_expiry_rule == "previous_month_25_minus_3bd":
        year, month = _month_add(delivery_year, delivery_month, -1)
        return _shift_business_days(date(year, month, 25), -3)
    raise ValueError(f"Unsupported demo expiry rule: {product.demo_expiry_rule}")


def _contract_security(root: str, year: int, month: int) -> str:
    return f"{root}{MONTH_CODES[month - 1]}{year % 100:02d} Comdty"


def generate_demo_data(settings: Settings, as_of: date) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Generate deterministic synthetic curves for tests and visual review."""

    latest_date = _shift_business_days(as_of, -1)
    # Mirror the production contract window so standard products have eight
    # same-month episodes and recent-roll products have consecutive monthly
    # episodes available for their per-product history target.
    start_year = as_of.year - settings.report.lookback_years - 1
    end_year = as_of.year + 2
    start_month = date(start_year, 1, 1)
    month_count = (end_year - start_year + 1) * 12
    contract_rows: list[dict[str, object]] = []
    observation_rows: list[dict[str, object]] = []
    for product_index, product in enumerate(settings.products):
        root = product.contract_roots[0]
        for month_offset in range(month_count):
            delivery_year, delivery_month = _month_add(start_month.year, start_month.month, month_offset)
            expiry = _expiry(product, delivery_year, delivery_month)
            security = _contract_security(root, delivery_year, delivery_month)
            contract_rows.append(
                {
                    "product": product.key,
                    "security": security,
                    "expiry": expiry,
                    "delivery_month": f"{calendar.month_abbr[delivery_month]} {delivery_year}",
                    "global_id": f"DEMO-{product.key}-{delivery_year:04d}{delivery_month:02d}",
                    "security_name": f"Demo {product.display_name} {calendar.month_abbr[delivery_month]} {delivery_year}",
                    "exchange_code": "DEMO",
                    "candidate_order": month_offset,
                }
            )
            first_date = _shift_business_days(expiry, -85)
            final_date = min(expiry, latest_date)
            if final_date < first_date:
                continue
            dates = pd.bdate_range(first_date, final_date)
            seed = zlib.crc32(f"{product.key}-{delivery_year}-{delivery_month}".encode("utf-8"))
            scale = product.demo_open_interest_scale
            seasonal = 0.88 + 0.20 * math.sin((delivery_month + product_index) * math.pi / 6.0)
            episode_tilt = 0.92 + (seed % 17) / 100.0
            # Vary the timing of each synthetic roll episode so the demo's
            # historical envelope resembles the real dispersion the report is
            # designed to show. This changes synthetic timing, not statistics
            # calculated from production observations.
            roll_exponent = 0.82 + ((seed >> 8) % 70) / 100.0
            for observed in dates:
                days = int(np.busday_count(np.datetime64(observed.date()), np.datetime64(expiry)))
                if product.expects_fixed_front_open_interest:
                    # Cleared Gulf Coast up-down positions are commonly left
                    # unchanged once the contract becomes M1.  The roll is
                    # therefore visible as M2 OI building against a nearly
                    # fixed M1 balance rather than as M1 liquidation.
                    if days <= 24:
                        lifecycle = 1.0
                        wave = 1.0
                    elif days <= 50:
                        build_progress = max(0.0, min(1.0, (50.0 - days) / 26.0))
                        lifecycle = build_progress ** roll_exponent
                        wave = 1.0 + 0.018 * math.sin((days + seed % 19) * 0.43)
                    else:
                        lifecycle = 0.0
                        wave = 1.0
                elif days > 28:
                    lifecycle = 0.30 + 0.70 * max(0.0, min(1.0, (85 - days) / 57.0))
                    wave = 1.0 + 0.035 * math.sin((days + seed % 23) * 0.57)
                else:
                    lifecycle = max(0.006, (days / 28.0) ** roll_exponent)
                    wave = 1.0 + 0.035 * math.sin((days + seed % 23) * 0.57)
                open_interest = max(0, int(round(scale * seasonal * episode_tilt * lifecycle * wave)))
                observation_rows.append(
                    {
                        "product": product.key,
                        "security": security,
                        "trade_date": observed.date(),
                        "open_interest": open_interest,
                    }
                )
    contracts = pd.DataFrame(contract_rows)
    observations = pd.DataFrame(observation_rows)
    contracts["expiry"] = pd.to_datetime(contracts["expiry"])
    observations["trade_date"] = pd.to_datetime(observations["trade_date"])
    return contracts, observations, ["DEMO MODE: all values are deterministic synthetic data."]
