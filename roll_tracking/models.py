from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

DIRECT_HOLDING_STATUSES = {
    "observed_holdings",
    "observed_holdings_calculated_weight",
    "observed_holdings_reported_notional",
    "observed_lookthrough_holding",
}


@dataclass(slots=True)
class HoldingRecord:
    fund_ticker: str
    provider: str
    as_of: str
    product: str
    contract_code: str
    contract_month: str
    contract_expiry: str
    description: str
    provider_weight_pct: float | None
    futures_basket_weight_pct: float | None
    exposure_value: float | None
    market_value: float | None
    contracts: float | None
    fund_assets: float | None
    fund_assets_currency: str
    fund_assets_as_of: str
    status: str
    source_file: str
    source_url: str
    source_sha256: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RollEvent:
    fund_ticker: str
    index_id: str
    product: str
    calendar_month: str
    roll_date: str
    roll_start: str
    roll_end: str
    sequence: int | None
    total_days: int | None
    sleeve: str
    sleeve_weight_pct: float | None
    from_contract: str
    to_contract: str
    target_roll_in_pct: float | None
    status: str
    source_url: str
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class IndexWeightRecord:
    index_id: str
    index_name: str
    weight_year: int
    effective_date: str
    effective_period: str
    sector: str
    product: str
    component_name: str
    target_weight_pct: float
    weight_measure: str
    status: str
    source_url: str
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
