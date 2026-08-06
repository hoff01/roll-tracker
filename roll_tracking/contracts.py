from __future__ import annotations

import re
from datetime import date


MONTH_CODES = {
    "F": 1,
    "G": 2,
    "H": 3,
    "J": 4,
    "K": 5,
    "M": 6,
    "N": 7,
    "Q": 8,
    "U": 9,
    "V": 10,
    "X": 11,
    "Z": 12,
}
MONTH_TO_CODE = {month: code for code, month in MONTH_CODES.items()}
MONTH_NAMES = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}

ROOT_PRODUCTS = {
    "CL": "wti",
    "CO": "brent",
    "LCO": "brent",
    "BRN": "brent",
    "B": "brent",
    "HO": "ulsd",
    "RB": "rbob",
    "XB": "rbob",
    "QS": "gasoil",
    "GO": "gasoil",
    "G": "gasoil",
    "LGO": "gasoil",
    "NG": "natural_gas",
}
PRODUCT_ROOTS = {
    "wti": "CL",
    "brent": "LCO",
    "ulsd": "HO",
    "rbob": "RB",
    "gasoil": "LGO",
    "natural_gas": "NG",
}

CONTRACT_RE = re.compile(r"\b([A-Z]{1,4})([FGHJKMNQUVXZ])(\d{1,4})\b", re.IGNORECASE)
NAMED_MONTH_RE = re.compile(
    r"\b(JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|"
    r"JUL(?:Y)?|AUG(?:UST)?|SEP(?:TEMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
    r"[\s/_-]*(\d{2,4})\b",
    re.IGNORECASE,
)


def _normalize_year(raw: str, reference_year: int) -> int:
    if len(raw) == 4:
        return int(raw)
    if len(raw) == 2:
        return 2000 + int(raw)
    candidate = (reference_year // 10) * 10 + int(raw)
    if candidate < reference_year - 5:
        candidate += 10
    elif candidate > reference_year + 5:
        candidate -= 10
    return candidate


def infer_product(root: str = "", description: str = "") -> str:
    normalized_root = root.upper().strip()
    if normalized_root in ROOT_PRODUCTS:
        return ROOT_PRODUCTS[normalized_root]
    text = description.upper()
    if "BRENT" in text:
        return "brent"
    if "GASOIL" in text or "GAS OIL" in text:
        return "gasoil"
    if "RBOB" in text or "GASOLINE" in text:
        return "rbob"
    if "HEATING OIL" in text or "ULSD" in text or "ULTRA LOW SUL" in text:
        return "ulsd"
    if "NATURAL GAS" in text or "HENRY HUB" in text:
        return "natural_gas"
    if "WTI" in text or "CRUDE OIL" in text:
        return "wti"
    return "unknown"


def parse_contract(
    value: str,
    *,
    description: str = "",
    reference_year: int | None = None,
) -> tuple[str, str, str, str]:
    """Return normalized code, root, YYYY-MM contract month, and product."""
    reference_year = reference_year or date.today().year
    # A provider description such as "WTI CRUDE FUTURE NOV26" can itself
    # look like a futures code (NOV26 -> root NO, month V). Prefer the actual
    # security-ticker field before examining natural-language descriptions.
    value_matches = list(CONTRACT_RE.finditer(value.upper()))
    if value_matches:
        match = value_matches[-1]
        root, month_code, raw_year = match.groups()
        root = root.upper()
        month_code = month_code.upper()
        year = _normalize_year(raw_year, reference_year)
        month = MONTH_CODES[month_code]
        code = f"{root}{month_code}{year % 100:02d}"
        return code, root, f"{year:04d}-{month:02d}", infer_product(root, description)

    description_matches = [
        match
        for match in CONTRACT_RE.finditer(description.upper())
        if match.group(1).upper() in ROOT_PRODUCTS
    ]
    if description_matches:
        match = description_matches[-1]
        root, month_code, raw_year = match.groups()
        root = root.upper()
        month_code = month_code.upper()
        year = _normalize_year(raw_year, reference_year)
        month = MONTH_CODES[month_code]
        code = f"{root}{month_code}{year % 100:02d}"
        return code, root, f"{year:04d}-{month:02d}", infer_product(root, description)

    product = infer_product(description=description)
    named = NAMED_MONTH_RE.search(description.upper())
    if named and product in PRODUCT_ROOTS:
        month_text, raw_year = named.groups()
        month = MONTH_NAMES[month_text[:3]]
        year = _normalize_year(raw_year, reference_year)
        root = PRODUCT_ROOTS[product]
        code = f"{root}{MONTH_TO_CODE[month]}{year % 100:02d}"
        return code, root, f"{year:04d}-{month:02d}", product

    return "", "", "", product


def format_contract(product: str, year: int, month: int) -> str:
    root = PRODUCT_ROOTS.get(product, "")
    month_code = MONTH_TO_CODE.get(month, "")
    if not root or not month_code:
        return ""
    return f"{root}{month_code}{year % 100:02d}"


def shift_contract_code(
    value: str,
    months: int,
    *,
    reference_year: int | None = None,
) -> str:
    code, root, contract_month, _product = parse_contract(
        value,
        reference_year=reference_year,
    )
    if not code or not root or not contract_month:
        return ""
    year, month = (int(part) for part in contract_month.split("-"))
    absolute_month = year * 12 + (month - 1) + months
    shifted_year, zero_based_month = divmod(absolute_month, 12)
    return f"{root}{MONTH_TO_CODE[zero_based_month + 1]}{shifted_year % 100:02d}"


def looks_like_futures(description: str, contract_code: str) -> bool:
    if contract_code:
        return True
    text = description.upper()
    return "FUTURE" in text or "FUTURES" in text
