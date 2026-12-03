"""Fund-by-fund energy allocation tables from normalized public disclosures."""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from html import escape
from pathlib import Path

from typing import Iterable
from urllib.parse import urlsplit


def _table(headers: tuple[str, ...], rows: Iterable[tuple], empty: str) -> str:
    def cell(value: object) -> str:
        if isinstance(value, tuple):
            label, url = value
            if urlsplit(url).scheme in {"https", "http"}:
                return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'
            return escape(label)
        return escape(str(value))

    body = "".join(
        "<tr>" + "".join(f"<td>{cell(value)}</td>" for value in row) + "</tr>"
        for row in rows
    )
    if not body:
        return f"<p>{escape(empty)}</p>"
    head = "".join(f'<th scope="col">{escape(col)}</th>' for col in headers)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

MARKETS = {"ulsd": "HO / ULSD", "gasoil": "ICE gasoil", "brent": "Brent", "wti": "WTI",
           "rbob": "RBOB", "natural_gas": "Natural gas"}
SINGLE = {"USO", "BNO", "UGA", "UNG", "DBO", "BRNT", "HEAT", "UGAS"}
LADDER = {"USL", "UNL"}


def pct(value):
    return "Unavailable" if value is None else f"{value:,.2f}%"


def date_span(start, end):
    return start if end == start else f"{start} – {end}"


def calendar(fund, schedule, as_of):
    cutoff = (date.fromisoformat(as_of) + timedelta(days=35)).isoformat()
    index = fund["evidence"]["index_id"]
    upcoming = {}
    for row in schedule:
        if row["fund_ticker"] != fund["ticker"] and not (
            index and not row["fund_ticker"] and row["index_id"] == index
        ):
            continue
        start = row["roll_start"] or row["roll_date"]
        end = row["roll_end"] or row["roll_date"]
        if not start or not end or end < as_of or start > cutoff or row["product"] not in MARKETS:
            continue
        key = (row["product"], row["sleeve"])
        if key not in upcoming or start < upcoming[key][0]:
            upcoming[key] = (start, end, row)
    return list(upcoming.values())


def current_rows(fund, extra):
    ticker = fund["ticker"]
    rows = []
    for h in fund["latest_holdings"]:
        product = h["product"]
        label = h["contract_code"] or h["description"]
        weight = h["provider_weight_pct"]
        if product not in MARKETS and h["status"] != "observed_index_future_overlay":
            continue
        basis = "Issuer holding weight"
        if h["status"] == "benchmark_component_weight_synthetic_replication":
            basis = "Benchmark composition"
            label = "Index component"
        elif h["status"] == "observed_index_future_overlay":
            basis = "Index future exposure"
        elif h["status"] == "observed_swap_holding":
            basis = "Swap exposure"
        elif h["status"] == "observed_holdings_calculated_weight":
            basis = "Tracker-calculated exposure weight"
        elif h["status"] == "observed_holdings_reported_notional":
            basis = "Reported notional / NAV"
        elif ticker == "PDBC":
            basis = "Subsidiary disclosure weight"
        if weight == 0 and h["contracts"] and not h["exposure_value"]:
            weight = None
        nav = None
        if (h["exposure_value"] and h["fund_assets"] and
                h["fund_assets_as_of"] == h["as_of"] and h["fund_assets_currency"] == "USD"):
            nav = 100 * h["exposure_value"] / h["fund_assets"]
        if ticker == "CRUD" and h["description"]:
            label = h["description"].split(" - ")[-1].split(" futures benchmark")[0]
        rows.append((product, label, h["as_of"], weight, basis, nav))
    if "rows" in extra:
        rows = [(*row, None) for row in extra["rows"]]
    return sorted(rows, key=lambda r: list(MARKETS).index(r[0]) if r[0] in MARKETS else -1)


def target(fund, product, annual, label, events):
    ticker = fund["ticker"]
    if product in annual.get("weights", {}):
        return pct(annual["weights"][product]) + " " + annual["basis"]
    if product not in MARKETS:
        return "Instrument allocation undisclosed"
    if ticker in SINGLE:
        return "100% of commodity benchmark"
    if ticker in LADDER:
        if any(e["from_contract"] == label and e["to_contract"] != label for _, _, e in events):
            return "0% after exit"
        return "8.33% per retained / incoming tenor"
    if ticker in {"SCO", "UCO"} and "SWAP" in label:
        return "Counterparty allocation undisclosed"
    if ticker in {"SCO", "UCO", "CRUD"}:
        return "33.33% per index sleeve"
    if ticker in {"USCI", "SDCI"}:
        return "7.14% if selected, 0% otherwise"
    for w in fund["index_target_weights"]:
        if w["product"] == product and w["status"] == "official_methodology_target_weight":
            return pct(w["target_weight_pct"]) + " of benchmark"
    return "Unpublished / unverified"


def end_mix(ticker, row):
    old, new = row["from_contract"], row["to_contract"]
    if not new:
        return f"{old} → pending" if old else "Selection pending"
    if old == new:
        return f"Keep {new} · 100% of sleeve"
    if ticker in LADDER:
        return f"{old} 0% → {new} 8.33% of benchmark"
    return f"{old or 'Outgoing'} 0% → {new} 100% of sleeve"


def allocation_section(data: Path, root: Path):
    feed = json.loads((data / "pace_of_roll_index_feed.json").read_text(encoding="utf-8"))
    with (data / "roll_schedule.csv").open(encoding="utf-8-sig", newline="") as source:
        schedule = list(csv.DictReader(source))
    as_of = feed["as_of"]
    # A dated observation applies only to its own edition. Annual targets have an independent life.
    folder = root / "config" / "allocation_editions"
    edition = {}
    targets = {}
    for path in sorted(folder.glob("*.json")):
        if path.stem > as_of:
            break
        stored = json.loads(path.read_text(encoding="utf-8"))
        if path.stem == as_of:
            edition = stored
        for symbol, entry in stored.get("funds", {}).items():
            reference = stored.get("annual", {}).get(entry.get("annual"))
            if reference and as_of <= reference["valid_through"]:
                targets[symbol] = reference
    sections = []
    menu = []
    quick_rows = []
    for f in sorted(feed["funds"], key=lambda e: e["ticker"]):
        ticker = f["ticker"]
        extra = edition.get("funds", {}).get(ticker, {})
        annual = targets.get(ticker, {})
        events = calendar(f, schedule, as_of)
        if extra.get("supersede_roll_events"):
            events = []
        holdings = current_rows(f, extra)
        seen = {r[0] for r in holdings}
        for product in annual.get("weights", {}):
            if product not in seen:
                holdings.append((product, "Component weight unavailable", "—", None, "Benchmark", None))
        timing = extra.get("timing") or " · ".join(sorted({date_span(a,b) for a,b,_ in events}))
        timing = timing or "Manager discretion / no verified date"
        source_links = [("Fund disclosure", f["holdings_source_url"]), ("Methodology / dates", f["roll_source_url"])]
        source_links += [("Roll calendar", u) for u in dict.fromkeys(e["source_url"] for _,_,e in events)]
        source_links += [("Additional source", u) for u in extra.get("sources", [])]
        if annual:
            source_links.append(("Annual weights", annual["url"]))
        note = extra.get("note") or f["roll_policy"]
        windows = []
        for a,b,e in events:
            windows.append((MARKETS[e["product"]], e["sleeve"].replace("_", " "),
                            end_mix(ticker,e),date_span(a,b),
                            "Provider dates · mapped contracts" if e["status"].startswith("provider") else "Index calendar"))
        current = [(MARKETS.get(p, p if p != "unknown" else "Index future"), label, dt, pct(w), basis,
                    pct(nav) if nav is not None else "—",extra.get("allocation_target_override") or target(f,p,annual,label,events)) for p,label,dt,w,basis,nav in holdings]
        sources = " · ".join(f'<a href="{escape(u, quote=True)}">{escape(label)}</a>'
                             for label,u in {u:(l,u) for l,u in source_links if u}.values())
        title = f'<h3 id="fund-{escape(ticker)}">{escape(ticker)} · {escape(f["name"])}</h3>'
        blocks = [title, f'<p>{escape(f["benchmark_or_strategy"])}</p>',
                  f'<p><b>Next roll or sizing review</b> &nbsp;{escape(timing)}</p>']
        if annual:
            blocks.append(f'<p><b>Allocation reset</b> &nbsp;{escape(annual["when"])}</p>')
        if note:
            blocks.append(f'<p>{escape(note)}</p>')
        blocks.append(_table(("Market","Instrument","Observation","Current %","Weight basis",
                              "Notional / same-day fund NAV","Allocation target"),current,
                             "A current energy weight could not be verified. Future target percentages are undisclosed."))
        if windows:
            blocks.append(_table(("Market","Benchmark sleeve","Post-roll contract mix","Estimated window","Date basis"),
                                 windows,""))
        blocks.append(f'<p class="sources">{sources} · <a href="#by-fund">All funds ↑</a></p>')
        distillates = []
        for product in ("ulsd", "gasoil"):
            lines = [r for r in holdings if r[0] == product and r[3] is not None]
            distillates.append(" / ".join(pct(r[3]) for r in lines) if lines else "—")
        if any(value != "—" for value in distillates):
            ho_target = extra.get("allocation_target_override") or target(f, "ulsd", annual, "", events) if any(r[0] == "ulsd" for r in holdings) else "—"
            go_target = extra.get("allocation_target_override") or target(f, "gasoil", annual, "", events) if any(r[0] == "gasoil" for r in holdings) else "—"
            brief_timing = timing.split(". ")[0]
            quick_rows.append((ticker, *distillates, ho_target, go_target, brief_timing))
        sections.append('<article>' + ''.join(blocks) + '</article>')
        menu.append(f'<a href="#fund-{escape(ticker)}">{escape(ticker)}</a>')
    return (f'<section id="by-fund"><h2>Fund allocations and roll dates</h2><p>{len(menu)} funds and products. '
            'Compare dated energy holdings with the next published allocation target. A sleeve is the part of an index assigned to a particular commodity or tenor. '
            'A switch to 100% of a sleeve transfers that exposure to the incoming month. Fund NAV weights can still drift with prices, flows and leverage. '
            'The NAV column requires same-day notional and assets. A dash means that comparison was unavailable. Negative exposure is short. '
            'Synthetic products show benchmark composition when the issuer discloses it. All dates are estimates unless identified as provider dates.</p>'
            '<nav>' + ' '.join(menu) + '</nav><h3>Distillate allocations at a glance</h3>'
            '<p>Current percentages follow the disclosure basis and date listed under each ticker. '
            'The target columns show commodity allocations. Each fund entry gives the effective date and the contract roll separately.</p>'
            + _table(("Fund", "Current HO", "Current gasoil", "HO target", "Gasoil target", "Next review / roll"), quick_rows, "")
            + ''.join(sections) + '</section>')
