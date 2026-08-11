from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from typing import TypeVar


T = TypeVar("T")


def nearest_lot(value: int | float | str | Decimal) -> int:
    """Round a contract quantity to the nearest whole lot.

    Provider quantities and calculated allocations are converted through their
    decimal string representation so binary floating-point noise cannot change
    the result. Half lots round away from zero.
    """

    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def allocate_nearest_lots(
    total_lots: int | float | str | Decimal,
    weighted_keys: list[tuple[T, int | float | str | Decimal]],
) -> dict[T, int]:
    """Allocate whole lots by weight while preserving the rounded total.

    The largest-remainder method makes every daily allocation an integer and
    guarantees that the daily rows sum to the nearest-lot total. Equal
    remainders are resolved in input order for deterministic reports.
    """

    if not weighted_keys:
        return {}
    target = abs(nearest_lot(total_lots))
    weights = [max(Decimal("0"), Decimal(str(weight))) for _key, weight in weighted_keys]
    weight_total = sum(weights, Decimal("0"))
    if weight_total <= 0:
        return {key: 0 for key, _weight in weighted_keys}

    quotas = [Decimal(target) * weight / weight_total for weight in weights]
    floors = [int(quota.to_integral_value(rounding=ROUND_FLOOR)) for quota in quotas]
    remainder = target - sum(floors)
    order = sorted(
        range(len(quotas)),
        key=lambda index: (-(quotas[index] - floors[index]), index),
    )
    for index in order[:remainder]:
        floors[index] += 1
    return {
        key: floors[index]
        for index, (key, _weight) in enumerate(weighted_keys)
    }
