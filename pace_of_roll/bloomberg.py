from __future__ import annotations

import importlib
import logging
import re
import time
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from .config import BloombergSettings, ProductSettings, Settings


LOGGER = logging.getLogger(__name__)
MONTH_CODES = "FGHJKMNQUVXZ"
TRADING_EXPIRY_FIELDS = ("FUT_LAST_TRADE_DT", "LAST_TRADEABLE_DT")


class BloombergError(RuntimeError):
    """Base Bloomberg data error."""


class BloombergUnavailableError(BloombergError):
    """Bloomberg Desktop API is not reachable."""


class BloombergResponseError(BloombergError):
    """Bloomberg returned a request or entitlement error."""


BLOOMBERG_ROLL_REFERENCE_SECURITIES = (
    "BEMEWTR Index",
    "BCOMTR Index",
    "BCOMF3T Index",
    "BCOMCO4T Index",
    "BRNT LN Equity",
    "LYTR GY Equity",
    "BCI US Equity",
    "BCD US Equity",
)
BLOOMBERG_ROLL_REFERENCE_FIELDS = (
    "NAME",
    "PX_LAST",
    "LAST_UPDATE",
    "FUND_TOTAL_ASSETS",
    "FUND_NET_ASSET_VAL",
    "CRNCY",
    "ID_ISIN",
    "INDX_MEMBERS",
)


def _chunks(values: list[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _date_value(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    for pattern in ("%m/%d/%Y", "%d/%m/%Y", "%b %Y", "%B %Y"):
        try:
            parsed = datetime.strptime(text, pattern)
            return parsed.date()
        except ValueError:
            continue
    year = getattr(value, "year", None)
    month = getattr(value, "month", None)
    day = getattr(value, "day", None)
    try:
        year = year() if callable(year) else year
        month = month() if callable(month) else month
        day = day() if callable(day) else day
        if year and month and day:
            return date(int(year), int(month), int(day))
    except (TypeError, ValueError):
        pass
    return None


def _json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class BloombergDesktopClient:
    """Small synchronous Bloomberg Desktop API client.

    Importing ``blpapi`` is deliberately lazy so demo mode and CI run on hosts
    without a Bloomberg installation.
    """

    def __init__(self, settings: BloombergSettings):
        self.settings = settings
        self._blpapi: Any = None
        self._session: Any = None
        self._service: Any = None

    def __enter__(self) -> "BloombergDesktopClient":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.stop()

    def start(self) -> None:
        try:
            self._blpapi = importlib.import_module("blpapi")
        except ImportError as exc:
            raise BloombergUnavailableError(
                "The Bloomberg Python package is unavailable. Run the Windows BAT once to install blpapi."
            ) from exc
        options = self._blpapi.SessionOptions()
        options.setServerHost(self.settings.host)
        options.setServerPort(self.settings.port)
        options.setConnectTimeout(self.settings.connect_timeout_ms)
        self._session = self._blpapi.Session(options)
        try:
            LOGGER.info(
                "Bloomberg session: connecting to %s:%s (%.1fs timeout)",
                self.settings.host,
                self.settings.port,
                self.settings.connect_timeout_ms / 1000,
            )
            if not self._session.start():
                raise BloombergUnavailableError(
                    f"Bloomberg Desktop API did not start at {self.settings.host}:{self.settings.port}."
                )
            LOGGER.info("Bloomberg session: connected; opening %s", self.settings.service)
            if not self._session.openService(self.settings.service):
                raise BloombergUnavailableError(
                    f"Bloomberg service {self.settings.service} could not be opened."
                )
            self._service = self._session.getService(self.settings.service)
            LOGGER.info("Bloomberg session: %s ready", self.settings.service)
        except BloombergUnavailableError:
            self.stop()
            raise
        except Exception as exc:
            self.stop()
            raise BloombergUnavailableError(
                "Bloomberg Desktop API is not reachable. Confirm that Bloomberg Terminal is open and logged in."
            ) from exc

    def stop(self) -> None:
        if self._session is not None:
            try:
                self._session.stop()
            except Exception:
                LOGGER.debug("Bloomberg session stop failed", exc_info=True)
        self._session = None
        self._service = None

    def _messages(self, request: Any, *, request_label: str) -> Iterator[Any]:
        if self._session is None:
            raise BloombergUnavailableError("Bloomberg session is not started")
        try:
            self._session.sendRequest(request)
            started = time.monotonic()
            timeout_seconds = self.settings.request_timeout_ms / 1000
            deadline = started + timeout_seconds
            response_started = False
            LOGGER.info(
                "%s sent; waiting up to %.0fs for Bloomberg",
                request_label,
                timeout_seconds,
            )
            while True:
                remaining_ms = int((deadline - time.monotonic()) * 1000)
                if remaining_ms <= 0:
                    raise BloombergUnavailableError(
                        f"{request_label} timed out after {timeout_seconds:.0f}s"
                    )
                event = self._session.nextEvent(min(5_000, remaining_ms))
                event_type = event.eventType()
                if event_type == self._blpapi.Event.TIMEOUT:
                    elapsed = time.monotonic() - started
                    if elapsed >= timeout_seconds:
                        raise BloombergUnavailableError(
                            f"{request_label} timed out after {timeout_seconds:.0f}s"
                        )
                    LOGGER.info(
                        "%s still waiting: %.0fs elapsed / %.0fs timeout",
                        request_label,
                        elapsed,
                        timeout_seconds,
                    )
                    continue
                if not response_started:
                    LOGGER.info(
                        "%s response started after %.1fs",
                        request_label,
                        time.monotonic() - started,
                    )
                    response_started = True
                for message in event:
                    if message.hasElement("responseError"):
                        raise BloombergResponseError(str(message.getElement("responseError")))
                    yield message
                if event_type == self._blpapi.Event.RESPONSE:
                    LOGGER.info(
                        "%s complete in %.1fs",
                        request_label,
                        time.monotonic() - started,
                    )
                    break
                if event_type == self._blpapi.Event.REQUEST_STATUS:
                    raise BloombergResponseError(f"Bloomberg request failed: {event}")
        except (BloombergUnavailableError, BloombergResponseError):
            raise
        except Exception as exc:
            raise BloombergUnavailableError(f"Bloomberg request failed: {exc}") from exc

    @staticmethod
    def _has(element: Any, name: str) -> bool:
        try:
            return bool(element.hasElement(name, True))
        except TypeError:
            return bool(element.hasElement(name))

    @classmethod
    def _scalar(cls, element: Any) -> Any:
        try:
            if element.isNull():
                return None
        except (AttributeError, TypeError):
            pass
        try:
            return element.getValue()
        except Exception:
            return str(element)

    @classmethod
    def _to_python(cls, element: Any) -> Any:
        try:
            if element.isArray():
                values: list[Any] = []
                for index in range(element.numValues()):
                    try:
                        values.append(cls._to_python(element.getValueAsElement(index)))
                    except Exception:
                        values.append(element.getValue(index))
                return values
        except AttributeError:
            pass
        try:
            if element.numElements() > 0:
                return {
                    str(element.getElement(index).name()): cls._to_python(element.getElement(index))
                    for index in range(element.numElements())
                }
        except Exception:
            pass
        return cls._scalar(element)

    def reference_data(self, securities: Iterable[str], fields: Iterable[str]) -> dict[str, dict[str, Any]]:
        security_list = list(dict.fromkeys(str(value) for value in securities))
        field_list = list(dict.fromkeys(str(value) for value in fields))
        if not security_list or not field_list:
            return {}
        request_label = f"Bloomberg REF request ({len(security_list)} securities)"
        LOGGER.info("BBG REF securities: %s", ", ".join(security_list))
        LOGGER.info("BBG REF fields: %s", ", ".join(field_list))
        request = self._service.createRequest("ReferenceDataRequest")
        security_element = request.getElement("securities")
        for security in security_list:
            security_element.appendValue(security)
        field_element = request.getElement("fields")
        for field in field_list:
            field_element.appendValue(field)
        results: dict[str, dict[str, Any]] = {}
        for message in self._messages(request, request_label=request_label):
            if not message.hasElement("securityData"):
                continue
            security_data = message.getElement("securityData")
            for index in range(security_data.numValues()):
                item = security_data.getValueAsElement(index)
                security = item.getElementAsString("security")
                record: dict[str, Any] = {"security": security, "errors": []}
                if self._has(item, "securityError"):
                    record["errors"].append(str(item.getElement("securityError")))
                if self._has(item, "fieldExceptions"):
                    exceptions = item.getElement("fieldExceptions")
                    for exception_index in range(exceptions.numValues()):
                        record["errors"].append(str(exceptions.getValueAsElement(exception_index)))
                if self._has(item, "fieldData"):
                    field_data = item.getElement("fieldData")
                    for field in field_list:
                        if self._has(field_data, field):
                            record[field] = self._to_python(field_data.getElement(field))
                results[security] = record
        return results

    def historical_data(
        self,
        securities: Iterable[str],
        field: str,
        start_date: date,
        end_date: date,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        security_list = list(dict.fromkeys(str(value) for value in securities))
        if not security_list:
            return [], []
        request_label = f"Bloomberg HIST request ({len(security_list)} securities)"
        LOGGER.info("BBG HIST securities: %s", ", ".join(security_list))
        LOGGER.info(
            "BBG HIST field/date range: %s | %s to %s",
            field,
            start_date.isoformat(),
            end_date.isoformat(),
        )
        request = self._service.createRequest("HistoricalDataRequest")
        for security in security_list:
            request.getElement("securities").appendValue(security)
        request.getElement("fields").appendValue(field)
        request.set("startDate", start_date.strftime("%Y%m%d"))
        request.set("endDate", end_date.strftime("%Y%m%d"))
        request.set("periodicitySelection", "DAILY")
        rows: list[dict[str, Any]] = []
        errors: list[str] = []
        for message in self._messages(request, request_label=request_label):
            if not message.hasElement("securityData"):
                continue
            security_data = message.getElement("securityData")
            security = security_data.getElementAsString("security")
            if self._has(security_data, "securityError"):
                errors.append(f"{security}: {security_data.getElement('securityError')}")
                continue
            if self._has(security_data, "fieldExceptions"):
                exceptions = security_data.getElement("fieldExceptions")
                for index in range(exceptions.numValues()):
                    errors.append(f"{security}: {exceptions.getValueAsElement(index)}")
            if not self._has(security_data, "fieldData"):
                continue
            field_data = security_data.getElement("fieldData")
            for index in range(field_data.numValues()):
                item = field_data.getValueAsElement(index)
                if not self._has(item, "date") or not self._has(item, field):
                    continue
                observed = _date_value(self._scalar(item.getElement("date")))
                value = self._scalar(item.getElement(field))
                try:
                    open_interest = int(round(float(value)))
                except (TypeError, ValueError):
                    continue
                if observed is not None and open_interest >= 0:
                    rows.append(
                        {
                            "security": security,
                            "trade_date": observed,
                            "open_interest": open_interest,
                        }
                    )
        return rows, errors


def pull_bloomberg_roll_reference_snapshot(settings: Settings, as_of: date) -> dict[str, Any]:
    """Optionally enrich the public roll report with Bloomberg reference data.

    Public provider files and methodologies remain authoritative inputs. This
    snapshot is an entitlement-dependent audit/enrichment file and is never
    required for the public-source roll build to complete.
    """

    with BloombergDesktopClient(settings.bloomberg) as client:
        data = client.reference_data(
            BLOOMBERG_ROLL_REFERENCE_SECURITIES,
            BLOOMBERG_ROLL_REFERENCE_FIELDS,
        )
    return {
        "status": "fetched_bloomberg_desktop_reference_data",
        "requested_as_of": as_of.isoformat(),
        "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "authoritative_public_fallback": True,
        "securities": list(BLOOMBERG_ROLL_REFERENCE_SECURITIES),
        "fields": list(BLOOMBERG_ROLL_REFERENCE_FIELDS),
        "data": _json_safe(data),
    }


def _generated_contract_tickers(
    product: ProductSettings,
    start_year: int,
    end_year: int,
    roots: tuple[str, ...] | None = None,
) -> list[str]:
    candidates: list[str] = []
    for root in roots or product.contract_roots:
        for year in range(start_year, end_year + 1):
            for month_code in MONTH_CODES:
                # Bloomberg commodity futures are commonly keyed with a one-
                # digit year, but the two-digit form is also queried and then
                # deduplicated by Bloomberg global ID.
                candidates.append(f"{root}{month_code}{year % 100:02d} Comdty")
                candidates.append(f"{root}{month_code}{year % 10} Comdty")
    return candidates


def _is_monthly_outright(security: str, roots: tuple[str, ...]) -> bool:
    """Return True only for a configured root/month/year futures ticker.

    FUT_CHAIN responses can contain aliases or related instruments.  The roll
    report must use dated outright contracts only, so keep securities such as
    ``HOU6 Comdty`` or ``QSQ26 Comdty`` and discard anything outside the
    configured root family.
    """

    label = str(security).replace(" Comdty", "").strip().upper()
    return any(
        re.fullmatch(rf"{re.escape(root.upper())}[{MONTH_CODES}]\d{{1,2}}", label)
        is not None
        for root in roots
    )


def _select_trading_expiry(
    record: dict[str, Any], configured_fields: Iterable[str]
) -> tuple[date | None, str | None]:
    """Select a true last-trade date and never substitute a delivery date.

    A last-delivery date can occur weeks after futures trading has ended.  Using
    it as the roll anchor creates zero/open-interest observations after expiry
    and can blow the historical min/max envelope out to 0%-100%.
    """

    for field in configured_fields:
        if field not in TRADING_EXPIRY_FIELDS:
            continue
        parsed = _date_value(record.get(field))
        if parsed is not None:
            return parsed, field
    return None, None


def _chain_members(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    members: list[str] = []
    for item in value:
        if isinstance(item, dict):
            for key in ("Security Description", "Security", "security"):
                if item.get(key):
                    members.append(str(item[key]))
                    break
        elif item:
            members.append(str(item))
    return members


def _next_business_day(value: date) -> date:
    result = value + timedelta(days=1)
    while result.weekday() >= 5:
        result += timedelta(days=1)
    return result


def _active_contract_pair(
    product_contracts: list[dict[str, Any]],
    as_of: date,
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    live_indexes = [
        index
        for index, contract in enumerate(product_contracts)
        if _date_value(contract.get("expiry")) is not None
        and _date_value(contract.get("expiry")) >= as_of
    ]
    if not live_indexes:
        raise BloombergResponseError(
            f"No contract expiry on or after {as_of.isoformat()} was discovered"
        )
    current_index = live_indexes[0]
    if current_index >= len(product_contracts) - 1:
        raise BloombergResponseError("No deferred contract follows the active front contract")
    return (
        current_index,
        product_contracts[current_index],
        product_contracts[current_index + 1],
    )


def _overlay_explicit_generic_pair(
    *,
    client: BloombergDesktopClient,
    product: ProductSettings,
    selected_generics: tuple[str, ...],
    generic_references: dict[str, dict[str, Any]],
    product_contracts: list[dict[str, Any]],
    observation_rows: list[dict[str, Any]],
    open_interest_field: str,
    configured_expiry_fields: tuple[str, ...],
    as_of: date,
    history_start: date,
    history_episode_count: int = 0,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Map an explicit front/second generic pair onto dated roll episodes.

    Standard explicit-pair products replace only the current active episode.
    Products configured for generic-pair history replace the current episode
    plus the requested number of immediately preceding completed monthly rolls.
    The mapped dated tickers keep chart labels and expiry alignment explicit.
    """

    if len(selected_generics) != 2:
        raise BloombergResponseError(
            f"{product.display_name}: an explicit generic pair requires exactly two tickers"
        )
    current_index, front_contract, deferred_contract = _active_contract_pair(
        product_contracts,
        as_of,
    )
    expected_expiries = (
        _date_value(front_contract["expiry"]),
        _date_value(deferred_contract["expiry"]),
    )
    for position, generic in enumerate(selected_generics):
        reference = generic_references.get(generic, {})
        generic_expiry, _field = _select_trading_expiry(
            reference,
            configured_expiry_fields,
        )
        expected_expiry = expected_expiries[position]
        if generic_expiry is not None and expected_expiry is not None and generic_expiry != expected_expiry:
            raise BloombergResponseError(
                f"{product.display_name}: {generic} resolves to {generic_expiry.isoformat()}, "
                f"but the discovered {'front' if position == 0 else 'deferred'} contract expires "
                f"{expected_expiry.isoformat()}"
            )

    generic_history_count = history_episode_count if product.uses_generic_pair_history else 0
    if generic_history_count < 0:
        raise BloombergResponseError(
            f"{product.display_name}: history_episode_count cannot be negative"
        )
    oldest_front_index = current_index - generic_history_count
    if oldest_front_index < 0:
        raise BloombergResponseError(
            f"{product.display_name}: only {current_index} completed monthly rolls were discovered, "
            f"but {generic_history_count} are required for generic-pair history"
        )

    if oldest_front_index > 0:
        prior_expiry = _date_value(product_contracts[oldest_front_index - 1]["expiry"])
        if prior_expiry is None:
            raise BloombergResponseError(
                f"{product.display_name}: prior expiry is unavailable for the generic-pair overlay"
            )
        replacement_start = prior_expiry
        pull_start = _next_business_day(prior_expiry)
    else:
        replacement_start = (
            history_start
            if generic_history_count
            else max(history_start, as_of - timedelta(days=60))
        )
        pull_start = replacement_start

    generic_rows, generic_errors = client.historical_data(
        selected_generics,
        open_interest_field,
        pull_start,
        as_of,
    )
    rows_by_generic = {
        generic: [row for row in generic_rows if row.get("security") == generic]
        for generic in selected_generics
    }
    missing = [generic for generic, rows in rows_by_generic.items() if not rows]
    if missing:
        raise BloombergResponseError(
            f"{product.display_name}: no {open_interest_field} history was returned for "
            f"{', '.join(missing)} inside the requested roll window"
        )
    common_dates = set(row["trade_date"] for row in rows_by_generic[selected_generics[0]]) & set(
        row["trade_date"] for row in rows_by_generic[selected_generics[1]]
    )
    if not common_dates:
        raise BloombergResponseError(
            f"{product.display_name}: {selected_generics[0]} and {selected_generics[1]} "
            "have no common open-interest date in the requested roll window"
        )

    covered_front_indexes = range(oldest_front_index, current_index + 1)
    covered_securities = {
        str(product_contracts[index]["security"])
        for index in range(oldest_front_index, current_index + 2)
    }
    retained_rows = [
        row
        for row in observation_rows
        if not (
            row.get("product") == product.key
            and row.get("security") in covered_securities
            and _date_value(row.get("trade_date")) is not None
            and _date_value(row.get("trade_date")) >= replacement_start
        )
    ]

    def pair_index_for_date(trade_date: date) -> int | None:
        for index in covered_front_indexes:
            expiry = _date_value(product_contracts[index]["expiry"])
            if expiry is not None and trade_date <= expiry:
                return index
        return None

    for row in generic_rows:
        source_security = str(row.get("security") or "")
        if source_security not in selected_generics:
            continue
        trade_date = _date_value(row.get("trade_date"))
        if trade_date is None:
            continue
        pair_index = pair_index_for_date(trade_date)
        if pair_index is None:
            continue
        position = 0 if source_security == selected_generics[0] else 1
        mapped_security = str(product_contracts[pair_index + position]["security"])
        retained_rows.append(
            {
                "product": product.key,
                "security": mapped_security,
                "trade_date": row["trade_date"],
                "open_interest": row["open_interest"],
                "source_security": source_security,
                "observation_source": "explicit_generic_pair",
                "generic_pair_front_security": str(product_contracts[pair_index]["security"]),
                "generic_pair_deferred_security": str(product_contracts[pair_index + 1]["security"]),
            }
        )
    if product.uses_generic_pair_history:
        note = (
            f"{product.display_name}: live and prior {generic_history_count} completed monthly "
            f"front/second-month roll observations use {selected_generics[0]} and "
            f"{selected_generics[1]}; the shorter recent-roll history is used due to thinness "
            "in historical swap open-interest data."
        )
    else:
        note = (
            f"{product.display_name}: live open interest uses {selected_generics[0]} and "
            f"{selected_generics[1]} mapped to {front_contract['security']} and "
            f"{deferred_contract['security']}; historical bands use exact dated contracts."
        )
    return retained_rows, [*generic_errors, note]


def pull_bloomberg_data(settings: Settings, as_of: date) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Discover exact contracts/expiries and pull daily contract open interest."""

    contract_rows: list[dict[str, Any]] = []
    observation_rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    start_year = as_of.year - settings.report.lookback_years - 1
    end_year = as_of.year + 2
    history_start = date(start_year, 1, 1)
    configured_trading_expiry_fields = tuple(
        field
        for field in settings.bloomberg.expiry_fields
        if field in TRADING_EXPIRY_FIELDS
    )
    if not configured_trading_expiry_fields:
        raise BloombergResponseError(
            "At least one true last-trade field must be configured: "
            + ", ".join(TRADING_EXPIRY_FIELDS)
        )
    with BloombergDesktopClient(settings.bloomberg) as client:
        for product_index, product in enumerate(settings.products, start=1):
            LOGGER.info(
                "Bloomberg product %s/%s: %s",
                product_index,
                len(settings.products),
                product.display_name,
            )
            chain: list[str] = []
            selected_root: str | None = None
            selected_generics: tuple[str, ...] = ()
            generic_references: dict[str, dict[str, Any]] = {}
            for generic_index, generic in enumerate(product.generic_tickers):
                generic_group = product.generic_pair_for_alias(generic_index)
                requested_fields = ["FUT_CHAIN"]
                if product.uses_explicit_generic_pair:
                    requested_fields.extend(settings.bloomberg.reference_fields)
                response = client.reference_data(generic_group, requested_fields)
                candidate_root = product.contract_roots[
                    min(generic_index, len(product.contract_roots) - 1)
                ]
                members: list[str] = []
                for generic_security in generic_group:
                    record = response.get(generic_security, {})
                    members.extend(
                        security
                        for security in _chain_members(record.get("FUT_CHAIN"))
                        if _is_monthly_outright(security, (candidate_root,))
                    )
                if members or product.uses_explicit_generic_pair:
                    chain.extend(members)
                    selected_root = candidate_root
                    selected_generics = generic_group
                    generic_references = response
                    break
            roots_to_generate = (selected_root,) if selected_root else product.contract_roots
            generated = _generated_contract_tickers(product, start_year, end_year, roots_to_generate)
            candidates = list(
                dict.fromkeys(chain + generated)
            )
            candidate_roots: dict[str, str] = {}
            if selected_root:
                candidate_roots.update({security: selected_root for security in chain})
            for root in roots_to_generate:
                for security in generated:
                    if security.startswith(root):
                        candidate_roots[security] = root
            references: dict[str, dict[str, Any]] = {}
            for chunk in _chunks(candidates, settings.bloomberg.request_chunk_size):
                references.update(client.reference_data(chunk, settings.bloomberg.reference_fields))
            product_contracts: list[dict[str, Any]] = []
            delivery_date_only_count = 0
            for candidate_order, security in enumerate(candidates):
                record = references.get(security, {})
                expiry, expiry_field = _select_trading_expiry(
                    record,
                    configured_trading_expiry_fields,
                )
                if expiry is None:
                    if _date_value(record.get("FUT_DLV_DT_LAST")) is not None:
                        delivery_date_only_count += 1
                    continue
                if expiry < history_start - timedelta(days=120) or expiry > as_of + timedelta(days=900):
                    continue
                global_id = str(record.get("ID_BB_GLOBAL") or "").strip()
                product_contracts.append(
                    {
                        "product": product.key,
                        "security": security,
                        "expiry": expiry,
                        "expiry_field": expiry_field,
                        "delivery_month": str(record.get("FUT_MONTH_YEAR") or "").strip(),
                        "global_id": global_id,
                        "security_name": str(record.get("SECURITY_NAME") or "").strip(),
                        "exchange_code": str(record.get("EXCH_CODE") or "").strip(),
                        "candidate_order": candidate_order,
                        "root": candidate_roots.get(security, selected_root or ""),
                        "source_front_generic": selected_generics[0] if selected_generics else "",
                        "source_deferred_generic": (
                            selected_generics[1] if len(selected_generics) > 1 else ""
                        ),
                    }
                )
            if delivery_date_only_count:
                warnings.append(
                    f"{product.display_name}: ignored {delivery_date_only_count} contract candidate(s) "
                    "with a delivery date but no usable last-trade date."
                )
            if not product_contracts:
                raise BloombergResponseError(
                    f"No valid contracts with expiry dates were discovered for {product.display_name}. "
                    f"Checked {', '.join(product.generic_tickers)} and roots {', '.join(product.contract_roots)}."
                )
            if selected_root is None and len(product.contract_roots) > 1:
                valid_counts = {
                    root: sum(row["root"] == root for row in product_contracts)
                    for root in product.contract_roots
                }
                selected_root = max(
                    product.contract_roots,
                    key=lambda root: (valid_counts[root], -product.contract_roots.index(root)),
                )
                product_contracts = [row for row in product_contracts if row["root"] == selected_root]
                if not product_contracts:
                    raise BloombergResponseError(
                        f"No internally consistent ticker family was discovered for {product.display_name}."
                    )
            product_contracts.sort(key=lambda row: (row["candidate_order"], row["security"]))
            deduplicated: dict[tuple[Any, ...], dict[str, Any]] = {}
            for row in product_contracts:
                identity = (
                    ("id", row["global_id"])
                    if row["global_id"]
                    else ("contract", row["expiry"], row["delivery_month"] or row["security_name"])
                )
                deduplicated.setdefault(identity, row)
            product_contracts = sorted(
                deduplicated.values(), key=lambda row: (row["expiry"], row["security"])
            )
            active_contracts = [
                row["security"] for row in product_contracts if row["expiry"] >= as_of
            ][:3]
            LOGGER.info(
                "Bloomberg active front three for %s: %s",
                product.display_name,
                ", ".join(active_contracts) if active_contracts else "none discovered",
            )
            contract_rows.extend(product_contracts)
            if not product.uses_generic_pair_history:
                securities = [row["security"] for row in product_contracts]
                for chunk in _chunks(securities, settings.bloomberg.request_chunk_size):
                    rows, errors = client.historical_data(
                        chunk,
                        settings.bloomberg.open_interest_field,
                        history_start,
                        as_of,
                    )
                    for row in rows:
                        row["product"] = product.key
                    observation_rows.extend(rows)
                    warnings.extend(errors)
            if product.uses_explicit_generic_pair:
                observation_rows, pair_warnings = _overlay_explicit_generic_pair(
                    client=client,
                    product=product,
                    selected_generics=selected_generics,
                    generic_references=generic_references,
                    product_contracts=product_contracts,
                    observation_rows=observation_rows,
                    open_interest_field=settings.bloomberg.open_interest_field,
                    configured_expiry_fields=configured_trading_expiry_fields,
                    as_of=as_of,
                    history_start=history_start,
                    history_episode_count=product.effective_history_episodes(settings.report),
                )
                warnings.extend(pair_warnings)
            if not any(row["product"] == product.key for row in observation_rows):
                raise BloombergResponseError(
                    f"Bloomberg returned no {settings.bloomberg.open_interest_field} history for "
                    f"{product.display_name}. Check the field entitlement and ticker aliases."
                )
    contracts = pd.DataFrame(contract_rows)
    observations = pd.DataFrame(observation_rows)
    if contracts.empty or observations.empty:
        raise BloombergResponseError("Bloomberg returned no usable contract/open-interest data")
    contracts["expiry"] = pd.to_datetime(contracts["expiry"])
    observations["trade_date"] = pd.to_datetime(observations["trade_date"])
    return contracts, observations, warnings
