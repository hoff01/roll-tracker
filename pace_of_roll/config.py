from __future__ import annotations

import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SETTINGS_PATH = REPO_ROOT / "config" / "settings.toml"
DEFAULT_PRODUCT_CATALOG_PATH = REPO_ROOT / "config" / "products.toml"
PRODUCT_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
DEMO_EXPIRY_RULES = {
    "previous_month_end",
    "same_month_end",
    "same_month_14_minus_2bd",
    "two_months_prior_end",
    "previous_month_25_minus_3bd",
}
OPEN_INTEREST_PROFILES = {
    "standard_roll",
    "fixed_front_building_deferred",
}
HISTORY_SELECTION_MODES = {
    "same_month_pair",
    "recent_rolls",
}
HISTORY_DATA_SOURCES = {
    "dated_contracts",
    "explicit_generic_pair",
}


@dataclass(frozen=True)
class BloombergSettings:
    host: str
    port: int
    service: str
    connect_timeout_ms: int
    open_interest_field: str
    expiry_fields: tuple[str, ...]
    reference_fields: tuple[str, ...]
    request_timeout_ms: int
    request_chunk_size: int
    retry_count: int
    retry_seconds: int


@dataclass(frozen=True)
class ReportSettings:
    lookback_years: int
    history_episodes: int
    max_trading_days: int
    minimum_history_episodes: int
    max_data_age_business_days: int
    max_product_date_spread_business_days: int
    title: str


@dataclass(frozen=True)
class EmailSettings:
    recipients_file: Path
    subject_prefix: str
    outlook_account: str | None
    outlook_retry_count: int
    outlook_retry_seconds: int


@dataclass(frozen=True)
class ProductSettings:
    key: str
    common_name: str
    generic_tickers: tuple[str, ...]
    deferred_generic_tickers: tuple[str, ...]
    contract_roots: tuple[str, ...]
    demo_open_interest_scale: int
    demo_expiry_rule: str
    open_interest_profile: str
    history_selection: str
    history_data_source: str
    history_episodes: int | None
    minimum_history_episodes: int | None

    @property
    def display_name(self) -> str:
        """Backward-compatible name used in chart, PDF, and email headings."""

        return self.common_name

    @property
    def uses_explicit_generic_pair(self) -> bool:
        """Whether each front generic has an explicitly configured M2 generic."""

        return bool(self.deferred_generic_tickers)

    @property
    def allows_zero_deferred_open_interest(self) -> bool:
        """Some cleared spread contracts legitimately begin with zero M2 OI."""

        return self.open_interest_profile == "fixed_front_building_deferred"

    @property
    def expects_fixed_front_open_interest(self) -> bool:
        return self.open_interest_profile == "fixed_front_building_deferred"

    @property
    def uses_recent_roll_history(self) -> bool:
        return self.history_selection == "recent_rolls"

    @property
    def uses_generic_pair_history(self) -> bool:
        return self.history_data_source == "explicit_generic_pair"

    def effective_history_episodes(self, report: ReportSettings) -> int:
        return self.history_episodes or report.history_episodes

    def effective_minimum_history_episodes(self, report: ReportSettings) -> int:
        if self.minimum_history_episodes is not None:
            return self.minimum_history_episodes
        return min(report.minimum_history_episodes, self.effective_history_episodes(report))

    def generic_pair_for_alias(self, alias_index: int) -> tuple[str, ...]:
        front = self.generic_tickers[alias_index]
        if not self.deferred_generic_tickers:
            return (front,)
        return (front, self.deferred_generic_tickers[alias_index])


@dataclass(frozen=True)
class Settings:
    path: Path
    product_catalog_path: Path
    bloomberg: BloombergSettings
    report: ReportSettings
    email: EmailSettings
    products: tuple[ProductSettings, ...]


def _resolve_relative(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def _required_text(item: dict[str, Any], field: str, product_key: str) -> str:
    raw_value = item.get(field)
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ValueError(f"Product {product_key!r} must define a non-empty {field}")
    return raw_value.strip()


def _required_text_list(item: dict[str, Any], field: str, product_key: str) -> tuple[str, ...]:
    values = item.get(field)
    if not isinstance(values, list) or not values:
        raise ValueError(f"Product {product_key!r} must define a non-empty {field} array")
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError(f"Product {product_key!r} has a non-text or blank value in {field}")
    result = tuple(value.strip() for value in values)
    if len(set(result)) != len(result):
        raise ValueError(f"Product {product_key!r} has duplicate values in {field}")
    return result


def _catalog_product(product_key: str, item: dict[str, Any]) -> ProductSettings:
    if not PRODUCT_KEY_PATTERN.fullmatch(product_key):
        raise ValueError(
            f"Product key {product_key!r} must use lowercase letters, numbers, and underscores"
        )
    common_name = _required_text(item, "common_name", product_key)
    generic_tickers = _required_text_list(item, "generic_tickers", product_key)
    contract_roots = _required_text_list(item, "contract_roots", product_key)
    if len(generic_tickers) != len(contract_roots):
        raise ValueError(
            f"Product {product_key!r} must positionally pair every generic_ticker with one contract_root"
        )
    invalid_tickers = [ticker for ticker in generic_tickers if not ticker.endswith(" Comdty")]
    if invalid_tickers:
        raise ValueError(
            f"Product {product_key!r} Bloomberg generic ticker(s) must end in ' Comdty': "
            f"{', '.join(invalid_tickers)}"
        )
    deferred_generic_values = item.get("deferred_generic_tickers", [])
    if deferred_generic_values:
        deferred_generic_tickers = _required_text_list(
            item,
            "deferred_generic_tickers",
            product_key,
        )
        if len(deferred_generic_tickers) != len(generic_tickers):
            raise ValueError(
                f"Product {product_key!r} must positionally pair every generic_ticker "
                "with one deferred_generic_ticker"
            )
        invalid_deferred = [
            ticker for ticker in deferred_generic_tickers if not ticker.endswith(" Comdty")
        ]
        if invalid_deferred:
            raise ValueError(
                f"Product {product_key!r} deferred generic ticker(s) must end in ' Comdty': "
                f"{', '.join(invalid_deferred)}"
            )
        overlapping = set(generic_tickers) & set(deferred_generic_tickers)
        if overlapping:
            raise ValueError(
                f"Product {product_key!r} cannot reuse the same front and deferred generic: "
                f"{', '.join(sorted(overlapping))}"
            )
    else:
        deferred_generic_tickers = ()
    raw_demo_scale = item.get("demo_open_interest_scale", 100_000)
    if isinstance(raw_demo_scale, bool):
        raise ValueError(f"Product {product_key!r} demo_open_interest_scale must be an integer")
    try:
        demo_open_interest_scale = int(raw_demo_scale)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Product {product_key!r} demo_open_interest_scale must be an integer"
        ) from exc
    if demo_open_interest_scale <= 0:
        raise ValueError(f"Product {product_key!r} demo_open_interest_scale must be positive")
    demo_expiry_rule = str(item.get("demo_expiry_rule", "previous_month_end")).strip()
    if demo_expiry_rule not in DEMO_EXPIRY_RULES:
        raise ValueError(
            f"Product {product_key!r} demo_expiry_rule must be one of "
            f"{', '.join(sorted(DEMO_EXPIRY_RULES))}"
        )
    open_interest_profile = str(
        item.get("open_interest_profile", "standard_roll")
    ).strip()
    if open_interest_profile not in OPEN_INTEREST_PROFILES:
        raise ValueError(
            f"Product {product_key!r} open_interest_profile must be one of "
            f"{', '.join(sorted(OPEN_INTEREST_PROFILES))}"
        )
    history_selection = str(item.get("history_selection", "same_month_pair")).strip()
    if history_selection not in HISTORY_SELECTION_MODES:
        raise ValueError(
            f"Product {product_key!r} history_selection must be one of "
            f"{', '.join(sorted(HISTORY_SELECTION_MODES))}"
        )
    history_data_source = str(item.get("history_data_source", "dated_contracts")).strip()
    if history_data_source not in HISTORY_DATA_SOURCES:
        raise ValueError(
            f"Product {product_key!r} history_data_source must be one of "
            f"{', '.join(sorted(HISTORY_DATA_SOURCES))}"
        )
    if history_data_source == "explicit_generic_pair" and not deferred_generic_tickers:
        raise ValueError(
            f"Product {product_key!r} history_data_source='explicit_generic_pair' requires "
            "deferred_generic_tickers"
        )

    def optional_positive_int(field: str) -> int | None:
        raw_value = item.get(field)
        if raw_value is None:
            return None
        if isinstance(raw_value, bool):
            raise ValueError(f"Product {product_key!r} {field} must be a positive integer")
        try:
            value = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Product {product_key!r} {field} must be a positive integer"
            ) from exc
        if value <= 0:
            raise ValueError(f"Product {product_key!r} {field} must be a positive integer")
        return value

    history_episodes = optional_positive_int("history_episodes")
    minimum_history_episodes = optional_positive_int("minimum_history_episodes")
    if (
        history_episodes is not None
        and minimum_history_episodes is not None
        and minimum_history_episodes > history_episodes
    ):
        raise ValueError(
            f"Product {product_key!r} minimum_history_episodes cannot exceed history_episodes"
        )
    return ProductSettings(
        key=product_key,
        common_name=common_name,
        generic_tickers=generic_tickers,
        deferred_generic_tickers=deferred_generic_tickers,
        contract_roots=contract_roots,
        demo_open_interest_scale=demo_open_interest_scale,
        demo_expiry_rule=demo_expiry_rule,
        open_interest_profile=open_interest_profile,
        history_selection=history_selection,
        history_data_source=history_data_source,
        history_episodes=history_episodes,
        minimum_history_episodes=minimum_history_episodes,
    )


def load_product_catalog(path: Path | str = DEFAULT_PRODUCT_CATALOG_PATH) -> tuple[ProductSettings, ...]:
    """Load enabled products in the exact PDF/email order declared by the user."""

    catalog_path = Path(path).expanduser().resolve()
    if not catalog_path.exists():
        raise FileNotFoundError(f"Product catalog not found: {catalog_path}")
    payload: dict[str, Any] = tomllib.loads(catalog_path.read_text(encoding="utf-8"))
    order_values = payload.get("report_order")
    if not isinstance(order_values, list) or not order_values:
        raise ValueError("products.toml must define a non-empty report_order array")
    if any(not isinstance(value, str) or not value.strip() for value in order_values):
        raise ValueError("products.toml report_order can contain only non-empty text keys")
    report_order = tuple(value.strip() for value in order_values)
    if len(set(report_order)) != len(report_order):
        raise ValueError("products.toml report_order cannot contain duplicate keys")
    definitions = payload.get("products")
    if not isinstance(definitions, dict) or not definitions:
        raise ValueError("products.toml must define at least one [products.<key>] block")
    configured: dict[str, ProductSettings] = {}
    for raw_key, raw_item in definitions.items():
        product_key = str(raw_key).strip()
        if not isinstance(raw_item, dict):
            raise ValueError(f"Product {product_key!r} must be a TOML table")
        configured[product_key] = _catalog_product(product_key, raw_item)
    missing = [key for key in report_order if key not in configured]
    if missing:
        raise ValueError(
            "products.toml report_order references undefined product key(s): " + ", ".join(missing)
        )
    products = tuple(configured[key] for key in report_order)
    common_names = [product.common_name.casefold() for product in products]
    if len(set(common_names)) != len(common_names):
        raise ValueError("Enabled products must have unique common_name values")
    return products


def load_settings(path: Path | str = DEFAULT_SETTINGS_PATH) -> Settings:
    settings_path = Path(path).expanduser().resolve()
    if not settings_path.exists():
        raise FileNotFoundError(f"Settings file not found: {settings_path}")
    payload: dict[str, Any] = tomllib.loads(settings_path.read_text(encoding="utf-8"))
    bloomberg = payload["bloomberg"]
    report = payload["report"]
    email = payload["email"]
    catalog = payload.get("catalog")
    if not isinstance(catalog, dict) or not str(catalog.get("file", "")).strip():
        raise ValueError("settings.toml must define catalog.file")
    product_catalog_path = _resolve_relative(settings_path.parent, str(catalog["file"]))
    products = load_product_catalog(product_catalog_path)
    outlook_retry_count = int(email.get("outlook_retry_count", 3))
    outlook_retry_seconds = int(email.get("outlook_retry_seconds", 300))
    bloomberg_connect_timeout_ms = int(bloomberg.get("connect_timeout_ms", 10_000))
    if not 1 <= bloomberg_connect_timeout_ms <= 120_000:
        raise ValueError("bloomberg.connect_timeout_ms must be between 1 and 120000")
    if outlook_retry_count < 0:
        raise ValueError("email.outlook_retry_count cannot be negative")
    if outlook_retry_seconds < 0:
        raise ValueError("email.outlook_retry_seconds cannot be negative")
    return Settings(
        path=settings_path,
        product_catalog_path=product_catalog_path,
        bloomberg=BloombergSettings(
            host=str(bloomberg["host"]),
            port=int(bloomberg["port"]),
            service=str(bloomberg["service"]),
            connect_timeout_ms=bloomberg_connect_timeout_ms,
            open_interest_field=str(bloomberg["open_interest_field"]),
            expiry_fields=tuple(str(value) for value in bloomberg["expiry_fields"]),
            reference_fields=tuple(str(value) for value in bloomberg["reference_fields"]),
            request_timeout_ms=int(bloomberg["request_timeout_ms"]),
            request_chunk_size=int(bloomberg["request_chunk_size"]),
            retry_count=int(bloomberg["retry_count"]),
            retry_seconds=int(bloomberg["retry_seconds"]),
        ),
        report=ReportSettings(
            lookback_years=int(report["lookback_years"]),
            history_episodes=int(report["history_episodes"]),
            max_trading_days=int(report["max_trading_days"]),
            minimum_history_episodes=int(report["minimum_history_episodes"]),
            max_data_age_business_days=int(report["max_data_age_business_days"]),
            max_product_date_spread_business_days=int(report["max_product_date_spread_business_days"]),
            title=str(report["title"]),
        ),
        email=EmailSettings(
            recipients_file=_resolve_relative(settings_path.parent.parent, str(email["recipients_file"])),
            subject_prefix=str(email["subject_prefix"]),
            outlook_account=str(email.get("outlook_account") or "").strip() or None,
            outlook_retry_count=outlook_retry_count,
            outlook_retry_seconds=outlook_retry_seconds,
        ),
        products=products,
    )


def default_runtime_root() -> Path:
    override = (
        os.environ.get("COMPLETE_ROLL_PULL_RUNTIME_ROOT", "").strip()
        or os.environ.get("PACE_OF_ROLL_RUNTIME_ROOT", "").strip()
    )
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "CompleteRollPull"
        return Path.home() / "AppData" / "Local" / "CompleteRollPull"
    return Path.home() / ".local" / "share" / "complete-roll-pull"
