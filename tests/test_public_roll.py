from __future__ import annotations

import json
import shutil
import csv
from datetime import date
from pathlib import Path

from roll_tracking.calendars import generate_methodology_events
from roll_tracking.contracts import parse_contract
from roll_tracking.pipeline import build, load_catalog, load_index_weights
from roll_tracking.public_sources import (
    configured_public_documents,
    normalize_uscf_holdings,
    normalize_uscf_roll_schedule,
    parse_proshares_holdings,
    refresh_public_documents,
)
from roll_tracking.reporting import build_roll_intelligence


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROLL_ROOT = ROOT / "public_roll"


def test_official_energy_weights_and_contract_calendars_reconcile():
    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    weights = load_index_weights(PUBLIC_ROLL_ROOT, indexes)
    gsci_weights = [row for row in weights if row.index_id == "SPGSCI"]
    bcom_weights = [row for row in weights if row.index_id == "BCOM"]
    assert round(sum(row.target_weight_pct for row in gsci_weights), 5) == 51.78283
    assert round(sum(row.target_weight_pct for row in bcom_weights), 4) == 29.4355

    events = generate_methodology_events(indexes, as_of=date(2026, 8, 5), months=1)
    gsci_wti = [row for row in events if row.index_id == "SPGSCI" and row.product == "wti"]
    gsci_brent = [row for row in events if row.index_id == "SPGSCI" and row.product == "brent"]
    bcom_wti = [row for row in events if row.index_id == "BCOM" and row.product == "wti"]
    assert (gsci_wti[0].from_contract, gsci_wti[0].to_contract) == ("CLU26", "CLV26")
    assert (gsci_brent[0].from_contract, gsci_brent[0].to_contract) == ("LCOV26", "LCOX26")
    assert (bcom_wti[0].from_contract, bcom_wti[0].to_contract) == ("CLU26", "CLX26")


def test_roll_intelligence_keeps_targets_and_observed_holdings_separate(tmp_path):
    roll_output = tmp_path / "roll_output"
    result = build(
        PUBLIC_ROLL_ROOT,
        as_of=date(2026, 8, 5),
        months=3,
        output_dir=roll_output,
    )
    report = build_roll_intelligence(roll_output, as_of=date(2026, 8, 5))
    assert result["configured_funds"] == 14
    assert result["latest_holding_rows"] == 0
    assert len(report.funds) == 14
    assert report.summary_windows
    gsg = next(fund for fund in report.funds if fund.ticker == "GSG")
    uso = next(fund for fund in report.funds if fund.ticker == "USO")
    assert len(gsg.mix) == 6
    assert all("official index target" in line.basis for line in gsg.mix)
    assert uso.mix[0].weight_pct is None
    assert "unrestricted automatic source" in uso.mix[0].weight_label
    payload = json.loads((roll_output / "roll_intelligence_report.json").read_text(encoding="utf-8"))
    assert payload["evidence_boundary"]


def test_dated_official_input_overrides_gap_without_touching_source_project(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    (root / "inputs" / "holdings").mkdir(parents=True)
    (root / "inputs" / "roll_schedules").mkdir(parents=True)
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "OILK__2026-08-05__holdings.csv",
        root / "inputs" / "holdings" / "OILK__2026-08-05__holdings.csv",
    )
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "USO__2026-08-05__rolls.csv",
        root / "inputs" / "roll_schedules" / "USO__2026-08-05__rolls.csv",
    )
    roll_output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 5), months=2, output_dir=roll_output)
    report = build_roll_intelligence(roll_output, as_of=date(2026, 8, 5))
    oilk = next(fund for fund in report.funds if fund.ticker == "OILK")
    uso = next(fund for fund in report.funds if fund.ticker == "USO")
    assert oilk.holdings_status == "observed_holdings"
    assert len(oilk.mix) == 2
    assert uso.roll_status == "provider_announced"
    assert "Provider announced" in uso.mix[0].next_roll


def test_public_document_refresh_is_network_optional(tmp_path):
    documents = configured_public_documents(PUBLIC_ROLL_ROOT)
    assert {document["purpose"] for document in documents} == {
        "annual index target weights",
        "roll methodology and designated-contract calendar",
    }
    payload = refresh_public_documents(
        PUBLIC_ROLL_ROOT,
        tmp_path,
        as_of=date(2026, 8, 5),
        network_enabled=False,
    )
    assert payload["network_enabled"] is False
    assert all(document["status"] == "demo_network_skipped" for document in payload["documents"])
    assert len(payload["provider_holdings"]) == 8
    assert all(row["status"] == "demo_network_skipped" for row in payload["provider_holdings"])
    assert payload["normalized_holdings_files"] == []
    assert payload["normalized_roll_schedule_files"] == []


def test_public_provider_normalizers_keep_dates_weights_and_derivative_mix():
    provider_as_of, uscf_rows = normalize_uscf_holdings(
        "USO",
        [
            {
                "asofdate": "2026-08-05T00:00:00",
                "possessionname": "Hold",
                "holdingtype": "Futures",
                "identifiertodisplay": "CLU6",
                "name": "WTI CRUDE FUTURE Sep26",
                "weight": 0.3528,
                "marketvalue": 565052640.0,
                "shares": 7512.0,
            },
            {
                "asofdate": "2026-08-05T00:00:00",
                "possessionname": "Hold",
                "holdingtype": "Cash",
                "name": "Cash",
            },
        ],
    )
    assert provider_as_of == "2026-08-05"
    assert uscf_rows[0]["weight"] == "35.28000000%"
    assert uscf_rows[0]["ticker"] == "CLU6"

    html = """
    <section id="Holdings">
      <p class="section-header-subtitle">as of 8/05/2026</p>
      <table id="holdings">
        <thead><tr><th>Exposure Weight</th><th>Ticker</th><th>Description</th>
          <th>Exposure Value<br>(Notional + GL)</th><th>Market Value</th>
          <th>Shares/Contracts</th></tr></thead>
        <tbody>
          <tr><td>20.73%</td><td>--</td><td>WTI CRUDE FUTURE DEC26</td>
            <td>79,847,570</td><td>--</td><td>1,111</td></tr>
          <tr><td>56.64%</td><td>--</td><td>BLOOMBERG WTI CRUDE OIL BALANCED SWAP</td>
            <td>218,132,909</td><td>--</td><td>2,127,302</td></tr>
          <tr><td>--</td><td>--</td><td>NET OTHER ASSETS / CASH</td><td>--</td><td>1</td><td>1</td></tr>
        </tbody>
      </table>
    </section>
    """
    proshares_as_of, proshares_rows = parse_proshares_holdings("UCO", html)
    assert proshares_as_of == "2026-08-05"
    assert [row["weight"] for row in proshares_rows] == ["20.73%", "56.64%"]
    assert "SWAP" in proshares_rows[1]["description"]


def test_uscf_official_roll_csv_normalizes_configured_funds_only():
    funds, _indexes = load_catalog(PUBLIC_ROLL_ROOT)
    source = "https://example.test/uscf-rolls.csv"
    rows = normalize_uscf_roll_schedule(
        """USCF Roll Dates 2026,,
FUND,Roll Begin,Roll End
USO,3-Aug-26,7-Aug-26
USL,6-Aug-26,
UNG,13-Aug-26,18-Aug-26
BNO,14-Aug-26,19-Aug-26
""",
        funds=funds,
        source_url=source,
    )
    assert [row["fund_ticker"] for row in rows] == ["USO", "USL", "BNO"]
    assert rows[0]["roll_start"] == "2026-08-03"
    assert rows[1]["roll_date"] == "2026-08-06"
    assert rows[2]["product"] == "brent"
    assert all(row["status"] == "provider_announced" for row in rows)


def test_named_month_description_does_not_become_a_false_contract_root():
    assert parse_contract("--", description="WTI CRUDE FUTURE NOV26", reference_year=2026) == (
        "CLX26",
        "CL",
        "2026-11",
        "wti",
    )
    assert parse_contract("CLZ6", description="WTI CRUDE FUTURE Dec26", reference_year=2026)[0] == "CLZ26"
    assert parse_contract(
        "--",
        description="WTI CRUDE FUTURE CRUDE OIL 20/NOV/2026 CLZ6 COMDTY",
        reference_year=2026,
    )[0] == "CLZ26"


def test_uscf_book_values_and_indicative_roll_lots_are_preserved(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    schedules_dir = root / "inputs" / "roll_schedules"
    holdings_dir.mkdir(parents=True)
    schedules_dir.mkdir(parents=True)
    (holdings_dir / "USO__2026-08-05__public_api.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "USO,2026-08-05,CLU6,WTI CRUDE FUTURE Sep26,35.28%,565052640,565052640,7512\n"
        "USO,2026-08-05,CLV6,WTI CRUDE FUTURE Oct26,52.92%,847576300,847576300,11446\n",
        encoding="utf-8",
    )
    (schedules_dir / "USCF__2026-01-01__public_roll_schedule.csv").write_text(
        "fund_ticker,product,roll_date,roll_start,roll_end,status,source_url\n"
        "USO,wti,,2026-08-03,2026-08-07,provider_announced,https://example.test/roll.csv\n"
        "USO,wti,,2026-09-01,2026-09-08,provider_announced,https://example.test/roll.csv\n",
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 5), months=2, output_dir=output)
    with (output / "roll_schedule.csv").open(encoding="utf-8", newline="") as stream:
        rows = [row for row in csv.DictReader(stream) if row["fund_ticker"] == "USO"]
    assert (rows[0]["from_contract"], rows[0]["to_contract"]) == ("CLU26", "CLV26")
    assert (rows[1]["from_contract"], rows[1]["to_contract"]) == ("CLV26", "CLX26")
    assert all(row["status"] == "provider_announced_date_mapped_contract" for row in rows)

    report = build_roll_intelligence(output, as_of=date(2026, 8, 5))
    uso_window = next(window for window in report.summary_windows if window.fund_ticker == "USO")
    assert uso_window.outgoing_lots == 7512
    assert uso_window.estimated_lots_per_day == 3756
    uso = next(fund for fund in report.funds if fund.ticker == "USO")
    outgoing = next(line for line in uso.mix if line.contract == "CLU26")
    assert outgoing.book_value_label == "$565,052,640 book value"
    assert outgoing.quantity_label == "7,512 lots"
    assert "7,512 remaining" in outgoing.roll_lots_label
