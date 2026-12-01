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
                   [("Total", _money(ho), _money(gasoil), _money(ho + gasoil), "Jan 8–15", "")], "")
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
<p class="estimate"><strong>About ${round((ho + gasoil) / 1e7) * 10:,}m</strong> of implied exposure reduction across eight funds during the Jan 8–15 resets.</p>
<p><b>HO</b> {_money(ho, direction=False)} · {ho / data['lot_value']['ulsd']:,.0f} equivalent lots &nbsp; | &nbsp;
<b>ICE gasoil</b> {_money(gasoil, direction=False)} · {gasoil / data['lot_value']['gasoil']:,.0f} equivalent lots.</p>
<p>BCI and BCD account for {_money(direct, direction=False)} using their disclosed futures books. The balance uses index exposures, older weights or modeled allocations.
The December contract rolls sell one delivery and buy another. Only changes in total commodity exposure count here.</p>
{table}<h3>December 28–31 · SummerHaven selection</h3>
<p>USCI and SDCI each target 1/14 of their futures book per selected commodity. If both commodities stay in both funds, the combined change is {_money(kept).lower()} on a net basis.
If both drop out of both funds, the two funds would {_money(dropped).lower()}. Each commodity can be selected independently.</p>{selection}
<h3>January 29 · Separate quarterly reset</h3>{_table(headers, [_trade_row(f) for f in data['later']], '')}
<p>LYTR’s gasoil estimate uses its October factsheet. The report date coincides with the October reset and the November weight is unverified. This scenario is separate from the Jan 8–15 total.</p>
<h3>DBE and DBC · November reset already completed</h3>
<p>These figures show the trades that would close today’s gap to the standing targets. December is a contract selection review. Neither fund has announced a new commodity-weight reset.</p>
{_table(headers, [_trade_row(f) for f in data.get("standing", [])], "")}
<h3>Other tracked funds</h3>{other}
<details><summary>Calculation, weights and sources</summary>
<p>Implied selling equals total commodity exposure multiplied by the current weight less the target weight. A negative amount represents buying.
Fund size, relative prices and flows are held constant. Swaps and index futures give equivalent exposure. Dealer hedge trades can differ.
Lot equivalents use the Nov 30 January contract values implied by BCI’s book, ${data['lot_value']['ulsd']:,.0f} per HO lot and ${data['lot_value']['gasoil']:,.0f} per gasoil lot.</p>
{''.join(evidence)}<p>{sources}</p></details></section>"""
