"""Render a dated allocation-change scenario with auditable exposure and weight inputs."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

from .fund_allocations import _table

MARKETS = {"ulsd": "HO", "gasoil": "ICE gasoil", "brent": "Brent",
           "wti": "WTI", "natural_gas": "Natural gas", "rbob": "RBOB"}


def _sale(fund: dict, product: str, *, dropped: bool = False) -> float:
    current, target = fund["weights"].get(product, (0, 0))
    return fund["exposure_usd"] * (current - (0 if dropped else target)) / 100


def _money(value: float, *, direction: bool = True) -> str:
    scale = abs(value) / 1_000_000
    if value == 0:
        return "$0"
    amount = f"${scale:,.2f}m" if scale < 1 else f"${scale:,.1f}m"
    if direction:
        return ("Sell " if value > 0 else "Buy ") + amount
    return amount


def _trade_row(fund: dict) -> tuple:
    ho = _sale(fund, "ulsd")
    gasoil = _sale(fund, "gasoil")
    return fund["ticker"], _money(ho), _money(gasoil), _money(ho + gasoil), fund["window"], fund["basis"]


def _bloomberg_schedule(data: dict) -> str:
    schedule = data.get("bloomberg_schedule")
    if not schedule:
        return ""
    accounts = _table(("Benchmark", "Tracked accounts or sleeves", "December 2026", "January 2027", "February 2027"),
                      schedule["accounts"], "")
    calendar = _table(("Roll month", "Standard BCOM", "BCOM 3 Month Forward"), schedule["calendar"], "")
    return ("<h3>Bloomberg distillate roll calendar</h3><p>Contract months apply to NYMEX HO and ICE gasoil unless specified. "
            "Arrows mean sell the first delivery and buy the second. The table shows benchmark exposure. Swaps and active positions can change the exchange footprint.</p>" + accounts +
            "<p><b>Five hedge closes.</b> Dec 7, 8, 9, 10, 11 and Jan 8, 11, 12, 13, 14. "
            "The benchmark returns use each new mix one business day later, Dec 8–14 and Jan 11–15. February hedge closes are Feb 5, 8, 9, 10, 11. "
            "Under normal conditions the incoming basket coefficient progresses through 20%, 40%, 60%, 80% and 100%. "
            "Assets, prices, whole-lot rounding and dealer offsets change actual trades. Forward benchmarks apply the flagship multipliers to deferred prices, so their dollar weights can differ.</p>"
            "<p><b>Disclosed positions.</b> On Nov 30 BCI held 727 January HO and 1,381 January gasoil. One fifth of the outgoing book is roughly 145 and 276 lots per close. "
            "BCD held 94 May HO and 178 May gasoil and keeps May in December. COMB held 28 January HO and 53 January gasoil on Nov 27.</p>"
            "<p>LYTR rolls 25 percentage points on each of its first four business days. The Enhanced Roll Yield benchmark phases in its new four-contract energy basket at 10 percentage points over each of its first ten index business days. "
            "The previous CMDY estimate assumed its old benchmark. Removing it lowers the named-fund subtotal by about $26.35m. The $112bn flagship scenario is separately modeled.</p>"
            "<details><summary>All delivery changes through December 2027</summary>" + calendar +
            "<p>Bloomberg Commodity Index Methodology, Tables 9a and 27. In each table, the next calendar column gives the destination.</p></details>")


def _january_curve_check(data: dict) -> str:
    audit = data["scope_audit"]
    curve = audit.get("january_leads")
    if not curve:
        return ""
    assets = audit["linked_assets_usd"]
    products = ("ulsd", "gasoil")
    march = audit["march_lot_values"]
    weighted = {r["name"]: r["price"] * r["cim"] for r in curve}
    total = sum(weighted.values())
    funds = {f["ticker"]: f for f in data["jan"]}
    sales = {"BCOM": [], "GSCI": []}
    for p, name in zip(products, ("ULS Diesel", "Low Sulphur Gas Oil")):
        target = funds["BCI"]["weights"][p][1] / 100
        sales["BCOM"].append(assets["bcom"] * (weighted[name] / total - target))
        current, revised = funds["GSG"]["weights"][p]
        sales["GSCI"].append(assets["gsci"] * (current - revised) / 100)
    sales["Combined"] = [sum(values) for values in zip(sales["BCOM"], sales["GSCI"])]
    rows = [(index, *(_money(v, direction=False) for v in values),
             *(f"{v/march[p]:,.0f}" for v, p in zip(values, products)), f"${sum(values)/1e9:,.2f}bn")
            for index, values in sales.items()]
    table = _table(("Benchmark", "HO reduction", "ICE gasoil reduction", "March HO equivalent lots", "March gasoil equivalent lots", "Net sale"), rows, "")
    oi_section = ""
    if audit.get("open_interest"):
        oi_rows = []
        for p, sale in zip(products, sales["Combined"]):
            oi = audit["open_interest"][p]
            equivalent = sale / march[p]
            oi_rows.append((MARKETS[p], f"{equivalent:,.0f}", f"{oi['march']:,} ({oi['march_date']})",
                            f"{equivalent / oi['march']:.1%}", f"{oi['all']:,} ({oi['all_date']})",
                            f"{equivalent / oi['all']:.1%}", f"{equivalent / 5:,.0f}"))
        oi_section = ("<h3>January sale as a share of late-November open interest</h3>" +
                      _table(("Market", "March-equivalent lots", "March OI", "% of March OI", "All futures OI",
                              "% of all OI", "Lots/day at 20%"), oi_rows, "") +
                      "<p>March open interest will change as December rolls bring positions forward. These percentages scale the "
                      "five-day net reduction. Open interest measures outstanding positions, while volume measures trading. "
                      "GSCI also rolls February into March, so its outright reduction can appear as fewer March purchases. "
                      "The percentage of dealer trades that will actually print in the January window is unknown.</p>"
                      "<p><b>January 8–14.</b> Both benchmark hedge windows normally cover five sessions. BCOM holds its "
                      "annual multipliers fixed as commodity percentages drift. GSCI resets its production weights in January "
                      "and reviews eligibility quarterly. Fund flows and manager or dealer hedges can change positions throughout the year.</p>"
                      "<p><b>Other mandates.</b> UBS CMCI Composite SF UCITS ETF reported $2.61bn on October 30 and target weights of "
                      "3.1% HO and 3.8% gasoil. It rolls daily and rebalances over the last three CMCI business days each month. "
                      "Invesco PDBC ($7.0bn) and First Trust FTGC ($3.1bn) are active. FTGC held 980 March HO and "
                      "899 March gasoil lots on November 27. These holdings do not establish a scheduled January sale. "
                      "USCI and SDCI select a new basket monthly. Their December scenarios appear below.</p>")
    inputs = _table(("Commodity", "January lead contract", "USD price", "2026 multiplier", "Mark source"),
                    [(r["name"], r["month"], f"{r['price']:.6f}", f"{r['cim']:.8f}", r["provider"]) for r in curve], "")
    return (f'<h3>January rebalance · contract-month check</h3><p class="estimate"><strong>'
            f'${sum(sales["Combined"])/1e9:.2f}bn of estimated net selling</strong> in HO and ICE gasoil.</p>'
            '<p>BCOM is sized on the 25 lead contracts it will hold when the January multipliers are set, valued at late-November marks. '
            'March HO is $3.5658/gal and March gasoil $1,058/tonne. GSCI retains the constant-price production-weight estimate. '
            'Both lot columns express dollar exposure at March prices. Linked assets are estimated at $112bn for BCOM and $47bn for GSCI. '
            'Asset flows, prices at the January fix, the index variants actually tracked and dealer netting can change realized trades.</p>'
            + table + oi_section + '<details><summary>January lead contracts and source marks</summary>' + inputs +
            '<p>BCI and FTGC marks align with November 27. The GSCI estimate uses 24 prices, including proxy tenors, to isolate the production-weight change. '
            'As a separate check, using S&amp;P’s annual reference-price mix implies about $164m of HO and $28m of gasoil selling for GSCI. '
            'The named-fund tables below retain their original disclosed-book basis and overlap these benchmark estimates.</p></details>')


def _coverage_audit(data: dict) -> str:
    audit = data.get("scope_audit")
    if not audit:
        return ""
    added = audit["additional"]
    funds = data["jan"] + added
    products = ("ulsd", "gasoil")
    lots = data["lot_value"]
    ho, go = (sum(_sale(f, p) for f in funds) for p in products)
    weights = {r["commodity"]: r["price"] * r["multiplier"] for r in audit["constituents"]}
    basket = sum(weights.values())
    current = [100 * weights[name] / basket for name in ("ULS Diesel", "Low Sulphur Gas Oil")]
    bci = next(f for f in data["jan"] if f["ticker"] == "BCI")
    targets = [bci["weights"][p][1] for p in products]
    march = audit["march_lot_values"]
    gaps = [(weight - target) / 100 for weight, target in zip(current, targets)]
    market_rows = []
    for base in (50e9, 75e9, 100e9, audit["historical_assets_usd"]):
        sales = [base * gap for gap in gaps]
        market_rows.append((f"${base / 1e9:g}bn", *(f"{sale / lots[p]:,.0f}" for p, sale in zip(products, sales)),
                            f"${sum(sales) / 1e9:.2f}bn"))
    fund_lot_rows = []
    for f in sorted(funds, key=lambda fund: sum(_sale(fund, p) for p in products), reverse=True):
        sales = [_sale(f, p) for p in products]
        fund_lot_rows.append((f["ticker"], *(f"{v / lots[p]:,.0f}" for p, v in zip(products, sales)),
                              _money(sum(sales)), f.get("window", "Jan 8–14 hedge / Jan 11–15 index")))
    fund_lot_table = _table(("Fund", "HO equivalent lots sold", "Gasoil equivalent lots sold", "Combined sell", "January window"),
                            fund_lot_rows, "")
    rows = []
    for f in added:
        sale = [_sale(f, p) for p in products]
        rows.append(((f["ticker"], f["url"]), f["base_date"], _money(f["exposure_usd"], direction=False),
                     f["basis"], *(f"{a:.2f}% → {b:.2f}%" for a, b in (f["weights"][p] for p in products)),
                     *(f"{v / lots[p]:,.0f}" for p, v in zip(products, sale)), _money(sum(sale))))
    additions = _table(("Additional fund", "Base date", "Exposure base", "Weight source", "HO current → target",
                        "Gasoil current → target", "HO lots sold", "Gasoil lots sold", "Reduction"), rows, "")
    evidence = "".join(f"<p><b>{escape(f['ticker'])}.</b> {escape(f['detail'])}</p>" for f in added)
    inputs = _table(("Commodity", "Contract", "Quoted USD price", "2026 multiplier"),
                    [(r["commodity"], r["contract"], f"{r['price']:.6f}", f"{r['multiplier']:.8f}")
                     for r in audit["constituents"]], "")
    scenarios = _table(("Assets following standard BCOM", "HO equivalent lots sold", "Gasoil equivalent lots sold",
                        "Combined reduction"), market_rows, "")
    roll = [100e9 * w / 100 / lots[p] for p, w in zip(products, current)]
    comparison = ""
    if "linked_assets_usd" in audit:
        assets = audit["linked_assets_usd"]
        capital = assets["bcom"] + assets["gsci"]
        gsci = next(f for f in data["jan"] if f["ticker"] == "GSG")
        gsci_gaps = [(gsci["weights"][p][0] - gsci["weights"][p][1]) / 100 for p in products]
        rows = []
        totals = [0.0, 0.0]
        for label, base, changes in (("Bloomberg BCOM", assets["bcom"], gaps),
                                     ("S&P GSCI", assets["gsci"], gsci_gaps)):
            amounts = [base * change for change in changes]
            totals = [old + new for old, new in zip(totals, amounts)]
            rows.append((label, f"${base/1e9:g}bn", *(f"{v/lots[p]:,.0f}" for p,v in zip(products, amounts)),
                         f"${sum(amounts)/1e9:.2f}bn"))
        rows.append(("Combined", f"${capital/1e9:g}bn", *(f"{v/lots[p]:,.0f}" for p,v in zip(products, totals)),
                     f"${sum(totals)/1e9:.2f}bn"))
        comparison = ("<h3>Prior estimate using the late-November holdings mix</h3>"
                      "<p>Société Générale estimated $112bn tracking BCOM and $47bn tracking GSCI in November. "
                      "Amounts represent net exposure reductions if all those assets follow the standard rules at these marks. "
                      "The named funds overlap this scenario.</p>" +
                      _table(("Benchmark", "Estimated linked assets", "HO equivalent lots sold", "ICE gasoil equivalent lots sold", "Net sale"), rows, "") +
                      "<p>HO moves from an estimated 5.03% to 4.65% under GSCI and gasoil from 7.26% to 7.20%. "
                      "These figures reprice both annual sets of production weights at the same futures marks. S&amp;P’s published "
                      "4.07% and 6.10% are reference weights based on historical average prices.</p>")
    incremental = sum(_sale(f, p) for f in added for p in products)
    etn = audit["etn_linked_usd"] * sum(gaps)
    return f"""{_january_curve_check(data)}<h3>January exposure reduction · named funds</h3>
<p class="estimate"><strong>{_money(ho + go, direction=False)} across {len(funds)} named funds</strong> ·
{ho / lots['ulsd']:,.0f} HO and {go / lots['gasoil']:,.0f} ICE gasoil equivalent lots.</p>
<p>The seven additions contribute {_money(incremental, direction=False)}. Fund disclosures establish positions or asset size.
The reductions are estimates at constant exposure and prices. Forward-fund figures use flagship target percentages as an approximation. Deferred prices can produce different dollar weights from the same index multipliers.</p>
{comparison}
<h3>How large could the broader BCOM trade be?</h3>
<p>From the 25 constituents in BCI’s Nov 30 report, the standard index has {current[0]:.2f}% in HO and {current[1]:.2f}% in gasoil.
The published 2027 targets are {targets[0]:.2f}% and {targets[1]:.2f}%. That implies cutting {100*gaps[0]/(current[0]/100):.1f}% of the HO position
and {100*gaps[1]/(current[1]/100):.1f}% of gasoil. Every $10bn following those weights implies {10e9*gaps[0]/lots['ulsd']:,.0f} HO and
{10e9*gaps[1]/lots['gasoil']:,.0f} gasoil equivalent lots of selling.</p>{scenarios}
<p>Bloomberg reported $108.8bn in October 2025. Its undated product page cites $120bn+ across the flagship and its family.
The amount tracking the standard basket one-for-one in January is unknown. Each scenario includes any qualifying named funds.
OTC swaps, structured notes, and institutional mandates can add exposure, while dealers can offset hedges across clients. Active funds and forward-tenor indices can differ.</p>
<p><b>December 7–11 hedge window (December 8–14 index calculation), 2026.</b> Under the $100bn standard-index scenario, rolling the January 2027 holdings implies selling
{roll[0]:,.0f} HO and {roll[1]:,.0f} gasoil lots and buying March exposure. <b>January 8–14 hedge window (January 11–15 BCOM index calculation), 2027.</b> The annual reset changes outright exposure,
principally in March for standard BCOM. January 7 prices determine the new multipliers. This snapshot uses the fund’s marks, which can lag the report date.
The January HO mark matches the Nov 27 close. The same dollar cut in the $100bn scenario translates to
{100e9*gaps[0]/march['ulsd']:,.0f} March HO lots and {100e9*gaps[1]/march['gasoil']:,.0f} March gasoil lots using FTGC’s November 27 book
(${march['ulsd']:,.0f} and ${march['gasoil']:,.0f} per contract). This changes only the units. Repricing the full basket after the December roll can change the dollar cut as well.</p>
<details><summary>All {len(funds)} funds ranked by estimated January selling</summary>{fund_lot_table}
<p>Figures use January contract-equivalent units for comparability across mandates. Each lot column is rounded independently.</p></details>
<h3>Seven additions to the January estimate</h3><p>Expected benchmark hedge window January 8–14. BCOM index returns reflect the new positions January 11–15. Current weights on synthetic funds represent economic exposure through the index.</p>{additions}
<details><summary>Additional fund evidence, index marks and exclusions</summary>{evidence}
<p>DJP had an estimated $908.8m of linked notes on November 30, equivalent to a further {_money(etn, direction=False)} of investor-side allocation change
under standard BCOM. Its issuer’s net hedge is unknown, so the fund subtotal excludes it. The BCOM-only sensitivity table excludes GSCI.
PIMCO’s CommodityRealReturn disclosures include several index swap variants with different maturities. Its total NAV cannot establish the January hedge. GSCI uses separate contract production weights. In the GSG model, each $10bn tracking standard GSCI implies about 250 HO and 47 gasoil equivalent lots at the same marks.</p>
<p>Reconstruct each weight by dividing price times Bloomberg’s 2026 multiplier by the sum for all 25 commodities. Compare with exposure as a percentage of the whole futures book.
For futures, contract notional divided by fund NAV measures exposure against shareholder capital. Variation margin, collateral and derivative fair value measure different things.
Use whole-index notional for a swap when available, or fund NAV as a proxy for a fully invested tracker.</p>{inputs}</details>
<h3>Initial coverage · {len(data["jan"])} modeled funds</h3>"""


def rebalance_section(root: Path, as_of: str) -> str:
    path = root / "config" / "rebalance_estimates" / f"{as_of}.json"
    if not path.is_file():
        return ""
    data = json.loads(path.read_text(encoding="utf-8"))
    january = data["jan"]
    summerhaven = data["selection"]
    ho, gasoil = (sum(_sale(fund, p) for fund in january) for p in ("ulsd", "gasoil"))
    direct = sum(_sale(f, p) for f in january if f["basis"] == "Observed futures"
                 for p in ("ulsd", "gasoil"))
    headers = ("Fund", "HO", "ICE gasoil", "Combined", "Window", "Evidence")
    table = _table(headers, [_trade_row(f) for f in january] +
                   [("Total", _money(ho), _money(gasoil), _money(ho + gasoil), "Jan 8–14 hedge", "")], "")
    select_rows = []
    for fund in summerhaven:
        select_rows.append((fund["ticker"], *[_money(_sale(fund, p)) for p in ("ulsd", "gasoil")],
                            *[_money(_sale(fund, p, dropped=True)) for p in ("ulsd", "gasoil")]))
    selection = _table(("Fund", "HO if kept", "Gasoil if kept", "HO if dropped", "Gasoil if dropped"),
                       select_rows, "")
    other = _table(("Funds", "Implied change in distillate exposure"),
                   [(", ".join(row["tickers"]), row["reason"]) for row in data["other"]], "")
    evidence = []
    for f in january + summerhaven + data["later"] + data.get("standing", []):
        weight_rows = []
        for p, name in MARKETS.items():
            if p in f["weights"]:
                current, target = f["weights"][p]
                weight_rows.append((name, f"{current:.2f}%", f"{target:.2f}%", _money(_sale(f, p))))
        evidence.append(f'<h4>{escape(f["ticker"])} · {_money(f["exposure_usd"], direction=False)} exposure base</h4>'
                        + f'<p>{escape(f["detail"])}</p>'
                        + _table(("Market", "Current / proxy", "Target / modeled", "Change"), weight_rows, ""))
    sources = " · ".join(f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'
                         for url, label in data["sources"].items())
    kept = sum(_sale(f, p) for f in summerhaven for p in ("ulsd", "gasoil"))
    dropped = sum(_sale(f, p, dropped=True) for f in summerhaven for p in ("ulsd", "gasoil"))
    return f"""<section id="selling"><h2>How much distillate could funds sell?</h2>
{_bloomberg_schedule(data)}
{_coverage_audit(data)}
<p class="estimate"><strong>About ${round((ho + gasoil) / 1e7) * 10:,}m</strong> of implied exposure reduction across {len(january)} funds during the Jan 8–14 hedge window.</p>
<p><b>HO</b> {_money(ho, direction=False)} · {ho / data['lot_value']['ulsd']:,.0f} equivalent lots &nbsp; | &nbsp;
<b>ICE gasoil</b> {_money(gasoil, direction=False)} · {gasoil / data['lot_value']['gasoil']:,.0f} equivalent lots.</p>
<p>BCI and BCD account for {_money(direct, direction=False)} using their disclosed futures books. The balance uses index exposures, older weights or modeled allocations.
The December contract rolls sell one delivery and buy another. Only changes in total commodity exposure count here.</p>
{table}<h3>December 28–31 · SummerHaven selection</h3>
<p>USCI and SDCI each target 1/14 of their futures book per selected commodity. If both commodities stay in both funds, the combined change is {_money(kept).lower()} on a net basis.
If both drop out of both funds, the two funds would {_money(dropped).lower()}. Each commodity can be selected independently.</p>{selection}
<h3>January 29 · Separate quarterly reset</h3>{_table(headers, [_trade_row(f) for f in data['later']], '')}
<p>LYTR’s gasoil estimate uses its October factsheet. The report date coincides with the October reset and the November weight is unverified. This scenario is separate from the Jan 8–14 hedge estimate.</p>
<h3>DBE and DBC · November reset already completed</h3>
<p>These figures show the trades that would close today’s gap to the standing targets. December is a contract selection review. Neither fund has announced a new commodity-weight reset.</p>
{_table(headers, [_trade_row(f) for f in data.get("standing", [])], "")}
<h3>Other tracked funds</h3>{other}
<details><summary>Calculation, weights and sources</summary>
<p>Implied selling equals total commodity exposure multiplied by the current weight less the target weight. A negative amount represents buying.
Fund size, relative prices and flows are held constant. Swaps and index futures give equivalent exposure. Dealer hedge trades can differ.
Lot equivalents use the Nov 30 January contract values implied by BCI’s book, ${data['lot_value']['ulsd']:,.0f} per HO lot and ${data['lot_value']['gasoil']:,.0f} per gasoil lot.</p>
{''.join(evidence)}<p>{sources}</p></details></section>"""
