from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .contracts import looks_like_futures, parse_contract
from .models import HoldingRecord, RollEvent


FILENAME_RE = re.compile(r"^(?P<ticker>[A-Za-z0-9]+)__(?P<date>\d{4}-\d{2}-\d{2})")


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


HOLDING_ALIASES = {
    "fund_ticker": {"fund_ticker", "fund", "portfolio", "portfolio_ticker"},
    "as_of": {"as_of", "as_of_date", "date", "holdings_date"},
    "security_ticker": {
        "ticker",
        "symbol",
        "security_ticker",
        "bloomberg_ticker",
        "contract",
        "contract_code",
    },
    "description": {"description", "security_description", "holding", "name", "instrument"},
    "weight": {"weight", "weight_pct", "exposure_weight", "portfolio_weight", "percent_of_fund"},
    "exposure_value": {
        "exposure_value",
        "notional_exposure",
        "notional_value",
        "notional_gl",
        "exposure_value_notional_gl",
    },
    "market_value": {"market_value", "value", "current_value"},
    "contracts": {"shares_contracts", "shares_or_contracts", "contracts", "quantity", "shares"},
    "contract_expiry": {"contract_expiry", "expiry", "expiry_date", "maturity", "maturity_date"},
    "fund_assets": {"fund_assets", "fund_aum", "assets_under_management", "aum"},
    "fund_assets_currency": {"fund_assets_currency", "fund_aum_currency", "aum_currency"},
    "fund_assets_as_of": {"fund_assets_as_of", "fund_aum_as_of", "aum_as_of"},
}

ROLL_ALIASES = {
    "fund_ticker": {"fund_ticker", "fund", "ticker", "portfolio_ticker"},
    "index_id": {"index_id", "index", "benchmark"},
    "product": {"product", "commodity", "market"},
    "roll_date": {"roll_date", "date", "rebalance_date"},
    "roll_start": {"roll_start", "start_date", "roll_start_date"},
    "roll_end": {"roll_end", "end_date", "roll_end_date"},
    "from_contract": {"from_contract", "current_contract", "outgoing_contract", "sell_contract"},
    "to_contract": {"to_contract", "next_contract", "incoming_contract", "buy_contract"},
    "target_roll_in_pct": {
        "target_roll_in_pct",
        "target_weight_pct",
        "roll_percent",
        "percentage",
        "weight",
    },
    "status": {"status", "schedule_status"},
    "source_url": {"source_url", "url", "source"},
    "notes": {"notes", "comment", "description"},
}


@dataclass(slots=True)
class ImportAudit:
    source_file: str
    source_sha256: str
    imported_rows: int
    skipped_rows: int
    source_url: str
    provider_as_of: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "source_sha256": self.source_sha256,
            "imported_rows": self.imported_rows,
            "skipped_rows": self.skipped_rows,
            "source_url": self.source_url,
            "provider_as_of": self.provider_as_of,
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _metadata(path: Path) -> dict[str, Any]:
    sidecar = path.with_suffix(path.suffix + ".meta.json")
    if not sidecar.exists():
        return {}
    with sidecar.open(encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"Metadata sidecar must contain a JSON object: {sidecar}")
    return payload


def _filename_metadata(path: Path) -> tuple[str, str]:
    match = FILENAME_RE.match(path.name)
    if not match:
        return "", ""
    return match.group("ticker").upper(), match.group("date")


def _dialect(text: str) -> csv.Dialect:
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        return csv.excel


def _read_table(path: Path, alias_groups: dict[str, set[str]]) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8-sig")
    dialect = _dialect(text)
    rows = list(csv.reader(io.StringIO(text), dialect=dialect))
    known_headers = set().union(*alias_groups.values())
    header_index = None
    for index, row in enumerate(rows[:30]):
        normalized = {_slug(cell) for cell in row if cell.strip()}
        if len(normalized & known_headers) >= 2:
            header_index = index
            break
    if header_index is None:
        raise ValueError(f"Could not find a recognized header row in {path}")
    header = [_slug(cell) for cell in rows[header_index]]
    result: list[dict[str, str]] = []
    for row in rows[header_index + 1 :]:
        if not any(cell.strip() for cell in row):
            continue
        padded = row + [""] * max(0, len(header) - len(row))
        result.append({key: padded[idx].strip() for idx, key in enumerate(header) if key})
    return result


def _get(row: dict[str, str], alias_groups: dict[str, set[str]], field: str) -> str:
    for alias in alias_groups[field]:
        value = row.get(alias, "").strip()
        if value:
            return value
    return ""


def parse_number(value: str) -> float | None:
    text = value.strip()
    if not text or text in {"-", "--", "N/A", "n/a", "NA", "null"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = re.sub(r"[$,%\s]", "", text.strip("()"))
    if not cleaned:
        return None
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return -number if negative else number


def _weight_scale(raw_values: Iterable[str]) -> float:
    values = [parse_number(value) for value in raw_values if value.strip() and "%" not in value]
    usable = [abs(value) for value in values if value is not None]
    if not usable:
        return 1.0
    total = sum(usable)
    return 100.0 if 0.5 <= total <= 3.0 else 1.0


def ingest_holdings(
    path: Path,
    *,
    fund_catalog: dict[str, dict[str, Any]],
) -> tuple[list[HoldingRecord], ImportAudit]:
    filename_ticker, filename_date = _filename_metadata(path)
    metadata = _metadata(path)
    rows = _read_table(path, HOLDING_ALIASES)
    raw_weights = [_get(row, HOLDING_ALIASES, "weight") for row in rows]
    scale = _weight_scale(raw_weights)
    source_hash = sha256_file(path)
    records: list[HoldingRecord] = []
    skipped = 0

    for row in rows:
        fund_ticker = (_get(row, HOLDING_ALIASES, "fund_ticker") or filename_ticker).upper()
        if not fund_ticker:
            raise ValueError(f"Fund ticker is missing; use TICKER__YYYY-MM-DD in {path.name}")
        if fund_ticker not in fund_catalog:
            raise ValueError(f"Unknown fund ticker {fund_ticker} in {path}; add it to config/funds.json")
        as_of = (
            str(metadata.get("provider_as_of") or "")
            or _get(row, HOLDING_ALIASES, "as_of")
            or filename_date
        )
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
            raise ValueError(f"A YYYY-MM-DD holdings date is required for {path.name}")
        description = _get(row, HOLDING_ALIASES, "description")
        security_ticker = _get(row, HOLDING_ALIASES, "security_ticker")
        code, _root, contract_month, product = parse_contract(
            security_ticker,
            description=description,
            reference_year=int(as_of[:4]),
        )
        is_swap = "SWAP" in description.upper()
        if not looks_like_futures(description, code) and not is_swap:
            skipped += 1
            continue
        raw_weight = _get(row, HOLDING_ALIASES, "weight")
        weight = parse_number(raw_weight)
        if weight is not None and "%" not in raw_weight:
            weight *= scale
        records.append(
            HoldingRecord(
                fund_ticker=fund_ticker,
                provider=str(fund_catalog[fund_ticker]["provider"]),
                as_of=as_of,
                product=product,
                contract_code=code,
                contract_month=contract_month,
                contract_expiry=_get(row, HOLDING_ALIASES, "contract_expiry"),
                description=description,
                provider_weight_pct=weight,
                futures_basket_weight_pct=None,
                exposure_value=parse_number(_get(row, HOLDING_ALIASES, "exposure_value")),
                market_value=parse_number(_get(row, HOLDING_ALIASES, "market_value")),
                contracts=parse_number(_get(row, HOLDING_ALIASES, "contracts")),
                fund_assets=parse_number(_get(row, HOLDING_ALIASES, "fund_assets")),
                fund_assets_currency=_get(row, HOLDING_ALIASES, "fund_assets_currency"),
                fund_assets_as_of=_get(row, HOLDING_ALIASES, "fund_assets_as_of"),
                status=(
                    str(metadata.get("holding_status") or "")
                    or (
                        "observed_holdings"
                        if code
                        else ("observed_swap_holding" if is_swap else "observed_unparsed_contract")
                    )
                ),
                source_file=path.name,
                source_url=str(metadata.get("source_url") or fund_catalog[fund_ticker]["holdings_source_url"]),
                source_sha256=source_hash,
            )
        )

    grouped: dict[tuple[str, str], list[HoldingRecord]] = {}
    for record in records:
        grouped.setdefault((record.fund_ticker, record.as_of), []).append(record)
    for group in grouped.values():
        denominator = sum(abs(record.exposure_value or 0.0) for record in group)
        if denominator > 0:
            for record in group:
                if record.exposure_value is not None:
                    record.futures_basket_weight_pct = 100.0 * record.exposure_value / denominator

    audit = ImportAudit(
        source_file=path.name,
        source_sha256=source_hash,
        imported_rows=len(records),
        skipped_rows=skipped,
        source_url=str(metadata.get("source_url") or ""),
        provider_as_of=str(metadata.get("provider_as_of") or filename_date),
    )
    return records, audit


def ingest_roll_schedule(path: Path) -> tuple[list[RollEvent], ImportAudit]:
    filename_ticker, filename_date = _filename_metadata(path)
    metadata = _metadata(path)
    rows = _read_table(path, ROLL_ALIASES)
    source_hash = sha256_file(path)
    result: list[RollEvent] = []
    skipped = 0
    for row in rows:
        fund_ticker = (_get(row, ROLL_ALIASES, "fund_ticker") or filename_ticker).upper()
        roll_date = _get(row, ROLL_ALIASES, "roll_date")
        roll_start = _get(row, ROLL_ALIASES, "roll_start")
        roll_end = _get(row, ROLL_ALIASES, "roll_end")
        if not any((roll_date, roll_start, roll_end)):
            skipped += 1
            continue
        for label, value in (("roll_date", roll_date), ("roll_start", roll_start), ("roll_end", roll_end)):
            if value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError(f"{label} must be YYYY-MM-DD in {path.name}: {value}")
        target_raw = _get(row, ROLL_ALIASES, "target_roll_in_pct")
        target = parse_number(target_raw)
        if target is not None and "%" not in target_raw and abs(target) <= 1:
            target *= 100.0
        anchor = roll_date or roll_start or roll_end
        result.append(
            RollEvent(
                fund_ticker=fund_ticker,
                index_id=_get(row, ROLL_ALIASES, "index_id"),
                product=_get(row, ROLL_ALIASES, "product") or "unknown",
                calendar_month=anchor[:7],
                roll_date=roll_date,
                roll_start=roll_start,
                roll_end=roll_end,
                sequence=None,
                total_days=None,
                sleeve="provider_announced",
                sleeve_weight_pct=None,
                from_contract=_get(row, ROLL_ALIASES, "from_contract"),
                to_contract=_get(row, ROLL_ALIASES, "to_contract"),
                target_roll_in_pct=target,
                status=_get(row, ROLL_ALIASES, "status") or "provider_announced",
                source_url=_get(row, ROLL_ALIASES, "source_url") or str(metadata.get("source_url") or ""),
                notes=_get(row, ROLL_ALIASES, "notes"),
            )
        )
    audit = ImportAudit(
        source_file=path.name,
        source_sha256=source_hash,
        imported_rows=len(result),
        skipped_rows=skipped,
        source_url=str(metadata.get("source_url") or ""),
        provider_as_of=str(metadata.get("provider_as_of") or filename_date),
    )
    return result, audit
