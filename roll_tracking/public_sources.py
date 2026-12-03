from __future__ import annotations

import csv
import calendar
import hashlib
import html
import io
import json
import math
import re
import statistics
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .contracts import parse_contract


MAX_PUBLIC_DOCUMENT_BYTES = 30 * 1024 * 1024
MAX_PUBLIC_DATA_BYTES = 8 * 1024 * 1024
USER_AGENT = "CompleteRollPull/2.4 public-provider-refresh"
USCF_TOKEN_URL = (
    "https://www.uscfinvestments.com/site-template/assets/javascript/api_key.php"
)
USCF_HOLDINGS_PAGE = "https://www.uscfinvestments.com/holdings/uso"
USCF_ROLL_URL_TEMPLATE = (
    "https://secure.alpsinc.com/MarketingAPI/api/v1/Content/uscfinvestments/"
    "uscf-rolldates-commodities-{year}.csv"
)
ABRDN_HOLDINGS_ENDPOINT = (
    "https://www.aberdeeninvestments.com/api/gateway/funds/breakdown/dailyHoldings"
)
AMUNDI_FACTSHEET_FALLBACK_TEMPLATES = (
    "https://www.amundietf.com/pdfDocuments/monthly-factsheet/{isin}/ENG/LUX/RETAIL/ETF/{date}",
    "https://www.amundietf.com/pdfDocuments/monthly-factsheet/{isin}/ENG/GBR/INSTITUTIONNEL/ETF/{date}",
)
NORMALIZED_HOLDING_FIELDS = [
    "fund_ticker",
    "as_of",
    "ticker",
    "description",
    "weight",
    "exposure_value",
    "market_value",
    "contracts",
    "contract_expiry",
    "fund_assets",
    "fund_assets_currency",
    "fund_assets_as_of",
]
NORMALIZED_ROLL_FIELDS = [
    "fund_ticker",
    "product",
    "roll_date",
    "roll_start",
    "roll_end",
    "from_contract",
    "to_contract",
    "status",
    "source_url",
    "notes",
]


def _load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def _load_funds(root: Path) -> list[dict[str, Any]]:
    return list(_load_json(root / "config" / "funds.json").get("funds") or [])


def configured_public_documents(root: Path) -> list[dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    methodologies = _load_json(root / "config" / "index_methodologies.json")
    for index in methodologies.get("indexes") or []:
        url = str(index.get("source_url") or "")
        if urlparse(url).path.lower().endswith(".pdf"):
            documents[url] = {
                "name": f"{index.get('name') or index.get('id')} methodology",
                "purpose": "roll methodology and designated-contract calendar",
                "url": url,
                "requires_as_of_year": False,
            }
        for supporting_url in index.get("supporting_source_urls") or []:
            supporting_url = str(supporting_url or "")
            if urlparse(supporting_url).path.lower().endswith(".pdf"):
                documents[supporting_url] = {
                    "name": f"{index.get('name') or index.get('id')} supporting methodology",
                    "purpose": "roll methodology and designated-contract calendar",
                    "url": supporting_url,
                    "requires_as_of_year": False,
                }
    weights = _load_json(root / "config" / "index_weights.json")
    for weight_set in weights.get("weight_sets") or []:
        url = str(weight_set.get("source_url") or "")
        if urlparse(url).path.lower().endswith(".pdf"):
            configured_requires_year = weight_set.get("requires_as_of_year")
            requires_as_of_year = (
                bool(configured_requires_year)
                if configured_requires_year is not None
                else str(weight_set.get("status") or "").startswith("official_annual_")
            )
            name_suffix = (
                f"{weight_set.get('weight_year')} weights"
                if requires_as_of_year
                else "methodology weights"
            )
            documents[url] = {
                "name": f"{weight_set.get('index_name') or weight_set.get('index_id')} "
                f"{name_suffix}",
                "purpose": "index target weights",
                "url": url,
                "requires_as_of_year": requires_as_of_year,
            }
    return sorted(documents.values(), key=lambda item: item["name"])


def _safe_filename(name: str, url: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:80]
    suffix = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
    return f"{stem}_{suffix}.pdf"


def _download_bytes(
    url: str,
    timeout_seconds: int,
    *,
    headers: dict[str, str] | None = None,
    maximum_bytes: int = MAX_PUBLIC_DATA_BYTES,
) -> bytes:
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        **(headers or {}),
    }
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        data = response.read(maximum_bytes + 1)
    if len(data) > maximum_bytes:
        raise ValueError(f"public source response exceeded the {maximum_bytes} byte safety limit")
    return data


def _download_bytes_with_retry(
    url: str,
    timeout_seconds: int,
    *,
    headers: dict[str, str] | None = None,
    maximum_bytes: int = MAX_PUBLIC_DATA_BYTES,
    attempts: int = 3,
) -> bytes:
    """Retry only transient public-source failures; parsing errors remain fail-fast."""
    if attempts <= 0:
        raise ValueError("attempts must be positive")
    for attempt in range(1, attempts + 1):
        try:
            return _download_bytes(
                url,
                timeout_seconds,
                headers=headers,
                maximum_bytes=maximum_bytes,
            )
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == attempts:
                raise
        except urllib.error.URLError:
            if attempt == attempts:
                raise
        time.sleep(float(attempt))
    raise AssertionError("unreachable")


def _post_json_bytes_with_retry(
    url: str,
    payload: dict[str, Any],
    timeout_seconds: int,
    *,
    headers: dict[str, str] | None = None,
    maximum_bytes: int = MAX_PUBLIC_DATA_BYTES,
    attempts: int = 3,
) -> bytes:
    body = json.dumps(payload).encode("utf-8")
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
        **(headers or {}),
    }
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(url, data=body, headers=request_headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                data = response.read(maximum_bytes + 1)
            if len(data) > maximum_bytes:
                raise ValueError(
                    f"public source response exceeded the {maximum_bytes} byte safety limit"
                )
            return data
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == attempts:
                raise
        except urllib.error.URLError:
            if attempt == attempts:
                raise
        time.sleep(float(attempt))
    raise AssertionError("unreachable")


def _download_pdf(url: str, timeout_seconds: int) -> bytes:
    data = _download_bytes(
        url,
        timeout_seconds,
        headers={"Accept": "application/pdf"},
        maximum_bytes=MAX_PUBLIC_DOCUMENT_BYTES,
    )
    if not data.startswith(b"%PDF-"):
        raise ValueError("public source response was not a PDF")
    return data


def _atomic_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _write_normalized_holdings(
    output_dir: Path,
    *,
    ticker: str,
    provider_as_of: str,
    acquisition: str,
    source_url: str,
    rows: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
) -> Path:
    path = output_dir / "holdings" / f"{ticker}__{provider_as_of}__{acquisition}.csv"
    _atomic_csv(path, NORMALIZED_HOLDING_FIELDS, rows)
    _atomic_json(
        path.with_suffix(path.suffix + ".meta.json"),
        {
            "provider_as_of": provider_as_of,
            "source_url": source_url,
            "acquisition": acquisition,
            **(metadata or {}),
        },
    )
    return path


def _filter_fund_exposures(
    fund: dict[str, Any],
    provider_as_of: str,
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if str(fund.get("holdings_filter_mode") or "") == "all_futures":
        return rows
    wanted = {str(value) for value in fund.get("exposure") or []}
    if not wanted:
        return rows
    result: list[dict[str, Any]] = []
    reference_year = int(provider_as_of[:4])
    for row in rows:
        _code, _root, _contract_month, product = parse_contract(
            str(row.get("ticker") or ""),
            description=str(row.get("description") or ""),
            reference_year=reference_year,
        )
        if product in wanted:
            result.append(row)
    return result


def _recent_official_holdings_cache(
    output_dir: Path,
    *,
    ticker: str,
    as_of: date,
    maximum_age_days: int = 7,
) -> tuple[str, list[dict[str, Any]], dict[str, Any], str] | None:
    """Find a recent normalized snapshot from a sibling timestamped run."""
    if len(output_dir.parents) < 3:
        return None
    sibling_root = output_dir.parents[2]
    current_holdings_dir = (output_dir / "holdings").resolve()
    candidates: list[tuple[date, Path, dict[str, Any]]] = []
    pattern = f"*/roll_data/public_sources/holdings/{ticker}__*.csv"
    for path in sibling_root.glob(pattern):
        if path.parent.resolve() == current_holdings_dir:
            continue
        sidecar = path.with_suffix(path.suffix + ".meta.json")
        if not sidecar.exists():
            continue
        try:
            metadata = _load_json(sidecar)
            provider_as_of = date.fromisoformat(str(metadata.get("provider_as_of") or ""))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        age = (as_of - provider_as_of).days
        if 0 <= age <= maximum_age_days:
            candidates.append((provider_as_of, path, metadata))
    if not candidates:
        return None
    provider_day, path, metadata = max(candidates, key=lambda item: (item[0], item[1].stat().st_mtime))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [dict(row) for row in csv.DictReader(stream)]
    if not rows:
        return None
    return provider_day.isoformat(), rows, metadata, str(path)


def _rewrite_recent_official_holdings_cache(
    output_dir: Path,
    *,
    ticker: str,
    as_of: date,
    source_url: str,
    live_error: str,
) -> tuple[str, str, int, str, str] | None:
    """Copy a recent official normalized snapshot into the current audited run."""
    cached = _recent_official_holdings_cache(
        output_dir,
        ticker=ticker,
        as_of=as_of,
    )
    if cached is None:
        return None
    provider_as_of, rows, cached_metadata, cached_path = cached
    reusable_metadata = {
        key: value
        for key, value in cached_metadata.items()
        if key not in {"provider_as_of", "source_url", "acquisition"}
    }
    path = _write_normalized_holdings(
        output_dir,
        ticker=ticker,
        provider_as_of=provider_as_of,
        acquisition="recent_official_cache",
        source_url=source_url,
        rows=rows,
        metadata={
            **reusable_metadata,
            "live_refresh_error": live_error,
            "cache_source_file": cached_path,
            "cache_reused_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        },
    )
    relative = path.relative_to(output_dir.parent).as_posix()
    return (
        provider_as_of,
        relative,
        len(rows),
        hashlib.sha256(path.read_bytes()).hexdigest(),
        cached_path,
    )


def _parse_js_string(text: str, name: str) -> str:
    match = re.search(
        rf"(?:var|const|let)\s+{re.escape(name)}\s*=\s*([\"'])(.*?)\1",
        text,
        re.DOTALL,
    )
    if not match:
        raise ValueError(f"USCF public site did not expose {name}")
    return match.group(2)


def _iso_date(value: Any) -> str:
    text = str(value or "").strip()
    candidate = text[:10]
    try:
        return date.fromisoformat(candidate).isoformat()
    except ValueError as exc:
        raise ValueError(f"invalid provider as-of date: {text!r}") from exc


def normalize_uscf_holdings(
    ticker: str,
    payload: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    if not payload:
        raise ValueError(f"USCF returned no holdings for {ticker}")
    provider_as_of = _iso_date(payload[0].get("asofdate"))
    fund_assets = _implied_fund_assets(
        [
            item
            for item in payload
            if isinstance(item, dict)
            and str(item.get("possessionname") or "").casefold() == "hold"
        ],
        weight_field="weight",
        value_field="marketvalue",
        weight_scale_to_percent=100.0,
    )
    rows: list[dict[str, Any]] = []
    for item in payload:
        if str(item.get("possessionname") or "").casefold() != "hold":
            continue
        if str(item.get("holdingtype") or "").casefold() != "futures":
            continue
        weight = item.get("weight")
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": item.get("identifiertodisplay") or item.get("holdingsymbol") or "",
                "description": item.get("name") or "",
                "weight": "" if weight is None else f"{float(weight) * 100:.8f}%",
                "exposure_value": item.get("marketvalue") if item.get("marketvalue") is not None else "",
                "market_value": item.get("marketvalue") if item.get("marketvalue") is not None else "",
                "contracts": item.get("shares") if item.get("shares") is not None else "",
                "contract_expiry": "",
                "fund_assets": "" if fund_assets is None else fund_assets,
                "fund_assets_currency": "USD" if fund_assets is not None else "",
                "fund_assets_as_of": provider_as_of if fund_assets is not None else "",
            }
        )
    if not rows:
        raise ValueError(f"USCF returned no futures holdings for {ticker}")
    return provider_as_of, rows


class _ProSharesHoldingsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_holdings_section = False
        self.in_holdings_table = False
        self.in_as_of = False
        self.in_cell = False
        self.current_cell: list[str] = []
        self.current_row: list[str] | None = None
        self.rows: list[list[str]] = []
        self.as_of_text: list[str] = []
        self.net_assets_tag = ""
        self.net_assets_as_of_tag = ""
        self.net_assets_text: list[str] = []
        self.net_assets_as_of_text: list[str] = []

    @staticmethod
    def _attrs(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {key.casefold(): str(value or "") for key, value in attrs}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = self._attrs(attrs)
        element_id = values.get("id", "").casefold()
        if element_id == "snapshot-netassets":
            self.net_assets_tag = tag
        if element_id == "price-asofdate":
            self.net_assets_as_of_tag = tag
        if tag == "section" and values.get("id", "").casefold() == "holdings":
            self.in_holdings_section = True
        if not self.in_holdings_section:
            return
        if tag == "p" and "section-header-subtitle" in values.get("class", ""):
            self.in_as_of = True
        if tag == "table" and values.get("id", "").casefold() == "holdings":
            self.in_holdings_table = True
        if self.in_holdings_table and tag == "tr":
            self.current_row = []
        if self.in_holdings_table and tag in {"th", "td"}:
            self.in_cell = True
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag == self.net_assets_tag:
            self.net_assets_tag = ""
        if tag == self.net_assets_as_of_tag:
            self.net_assets_as_of_tag = ""
        if tag == "p" and self.in_as_of:
            self.in_as_of = False
        if self.in_holdings_table and tag in {"th", "td"} and self.in_cell:
            if self.current_row is not None:
                self.current_row.append(" ".join("".join(self.current_cell).split()))
            self.in_cell = False
            self.current_cell = []
        if self.in_holdings_table and tag == "tr" and self.current_row is not None:
            if self.current_row:
                self.rows.append(self.current_row)
            self.current_row = None
        if tag == "table" and self.in_holdings_table:
            self.in_holdings_table = False
        if tag == "section" and self.in_holdings_section:
            self.in_holdings_section = False

    def handle_data(self, data: str) -> None:
        if self.net_assets_tag:
            self.net_assets_text.append(data)
        if self.net_assets_as_of_tag:
            self.net_assets_as_of_text.append(data)
        if self.in_as_of:
            self.as_of_text.append(data)
        if self.in_cell:
            self.current_cell.append(data)


def _header_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def parse_proshares_holdings(
    ticker: str,
    html: str,
) -> tuple[str, list[dict[str, Any]]]:
    parser = _ProSharesHoldingsParser()
    parser.feed(html)
    as_of_match = re.search(
        r"as\s+of\s+(\d{1,2}/\d{1,2}/\d{4})",
        " ".join(parser.as_of_text),
        re.IGNORECASE,
    )
    if not as_of_match:
        raise ValueError(f"ProShares {ticker} page did not contain a holdings as-of date")
    provider_as_of = datetime.strptime(as_of_match.group(1), "%m/%d/%Y").date().isoformat()
    net_assets_match = re.search(
        r"\$?\s*([0-9][0-9,]*(?:\.\d+)?)",
        " ".join(parser.net_assets_text),
    )
    net_assets_as_of_match = re.search(
        r"as\s+of\s+(\d{1,2}/\d{1,2}/\d{4})",
        " ".join(parser.net_assets_as_of_text),
        re.IGNORECASE,
    )
    fund_assets = (
        _provider_float(net_assets_match.group(1))
        if net_assets_match and net_assets_as_of_match
        else None
    )
    fund_assets_as_of = (
        datetime.strptime(net_assets_as_of_match.group(1), "%m/%d/%Y").date().isoformat()
        if fund_assets is not None and net_assets_as_of_match
        else ""
    )
    if len(parser.rows) < 2:
        raise ValueError(f"ProShares {ticker} page did not contain a holdings table")
    headers = [_header_key(value) for value in parser.rows[0]]
    positions = {value: index for index, value in enumerate(headers)}

    def cell(row: list[str], name: str) -> str:
        index = positions.get(name)
        return row[index] if index is not None and index < len(row) else ""

    rows: list[dict[str, Any]] = []
    for source_row in parser.rows[1:]:
        description = cell(source_row, "description")
        derivative_text = description.upper()
        if "FUTURE" not in derivative_text and "SWAP" not in derivative_text:
            continue
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": cell(source_row, "ticker"),
                "description": description,
                "weight": cell(source_row, "exposure_weight"),
                "exposure_value": cell(source_row, "exposure_value_notional_gl"),
                "market_value": cell(source_row, "market_value"),
                "contracts": cell(source_row, "shares_contracts"),
                "contract_expiry": "",
                "fund_assets": "" if fund_assets is None else fund_assets,
                "fund_assets_currency": "USD" if fund_assets is not None else "",
                "fund_assets_as_of": fund_assets_as_of,
            }
        )
    if not rows:
        raise ValueError(f"ProShares {ticker} page contained no futures or swap holdings")
    return provider_as_of, rows


def _provider_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.casefold() in {"-", "--", "n/a", "na", "null"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = re.sub(r"[$,%\s]", "", text.strip("()"))
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return -number if negative else number


def normalize_invesco_holdings(
    ticker: str,
    payload: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    provider_as_of = _iso_date(payload.get("effectiveBusinessDate") or payload.get("effectiveDate"))
    positions = payload.get("holdingsFutures")
    if not isinstance(positions, list):
        raise ValueError(f"Invesco {ticker} response did not contain holdingsFutures")
    combined_holdings = payload.get("holdings")
    published_collections = (
        [combined_holdings]
        if isinstance(combined_holdings, list)
        else [
            value
            for key, value in payload.items()
            if str(key).casefold().startswith("holdings") and isinstance(value, list)
        ]
    )
    published_value_weight_pairs = [
        item
        for collection in published_collections
        for item in collection
        if isinstance(item, dict)
        and "marketValueBase" in item
        and "percentageOfTotalNetAssets" in item
    ]
    # A subsidiary look-through response can mix percentages calculated on the
    # parent ETF NAV with percentages calculated on a smaller Cayman book. The
    # largest disclosed non-derivative holding belongs to the parent collateral
    # book and therefore carries the parent-fund percentage basis. Fall back to
    # the largest disclosed value of any type when a futures-only response is
    # supplied (as some non-look-through Invesco endpoints do).
    non_derivative_pairs = [
        item
        for item in published_value_weight_pairs
        if "future" not in str(item.get("securityTypeName") or "").casefold()
        and str(item.get("assetClass") or "").casefold() != "derivative"
    ]
    largest_parent_pair = (
        max(
            non_derivative_pairs,
            key=lambda item: abs(_provider_float(item.get("marketValueBase")) or 0.0),
        )
        if non_derivative_pairs
        else None
    )
    fund_assets = _implied_fund_assets(
        (
            [largest_parent_pair]
            if largest_parent_pair is not None
            else published_value_weight_pairs
        ),
        weight_field="percentageOfTotalNetAssets",
        value_field="marketValueBase",
    )
    aggregated: dict[tuple[str, str], dict[str, Any]] = {}
    for item in positions:
        if not isinstance(item, dict):
            continue
        security_type = str(item.get("securityTypeName") or "")
        if "future" not in security_type.casefold():
            continue
        security_ticker = re.sub(r"\s+", "", str(item.get("ticker") or item.get("cusip") or ""))
        description = " ".join(str(item.get("issuerName") or "").split())
        if not security_ticker and not description:
            continue
        key = (security_ticker, description)
        row = aggregated.setdefault(
            key,
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": security_ticker,
                "description": description,
                "weight": 0.0,
                "exposure_value": 0.0,
                "market_value": 0.0,
                "contracts": 0.0,
                "contract_expiry": str(item.get("contractExpiryDate") or item.get("maturityDate") or "")[:10],
            },
        )
        row["weight"] += _provider_float(item.get("percentageOfTotalNetAssets")) or 0.0
        row["exposure_value"] += _provider_float(item.get("marketValueBase")) or 0.0
        row["market_value"] += _provider_float(item.get("marketValueBase")) or 0.0
        row["contracts"] += _provider_float(item.get("units")) or 0.0
    rows: list[dict[str, Any]] = []
    for row in aggregated.values():
        if abs(float(row["contracts"])) < 1e-10 and abs(float(row["exposure_value"])) < 0.01:
            continue
        row["weight"] = f"{float(row['weight']):.8f}%"
        row["fund_assets"] = "" if fund_assets is None else fund_assets
        row["fund_assets_currency"] = "USD" if fund_assets is not None else ""
        row["fund_assets_as_of"] = provider_as_of if fund_assets is not None else ""
        rows.append(row)
    if not rows:
        raise ValueError(f"Invesco {ticker} response contained no commodity futures")
    return provider_as_of, rows


def normalize_ishares_holdings(
    ticker: str,
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    source_rows = list(csv.reader(io.StringIO(text)))
    provider_as_of = ""
    for row in source_rows[:20]:
        if row and _header_key(row[0]) == "fund_holdings_as_of" and len(row) > 1:
            provider_as_of = datetime.strptime(row[1].strip(), "%b %d, %Y").date().isoformat()
            break
    if not provider_as_of:
        raise ValueError(f"iShares {ticker} file did not contain a holdings as-of date")
    header_index = next(
        (
            index
            for index, row in enumerate(source_rows[:40])
            if {_header_key(value) for value in row} >= {"ticker", "name", "type", "notional_value", "quantity"}
        ),
        None,
    )
    if header_index is None:
        raise ValueError(f"iShares {ticker} file did not contain the expected holdings header")
    headers = [_header_key(value) for value in source_rows[header_index]]
    parsed: list[dict[str, str]] = []
    for source_row in source_rows[header_index + 1 :]:
        if not any(value.strip() for value in source_row):
            continue
        padded = source_row + [""] * max(0, len(headers) - len(source_row))
        parsed.append({key: padded[index].strip() for index, key in enumerate(headers) if key})
    book_nav = sum(_provider_float(row.get("market_value")) or 0.0 for row in parsed)
    if book_nav <= 0:
        raise ValueError(f"iShares {ticker} file did not contain a positive disclosed book value")
    rows: list[dict[str, Any]] = []
    for item in parsed:
        if str(item.get("type") or "").casefold() != "future":
            continue
        notional = _provider_float(item.get("notional_value"))
        maturity = str(item.get("maturity") or "").strip()
        contract_expiry = ""
        if maturity and maturity != "-":
            contract_expiry = datetime.strptime(maturity, "%b %d, %Y").date().isoformat()
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": re.sub(r"\s+", "", str(item.get("ticker") or "")),
                "description": item.get("name") or "",
                "weight": "" if notional is None else f"{100.0 * notional / book_nav:.8f}%",
                "exposure_value": "" if notional is None else notional,
                "market_value": item.get("market_value") or "",
                "contracts": item.get("quantity") or "",
                "contract_expiry": contract_expiry,
            }
        )
    if not rows:
        raise ValueError(f"iShares {ticker} file contained no futures holdings")
    return provider_as_of, rows


def _implied_fund_assets(
    rows: list[dict[str, Any]],
    *,
    weight_field: str,
    value_field: str,
    weight_scale_to_percent: float = 1.0,
) -> float | None:
    """Estimate net assets only from provider-published value/weight pairs."""
    estimates: list[float] = []
    for row in rows:
        weight = _provider_float(row.get(weight_field))
        value = _provider_float(row.get(value_field))
        if weight is None or value is None:
            continue
        weight_percent = abs(weight) * weight_scale_to_percent
        if weight_percent < 0.01 or abs(value) < 0.01:
            continue
        if weight * value < 0:
            continue
        estimates.append(abs(value) / (weight_percent / 100.0))
    return statistics.median(estimates) if estimates else None


def normalize_kraneshares_holdings(
    ticker: str,
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    source_rows = list(csv.reader(io.StringIO(text)))
    provider_as_of = ""
    for row in source_rows[:10]:
        for value in row:
            match = re.search(r"\bAs\s+of\s+(\d{4}-\d{2}-\d{2})\b", value, re.IGNORECASE)
            if match:
                provider_as_of = date.fromisoformat(match.group(1)).isoformat()
                break
        if provider_as_of:
            break
    if not provider_as_of:
        raise ValueError(f"KraneShares {ticker} file did not contain a holdings as-of date")
    header_index = next(
        (
            index
            for index, row in enumerate(source_rows[:30])
            if {_header_key(value) for value in row}
            >= {"company_name", "of_net_assets", "ticker", "type", "shares_held", "notional_value"}
        ),
        None,
    )
    if header_index is None:
        raise ValueError(f"KraneShares {ticker} file did not contain the expected holdings header")
    headers = [_header_key(value) for value in source_rows[header_index]]
    parsed: list[dict[str, str]] = []
    for source_row in source_rows[header_index + 1 :]:
        if not any(value.strip() for value in source_row):
            continue
        padded = source_row + [""] * max(0, len(headers) - len(source_row))
        parsed.append({key: padded[index].strip() for index, key in enumerate(headers) if key})
    fund_assets = _implied_fund_assets(
        parsed,
        weight_field="of_net_assets",
        value_field="market_value",
    )
    rows: list[dict[str, Any]] = []
    for item in parsed:
        if str(item.get("type") or "").casefold() != "future":
            continue
        notional = _provider_float(item.get("notional_value"))
        weight = (
            None
            if notional is None or fund_assets is None or fund_assets <= 0
            else 100.0 * notional / fund_assets
        )
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": re.sub(r"\s+", "", str(item.get("ticker") or "")),
                "description": item.get("company_name") or "",
                "weight": "" if weight is None else f"{weight:.8f}%",
                "exposure_value": "" if notional is None else notional,
                "market_value": item.get("market_value") or "",
                "contracts": item.get("shares_held") or "",
                "contract_expiry": "",
                "fund_assets": "" if fund_assets is None else fund_assets,
                "fund_assets_currency": "USD" if fund_assets is not None else "",
                "fund_assets_as_of": provider_as_of if fund_assets is not None else "",
            }
        )
    if not rows:
        raise ValueError(f"KraneShares {ticker} file contained no futures holdings")
    return provider_as_of, rows


def kraneshares_holdings_url(
    ticker: str,
    page_html: str,
    *,
    source_url: str,
) -> str:
    decoded = html.unescape(page_html)
    candidates = re.findall(r"href\s*=\s*[\"']([^\"']+\.csv(?:\?[^\"']*)?)[\"']", decoded, re.IGNORECASE)
    wanted = f"_{ticker.casefold()}_holdings.csv"
    for candidate in candidates:
        resolved = urljoin(source_url, candidate.strip())
        parsed = urlparse(resolved)
        if parsed.scheme != "https" or parsed.netloc.casefold() not in {
            "kraneshares.com",
            "www.kraneshares.com",
        }:
            continue
        if wanted in parsed.path.casefold():
            return resolved
    raise ValueError(f"KraneShares {ticker} page did not expose its official holdings CSV")


def normalize_direxion_holdings(
    ticker: str,
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    source_rows = list(csv.reader(io.StringIO(text)))
    header_index = next(
        (
            index
            for index, row in enumerate(source_rows[:30])
            if {_header_key(value) for value in row}
            >= {"tradedate", "accountticker", "stockticker", "securitydescription", "shares", "marketvalue", "holdingspercent"}
        ),
        None,
    )
    if header_index is None:
        raise ValueError(f"Direxion {ticker} file did not contain the expected holdings header")
    headers = [_header_key(value) for value in source_rows[header_index]]
    parsed: list[dict[str, str]] = []
    for source_row in source_rows[header_index + 1 :]:
        if not any(value.strip() for value in source_row):
            continue
        padded = source_row + [""] * max(0, len(headers) - len(source_row))
        parsed.append({key: padded[index].strip() for index, key in enumerate(headers) if key})
    if not parsed:
        raise ValueError(f"Direxion {ticker} file contained no holdings")
    trade_date = str(parsed[0].get("tradedate") or "").split()[0]
    try:
        provider_as_of = datetime.strptime(trade_date, "%m/%d/%Y").date().isoformat()
    except ValueError as exc:
        raise ValueError(f"Direxion {ticker} file contained an invalid trade date") from exc
    fund_assets = _implied_fund_assets(
        parsed,
        weight_field="holdingspercent",
        value_field="marketvalue",
    )
    rows: list[dict[str, Any]] = []
    for item in parsed:
        description = str(item.get("securitydescription") or "")
        security_ticker = re.sub(r"\s+", "", str(item.get("stockticker") or ""))
        if not security_ticker or "FUT" not in description.upper():
            continue
        market_value = _provider_float(item.get("marketvalue"))
        weight = _provider_float(item.get("holdingspercent"))
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": security_ticker,
                "description": description,
                "weight": "" if weight is None else f"{weight:.8f}%",
                "exposure_value": "" if market_value is None else market_value,
                "market_value": "" if market_value is None else market_value,
                "contracts": item.get("shares") or "",
                "contract_expiry": "",
                "fund_assets": "" if fund_assets is None else fund_assets,
                "fund_assets_currency": "USD" if fund_assets is not None else "",
                "fund_assets_as_of": provider_as_of if fund_assets is not None else "",
            }
        )
    if not rows:
        raise ValueError(f"Direxion {ticker} file contained no futures holdings")
    return provider_as_of, rows


def parse_ishares_fund_assets(ticker: str, page_html: str) -> dict[str, Any]:
    decoded = html.unescape(page_html)
    match = re.search(
        r'aria-label="\$([0-9,]+(?:\.[0-9]+)?)\s+as\s+of\s+([A-Za-z]{3}\s+\d{1,2},\s+\d{4})"',
        decoded,
        re.IGNORECASE,
    )
    if not match:
        raise ValueError(f"iShares {ticker} page did not contain dated Net Assets of Fund")
    assets = float(match.group(1).replace(",", ""))
    assets_as_of = datetime.strptime(match.group(2), "%b %d, %Y").date().isoformat()
    return {
        "fund_assets": assets,
        "fund_assets_currency": "USD",
        "fund_assets_as_of": assets_as_of,
    }


def parse_wisdomtree_product_page(ticker: str, page_html: str) -> dict[str, Any]:
    decoded = html.unescape(page_html)
    compact = " ".join(re.sub(r"<[^>]+>", " ", decoded).split())
    assets_match = re.search(
        r"(?:Total\s+AUM\s+of\s+fund|Fund\s+AUM)\s+(?:US)?\$\s*([0-9,]+(?:\.[0-9]+)?)",
        compact,
        re.IGNORECASE,
    )
    date_match = re.search(r"As\s+of\s+(\d{2}/\d{2}/\d{4})", compact, re.IGNORECASE)
    if not assets_match or not date_match:
        raise ValueError(f"WisdomTree {ticker} page did not contain dated fund AUM")
    return {
        "fund_assets": float(assets_match.group(1).replace(",", "")),
        "fund_assets_currency": "USD",
        "fund_assets_as_of": datetime.strptime(date_match.group(1), "%d/%m/%Y").date().isoformat(),
    }


class _NextDataParser(HTMLParser):
    """Extract the JSON payload emitted by an official Next.js fund page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_next_data = False
        self.fragments: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.casefold(): str(value or "") for key, value in attrs}
        if tag == "script" and values.get("id") == "__NEXT_DATA__":
            self.in_next_data = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.in_next_data:
            self.in_next_data = False

    def handle_data(self, data: str) -> None:
        if self.in_next_data:
            self.fragments.append(data)


def parse_abrdn_fund_page(
    ticker: str,
    html: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    parser = _NextDataParser()
    parser.feed(html)
    if not parser.fragments:
        raise ValueError(f"abrdn {ticker} page did not expose its official fund data")
    payload = json.loads("".join(parser.fragments))
    page_props = payload.get("props", {}).get("pageProps", {})
    page = page_props.get("page") or page_props
    fund = page.get("pageData", {}).get("fundDetailsData", {})
    layout = page.get("layout") or page.get("layoutData") or {}
    context = layout.get("sitecore", {}).get("context", {})
    country = context.get("fundsConfiguration", {}).get("countryInvestors", {})
    share_class = fund.get("selectedShareclass") or {}
    required = {
        "fund": fund.get("fundId") or fund.get("id"),
        "shareClass": share_class.get("id"),
        "fundName": fund.get("name"),
        "correlationFundRangeId": fund.get("correlationFundRangeID"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ValueError(f"abrdn {ticker} page omitted required fields: {', '.join(missing)}")
    request_body = {
        "countryCode": country.get("countryCode") or "USA",
        "language": context.get("language") or "en-US",
        "shareClass": required["shareClass"],
        "assetClassId": fund.get("assetClassId"),
        "fund": required["fund"],
        "correlationFundRangeId": required["correlationFundRangeId"],
        "fundRangeName": fund.get("fundRangeName"),
        "fundName": required["fundName"],
        "fundNameId": fund.get("fundNameId"),
        "shareClassNameId": fund.get("shareClassNameId"),
        "literatureAuthorizations": [country.get("literatureAuthorization") or "1"],
        "sfdrClassificationId": fund.get("sfdrClassificationId"),
        "countryInvestors": {
            "countryCode": country.get("countryCode") or "USA",
            "investorType": country.get("investorType") or "1,4",
            "jurisdiction": country.get("jurisdiction") or "Live",
        },
        "site": (context.get("site") or {}).get("name") or "Investor",
        "topHoldings": False,
        "holdingType": 2,
        "take": 1000,
        "skip": 0,
    }
    metrics = {
        "fund_assets": _provider_float(fund.get("fundSizeValue")),
        "fund_assets_currency": str(fund.get("fundSizeCurrency") or ""),
        "fund_assets_as_of": _iso_date(fund.get("fundSizeValueDate")),
        "share_class_id": required["shareClass"],
        "fund_id": required["fund"],
        "isin": str(share_class.get("isin") or fund.get("isinCode") or ""),
    }
    return request_body, metrics


def normalize_abrdn_holdings(
    ticker: str,
    payload: dict[str, Any],
    *,
    metrics: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    provider_as_of = _iso_date(payload.get("reportDate"))
    positions = payload.get("results")
    if not isinstance(positions, list):
        raise ValueError(f"abrdn {ticker} response did not contain holdings results")
    rows: list[dict[str, Any]] = []
    for item in positions:
        if not isinstance(item, dict):
            continue
        columns = {
            str(column.get("invariantColumnLabel") or column.get("columnLabel") or ""): column.get(
                "columnRowValue"
            )
            for column in item.get("columns") or []
            if isinstance(column, dict)
        }
        if str(columns.get("Asset Group") or "").upper() != "F":
            continue
        maturity = str(columns.get("Maturity Date") or "").strip()
        contract_expiry = ""
        if maturity:
            contract_expiry = datetime.strptime(maturity, "%m/%d/%Y").date().isoformat()
        weight = _provider_float(columns.get("Weight"))
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": re.sub(r"\s+", "", str(columns.get("Reuters Ticker") or "")),
                "description": " ".join(str(item.get("rowLabel") or "").split()),
                "weight": "" if weight is None else f"{weight:.8f}%",
                "exposure_value": columns.get("Market Value") or "",
                "market_value": columns.get("Market Value") or "",
                "contracts": columns.get("Shares/Par") or "",
                "contract_expiry": contract_expiry,
                "fund_assets": metrics.get("fund_assets") or "",
                "fund_assets_currency": metrics.get("fund_assets_currency") or "",
                "fund_assets_as_of": metrics.get("fund_assets_as_of") or "",
            }
        )
    if not rows:
        raise ValueError(f"abrdn {ticker} response contained no futures holdings")
    return provider_as_of, rows


AMUNDI_ENERGY_COMPONENTS = {
    "Crude Oil": "wti",
    "Brent Oil": "brent",
    "Gasoil": "gasoil",
    "Natural Gas": "natural_gas",
}


def normalize_amundi_factsheet_text(
    ticker: str,
    text: str,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    compact = " ".join(text.replace("ﬁ", "fi").split())
    date_match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", compact)
    if not date_match:
        raise ValueError(f"Amundi {ticker} factsheet did not contain a report date")
    provider_as_of = datetime.strptime(date_match.group(1), "%d/%m/%Y").date().isoformat()
    aum_match = re.search(
        r"Assets\s+Under\s+Management\s*\(AUM\)\s*:?\s*([0-9.,]+)\s*\(\s*"
        r"(million|billion)\s+([A-Z]{3})(?:\s*;\s*(\d{2}/\d{2}/\d{4}))?\s*\)",
        compact,
        re.IGNORECASE,
    )
    if not aum_match:
        raise ValueError(f"Amundi {ticker} factsheet did not contain AUM")
    aum_number = float(aum_match.group(1).replace(",", ""))
    aum_scale = 1_000_000_000.0 if aum_match.group(2).casefold() == "billion" else 1_000_000.0
    fund_assets = aum_number * aum_scale
    currency = aum_match.group(3).upper()
    assets_date = (datetime.strptime(aum_match.group(4), "%d/%m/%Y").date().isoformat()
                   if aum_match.group(4) else provider_as_of)
    rows: list[dict[str, Any]] = []
    for component, product in AMUNDI_ENERGY_COMPONENTS.items():
        match = re.search(rf"\b{re.escape(component)}\s*([0-9]+(?:\.[0-9]+)?)%", compact)
        if not match:
            raise ValueError(f"Amundi {ticker} factsheet omitted the {component} benchmark weight")
        weight = float(match.group(1))
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": "",
                "description": (
                    f"Bloomberg benchmark {component} futures component; "
                    "synthetic ETF exposure with no direct fund futures lot"
                ),
                "weight": f"{weight:.8f}%",
                "exposure_value": "",
                "market_value": "",
                "contracts": "",
                "contract_expiry": "",
                "fund_assets": fund_assets,
                "fund_assets_currency": currency,
                "fund_assets_as_of": assets_date,
            }
        )
    return provider_as_of, rows, {
        "fund_assets": fund_assets,
        "fund_assets_currency": currency,
        "fund_assets_as_of": assets_date,
        "replication_type": "synthetic",
    }


def normalize_amundi_factsheet(
    ticker: str,
    data: bytes,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"Amundi {ticker} factsheet response was not a PDF")
    reader = PdfReader(io.BytesIO(data))
    if not reader.pages:
        raise ValueError(f"Amundi {ticker} factsheet contained no pages")
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return normalize_amundi_factsheet_text(ticker, text)


INVESCO_UCITS_ENERGY_EXPOSURES = (
    (
        "brent",
        "Brent Crude",
        r"Intercontinental\s+Exchange\s+Europe\s+Brent\s+Crude.*?Energy\s+Future\s+([0-9]+(?:\.[0-9]+)?)",
    ),
    (
        "wti",
        "WTI Crude Oil",
        r"Light\s+Sweet\s+Crude\s+Oil\s*\(WTI\).*?Energy\s+Future\s+([0-9]+(?:\.[0-9]+)?)",
    ),
    (
        "natural_gas",
        "Henry Hub Natural Gas",
        r"Henry\s+Hub\s+Natural\s+Gas.*?Energy\s+Future\s+([0-9]+(?:\.[0-9]+)?)",
    ),
    (
        "gasoil",
        "Low Sulphur Gasoil",
        r"Low\s+Sulphur\s+Gasoil.*?Energy\s+Future\s+([0-9]+(?:\.[0-9]+)?)",
    ),
)


def normalize_invesco_ucits_key_stats(
    ticker: str,
    payload: dict[str, Any],
    *,
    expected_isin: str,
) -> dict[str, Any]:
    if str(payload.get("isin") or "").upper() != expected_isin.upper():
        raise ValueError(f"Invesco {ticker} key-stats response did not match {expected_isin}")
    currency = str(payload.get("currency") or "").upper()
    if currency != "USD":
        raise ValueError(f"Invesco {ticker} key-stats response was not USD")
    stats = payload.get("keyStats")
    if not isinstance(stats, list):
        raise ValueError(f"Invesco {ticker} key-stats response did not contain keyStats")
    aum = next(
        (
            item
            for item in stats
            if isinstance(item, dict) and item.get("name") == "assetsUnderManagement"
        ),
        None,
    )
    if aum is None:
        raise ValueError(f"Invesco {ticker} key-stats response omitted assetsUnderManagement")
    fund_assets = _provider_float(aum.get("value"))
    if fund_assets is None or not math.isfinite(fund_assets) or fund_assets <= 0:
        raise ValueError(f"Invesco {ticker} key-stats AUM was not a positive finite value")
    fund_assets_as_of = _iso_date(aum.get("asOfDate"))
    return {
        "fund_assets": fund_assets,
        "fund_assets_currency": currency,
        "fund_assets_as_of": fund_assets_as_of,
        "aum_acquisition": "official_invesco_key_stats_api",
    }


def normalize_invesco_ucits_swap_counterparties(
    ticker: str,
    payload: dict[str, Any],
    *,
    expected_isin: str,
) -> dict[str, Any]:
    if str(payload.get("isin") or "").upper() != expected_isin.upper():
        raise ValueError(f"Invesco {ticker} swaps response did not match {expected_isin}")
    effective_date = _iso_date(payload.get("effectiveDate"))
    counterparties = payload.get("swapsCounterParties")
    if not isinstance(counterparties, list) or not counterparties:
        raise ValueError(f"Invesco {ticker} swaps response contained no counterparties")
    normalized: list[dict[str, Any]] = []
    for item in counterparties:
        if not isinstance(item, dict):
            raise ValueError(f"Invesco {ticker} swaps response contained an invalid counterparty")
        name = " ".join(str(item.get("name") or "").split())
        weight = _provider_float(item.get("weight"))
        if not name or weight is None or not math.isfinite(weight) or weight < 0:
            raise ValueError(f"Invesco {ticker} swaps response contained an invalid counterparty")
        normalized.append({"name": name, "weight_pct": weight})
    weight_total = sum(float(item["weight_pct"]) for item in normalized)
    if abs(weight_total - 100.0) > 0.02:
        raise ValueError(
            f"Invesco {ticker} swap counterparty weights sum to {weight_total:.6f}, not 100"
        )
    return {
        "swap_effective_date": effective_date,
        "swap_counterparties": normalized,
        "swap_counterparty_weight_pct": weight_total,
        "swap_quantity_basis": (
            "Counterparty allocation only; no direct fund or counterparty hedge futures lots disclosed"
        ),
    }


def normalize_invesco_ucits_factsheet_text(
    ticker: str,
    text: str,
    *,
    metrics: dict[str, Any] | None = None,
    expected_isin: str = "IE00BD6FTQ80",
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    compact = " ".join(text.replace("ﬁ", "fi").split())
    required_markers = (
        expected_isin,
        "CMOD",
        "BCOMTR",
        "Replication method Synthetic",
        "Domicile Ireland",
        "passively managed",
    )
    missing = [marker for marker in required_markers if marker.casefold() not in compact.casefold()]
    if missing:
        raise ValueError(
            f"Invesco {ticker} factsheet omitted required marker(s): {', '.join(missing)}"
        )
    date_match = re.search(
        r"\bAs\s+of\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})\b",
        compact,
        re.IGNORECASE,
    )
    if not date_match:
        raise ValueError(f"Invesco {ticker} factsheet did not contain a report date")
    try:
        document_as_of = datetime.strptime(
            date_match.group(1).title(),
            "%d %B %Y",
        ).date().isoformat()
    except ValueError as exc:
        raise ValueError(f"Invesco {ticker} factsheet contained an invalid report date") from exc
    aum_match = re.search(
        r"\bFund\s+size\s+([A-Z]{3})\s+([0-9.,]+)\s*([mb])\b",
        compact,
        re.IGNORECASE,
    )
    if not aum_match:
        raise ValueError(f"Invesco {ticker} factsheet did not contain fund size")
    factsheet_currency = aum_match.group(1).upper()
    factsheet_number = _provider_float(aum_match.group(2))
    if factsheet_number is None or not math.isfinite(factsheet_number) or factsheet_number <= 0:
        raise ValueError(f"Invesco {ticker} factsheet fund size was invalid")
    factsheet_scale = 1_000_000_000.0 if aum_match.group(3).casefold() == "b" else 1_000_000.0
    factsheet_assets = factsheet_number * factsheet_scale
    energy_match = re.search(
        r"\bEnergy\s+([0-9]+(?:\.[0-9]+)?)\b",
        compact,
        re.IGNORECASE,
    )
    if not energy_match:
        raise ValueError(f"Invesco {ticker} factsheet did not contain the energy allocation")
    energy_weight = float(energy_match.group(1))
    parsed_components: list[tuple[str, str, float]] = []
    for product, component_name, pattern in INVESCO_UCITS_ENERGY_EXPOSURES:
        match = re.search(pattern, compact, re.IGNORECASE)
        if not match:
            raise ValueError(
                f"Invesco {ticker} factsheet omitted the disclosed {component_name} exposure"
            )
        weight = float(match.group(1))
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"Invesco {ticker} factsheet had an invalid {component_name} weight")
        parsed_components.append((product, component_name, weight))
    disclosed_energy_weight = sum(component[2] for component in parsed_components)
    if disclosed_energy_weight > energy_weight + 0.02:
        raise ValueError(
            f"Invesco {ticker} disclosed energy exposures exceed the energy allocation"
        )
    supplied = dict(metrics or {})
    fund_assets = _provider_float(supplied.get("fund_assets"))
    fund_assets_currency = str(supplied.get("fund_assets_currency") or "").upper()
    fund_assets_as_of = str(supplied.get("fund_assets_as_of") or "")
    if fund_assets is None:
        fund_assets = factsheet_assets
        fund_assets_currency = factsheet_currency
        fund_assets_as_of = document_as_of
    if (
        not math.isfinite(fund_assets)
        or fund_assets <= 0
        or not fund_assets_currency
        or not fund_assets_as_of
    ):
        raise ValueError(f"Invesco {ticker} factsheet metrics did not contain valid AUM")
    _iso_date(fund_assets_as_of)
    rows = [
        {
            "fund_ticker": ticker,
            "as_of": document_as_of,
            "ticker": "",
            "description": (
                f"Bloomberg Commodity Index {component_name} futures benchmark exposure; "
                "synthetic unfunded-swap ETF with no direct fund or counterparty hedge futures lots"
            ),
            "weight": f"{weight:.8f}%",
            "exposure_value": "",
            "market_value": "",
            "contracts": "",
            "contract_expiry": "",
            "fund_assets": fund_assets,
            "fund_assets_currency": fund_assets_currency,
            "fund_assets_as_of": fund_assets_as_of,
        }
        for _product, component_name, weight in parsed_components
    ]
    return document_as_of, rows, {
        **supplied,
        "fund_assets": fund_assets,
        "fund_assets_currency": fund_assets_currency,
        "fund_assets_as_of": fund_assets_as_of,
        "document_as_of": document_as_of,
        "factsheet_fund_assets": factsheet_assets,
        "factsheet_fund_assets_currency": factsheet_currency,
        "factsheet_fund_assets_as_of": document_as_of,
        "benchmark_ticker": "BCOMTR",
        "replication_type": "synthetic_unfunded_swap",
        "energy_weight_pct": energy_weight,
        "disclosed_energy_weight_pct": disclosed_energy_weight,
        "energy_weight_not_itemized_in_top_exposures_pct": max(
            0.0,
            energy_weight - disclosed_energy_weight,
        ),
        "direct_futures_lots": None,
        "counterparty_hedge_futures_lots": None,
    }


def normalize_invesco_ucits_factsheet(
    ticker: str,
    data: bytes,
    *,
    metrics: dict[str, Any] | None = None,
    expected_isin: str = "IE00BD6FTQ80",
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"Invesco {ticker} factsheet response was not a PDF")
    reader = PdfReader(io.BytesIO(data))
    if not reader.pages:
        raise ValueError(f"Invesco {ticker} factsheet contained no pages")
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return normalize_invesco_ucits_factsheet_text(
        ticker,
        text,
        metrics=metrics,
        expected_isin=expected_isin,
    )


def normalize_wisdomtree_factsheet_text(
    ticker: str,
    text: str,
    *,
    metrics: dict[str, Any] | None = None,
    fund: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    compact = " ".join(text.replace("ﬁ", "fi").split())
    date_match = re.search(r"Document\s+Date:\s*(\d{2}/\d{2}/\d{4})", compact, re.IGNORECASE)
    if not date_match:
        raise ValueError(f"WisdomTree {ticker} factsheet did not contain a document date")
    document_as_of = datetime.strptime(date_match.group(1), "%d/%m/%Y").date().isoformat()
    specification = dict(fund or {})
    required_markers = tuple(
        specification.get("factsheet_required_markers")
        or (
            "JE00B78CGV99",
            "BCOMCO4T",
            "Synthetic - fully funded collateralised swap",
        )
    )
    missing = [marker for marker in required_markers if marker.casefold() not in compact.casefold()]
    if missing:
        raise ValueError(
            f"WisdomTree {ticker} factsheet omitted required marker(s): {', '.join(missing)}"
        )
    supplied = dict(metrics or {})
    components = list(specification.get("synthetic_benchmark_components") or [])
    benchmark_name = str(
        specification.get("benchmark_or_strategy")
        or "Bloomberg Commodity Brent Crude Subindex 4W Total Return"
    )
    if not components:
        components = [
            {
                "product": "brent",
                "component_name": "Brent Crude Oil Benchmark Exposure",
                "weight_pct": 100.0,
            }
        ]
    component_total = sum(float(component.get("weight_pct") or 0.0) for component in components)
    if abs(component_total - 100.0) > 0.02:
        raise ValueError(
            f"WisdomTree {ticker} benchmark component weights sum to {component_total:.6f}, not 100"
        )
    components_as_of = str(specification.get("last_verified_benchmark_components_as_of") or "")
    provider_as_of = max(document_as_of, components_as_of)
    rows: list[dict[str, Any]] = []
    for component in components:
        product = str(component.get("product") or "unknown")
        component_name = str(
            component.get("component_name")
            or product.replace("_", " ").title()
        )
        weight = float(component.get("weight_pct") or 0.0)
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": "",
                "description": (
                    f"{benchmark_name} - {component_name} futures benchmark exposure; "
                    "synthetic collateralized-swap vehicle with no direct fund futures lot"
                ),
                "weight": f"{weight:.8f}%",
                "exposure_value": "",
                "market_value": "",
                "contracts": "",
                "contract_expiry": "",
                "fund_assets": supplied.get("fund_assets") or "",
                "fund_assets_currency": supplied.get("fund_assets_currency") or "",
                "fund_assets_as_of": supplied.get("fund_assets_as_of") or "",
            }
        )
    return provider_as_of, rows, {
        **supplied,
        "document_as_of": document_as_of,
        "benchmark_components_as_of": components_as_of or document_as_of,
        "benchmark_component_source_url": str(
            specification.get("benchmark_components_source_url")
            or specification.get("holdings_source_url")
            or ""
        ),
        "replication_type": "synthetic_fully_funded_collateralized_swap",
        "benchmark_weight_pct": component_total,
    }


def normalize_wisdomtree_factsheet(
    ticker: str,
    data: bytes,
    *,
    metrics: dict[str, Any] | None = None,
    fund: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"WisdomTree {ticker} factsheet response was not a PDF")
    reader = PdfReader(io.BytesIO(data))
    if not reader.pages:
        raise ValueError(f"WisdomTree {ticker} factsheet contained no pages")
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return normalize_wisdomtree_factsheet_text(ticker, text, metrics=metrics, fund=fund)


class _HtmlTablesParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.table_depth = 0
        self.current_table: list[list[str]] | None = None
        self.current_row: list[str] | None = None
        self.in_cell = False
        self.current_cell: list[str] = []
        self.tables: list[list[list[str]]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.table_depth += 1
            if self.table_depth == 1:
                self.current_table = []
        if self.table_depth == 1 and tag == "tr":
            self.current_row = []
        if self.table_depth == 1 and tag in {"th", "td"}:
            self.in_cell = True
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        if self.table_depth == 1 and tag in {"th", "td"} and self.in_cell:
            if self.current_row is not None:
                self.current_row.append(" ".join("".join(self.current_cell).split()))
            self.in_cell = False
            self.current_cell = []
        if self.table_depth == 1 and tag == "tr" and self.current_row is not None:
            if self.current_row:
                assert self.current_table is not None
                self.current_table.append(self.current_row)
            self.current_row = None
        if tag == "table" and self.table_depth:
            if self.table_depth == 1 and self.current_table:
                self.tables.append(self.current_table)
                self.current_table = None
            self.table_depth -= 1

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self.in_cell:
            self.current_cell.append(data)


def parse_first_trust_holdings(
    ticker: str,
    html: str,
) -> tuple[str, list[dict[str, Any]]]:
    page_parser = _HtmlTablesParser()
    page_parser.feed(html)
    as_of_match = re.search(
        r"Holdings\s+of\s+the\s+Fund\s+as\s+of\s+(\d{1,2}/\d{1,2}/\d{4})",
        " ".join(" ".join(page_parser.text).split()),
        re.IGNORECASE,
    )
    if not as_of_match:
        raise ValueError(f"First Trust {ticker} page did not contain a holdings as-of date")
    provider_as_of = datetime.strptime(as_of_match.group(1), "%m/%d/%Y").date().isoformat()

    # First Trust's page is itself nested inside a layout table. Isolate the
    # provider-labelled futures table so outer presentation markup cannot
    # collapse the holdings into one giant HTML cell.
    marker = html.find("HoldingsListing_lblFuturesSectionTitle")
    table_start = html.find("<table", marker)
    table_end = html.find("</table>", table_start)
    if marker < 0 or table_start < 0 or table_end < 0:
        raise ValueError(f"First Trust {ticker} page did not contain the futures table")
    parser = _HtmlTablesParser()
    parser.feed(html[table_start : table_end + len("</table>")])
    table = next(
        (
            candidate
            for candidate in parser.tables
            if candidate
            and {_header_key(value) for value in candidate[0]}
            >= {"security_name", "identifier", "classification", "shares_contracts", "notional_value", "weighting"}
        ),
        None,
    )
    if table is None:
        raise ValueError(f"First Trust {ticker} page did not contain the futures table")
    headers = [_header_key(value) for value in table[0]]
    parsed: list[dict[str, str]] = []
    for source_row in table[1:]:
        padded = source_row + [""] * max(0, len(headers) - len(source_row))
        parsed.append({key: padded[index].strip() for index, key in enumerate(headers) if key})
    fund_assets = _implied_fund_assets(
        parsed,
        weight_field="weighting",
        value_field="notional_value",
    )
    rows: list[dict[str, Any]] = []
    for item in parsed:
        rows.append(
            {
                "fund_ticker": ticker,
                "as_of": provider_as_of,
                "ticker": re.sub(r"\s+", "", item.get("identifier") or ""),
                "description": item.get("security_name") or "",
                "weight": item.get("weighting") or "",
                "exposure_value": item.get("notional_value") or "",
                "market_value": item.get("notional_value") or "",
                "contracts": item.get("shares_contracts") or "",
                "contract_expiry": "",
                "fund_assets": "" if fund_assets is None else fund_assets,
                "fund_assets_currency": "USD" if fund_assets is not None else "",
                "fund_assets_as_of": provider_as_of if fund_assets is not None else "",
            }
        )
    if not rows:
        raise ValueError(f"First Trust {ticker} page contained no futures holdings")
    return provider_as_of, rows


def _refresh_invesco_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_json_api"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or "")
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": str(fund.get("provider") or "Invesco"),
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not data_url:
                raise ValueError(f"{ticker} has no configured official holdings data URL")
            raw = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={
                    "Accept": "application/json",
                    "Origin": "https://www.invesco.com",
                    "Referer": source_url,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36 CompleteRollPull/2.4"
                    ),
                },
            )
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("Invesco holdings response was not a JSON object")
            provider_as_of, rows = normalize_invesco_holdings(ticker, payload)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"Invesco returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            lookthrough = bool(fund.get("holdings_lookthrough"))
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_json_api",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "holding_status": (
                        "observed_lookthrough_holding" if lookthrough else "observed_holdings"
                    ),
                    "quantity_basis": (
                        "net subsidiary look-through contract equivalents"
                        if lookthrough
                        else "reported futures contracts"
                    ),
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_json_api",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            live_error = f"{type(exc).__name__}: {exc}"
            cached = _recent_official_holdings_cache(
                output_dir,
                ticker=ticker,
                as_of=as_of,
            )
            if cached is None:
                record["status"] = "unavailable"
                record["error"] = live_error
                warnings.append(
                    f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
                )
            else:
                provider_as_of, rows, cached_metadata, cached_path = cached
                reusable_metadata = {
                    key: value
                    for key, value in cached_metadata.items()
                    if key not in {"provider_as_of", "source_url", "acquisition"}
                }
                path = _write_normalized_holdings(
                    output_dir,
                    ticker=ticker,
                    provider_as_of=provider_as_of,
                    acquisition="recent_official_cache",
                    source_url=source_url,
                    rows=rows,
                    metadata={
                        **reusable_metadata,
                        "live_refresh_error": live_error,
                        "cache_source_file": cached_path,
                        "cache_reused_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    },
                )
                relative = path.relative_to(output_dir.parent).as_posix()
                files.append(relative)
                record.update(
                    {
                        "status": "reused_recent_official_cache",
                        "live_refresh_error": live_error,
                        "cache_source_file": cached_path,
                        "normalized_file": relative,
                        "provider_as_of": provider_as_of,
                        "rows": len(rows),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                )
                warnings.append(
                    f"The live {ticker} endpoint was temporarily unavailable; reused the dated official "
                    f"{provider_as_of} snapshot from a prior local run."
                )
        records.append(record)
    return records, files, warnings


def _refresh_ishares_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_csv"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or "")
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": str(fund.get("provider") or "iShares"),
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not data_url:
                raise ValueError(f"{ticker} has no configured official holdings data URL")
            metrics: dict[str, Any] = {}
            try:
                page_text = _download_bytes_with_retry(
                    source_url,
                    timeout_seconds,
                    headers={"Accept": "text/html,application/xhtml+xml"},
                ).decode("utf-8", errors="replace")
                candidate_metrics = parse_ishares_fund_assets(ticker, page_text)
                if date.fromisoformat(candidate_metrics["fund_assets_as_of"]) <= as_of:
                    metrics = candidate_metrics
                else:
                    warnings.append(
                        f"The current {ticker} AUM date is later than the requested report date; AUM was omitted."
                    )
            except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
                warnings.append(
                    f"Could not refresh official {ticker} AUM ({type(exc).__name__}); holdings remain available."
                )
            raw = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={"Accept": "text/csv,text/plain,*/*", "Referer": source_url},
            )
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            provider_as_of, rows = normalize_ishares_holdings(ticker, text)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"iShares returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            for row in rows:
                row.update(metrics)
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_csv",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "holding_status": str(
                        fund.get("holding_status") or "observed_holdings_calculated_weight"
                    ),
                    "weight_basis": (
                        str(fund.get("weight_basis") or "")
                        or "Calculated as official futures notional divided by the total disclosed "
                        "book market value because the provider futures weight field is zero."
                    ),
                    **metrics,
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_csv",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    **metrics,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _refresh_kraneshares_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_csv_kraneshares"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    browser_headers = {
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36 CompleteRollPull/2.4"
        ),
    }
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": str(fund.get("provider") or "KraneShares"),
            "status": "pending",
            "source_url": source_url,
            "data_url": None,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            page_html = _download_bytes_with_retry(
                source_url,
                timeout_seconds,
                headers=browser_headers,
            ).decode("utf-8", errors="replace")
            data_url = kraneshares_holdings_url(
                ticker,
                page_html,
                source_url=source_url,
            )
            record["data_url"] = data_url
            raw = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={
                    "Accept": "text/csv,text/plain,*/*",
                    "Referer": source_url,
                    "User-Agent": browser_headers["User-Agent"],
                },
            )
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            provider_as_of, rows = normalize_kraneshares_holdings(ticker, text)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"KraneShares returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_csv_kraneshares",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "holding_status": "observed_holdings_calculated_weight",
                    "quantity_basis": "provider-reported signed futures lots",
                    "value_basis": "provider-reported signed futures notional",
                    "weight_basis": "signed futures notional divided by fund assets implied by official value/weight pairs",
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_csv",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            live_error = f"{type(exc).__name__}: {exc}"
            cached = _rewrite_recent_official_holdings_cache(
                output_dir,
                ticker=ticker,
                as_of=as_of,
                source_url=source_url,
                live_error=live_error,
            )
            if cached is None:
                record["status"] = "unavailable"
                record["error"] = live_error
                warnings.append(
                    f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
                )
            else:
                provider_as_of, relative, row_count, digest, cached_path = cached
                files.append(relative)
                record.update(
                    {
                        "status": "reused_recent_official_cache",
                        "live_refresh_error": live_error,
                        "cache_source_file": cached_path,
                        "normalized_file": relative,
                        "provider_as_of": provider_as_of,
                        "rows": row_count,
                        "sha256": digest,
                    }
                )
                warnings.append(
                    f"The live {ticker} endpoint was temporarily unavailable; reused the dated official "
                    f"{provider_as_of} snapshot from a prior local run."
                )
        records.append(record)
    return records, files, warnings


def _refresh_direxion_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_csv_direxion"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or "")
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": str(fund.get("provider") or "Direxion"),
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not data_url:
                raise ValueError(f"{ticker} has no configured official holdings data URL")
            raw = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={
                    "Accept": "text/csv,text/plain,*/*",
                    "Referer": source_url,
                },
            )
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252")
            provider_as_of, rows = normalize_direxion_holdings(ticker, text)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"Direxion returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_csv_direxion",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "holding_status": "observed_holdings_reported_notional",
                    "quantity_basis": "provider-reported futures lots",
                    "value_basis": "provider-reported futures notional",
                    "weight_basis": "provider-reported holdings percent",
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_csv",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            live_error = f"{type(exc).__name__}: {exc}"
            cached = _rewrite_recent_official_holdings_cache(
                output_dir,
                ticker=ticker,
                as_of=as_of,
                source_url=source_url,
                live_error=live_error,
            )
            if cached is None:
                record["status"] = "unavailable"
                record["error"] = live_error
                warnings.append(
                    f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
                )
            else:
                provider_as_of, relative, row_count, digest, cached_path = cached
                files.append(relative)
                record.update(
                    {
                        "status": "reused_recent_official_cache",
                        "live_refresh_error": live_error,
                        "cache_source_file": cached_path,
                        "normalized_file": relative,
                        "provider_as_of": provider_as_of,
                        "rows": row_count,
                        "sha256": digest,
                    }
                )
                warnings.append(
                    f"The live {ticker} endpoint was temporarily unavailable; reused the dated official "
                    f"{provider_as_of} snapshot from a prior local run."
                )
        records.append(record)
    return records, files, warnings


def _refresh_abrdn_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_json_api_abrdn"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or ABRDN_HOLDINGS_ENDPOINT)
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "abrdn",
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            page_html = _download_bytes_with_retry(
                source_url,
                timeout_seconds,
                headers={"Accept": "text/html,application/xhtml+xml"},
            ).decode("utf-8")
            request_body, metrics = parse_abrdn_fund_page(ticker, page_html)
            raw = _post_json_bytes_with_retry(
                data_url,
                request_body,
                timeout_seconds,
                headers={
                    "Origin": "https://www.aberdeeninvestments.com",
                    "Referer": source_url,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36 CompleteRollPull/2.4"
                    ),
                },
            )
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("abrdn holdings response was not a JSON object")
            provider_as_of, rows = normalize_abrdn_holdings(ticker, payload, metrics=metrics)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"abrdn returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_json_api_abrdn",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "holding_status": "observed_holdings",
                    "quantity_basis": "reported futures contracts",
                    "value_basis": "provider-reported futures market value",
                    **metrics,
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_json_api",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "fund_assets": metrics.get("fund_assets"),
                    "fund_assets_currency": metrics.get("fund_assets_currency"),
                    "fund_assets_as_of": metrics.get("fund_assets_as_of"),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (
            OSError,
            UnicodeDecodeError,
            ValueError,
            json.JSONDecodeError,
            urllib.error.URLError,
        ) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _month_end_candidates(as_of: date, count: int = 8) -> list[date]:
    year = as_of.year
    month = as_of.month
    result: list[date] = []
    while len(result) < count:
        candidate = date(year, month, calendar.monthrange(year, month)[1])
        if candidate <= as_of:
            result.append(candidate)
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return result


def _refresh_amundi_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_monthly_factsheet_pdf"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        isin = str(fund.get("isin") or "")
        templates = list(fund.get("holdings_data_url_templates") or AMUNDI_FACTSHEET_FALLBACK_TEMPLATES)
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "Amundi",
            "status": "pending",
            "source_url": source_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not isin:
                raise ValueError(f"{ticker} has no configured ISIN")
            data = b""
            data_url = ""
            last_error: Exception | None = None
            for candidate in _month_end_candidates(as_of):
                stamp = candidate.strftime("%Y%m%d")
                for template in templates:
                    candidate_url = str(template).format(isin=isin, date=stamp)
                    try:
                        data = _download_bytes(
                            candidate_url,
                            timeout_seconds,
                            headers={"Accept": "application/pdf"},
                            maximum_bytes=MAX_PUBLIC_DOCUMENT_BYTES,
                        )
                        if data.startswith(b"%PDF-"):
                            data_url = candidate_url
                            break
                    except (OSError, ValueError, urllib.error.URLError) as exc:
                        last_error = exc
                if data_url:
                    break
            if not data_url:
                raise ValueError(
                    f"no current official Amundi monthly factsheet was available ({last_error})"
                )
            provider_as_of, rows, metrics = normalize_amundi_factsheet(ticker, data)
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider factsheet {provider_as_of} is newer than requested report date {as_of.isoformat()}"
                )
            raw_path = output_dir / "documents" / f"{ticker}__{provider_as_of}__official_monthly_factsheet.pdf"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            temp = raw_path.with_suffix(".pdf.tmp")
            temp.write_bytes(data)
            temp.replace(raw_path)
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_monthly_factsheet_pdf",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "holding_status": "benchmark_component_weight_synthetic_replication",
                    "weight_basis": "current benchmark component weight published by Amundi",
                    "quantity_basis": "no direct fund futures lots; synthetic replication",
                    **metrics,
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_monthly_factsheet_pdf",
                    "data_url": data_url,
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    **metrics,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "raw_sha256": hashlib.sha256(data).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, PdfReadError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} factsheet; the report left that fund explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _refresh_wisdomtree_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_wisdomtree_factsheet_pdf"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or "")
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "WisdomTree",
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not data_url:
                raise ValueError(f"{ticker} has no configured official factsheet URL")
            data = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={"Accept": "application/pdf"},
                maximum_bytes=MAX_PUBLIC_DOCUMENT_BYTES,
            )
            metrics = {
                "fund_assets": _provider_float(fund.get("last_verified_fund_assets")),
                "fund_assets_currency": str(fund.get("last_verified_fund_assets_currency") or ""),
                "fund_assets_as_of": str(fund.get("last_verified_fund_assets_as_of") or ""),
                "aum_acquisition": "last_verified_official_product_page_snapshot",
            }
            try:
                page_text = _download_bytes_with_retry(
                    source_url,
                    timeout_seconds,
                    headers={"Accept": "text/html,application/xhtml+xml"},
                ).decode("utf-8", errors="replace")
                live_metrics = parse_wisdomtree_product_page(ticker, page_text)
                if date.fromisoformat(live_metrics["fund_assets_as_of"]) <= as_of:
                    metrics = {**live_metrics, "aum_acquisition": "official_product_page"}
            except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
                if metrics.get("fund_assets") is None or not metrics.get("fund_assets_as_of"):
                    metrics = {}
                    warnings.append(
                        f"Could not refresh official {ticker} AUM ({type(exc).__name__}); no AUM was inferred."
                    )
                else:
                    warnings.append(
                        f"The {ticker} product page blocked the automated AUM refresh; retained the dated "
                        f"official {metrics['fund_assets_as_of']} snapshot and refreshed the official factsheet."
                    )
            provider_as_of, rows, parsed_metrics = normalize_wisdomtree_factsheet(
                ticker,
                data,
                metrics=metrics,
                fund=fund,
            )
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider factsheet {provider_as_of} is newer than requested report date {as_of.isoformat()}"
                )
            raw_path = output_dir / "documents" / f"{ticker}__{provider_as_of}__official_factsheet.pdf"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            temp = raw_path.with_suffix(".pdf.tmp")
            temp.write_bytes(data)
            temp.replace(raw_path)
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_wisdomtree_factsheet_pdf",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "holding_status": "benchmark_component_weight_synthetic_replication",
                    "weight_basis": (
                        "Official benchmark component exposure; not a direct fund future. "
                        "A dated product-page snapshot is retained when the page blocks automation."
                    ),
                    "quantity_basis": "No direct fund or swap-counterparty futures lots disclosed",
                    **parsed_metrics,
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_wisdomtree_factsheet_pdf",
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    **parsed_metrics,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "raw_sha256": hashlib.sha256(data).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, PdfReadError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} factsheet; the report left that vehicle explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _refresh_invesco_ucits_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_invesco_ucits_factsheet_pdf"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        data_url = str(fund.get("holdings_data_url") or "")
        aum_url = str(fund.get("fund_assets_data_url") or "")
        swaps_url = str(fund.get("swap_counterparties_data_url") or "")
        expected_isin = str(fund.get("isin") or "")
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "Invesco",
            "status": "pending",
            "source_url": source_url,
            "data_url": data_url,
            "fund_assets_data_url": aum_url,
            "swap_counterparties_data_url": swaps_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            if not expected_isin:
                raise ValueError(f"{ticker} has no configured ISIN")
            if not data_url:
                raise ValueError(f"{ticker} has no configured official factsheet URL")
            data = _download_bytes_with_retry(
                data_url,
                timeout_seconds,
                headers={"Accept": "application/pdf"},
                maximum_bytes=MAX_PUBLIC_DOCUMENT_BYTES,
            )
            metrics: dict[str, Any] = {}
            fallback_assets_as_of = str(fund.get("last_verified_fund_assets_as_of") or "")
            try:
                if fallback_assets_as_of and date.fromisoformat(fallback_assets_as_of) <= as_of:
                    fallback_assets = _provider_float(fund.get("last_verified_fund_assets"))
                    if fallback_assets is not None:
                        metrics = {
                            "fund_assets": fallback_assets,
                            "fund_assets_currency": str(
                                fund.get("last_verified_fund_assets_currency") or ""
                            ),
                            "fund_assets_as_of": fallback_assets_as_of,
                            "aum_acquisition": "last_verified_official_invesco_key_stats_snapshot",
                        }
            except ValueError:
                metrics = {}
            raw_aum_file = ""
            aum_sha256 = ""
            if aum_url:
                try:
                    aum_data = _download_bytes_with_retry(
                        aum_url,
                        timeout_seconds,
                        headers={"Accept": "application/json"},
                    )
                    aum_payload = json.loads(aum_data.decode("utf-8"))
                    if not isinstance(aum_payload, dict):
                        raise ValueError(f"Invesco {ticker} key-stats response was not an object")
                    live_metrics = normalize_invesco_ucits_key_stats(
                        ticker,
                        aum_payload,
                        expected_isin=expected_isin,
                    )
                    if date.fromisoformat(live_metrics["fund_assets_as_of"]) > as_of:
                        raise ValueError(
                            f"key-stats date {live_metrics['fund_assets_as_of']} is newer than "
                            f"requested report date {as_of.isoformat()}"
                        )
                    metrics = live_metrics
                    raw_aum_path = (
                        output_dir
                        / "documents"
                        / f"{ticker}__{live_metrics['fund_assets_as_of']}__official_key_stats.json"
                    )
                    _atomic_json(raw_aum_path, aum_payload)
                    raw_aum_file = raw_aum_path.relative_to(output_dir.parent).as_posix()
                    aum_sha256 = hashlib.sha256(aum_data).hexdigest()
                except (
                    OSError,
                    UnicodeDecodeError,
                    ValueError,
                    urllib.error.URLError,
                ) as exc:
                    fallback_label = (
                        f"retained the dated official {metrics['fund_assets_as_of']} snapshot"
                        if metrics.get("fund_assets_as_of")
                        else "used AUM from the validated official factsheet"
                    )
                    warnings.append(
                        f"Could not refresh official {ticker} key stats ({type(exc).__name__}); "
                        f"{fallback_label}."
                    )
            swap_metrics: dict[str, Any] = {}
            raw_swaps_file = ""
            swaps_sha256 = ""
            if swaps_url:
                try:
                    swaps_data = _download_bytes_with_retry(
                        swaps_url,
                        timeout_seconds,
                        headers={"Accept": "application/json"},
                    )
                    swaps_payload = json.loads(swaps_data.decode("utf-8"))
                    if not isinstance(swaps_payload, dict):
                        raise ValueError(f"Invesco {ticker} swaps response was not an object")
                    swap_metrics = normalize_invesco_ucits_swap_counterparties(
                        ticker,
                        swaps_payload,
                        expected_isin=expected_isin,
                    )
                    if date.fromisoformat(swap_metrics["swap_effective_date"]) > as_of:
                        raise ValueError(
                            f"swaps date {swap_metrics['swap_effective_date']} is newer than "
                            f"requested report date {as_of.isoformat()}"
                        )
                    raw_swaps_path = (
                        output_dir
                        / "documents"
                        / f"{ticker}__{swap_metrics['swap_effective_date']}__official_swaps.json"
                    )
                    _atomic_json(raw_swaps_path, swaps_payload)
                    raw_swaps_file = raw_swaps_path.relative_to(output_dir.parent).as_posix()
                    swaps_sha256 = hashlib.sha256(swaps_data).hexdigest()
                except (
                    OSError,
                    UnicodeDecodeError,
                    ValueError,
                    urllib.error.URLError,
                ) as exc:
                    warnings.append(
                        f"Could not refresh official {ticker} swap counterparties "
                        f"({type(exc).__name__}); no counterparty allocation was inferred."
                    )
            provider_as_of, rows, parsed_metrics = normalize_invesco_ucits_factsheet(
                ticker,
                data,
                metrics=metrics,
                expected_isin=expected_isin,
            )
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider factsheet {provider_as_of} is newer than requested report date "
                    f"{as_of.isoformat()}"
                )
            raw_path = (
                output_dir
                / "documents"
                / f"{ticker}__{provider_as_of}__official_invesco_ucits_factsheet.pdf"
            )
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            temp = raw_path.with_suffix(".pdf.tmp")
            temp.write_bytes(data)
            temp.replace(raw_path)
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_invesco_ucits_factsheet_pdf",
                source_url=source_url,
                rows=rows,
                metadata={
                    "data_url": data_url,
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "raw_aum_file": raw_aum_file,
                    "raw_swaps_file": raw_swaps_file,
                    "holding_status": "benchmark_component_weight_synthetic_replication",
                    "weight_basis": (
                        "Current energy weights explicitly itemized in the official Invesco "
                        "factsheet top-exposures table; the unitemized energy remainder stays explicit"
                    ),
                    "quantity_basis": (
                        "No direct fund or swap-counterparty futures lots disclosed; none inferred"
                    ),
                    **parsed_metrics,
                    **swap_metrics,
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_invesco_ucits_factsheet_pdf",
                    "raw_file": raw_path.relative_to(output_dir.parent).as_posix(),
                    "raw_aum_file": raw_aum_file,
                    "raw_swaps_file": raw_swaps_file,
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    **parsed_metrics,
                    **swap_metrics,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "raw_sha256": hashlib.sha256(data).hexdigest(),
                    "aum_raw_sha256": aum_sha256,
                    "swaps_raw_sha256": swaps_sha256,
                }
            )
        except (
            OSError,
            UnicodeDecodeError,
            ValueError,
            PdfReadError,
            urllib.error.URLError,
        ) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} factsheet; the report left that vehicle "
                "explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _refresh_first_trust_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [
        fund
        for fund in funds
        if str(fund.get("holdings_acquisition")) == "official_public_html_first_trust"
    ]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": str(fund.get("provider") or "First Trust"),
            "status": "pending",
            "source_url": source_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            html = _download_bytes_with_retry(
                source_url,
                timeout_seconds,
                headers={"Accept": "text/html,application/xhtml+xml"},
            ).decode("utf-8")
            provider_as_of, rows = parse_first_trust_holdings(ticker, html)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"First Trust returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="official_public_html_first_trust",
                source_url=source_url,
                rows=rows,
                metadata={
                    "holding_status": "observed_holdings",
                    "quantity_basis": "reported futures contracts held through the fund subsidiary",
                },
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_html",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable."
            )
        records.append(record)
    return records, files, warnings


def _refresh_uscf_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [fund for fund in funds if str(fund.get("provider")) == "USCF"]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    try:
        token_script = _download_bytes(
            USCF_TOKEN_URL,
            timeout_seconds,
            headers={"Accept": "application/javascript", "Referer": USCF_HOLDINGS_PAGE},
        ).decode("utf-8")
        token = _parse_js_string(token_script, "token")
        api_base = _parse_js_string(token_script, "api_url_v2")
    except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
        warning = "Could not initialize the public USCF holdings API; USCF holdings were left explicit as unavailable."
        warnings.append(warning)
        for fund in selected:
            records.append(
                {
                    "ticker": fund["ticker"],
                    "provider": "USCF",
                    "status": "unavailable",
                    "source_url": fund["holdings_source_url"],
                    "error": f"{type(exc).__name__}: {exc}",
                    "normalized_file": None,
                    "provider_as_of": None,
                    "rows": 0,
                }
            )
        return records, files, warnings

    for fund in selected:
        ticker = str(fund["ticker"])
        endpoint = f"{api_base}holding/{ticker}/full"
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "USCF",
            "status": "pending",
            "source_url": str(fund["holdings_source_url"]),
            "api_endpoint": endpoint,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            raw = _download_bytes(
                endpoint,
                timeout_seconds,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {token}",
                    "Referer": str(fund["holdings_source_url"]),
                },
            )
            payload = json.loads(raw)
            if not isinstance(payload, list):
                raise ValueError("USCF holdings response was not a JSON array")
            provider_as_of, rows = normalize_uscf_holdings(ticker, payload)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"USCF returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="public_api",
                source_url=str(fund["holdings_source_url"]),
                rows=rows,
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_api",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable.")
        records.append(record)
    return records, files, warnings


def _refresh_proshares_holdings(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    selected = [fund for fund in funds if str(fund.get("provider")) == "ProShares"]
    records: list[dict[str, Any]] = []
    files: list[str] = []
    warnings: list[str] = []
    for fund in selected:
        ticker = str(fund["ticker"])
        source_url = str(fund["holdings_source_url"])
        record: dict[str, Any] = {
            "ticker": ticker,
            "provider": "ProShares",
            "status": "pending",
            "source_url": source_url,
            "normalized_file": None,
            "provider_as_of": None,
            "rows": 0,
        }
        try:
            html = _download_bytes(
                source_url,
                timeout_seconds,
                headers={"Accept": "text/html,application/xhtml+xml"},
            ).decode("utf-8")
            provider_as_of, rows = parse_proshares_holdings(ticker, html)
            rows = _filter_fund_exposures(fund, provider_as_of, rows)
            if not rows:
                raise ValueError(f"ProShares returned no configured energy holdings for {ticker}")
            if date.fromisoformat(provider_as_of) > as_of:
                raise ValueError(
                    f"provider holdings {provider_as_of} are newer than requested report date {as_of.isoformat()}"
                )
            path = _write_normalized_holdings(
                output_dir,
                ticker=ticker,
                provider_as_of=provider_as_of,
                acquisition="public_html",
                source_url=source_url,
                rows=rows,
            )
            relative = path.relative_to(output_dir.parent).as_posix()
            files.append(relative)
            record.update(
                {
                    "status": "fetched_official_public_html",
                    "normalized_file": relative,
                    "provider_as_of": provider_as_of,
                    "rows": len(rows),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
            record["status"] = "unavailable"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(f"Could not refresh official {ticker} holdings; the report left that fund explicit as unavailable.")
        records.append(record)
    return records, files, warnings


def normalize_uscf_roll_schedule(
    text: str,
    *,
    funds: list[dict[str, Any]],
    source_url: str,
) -> list[dict[str, Any]]:
    rows = list(csv.reader(io.StringIO(text)))
    header_index = next(
        (
            index
            for index, row in enumerate(rows[:20])
            if {_header_key(value) for value in row} >= {"fund", "roll_begin", "roll_end"}
        ),
        None,
    )
    if header_index is None:
        raise ValueError("USCF roll CSV did not contain the expected header")
    known = {str(fund["ticker"]): fund for fund in funds}
    result: list[dict[str, Any]] = []
    for row in rows[header_index + 1 :]:
        padded = row + [""] * max(0, 3 - len(row))
        ticker, begin_raw, end_raw = (value.strip() for value in padded[:3])
        if ticker not in known or not begin_raw:
            continue
        try:
            begin = datetime.strptime(begin_raw, "%d-%b-%y").date().isoformat()
            end = datetime.strptime(end_raw, "%d-%b-%y").date().isoformat() if end_raw else ""
        except ValueError as exc:
            raise ValueError(f"invalid USCF roll date row: {padded[:3]}") from exc
        exposures = [str(value) for value in known[ticker].get("exposure") or []]
        products = exposures or ["unknown"]
        is_fund_window = len(products) > 1
        for product in products:
            result.append(
                {
                    "fund_ticker": ticker,
                    "product": product,
                    "roll_date": begin if not end else "",
                    "roll_start": begin if end else "",
                    "roll_end": end,
                    "from_contract": "",
                    "to_contract": "",
                    "status": (
                        "provider_announced_fund_window" if is_fund_window else "provider_announced"
                    ),
                    "source_url": source_url,
                    "notes": (
                        "Official USCF fund-level projected roll/rebalance window; current holdings identify "
                        "the book but the provider calendar does not announce a destination contract."
                        if is_fund_window
                        else "Official USCF projected roll/rebalance date; subject to provider change."
                    ),
                }
            )
    if not result:
        raise ValueError("USCF roll CSV contained no configured fund schedules")
    return result


def _refresh_uscf_roll_schedule(
    funds: list[dict[str, Any]],
    output_dir: Path,
    *,
    as_of: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    url = USCF_ROLL_URL_TEMPLATE.format(year=as_of.year)
    record: dict[str, Any] = {
        "provider": "USCF",
        "year": as_of.year,
        "status": "pending",
        "source_url": url,
        "normalized_file": None,
        "rows": 0,
    }
    warnings: list[str] = []
    files: list[str] = []
    try:
        raw = _download_bytes(
            url,
            timeout_seconds,
            headers={"Accept": "text/csv,text/plain,*/*"},
        )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        rows = normalize_uscf_roll_schedule(text, funds=funds, source_url=url)
        path = output_dir / "roll_schedules" / f"USCF__{as_of.year}-01-01__public_roll_schedule.csv"
        _atomic_csv(path, NORMALIZED_ROLL_FIELDS, rows)
        _atomic_json(
            path.with_suffix(path.suffix + ".meta.json"),
            {
                "provider_as_of": f"{as_of.year}-01-01",
                "source_url": url,
                "acquisition": "official_public_csv",
            },
        )
        relative = path.relative_to(output_dir.parent).as_posix()
        files.append(relative)
        record.update(
            {
                "status": "fetched_official_public_csv",
                "normalized_file": relative,
                "rows": len(rows),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError) as exc:
        record["status"] = "unavailable"
        record["error"] = f"{type(exc).__name__}: {exc}"
        warnings.append(
            f"Could not refresh the official USCF {as_of.year} roll-date CSV; USCF announced dates were left unavailable."
        )
    return [record], files, warnings


def refresh_public_documents(
    root: Path,
    output_dir: Path,
    *,
    as_of: date,
    network_enabled: bool,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    document_records: list[dict[str, Any]] = []
    warnings: list[str] = []
    for document in configured_public_documents(root):
        record: dict[str, Any] = {
            **document,
            "status": "demo_network_skipped" if not network_enabled else "pending",
            "retrieved_at": None,
            "file": None,
            "bytes": None,
            "sha256": None,
            "pages": None,
            "mentions_as_of_year": None,
        }
        if not network_enabled:
            document_records.append(record)
            continue
        try:
            data = _download_pdf(document["url"], timeout_seconds)
            reader = PdfReader(io.BytesIO(data))
            if not reader.pages:
                raise ValueError("public source PDF contained no pages")
            extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
            destination = output_dir / "documents" / _safe_filename(document["name"], document["url"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            temp = destination.with_suffix(".pdf.tmp")
            temp.write_bytes(data)
            temp.replace(destination)
            record.update(
                {
                    "status": "fetched_official_public_pdf",
                    "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "file": destination.relative_to(output_dir.parent).as_posix(),
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "pages": len(reader.pages),
                    "mentions_as_of_year": str(as_of.year) in extracted,
                }
            )
            if document.get("requires_as_of_year") and not record["mentions_as_of_year"]:
                warnings.append(
                    f"{document['name']} was fetched but does not mention {as_of.year}; annual configuration review is required."
                )
        except (OSError, PdfReadError, ValueError, urllib.error.URLError) as exc:
            record["status"] = "unavailable_using_bundled_verified_config"
            record["error"] = f"{type(exc).__name__}: {exc}"
            warnings.append(
                f"Could not refresh {document['name']}; the report used the bundled verified configuration."
            )
        document_records.append(record)

    funds = _load_funds(root)
    provider_holdings: list[dict[str, Any]] = []
    provider_roll_schedules: list[dict[str, Any]] = []
    holding_files: list[str] = []
    roll_files: list[str] = []
    if network_enabled:
        uscf_records, uscf_files, uscf_warnings = _refresh_uscf_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        proshares_records, proshares_files, proshares_warnings = _refresh_proshares_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        invesco_records, invesco_files, invesco_warnings = _refresh_invesco_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        ishares_records, ishares_files, ishares_warnings = _refresh_ishares_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        kraneshares_records, kraneshares_files, kraneshares_warnings = _refresh_kraneshares_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        direxion_records, direxion_files, direxion_warnings = _refresh_direxion_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        abrdn_records, abrdn_files, abrdn_warnings = _refresh_abrdn_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        amundi_records, amundi_files, amundi_warnings = _refresh_amundi_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        wisdomtree_records, wisdomtree_files, wisdomtree_warnings = _refresh_wisdomtree_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        invesco_ucits_records, invesco_ucits_files, invesco_ucits_warnings = (
            _refresh_invesco_ucits_holdings(
                funds,
                output_dir,
                as_of=as_of,
                timeout_seconds=timeout_seconds,
            )
        )
        first_trust_records, first_trust_files, first_trust_warnings = _refresh_first_trust_holdings(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        roll_records, refreshed_roll_files, roll_warnings = _refresh_uscf_roll_schedule(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        provider_holdings.extend(
            [
                *uscf_records,
                *proshares_records,
                *invesco_records,
                *ishares_records,
                *kraneshares_records,
                *direxion_records,
                *abrdn_records,
                *amundi_records,
                *wisdomtree_records,
                *invesco_ucits_records,
                *first_trust_records,
            ]
        )
        provider_roll_schedules.extend(roll_records)
        holding_files.extend(
            [
                *uscf_files,
                *proshares_files,
                *invesco_files,
                *ishares_files,
                *kraneshares_files,
                *direxion_files,
                *abrdn_files,
                *amundi_files,
                *wisdomtree_files,
                *invesco_ucits_files,
                *first_trust_files,
            ]
        )
        roll_files.extend(refreshed_roll_files)
        warnings.extend(
            [
                *uscf_warnings,
                *proshares_warnings,
                *invesco_warnings,
                *ishares_warnings,
                *kraneshares_warnings,
                *direxion_warnings,
                *abrdn_warnings,
                *amundi_warnings,
                *wisdomtree_warnings,
                *invesco_ucits_warnings,
                *first_trust_warnings,
                *roll_warnings,
            ]
        )
    else:
        for fund in funds:
            if str(fund.get("holdings_acquisition")) in {
                "official_public_api",
                "official_public_html",
                "official_public_json_api",
                "official_public_csv",
                "official_public_html_first_trust",
                "official_public_json_api_abrdn",
                "official_public_csv_kraneshares",
                "official_public_csv_direxion",
                "official_monthly_factsheet_pdf",
                "official_wisdomtree_factsheet_pdf",
                "official_invesco_ucits_factsheet_pdf",
            }:
                provider_holdings.append(
                    {
                        "ticker": fund["ticker"],
                        "provider": fund["provider"],
                        "status": "demo_network_skipped",
                        "source_url": fund["holdings_source_url"],
                        "normalized_file": None,
                        "provider_as_of": None,
                        "rows": 0,
                    }
                )
        provider_roll_schedules.append(
            {
                "provider": "USCF",
                "year": as_of.year,
                "status": "demo_network_skipped",
                "source_url": USCF_ROLL_URL_TEMPLATE.format(year=as_of.year),
                "normalized_file": None,
                "rows": 0,
            }
        )

    recorded_tickers = {
        str(record.get("ticker") or "")
        for record in provider_holdings
        if str(record.get("ticker") or "")
    }
    for fund in funds:
        ticker = str(fund.get("ticker") or "")
        if not ticker or ticker in recorded_tickers:
            continue
        provider_holdings.append(
            {
                "ticker": ticker,
                "provider": str(fund.get("provider") or ""),
                "status": "unsupported_live_connector",
                "source_url": str(fund.get("holdings_source_url") or ""),
                "normalized_file": None,
                "provider_as_of": None,
                "rows": 0,
                "note": (
                    "The fund remains in the ranked evidence universe, but no verified "
                    "unrestricted current-holdings connector is configured."
                ),
            }
        )

    payload = {
        "schema_version": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "network_enabled": network_enabled,
        "documents": document_records,
        "provider_holdings": provider_holdings,
        "provider_roll_schedules": provider_roll_schedules,
        "normalized_holdings_files": sorted(holding_files),
        "normalized_roll_schedule_files": sorted(roll_files),
        "warnings": warnings,
    }
    status_path = output_dir / "public_source_status.json"
    _atomic_json(status_path, payload)
    payload["status_path"] = str(status_path)
    return payload
