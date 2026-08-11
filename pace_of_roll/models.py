from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from .config import ProductSettings


METRICS = ("front_share", "deferred_share", "front_oi", "deferred_oi")


@dataclass(frozen=True)
class ContractOpenInterestSnapshot:
    rank: int
    security: str
    contract_month: str
    expiry: date
    open_interest: int | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "security": self.security,
            "contract_month": self.contract_month,
            "expiry": self.expiry.isoformat(),
            "open_interest": self.open_interest,
        }


@dataclass
class ProductRollReport:
    product: ProductSettings
    as_of: date
    front_security: str
    deferred_security: str
    front_expiry: date
    deferred_expiry: date
    front_contract_month: str
    deferred_contract_month: str
    current: pd.DataFrame
    bands: dict[str, pd.DataFrame]
    completed_episode_count: int
    history_month_pair: str
    history_candidate_count: int
    history_episode_audit: list[dict[str, Any]]
    latest: dict[str, Any]
    front_three_contracts: tuple[ContractOpenInterestSnapshot, ...]

    def summary(self) -> dict[str, Any]:
        return {
            "product": self.product.key,
            "common_name": self.product.common_name,
            "display_name": self.product.display_name,
            "generic_tickers": list(self.product.generic_tickers),
            "deferred_generic_tickers": list(self.product.deferred_generic_tickers),
            "open_interest_profile": self.product.open_interest_profile,
            "history_selection": self.product.history_selection,
            "history_data_source": self.product.history_data_source,
            "as_of": self.as_of.isoformat(),
            "front_security": self.front_security,
            "deferred_security": self.deferred_security,
            "front_expiry": self.front_expiry.isoformat(),
            "deferred_expiry": self.deferred_expiry.isoformat(),
            "front_contract_month": self.front_contract_month,
            "deferred_contract_month": self.deferred_contract_month,
            "completed_episode_count": self.completed_episode_count,
            "history_month_pair": self.history_month_pair,
            "history_candidate_count": self.history_candidate_count,
            "history_excluded_count": sum(
                1
                for record in self.history_episode_audit
                if str(record.get("status", "")).startswith("excluded")
            ),
            "history_episode_audit": self.history_episode_audit,
            "latest": self.latest,
            "front_three_contracts": [
                contract.as_dict() for contract in self.front_three_contracts
            ],
        }
