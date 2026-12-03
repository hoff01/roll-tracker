"""A standalone public-source view of fund inventories and scheduled futures rolls."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path

from .fund_allocations import _table, allocation_section
from .lots import nearest_lot
from .models import DIRECT_HOLDING_STATUSES
from .pipeline import _write_json, build
from .public_sources import refresh_public_documents
from .rebalance_view import rebalance_section
from .reporting import ROLL_FOCUS_LABELS, RollIntelligenceReport, build_roll_intelligence

PRODUCTS = ("ulsd", "gasoil", "wti", "brent", "rbob", "natural_gas")
DISTILLATE_INDEXES = {
    "BEMEWTR": "Bloomberg Energy & Metals Equal-Weighted",
    "DBIQ_OY_ENERGY": "DBIQ Optimum Yield Energy",
    "SPGSCI": "S&P GSCI",
    "SPGSCI_DR": "S&P GSCI Dynamic Roll",
    "BCOM": "Bloomberg Commodity Index",
    "BCOMF3": "Bloomberg Commodity Index 3 Month Forward",
}


def render_positions(report: RollIntelligenceReport, *, fund_section: str = "", selling_section: str = "") -> str:
    funds = {fund.ticker: fund for fund in report.funds}
    ranks = {fund.ticker: fund.rank for fund in report.top_crude_funds}
    sections = []
    distillate_books = defaultdict(lambda: defaultdict(list))
    distillate_calendar = defaultdict(dict)
    for product in PRODUCTS:
        positions = []
        books = defaultdict(float)
        for fund in sorted(report.funds, key=lambda f: (ranks.get(f.ticker, 1000), f.ticker)):
            for line in fund.mix:
                if line.product != product or line.contracts is None or not line.contract_month:
                    continue
                if line.holding_status not in DIRECT_HOLDING_STATUSES:
                    continue
                books[fund.ticker, line.contract] += line.contracts
                if product in ("ulsd", "gasoil"):
                    distillate_books[line.contract_month][product].append(line.contracts)
                positions.append(((fund.ticker, fund.source_url), fund.holdings_as_of,
                                  line.contract, f"{nearest_lot(line.contracts):+,}",
                                  fund.benchmark_or_strategy, ranks.get(fund.ticker, "—")))

        rolls = []
        for row in report.thirty_day_lot_projections:
            if row.product != product:
                continue
            lots = [(d, n) for d, n in sorted(row.lots_by_date.items()) if n is not None and n > 0]
            book = books.get((row.fund_ticker, row.from_contract))
            if not lots or not book or not row.to_contract:
                continue
            fund = funds[row.fund_ticker]
            direction = "Sell / buy" if book > 0 else "Buy / sell"
            dates = " · ".join(f"{d[5:]} ({n:,.0f})" for d, n in lots)
            basis = "Provider dates" if row.status.startswith("provider") else "Index rule"
            rolls.append((lots[0][0], ((fund.ticker, fund.source_url), fund.holdings_as_of,
                         direction, f"{row.from_contract} → {row.to_contract}",
                         f"{sum(n for _, n in lots):,.0f}", dates, basis)))

        windows = []
        for row in report.summary_windows:
            if row.product != product:
                continue
            if row.from_contract and row.from_contract == row.to_contract:
                path = f"Hold {row.from_contract}"
            else:
                path = f"{row.from_contract or 'Pending'} → {row.to_contract or 'Pending'}"
            if product in ("ulsd", "gasoil") and row.index_id in DISTILLATE_INDEXES:
                key = (row.roll_start, row.roll_end, row.index_id, row.source_url)
                distillate_calendar[key][product] = path
            windows.append(((row.index_id or row.owner, row.source_url), row.sleeve.replace("_", " "),
                            row.date_label, path, row.evidence_label))

        sections.append(
            f'<section id="{product}"><h2>{escape(ROLL_FOCUS_LABELS[product])}</h2>'
            + "<h3>Estimated scheduled flow</h3>"
            + _table(("Fund", "Book date", "Out / in", "Contract path", "Lots", "Session (lots)", "Basis"),
                     (entry for _, entry in sorted(rolls)),
                     "No outgoing lots could be sized from disclosed books and a confirmed contract path.")
            + "<h3>Disclosed positions</h3>"
            + _table(("Fund", "Book date", "Contract", "Signed lots", "Benchmark or strategy", "AUM rank"),
                     positions, "No dated direct futures position was available.")
            + "<details><summary>Index and provider calendar</summary>"
            + _table(("Fund or index", "Sleeve", "Window", "Contract path", "Source basis"),
                     windows, "No calendar was available for this period.")
            + "</details></section>"
        )

    coverage = [
        ((fund.ticker, fund.source_url), fund.holdings_as_of or "—",
         fund.holdings_status.replace("_", " "), fund.fund_assets_label, ranks.get(fund.ticker, "—"))
        for fund in sorted(report.funds, key=lambda f: (ranks.get(f.ticker, 1000), f.ticker))
    ]
    nav = " ".join(f'<a href="#{p}">{escape(ROLL_FOCUS_LABELS[p])}</a>' for p in PRODUCTS)
    curve_rows = []
    for month, by_product in sorted(distillate_books.items()):
        row = [month]
        for product in ("ulsd", "gasoil"):
            lots = by_product.get(product)
            if lots is None:
                row.extend(("—", "—"))
            else:
                row.extend((f"{sum(max(0, n) for n in lots):,.0f}",
                            f"{sum(max(0, -n) for n in lots):,.0f}"))
        curve_rows.append(tuple(row))
    curve = _table(("Delivery", "HO long", "HO short", "Gasoil long", "Gasoil short"),
                   curve_rows, "No dated direct distillate lots available.")
    calendar = _table(
        ("Index", "Start", "End", "HO / ULSD", "Gasoil"),
        (((DISTILLATE_INDEXES[key[2]], key[3]), key[0], key[1],
          paths.get("ulsd", "—"), paths.get("gasoil", "—"))
         for key, paths in sorted(distillate_calendar.items())),
        "No distillate index calendars in this window.",
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Fund positioning | {report.as_of}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0 auto;max-width:1240px;padding:30px 4vw 60px;color:#182a36;background:#fff;font:15px/1.45 system-ui,sans-serif}}
h1{{font-size:clamp(2rem,4vw,3.2rem);line-height:1.08;margin:8px 0}}h2{{font-size:1.8rem;color:#153d50;margin:0}}
h3,summary{{font-size:1rem;margin:18px 0 6px}}summary{{cursor:pointer;color:#075968;font-weight:650}}
.date{{color:#44636b;font-weight:650}}a{{color:#086070;text-underline-offset:3px}}nav{{display:flex;flex-wrap:wrap;gap:6px 20px;margin:18px 0}}p{{max-width:96ch}}
.estimate{{font-size:1.15rem;margin-bottom:7px}}.estimate strong{{font-size:1.5rem;color:#124d54}}article{{border-bottom:1px solid #b4cacc;padding:10px 0 15px}}article h3{{font-size:1.24rem;color:#153d50}}.sources{{font-size:.85rem}}section{{border-top:2px solid #246776;margin:28px 0;padding-top:16px}}.scroll{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;padding:7px 8px;vertical-align:top;border-bottom:1px solid #dce6e9}}th{{background:#eaf2f3;color:#193b46}}tr:nth-child(even) td{{background:#f8fafb}}
@media print{{body{{padding:0}}nav{{display:none}}tr{{break-inside:avoid}}.scroll{{overflow:visible}}}}
</style><body><header><div class="date">As of {report.as_of}</div><h1>Energy fund positioning</h1>
{'<details><summary>Roll calendar coverage and definitions</summary>' if selling_section else ''}
<p>Signed lots show the latest disclosed direct futures book for each fund. Scheduled flow uses the outgoing book
and the published roll rule or provider dates. Positive positions sell the outgoing contract. Negative positions buy it back.
Actual execution and swap dealers’ hedge quantities are undisclosed.</p>
<p>Estimated lots cover {report.thirty_day_projection_dates[0]} through {report.thirty_day_projection_dates[-1]} on the tracker’s trading calendar.
The calendar also shows windows through {report.horizon_end}. The tables include all covered funds.
AUM rank identifies members of the tracker’s top {report.top_crude_fund_target} crude-exposed funds using the dated USD assets shown below.</p>
{'</details>' if selling_section else ''}
<nav>{'<a href="#selling">Implied selling</a>' if selling_section else ''} {'<a href="#by-fund">Fund allocations and dates</a>' if fund_section else ''} {nav} <a href="#coverage">Fund coverage</a></nav></header>
{selling_section}{fund_section}<section><h2>Distillate positions by delivery</h2>
<p>Gross futures lots across the disclosed books below. A dash marks a delivery month with no reported position in that market.
Holdings can stay in the same contract through a scheduled index window.</p>{curve}</section>
<section><h2>Distillate index calendar</h2><p>Contract paths apply to each benchmark. Standard BCOM calendar dates show when the index return changes. Its corresponding hedge closes fall one benchmark business day earlier.
Pending legs require a published designation or a confirmed dynamic selection.</p>{calendar}</section>
{''.join(sections)}<section id="coverage"><h2>Fund coverage</h2>
<p>Fund assets and portfolio disclosures can have different dates. Swap and index-future holdings provide benchmark exposure only.
Dates and active selections without a verified contract change carry no estimated flow.</p>
{_table(("Fund", "Book date", "Evidence", "Dated fund assets", "AUM rank"), coverage, "No funds configured.")}
</section></body></html>"""


def refresh_positions(root: Path, *, as_of: date, run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=False)
    data = run_dir / "roll_data"
    refresh = refresh_public_documents(root, data / "public_sources", as_of=as_of, network_enabled=True)
    build(root, as_of=as_of, months=3, output_dir=data,
          additional_holdings_paths=[data / f for f in refresh["normalized_holdings_files"]],
          additional_roll_schedule_paths=[data / f for f in refresh["normalized_roll_schedule_files"]])
    report = build_roll_intelligence(data, as_of=as_of)
    _write_json(data / "roll_intelligence_report.json", report.as_dict())
    path = run_dir / f"Fund_Roll_Tracker_{as_of.isoformat()}.html"
    path.write_text(render_positions(report, fund_section=allocation_section(data, root),
                                     selling_section=rebalance_section(root, as_of.isoformat())), encoding="utf-8")
    return path
