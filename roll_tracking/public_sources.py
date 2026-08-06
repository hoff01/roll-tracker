from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import urllib.error
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pypdf import PdfReader
from pypdf.errors import PdfReadError


MAX_PUBLIC_DOCUMENT_BYTES = 30 * 1024 * 1024
MAX_PUBLIC_DATA_BYTES = 8 * 1024 * 1024
USER_AGENT = "CompleteRollPull/2.0 public-provider-refresh"
USCF_TOKEN_URL = (
    "https://www.uscfinvestments.com/site-template/assets/javascript/api_key.php"
)
USCF_HOLDINGS_PAGE = "https://www.uscfinvestments.com/holdings/uso"
USCF_ROLL_URL_TEMPLATE = (
    "https://secure.alpsinc.com/MarketingAPI/api/v1/Content/uscfinvestments/"
    "uscf-rolldates-commodities-{year}.csv"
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


def configured_public_documents(root: Path) -> list[dict[str, str]]:
    documents: dict[str, dict[str, str]] = {}
    methodologies = _load_json(root / "config" / "index_methodologies.json")
    for index in methodologies.get("indexes") or []:
        url = str(index.get("source_url") or "")
        if urlparse(url).path.lower().endswith(".pdf"):
            documents[url] = {
                "name": f"{index.get('name') or index.get('id')} methodology",
                "purpose": "roll methodology and designated-contract calendar",
                "url": url,
            }
    weights = _load_json(root / "config" / "index_weights.json")
    for weight_set in weights.get("weight_sets") or []:
        url = str(weight_set.get("source_url") or "")
        if urlparse(url).path.lower().endswith(".pdf"):
            documents[url] = {
                "name": f"{weight_set.get('index_name') or weight_set.get('index_id')} "
                f"{weight_set.get('weight_year')} weights",
                "purpose": "annual index target weights",
                "url": url,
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
) -> Path:
    path = output_dir / "holdings" / f"{ticker}__{provider_as_of}__{acquisition}.csv"
    _atomic_csv(path, NORMALIZED_HOLDING_FIELDS, rows)
    _atomic_json(
        path.with_suffix(path.suffix + ".meta.json"),
        {
            "provider_as_of": provider_as_of,
            "source_url": source_url,
            "acquisition": acquisition,
        },
    )
    return path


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

    @staticmethod
    def _attrs(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {key.casefold(): str(value or "") for key, value in attrs}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = self._attrs(attrs)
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
            }
        )
    if not rows:
        raise ValueError(f"ProShares {ticker} page contained no futures or swap holdings")
    return provider_as_of, rows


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
        exposures = list(known[ticker].get("exposure") or [])
        product = str(exposures[0]) if len(exposures) == 1 else "unknown"
        result.append(
            {
                "fund_ticker": ticker,
                "product": product,
                "roll_date": begin if not end else "",
                "roll_start": begin if end else "",
                "roll_end": end,
                "from_contract": "",
                "to_contract": "",
                "status": "provider_announced",
                "source_url": source_url,
                "notes": "Official USCF projected roll/rebalance date; subject to provider change.",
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
            if not record["mentions_as_of_year"]:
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
        roll_records, refreshed_roll_files, roll_warnings = _refresh_uscf_roll_schedule(
            funds,
            output_dir,
            as_of=as_of,
            timeout_seconds=timeout_seconds,
        )
        provider_holdings.extend([*uscf_records, *proshares_records])
        provider_roll_schedules.extend(roll_records)
        holding_files.extend([*uscf_files, *proshares_files])
        roll_files.extend(refreshed_roll_files)
        warnings.extend([*uscf_warnings, *proshares_warnings, *roll_warnings])
    else:
        for fund in funds:
            if str(fund.get("provider")) in {"USCF", "ProShares"}:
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
