from __future__ import annotations

import json
import shutil
import csv
from datetime import date
from pathlib import Path

from roll_tracking.calendars import (
    SPGSCI_ENERGY_LEADS_BY_YEAR,
    generate_methodology_events,
    projected_business_days,
)
from roll_tracking.contracts import parse_contract
from roll_tracking.lots import allocate_nearest_lots, nearest_lot
from roll_tracking.pipeline import build, load_catalog, load_index_weights
from roll_tracking.public_sources import (
    _recent_official_holdings_cache,
    configured_public_documents,
    normalize_abrdn_holdings,
    normalize_amundi_factsheet_text,
    normalize_direxion_holdings,
    normalize_invesco_holdings,
    normalize_ishares_holdings,
    normalize_kraneshares_holdings,
    normalize_wisdomtree_factsheet_text,
    normalize_uscf_holdings,
    normalize_uscf_roll_schedule,
    parse_abrdn_fund_page,
    parse_first_trust_holdings,
    parse_ishares_fund_assets,
    parse_proshares_holdings,
    parse_wisdomtree_product_page,
    kraneshares_holdings_url,
    refresh_public_documents,
)
from roll_tracking.reporting import aggregate_five_day_lot_projections, build_roll_intelligence
from roll_tracking.position_view import render_positions


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROLL_ROOT = ROOT / "public_roll"


def test_official_energy_weights_and_contract_calendars_reconcile():
    funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    tickers = {fund["ticker"] for fund in funds}
    assert tickers == {
        "USO", "BNO", "USL", "UGA", "UCO", "SCO", "DBO", "DBE", "DBC",
        "GSG", "BCI", "BCD", "USCI", "COMT", "CMDY", "CRUD", "HEAT",
        "UGAS", "AIGE", "AIGO", "BRNT", "LYTR", "UNG", "UNL", "KMLM", "COM",
        "PDBC", "HGER", "FTGC", "SDCI", "NBCM", "GCC", "CMOD",
    }
    assert not ({"OILK", "USE", "PIT", "WTIB", "UHN"} & tickers)
    assert all(str(fund["holdings_acquisition"]).startswith("official_") for fund in funds)
    weights = load_index_weights(PUBLIC_ROLL_ROOT, indexes)
    gsci_weights = [row for row in weights if row.index_id == "SPGSCI"]
    bcom_weights = [row for row in weights if row.index_id == "BCOM"]
    bcomf3_weights = [row for row in weights if row.index_id == "BCOMF3"]
    bemew_weights = [row for row in weights if row.index_id == "BEMEWTR"]
    brnt_weights = [row for row in weights if row.index_id == "BCOMCO4T"]
    crud_weights = [row for row in weights if row.index_id == "BCLMT4T"]
    heat_weights = [row for row in weights if row.index_id == "BCOMHO4T"]
    ugas_weights = [row for row in weights if row.index_id == "BCOMRB4T"]
    aige_weights = [row for row in weights if row.index_id == "BCOMEN4T"]
    aigo_weights = [row for row in weights if row.index_id == "BCOMPE4T"]
    assert {row.product: row.target_weight_pct for row in gsci_weights} == {
        "wti": 17.78920,
        "brent": 18.22456,
        "gasoil": 5.220289,
        "ulsd": 3.686760,
        "rbob": 3.290147,
        "natural_gas": 3.571871,
    }
    assert round(sum(row.target_weight_pct for row in gsci_weights), 5) == 51.78283
    assert round(sum(row.target_weight_pct for row in bcom_weights), 4) == 29.4355
    assert round(sum(row.target_weight_pct for row in bcomf3_weights), 4) == 29.4355
    assert round(sum(row.target_weight_pct for row in bemew_weights), 6) == 33.333332
    assert sum(row.target_weight_pct for row in brnt_weights) == 100.0
    assert sum(row.target_weight_pct for row in crud_weights) == 100.0
    assert sum(row.target_weight_pct for row in heat_weights) == 100.0
    assert sum(row.target_weight_pct for row in ugas_weights) == 100.0
    assert round(sum(row.target_weight_pct for row in aige_weights), 2) == 100.0
    assert round(sum(row.target_weight_pct for row in aigo_weights), 2) == 100.01
    calendars = {index["id"]: index["calendar_id"] for index in indexes}
    assert calendars["SPGSCI"] == "nyse_projected"
    assert calendars["SPGSCI_DR"] == "nyse_projected"
    assert calendars["BEMEWTR"] == "nymex_lme_intersection_projected"
    assert calendars["BCLMT4T"] == "cme_group_energy_projected"

    events = generate_methodology_events(indexes, as_of=date(2026, 8, 5), months=1)
    gsci_wti = [row for row in events if row.index_id == "SPGSCI" and row.product == "wti"]
    gsci_brent = [row for row in events if row.index_id == "SPGSCI" and row.product == "brent"]
    bcom_wti = [row for row in events if row.index_id == "BCOM" and row.product == "wti"]
    bcomf3_wti = [row for row in events if row.index_id == "BCOMF3" and row.product == "wti"]
    bemew_wti = [row for row in events if row.index_id == "BEMEWTR" and row.product == "wti"]
    brnt = [row for row in events if row.index_id == "BCOMCO4T" and row.product == "brent"]
    crud = [row for row in events if row.index_id == "BCLMT4T" and row.product == "wti"]
    heat = [row for row in events if row.index_id == "BCOMHO4T" and row.product == "ulsd"]
    assert (gsci_wti[0].from_contract, gsci_wti[0].to_contract) == ("CLU26", "CLV26")
    assert (gsci_brent[0].from_contract, gsci_brent[0].to_contract) == ("LCOV26", "LCOX26")
    assert (bcom_wti[0].from_contract, bcom_wti[0].to_contract) == ("CLU26", "CLX26")
    assert (bcomf3_wti[0].from_contract, bcomf3_wti[0].to_contract) == ("CLF27", "CLF27")
    assert [row.roll_date for row in bemew_wti] == [
        "2026-08-03", "2026-08-04", "2026-08-05", "2026-08-06",
    ]
    assert (bemew_wti[0].from_contract, bemew_wti[0].to_contract) == ("CLU26", "CLV26")
    assert (brnt[0].from_contract, brnt[0].to_contract) == ("LCOX26", "LCOX26")
    assert all(row.status == "projected_no_contract_change" for row in brnt)
    assert [row.roll_date for row in crud[:5]] == [
        "2026-08-07", "2026-08-10", "2026-08-11", "2026-08-12", "2026-08-13",
    ]
    assert [(row.from_contract, row.to_contract) for row in crud[::5]] == [
        ("CLV26", "CLX26"), ("CLX26", "CLZ26"), ("CLZ26", "CLF27"),
    ]
    assert (heat[0].from_contract, heat[0].to_contract) == ("HOU26", "HOX26")

    assert SPGSCI_ENERGY_LEADS_BY_YEAR[2026] == {
        "wti": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "ulsd": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "rbob": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "brent": (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2),
        "gasoil": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
        "natural_gas": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 1),
    }


def test_spgsci_contract_table_stops_at_its_published_annual_boundary():
    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    events = generate_methodology_events(indexes, as_of=date(2026, 11, 1), months=3)
    november = next(
        row
        for row in events
        if row.index_id == "SPGSCI" and row.product == "wti" and row.calendar_month == "2026-11"
    )
    december = next(
        row
        for row in events
        if row.index_id == "SPGSCI" and row.product == "wti" and row.calendar_month == "2026-12"
    )
    january = next(
        row
        for row in events
        if row.index_id == "SPGSCI" and row.product == "wti" and row.calendar_month == "2027-01"
    )
    assert (november.from_contract, november.to_contract) == ("CLZ26", "CLF27")
    assert november.status == "projected_methodology"
    assert (december.from_contract, december.to_contract) == ("CLF27", "")
    assert december.status == "projected_calendar_only_annual_contract_table_pending"
    assert (january.from_contract, january.to_contract) == ("", "")
    assert january.status == "projected_calendar_only_annual_contract_table_pending"


def test_named_market_calendars_and_bemew_standing_contract_table_remain_distinct():
    cme_days = projected_business_days(
        2026, 1, calendar_id="cme_group_energy_projected"
    )
    nyse_days = projected_business_days(2026, 1, calendar_id="nyse_projected")
    assert date(2026, 1, 19) in cme_days
    assert date(2026, 1, 19) not in nyse_days

    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    events = generate_methodology_events(indexes, as_of=date(2026, 12, 1), months=2)
    december = next(
        row
        for row in events
        if row.index_id == "BEMEWTR" and row.product == "wti" and row.calendar_month == "2026-12"
    )
    january = next(
        row
        for row in events
        if row.index_id == "BEMEWTR" and row.product == "wti" and row.calendar_month == "2027-01"
    )
    assert (december.from_contract, december.to_contract) == ("CLF27", "CLG27")
    assert (january.from_contract, january.to_contract) == ("CLG27", "CLH27")
    assert {december.status, january.status} == {"projected_methodology"}

    may_events = generate_methodology_events(
        indexes,
        as_of=date(2027, 5, 1),
        months=1,
    )
    bemew_may = [
        row
        for row in may_events
        if row.index_id == "BEMEWTR" and row.product == "wti"
    ]
    assert [row.roll_date for row in bemew_may] == [
        "2027-05-04",
        "2027-05-05",
        "2027-05-06",
        "2027-05-07",
    ]


def test_roll_intelligence_keeps_targets_and_observed_holdings_separate(tmp_path):
    roll_output = tmp_path / "roll_output"
    result = build(
        PUBLIC_ROLL_ROOT,
        as_of=date(2026, 8, 5),
        months=3,
        output_dir=roll_output,
    )
    report = build_roll_intelligence(roll_output, as_of=date(2026, 8, 5))
    assert result["configured_funds"] == 33
    assert result["latest_holding_rows"] == 0
    assert len(report.funds) == 33
    assert (roll_output / "coverage_certification.csv").exists()
    assert {fund.certification_code for fund in report.funds} == {"GAP", "C-SWAP"}
    assert report.summary_windows
    gsg = next(fund for fund in report.funds if fund.ticker == "GSG")
    uso = next(fund for fund in report.funds if fund.ticker == "USO")
    hger = next(fund for fund in report.funds if fund.ticker == "HGER")
    assert len(gsg.mix) == 6
    assert all("official index target" in line.basis for line in gsg.mix)
    assert uso.mix[0].weight_pct is None
    assert "unrestricted automatic source" in uso.mix[0].weight_label
    assert hger.certification_code == "C-SWAP"
    assert hger.mix[0].quantity_label == "N/A - no direct fund futures lots"
    payload = json.loads((roll_output / "roll_intelligence_report.json").read_text(encoding="utf-8"))
    assert payload["evidence_boundary"]


def test_dated_official_input_overrides_gap_without_touching_source_project(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    (root / "inputs" / "holdings").mkdir(parents=True)
    (root / "inputs" / "roll_schedules").mkdir(parents=True)
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "UCO__2026-08-05__holdings.csv",
        root / "inputs" / "holdings" / "UCO__2026-08-05__holdings.csv",
    )
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "UCO__2026-08-05__holdings.csv",
        root / "inputs" / "holdings" / "UCO__2026-08-06__holdings.csv",
    )
    shutil.copy2(
        ROOT / "tests" / "fixtures" / "USO__2026-08-05__rolls.csv",
        root / "inputs" / "roll_schedules" / "USO__2026-08-05__rolls.csv",
    )
    roll_output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 5), months=2, output_dir=roll_output)
    report = build_roll_intelligence(roll_output, as_of=date(2026, 8, 5))
    uco = next(fund for fund in report.funds if fund.ticker == "UCO")
    uso = next(fund for fund in report.funds if fund.ticker == "USO")
    assert uco.holdings_status == "observed_holdings"
    assert len(uco.mix) == 2
    assert uco.holdings_as_of == "2026-08-05"
    html_report = render_positions(report)
    assert "+919" in html_report and "+851" in html_report
    assert '<section id="gasoil">' in html_report
    assert uso.roll_status == "provider_announced"
    assert "Provider announced" in uso.mix[0].next_roll


def test_public_document_refresh_is_network_optional(tmp_path):
    documents = configured_public_documents(PUBLIC_ROLL_ROOT)
    assert {document["purpose"] for document in documents} == {
        "index target weights",
        "roll methodology and designated-contract calendar",
    }
    assert any(
        document["url"].endswith(
            "Bloomberg-Commodity-4-Week-Total-Return-Index-Methodology.pdf"
        )
        for document in documents
    )
    payload = refresh_public_documents(
        PUBLIC_ROLL_ROOT,
        tmp_path,
        as_of=date(2026, 8, 5),
        network_enabled=False,
    )
    assert payload["network_enabled"] is False
    assert all(document["status"] == "demo_network_skipped" for document in payload["documents"])
    assert len(payload["provider_holdings"]) == 33
    assert {row["status"] for row in payload["provider_holdings"]} == {
        "demo_network_skipped",
        "unsupported_live_connector",
    }
    assert next(row for row in payload["provider_holdings"] if row["ticker"] == "HGER")[
        "status"
    ] == "unsupported_live_connector"
    assert payload["normalized_holdings_files"] == []
    assert payload["normalized_roll_schedule_files"] == []


def test_recent_official_holdings_cache_is_bounded_and_auditable(tmp_path):
    holdings_dir = tmp_path / "runs" / "prior" / "roll_data" / "public_sources" / "holdings"
    holdings_dir.mkdir(parents=True)
    cached = holdings_dir / "DBC__2026-08-04__official_public_json_api.csv"
    cached.write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts,contract_expiry\n"
        "DBC,2026-08-04,CLU6,WTI CRUDE FUTURE,13.89%,230189260,230189260,3038,2026-08-20\n",
        encoding="utf-8",
    )
    cached.with_suffix(".csv.meta.json").write_text(
        json.dumps(
            {
                "provider_as_of": "2026-08-04",
                "source_url": "https://example.test/dbc",
                "acquisition": "official_public_json_api",
                "holding_status": "observed_holdings",
            }
        ),
        encoding="utf-8",
    )
    current = tmp_path / "runs" / "current" / "roll_data" / "public_sources"
    result = _recent_official_holdings_cache(
        current,
        ticker="DBC",
        as_of=date(2026, 8, 5),
    )
    assert result is not None
    provider_as_of, rows, metadata, source_file = result
    assert provider_as_of == "2026-08-04"
    assert rows[0]["contracts"] == "3038"
    assert metadata["holding_status"] == "observed_holdings"
    assert source_file.endswith(cached.name)
    assert (
        _recent_official_holdings_cache(
            current,
            ticker="DBC",
            as_of=date(2026, 8, 20),
        )
        is None
    )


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
    assert round(uscf_rows[0]["fund_assets"], 2) == round(565_052_640 / 0.3528, 2)
    assert uscf_rows[0]["fund_assets_currency"] == "USD"
    assert uscf_rows[0]["fund_assets_as_of"] == "2026-08-05"

    html = """
    <span id="snapshot-netAssets">$400,787,331</span>
    <span id="price-asOfDate">as of 8/06/2026</span>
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
    assert all(row["fund_assets"] == 400_787_331 for row in proshares_rows)
    assert all(row["fund_assets_currency"] == "USD" for row in proshares_rows)
    assert all(row["fund_assets_as_of"] == "2026-08-06" for row in proshares_rows)
    _no_aum_as_of, no_aum_rows = parse_proshares_holdings(
        "UCO",
        html.replace('<span id="price-asOfDate">as of 8/06/2026</span>', ""),
    )
    assert all(row["fund_assets"] == "" for row in no_aum_rows)
    assert all(row["fund_assets_as_of"] == "" for row in no_aum_rows)


def test_kraneshares_and_direxion_normalizers_preserve_direct_signed_lots_and_notional():
    kmlm_as_of, kmlm_rows = normalize_kraneshares_holdings(
        "KMLM",
        '''"KMLM Holdings","As of 2026-08-05","Holdings Are Subject To Change"
Rank,"Company Name","% of Net Assets",Ticker,Identifier,Type,"Shares Held","Market Value($)","Notional Value($)"
1,Cash,25.00,,--,Cash,"100,000,000","100,000,000",0
2,"B 09/01/26",25.00,,US123,"Treasury Bill","100,000,000","100,000,000",0
3,"WTI CRUDE FUTURE SEP26",0.00,CLU6,--,Future,300,0,"20,000,000"
4,"NATURAL GAS FUTR SEP26",0.00,NGU26,--,Future,-500,0,"-10,000,000"
''',
    )
    assert kmlm_as_of == "2026-08-05"
    assert [row["ticker"] for row in kmlm_rows] == ["CLU6", "NGU26"]
    assert [row["contracts"] for row in kmlm_rows] == ["300", "-500"]
    assert [row["weight"] for row in kmlm_rows] == ["5.00000000%", "-2.50000000%"]
    assert all(row["fund_assets"] == 400_000_000 for row in kmlm_rows)

    page_url = "https://kraneshares.com/etf/kmlm/"
    assert kraneshares_holdings_url(
        "KMLM",
        '<a id="full_holdings" href="https://kraneshares.com/csv/08_05_2026_kmlm_holdings.csv">Full Holdings</a>',
        source_url=page_url,
    ) == "https://kraneshares.com/csv/08_05_2026_kmlm_holdings.csv"

    com_as_of, com_rows = normalize_direxion_holdings(
        "COM",
        '''Direxion Auspice Broad Commodity Strategy ETF
COM
Shares Outstanding:3000000

"TradeDate","AccountTicker","StockTicker","SecurityDescription","Shares","Price","MarketValue","Cusip","HoldingsPercent"
"8/6/2026 12:00:00 AM","COM","","CASH","90000000","1","90000000","CASH","90"
"8/6/2026 12:00:00 AM","COM","CLZ6 ","WTI CRUDE FUTURE DEC26","100","100","10000000","CLZ6 COM","10"
"8/6/2026 12:00:00 AM","COM","HOZ6 ","NY HARB ULSD FUT DEC26","50","100","5000000","HOZ6 COM","5"
''',
    )
    assert com_as_of == "2026-08-06"
    assert [row["ticker"] for row in com_rows] == ["CLZ6", "HOZ6"]
    assert [row["contracts"] for row in com_rows] == ["100", "50"]
    assert [row["weight"] for row in com_rows] == ["10.00000000%", "5.00000000%"]
    assert all(row["fund_assets"] == 100_000_000 for row in com_rows)


def test_abrdn_page_and_daily_holdings_preserve_aum_weight_value_and_lots():
    next_data = {
        "props": {
            "pageProps": {
                "pageData": {
                    "fundDetailsData": {
                        "fundId": "fund-1",
                        "name": "abrdn Bloomberg All Commodity Strategy K-1 Free ETF",
                        "correlationFundRangeID": "range-1",
                        "assetClassId": "asset-1",
                        "fundRangeName": "ETF",
                        "fundNameId": "name-1",
                        "shareClassNameId": "share-name-1",
                        "fundSizeValue": "2917512832.62",
                        "fundSizeCurrency": "USD",
                        "fundSizeValueDate": "2026-08-05T00:00:00",
                        "selectedShareclass": {"id": "share-1", "isin": "US0032611040"},
                    }
                },
                "layoutData": {
                    "sitecore": {
                        "context": {
                            "language": "en-US",
                            "site": {"name": "Investor"},
                            "fundsConfiguration": {
                                "countryInvestors": {
                                    "countryCode": "USA",
                                    "investorType": "1,4",
                                    "jurisdiction": "Live",
                                    "literatureAuthorization": "1",
                                }
                            },
                        }
                    }
                },
            }
        }
    }
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script>'
    request_body, metrics = parse_abrdn_fund_page("BCI", html)
    previous = next_data["props"]["pageProps"]
    current = {"page": {"pageData": previous["pageData"], "layout": previous["layoutData"]}}
    current_html = html.replace(json.dumps(next_data), json.dumps({"props": {"pageProps": current}}))
    assert parse_abrdn_fund_page("BCI", current_html) == (request_body, metrics)
    assert request_body["holdingType"] == 2
    assert request_body["take"] == 1000
    assert metrics == {
        "fund_assets": 2917512832.62,
        "fund_assets_currency": "USD",
        "fund_assets_as_of": "2026-08-05",
        "share_class_id": "share-1",
        "fund_id": "fund-1",
        "isin": "US0032611040",
    }

    provider_as_of, rows = normalize_abrdn_holdings(
        "BCI",
        {
            "reportDate": "2026-08-05T00:00:00",
            "results": [
                {
                    "rowLabel": "NYMEX WTI Crude Oil Future Sep 2026",
                    "columns": [
                        {"invariantColumnLabel": "Asset Group", "columnRowValue": "F"},
                        {"invariantColumnLabel": "Reuters Ticker", "columnRowValue": "CLU6"},
                        {"invariantColumnLabel": "Maturity Date", "columnRowValue": "08/20/2026"},
                        {"invariantColumnLabel": "Weight", "columnRowValue": "4.00%"},
                        {"invariantColumnLabel": "Market Value", "columnRowValue": "$232,310,820"},
                        {"invariantColumnLabel": "Shares/Par", "columnRowValue": "3,066"},
                    ],
                }
            ],
        },
        metrics=metrics,
    )
    assert provider_as_of == "2026-08-05"
    assert rows[0]["ticker"] == "CLU6"
    assert rows[0]["weight"] == "4.00000000%"
    assert rows[0]["contracts"] == "3,066"
    assert rows[0]["fund_assets"] == 2917512832.62


def test_amundi_factsheet_keeps_current_benchmark_mix_and_marks_synthetic_lots():
    provider_as_of, rows, metrics = normalize_amundi_factsheet_text(
        "LYTR",
        """Monthly factsheet 30/06/2026
        Assets Under Management (AUM): 1,615.70 (million EUR)
        Natural Gas 11.02% Gasoil 8.19% Brent Oil 7.54% Crude Oil 7.53%
        """,
    )
    assert provider_as_of == "2026-06-30"
    assert metrics["fund_assets"] == 1_615_700_000
    assert metrics["fund_assets_currency"] == "EUR"
    assert {row["description"].split()[2] for row in rows} == {
        "Natural", "Gasoil", "Brent", "Crude",
    }
    assert [row["weight"] for row in rows] == [
        "7.53000000%", "7.54000000%", "8.19000000%", "11.02000000%",
    ]
    assert all(row["contracts"] == "" for row in rows)


def test_amundi_month_end_factsheet_has_a_separate_valuation_date():
    report_date, rows, metrics = normalize_amundi_factsheet_text(
        "LYTR", "FACTSHEET 31/10/2026 Assets Under Management (AUM) 1,912.20 "
        "( million EUR ; 30/10/2026 ) Brent Oil 11.36% Crude Oil 10.85% Gasoil 10.28% Natural Gas 9.18%"
    )
    assert report_date == "2026-10-31"
    assert metrics["fund_assets_as_of"] == "2026-10-30"
    assert all(row["fund_assets_as_of"] == "2026-10-30" for row in rows)


def test_ishares_and_wisdomtree_product_metrics_remain_dated_and_semantically_separate():
    assert parse_ishares_fund_assets(
        "COMT",
        '<div aria-label="$1,171,996,539 as of Aug 05, 2026">Net Assets of Fund</div>',
    ) == {
        "fund_assets": 1_171_996_539.0,
        "fund_assets_currency": "USD",
        "fund_assets_as_of": "2026-08-05",
    }
    wisdomtree_metrics = parse_wisdomtree_product_page(
        "BRNT",
        "<div>Total AUM of fund US$819,824,254</div><div>As of 04/08/2026</div>",
    )
    assert wisdomtree_metrics["fund_assets"] == 819_824_254
    assert wisdomtree_metrics["fund_assets_as_of"] == "2026-08-04"
    provider_as_of, rows, metrics = normalize_wisdomtree_factsheet_text(
        "BRNT",
        """Document Date: 30/06/2026 JE00B78CGV99 BCOMCO4T
        Synthetic - fully funded collateralised swap""",
        metrics=wisdomtree_metrics,
    )
    assert provider_as_of == "2026-06-30"
    assert rows[0]["as_of"] == "2026-06-30"
    assert rows[0]["fund_assets_as_of"] == "2026-08-04"
    assert rows[0]["weight"] == "100.00000000%"
    assert rows[0]["contracts"] == ""
    assert metrics["document_as_of"] == "2026-06-30"

    funds, _indexes = load_catalog(PUBLIC_ROLL_ROOT)
    aige = next(fund for fund in funds if fund["ticker"] == "AIGE")
    provider_as_of, rows, metrics = normalize_wisdomtree_factsheet_text(
        "AIGE",
        """Document Date: 30/06/2026 GB00B15KYB02 BCOMEN4T
        Synthetic - fully funded collateralised swap""",
        metrics={
            "fund_assets": 135_529_998,
            "fund_assets_currency": "USD",
            "fund_assets_as_of": "2026-07-27",
        },
        fund=aige,
    )
    assert provider_as_of == "2026-07-27"
    assert len(rows) == 6
    assert round(sum(float(row["weight"].rstrip("%")) for row in rows), 2) == 100.0
    assert all(row["contracts"] == "" for row in rows)
    assert metrics["benchmark_components_as_of"] == "2026-07-27"


def test_synthetic_factsheet_rows_never_become_direct_fund_lots(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    (root / "inputs" / "roll_schedules").mkdir(parents=True)
    holdings_dir.mkdir(parents=True)
    _provider_as_of, rows, _metrics = normalize_amundi_factsheet_text(
        "LYTR",
        """30/06/2026 Assets Under Management (AUM): 1,615.70 (million EUR)
        Natural Gas 11.02% Gasoil 8.19% Brent Oil 7.54% Crude Oil 7.53%""",
    )
    path = holdings_dir / "LYTR__2026-06-30__official_monthly_factsheet_pdf.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    path.with_suffix(".csv.meta.json").write_text(
        json.dumps(
            {
                "provider_as_of": "2026-06-30",
                "source_url": "https://example.test/amundi.pdf",
                "holding_status": "benchmark_component_weight_synthetic_replication",
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 6), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 6))
    lytr = next(fund for fund in report.funds if fund.ticker == "LYTR")
    assert lytr.holdings_status == "benchmark_component_weight_synthetic_replication"
    assert lytr.fund_assets_label == "Fund AUM: EUR 1.62bn as of 2026-06-30"
    assert all(line.contract == "Synthetic index exposure" for line in lytr.mix)
    assert all(
        line.quantity_label == "No direct vehicle futures lots (synthetic exposure)"
        for line in lytr.mix
    )


def test_new_official_holding_connectors_preserve_lots_weights_and_lookthrough_netting():
    invesco_as_of, invesco_rows = normalize_invesco_holdings(
        "DBC",
        {
            "effectiveBusinessDate": "2026-08-04",
            "holdingsFutures": [
                {
                    "ticker": "CLU6",
                    "issuerName": "NYMEX Light Sweet Crude Oil Future",
                    "securityTypeName": "Commodity Future",
                    "units": 912.450352,
                    "marketValueBase": 69136363.149531,
                    "percentageOfTotalNetAssets": 2.686137,
                    "contractExpiryDate": "2026-08-20",
                },
                {
                    "ticker": "CLU6",
                    "issuerName": "NYMEX Light Sweet Crude Oil Future",
                    "securityTypeName": "Commodity Future",
                    "units": -76.240296,
                    "marketValueBase": -5776727.23205,
                    "percentageOfTotalNetAssets": -0.224442,
                    "contractExpiryDate": "2026-08-20",
                },
                {
                    "ticker": "HOM7",
                    "issuerName": "NYMEX NY Harbor ULSD Futures",
                    "securityTypeName": "Commodity Future",
                    "units": 181.408648,
                    "marketValueBase": 22836917.870074,
                    "percentageOfTotalNetAssets": 0.887277,
                    "contractExpiryDate": "2027-05-28",
                },
            ],
        },
    )
    assert invesco_as_of == "2026-08-04"
    crude = next(row for row in invesco_rows if row["ticker"] == "CLU6")
    assert round(crude["contracts"], 6) == 836.210056
    assert crude["weight"] == "2.46169500%"
    assert crude["contract_expiry"] == "2026-08-20"
    assert round(crude["fund_assets"]) == 2_573_820_562
    assert crude["fund_assets_currency"] == "USD"
    assert crude["fund_assets_as_of"] == "2026-08-04"

    ishares_as_of, ishares_rows = normalize_ishares_holdings(
        "COMT",
        """iShares GSCI Commodity Dynamic Roll Strategy ETF
Fund Holdings as of,"Aug 04, 2026"

Ticker,Name,Type,Market Value,Weight (%),Notional Value,Quantity,Maturity
CASH,Cash,CASH,"1,000.00",100,"1,000.00","1,000.00",-
HOZ6,Heating Oil Dec 26,FUTURE,0,0,250,10,"Nov 30, 2026"
""",
    )
    assert ishares_as_of == "2026-08-04"
    assert ishares_rows[0]["weight"] == "25.00000000%"
    assert ishares_rows[0]["contracts"] == "10"
    assert ishares_rows[0]["contract_expiry"] == "2026-11-30"

    first_trust_as_of, first_trust_rows = parse_first_trust_holdings(
        "TEST",
        """<div>Fund Holdings of the Fund as of 8/4/2026</div>
<span id="ContentPlaceHolder1_HoldingsListing_lblFuturesSectionTitle">Futures **</span>
<table>
  <tr><td>Security Name</td><td>Identifier</td><td>Classification</td>
      <td>Shares / Contracts</td><td>Notional Value</td><td>Weighting</td></tr>
  <tr><td>NY Harb ULSD Fut Sep26</td><td>HOU6</td><td>Energy</td>
      <td>447.0000</td><td>$70,787,367.00</td><td>2.38%</td></tr>
</table>""",
    )
    assert first_trust_as_of == "2026-08-04"
    assert first_trust_rows[0]["ticker"] == "HOU6"
    assert first_trust_rows[0]["contracts"] == "447.0000"
    assert round(first_trust_rows[0]["fund_assets"]) == 2_974_259_118
    assert first_trust_rows[0]["fund_assets_currency"] == "USD"
    assert first_trust_rows[0]["fund_assets_as_of"] == "2026-08-04"


def test_invesco_aum_uses_published_non_futures_value_weight_pairs():
    provider_as_of, rows = normalize_invesco_holdings(
        "PDBC",
        {
            "effectiveBusinessDate": "2026-08-05",
            "holdingsFutures": [
                {
                    "ticker": "CLU6",
                    "issuerName": "NYMEX Light Sweet Crude Oil Future",
                    "securityTypeName": "Commodity Future",
                    "units": 100,
                    "marketValueBase": 7_500_000,
                    "percentageOfTotalNetAssets": None,
                    "contractExpiryDate": "2026-08-20",
                }
            ],
            "holdingsCollateral": [
                {
                    "issuerName": "United States Treasury Bill",
                    "marketValueBase": 800_000_000,
                    "percentageOfTotalNetAssets": 80.0,
                }
            ],
        },
    )
    assert provider_as_of == "2026-08-05"
    assert rows[0]["fund_assets"] == 1_000_000_000
    assert rows[0]["fund_assets_as_of"] == "2026-08-05"


def test_invesco_lookthrough_aum_uses_parent_not_subsidiary_percentage_basis():
    _provider_as_of, rows = normalize_invesco_holdings(
        "PDBC",
        {
            "effectiveBusinessDate": "2026-08-05",
            "holdings": [
                {
                    "ticker": "PARENT-COLLATERAL",
                    "securityTypeName": "Money Market Fund, Taxable",
                    "assetClass": "EQUITY",
                    "marketValueBase": 5_000_000_000,
                    "percentageOfTotalNetAssets": 80.0,
                },
                {
                    "ticker": "SUBSIDIARY-CASH",
                    "securityTypeName": "Currency Collateral",
                    "assetClass": "CASH",
                    "marketValueBase": 200_000_000,
                    "percentageOfTotalNetAssets": 10.0,
                },
            ],
            "holdingsFutures": [
                {
                    "ticker": "CLU6",
                    "issuerName": "NYMEX Light Sweet Crude Oil Future",
                    "securityTypeName": "Commodity Future",
                    "assetClass": "DERIVATIVE",
                    "units": 100,
                    "marketValueBase": 50_000_000,
                    "percentageOfTotalNetAssets": 2.5,
                    "contractExpiryDate": "2026-08-20",
                }
            ],
        },
    )

    assert rows[0]["fund_assets"] == 6_250_000_000


def test_dynamic_and_modified_optimum_yield_windows_use_current_public_rules():
    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    events = generate_methodology_events(indexes, as_of=date(2026, 8, 5), months=1)
    dbiq = [
        event
        for event in events
        if event.index_id == "DBIQ_OY_CRUDE" and event.product == "wti"
    ]
    dynamic = [
        event
        for event in events
        if event.index_id == "SPGSCI_DR" and event.product == "ulsd"
    ]
    assert [event.roll_date for event in dbiq] == [
        "2026-08-04",
        "2026-08-05",
        "2026-08-06",
        "2026-08-07",
        "2026-08-10",
    ]
    assert [event.roll_date for event in dynamic] == [
        "2026-08-07",
        "2026-08-10",
        "2026-08-11",
        "2026-08-12",
        "2026-08-13",
    ]
    assert all(not event.to_contract for event in [*dbiq, *dynamic])


def test_uscf_official_roll_csv_normalizes_configured_funds_only():
    funds, _indexes = load_catalog(PUBLIC_ROLL_ROOT)
    source = "https://example.test/uscf-rolls.csv"
    rows = normalize_uscf_roll_schedule(
        """USCF Roll Dates 2026,,
FUND,Roll Begin,Roll End
USO,3-Aug-26,7-Aug-26
USL,6-Aug-26,
UNG,13-Aug-26,18-Aug-26
UNL,13-Aug-26,
BNO,14-Aug-26,19-Aug-26
""",
        funds=funds,
        source_url=source,
    )
    assert [row["fund_ticker"] for row in rows] == ["USO", "USL", "UNG", "UNL", "BNO"]
    assert rows[0]["roll_start"] == "2026-08-03"
    assert rows[1]["roll_date"] == "2026-08-06"
    assert rows[2]["product"] == "natural_gas"
    assert rows[3]["roll_date"] == "2026-08-13"
    assert rows[4]["product"] == "brent"
    assert all(row["status"] == "provider_announced" for row in rows)


def test_uscf_multi_commodity_calendar_remains_a_fund_level_window():
    funds, _indexes = load_catalog(PUBLIC_ROLL_ROOT)
    rows = normalize_uscf_roll_schedule(
        """FUND,Roll Begin,Roll End
USCI,26-Aug-26,31-Aug-26
""",
        funds=funds,
        source_url="https://example.test/uscf-rolls.csv",
    )
    assert {row["product"] for row in rows} == {
        "wti",
        "brent",
        "ulsd",
        "rbob",
        "gasoil",
        "natural_gas",
    }
    assert all(row["status"] == "provider_announced_fund_window" for row in rows)
    assert all(not row["to_contract"] for row in rows)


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
    (holdings_dir / "USL__2026-08-05__public_api.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "USL,2026-08-05,CLU6,WTI CRUDE FUTURE SEP26,8.0%,4000000,4000000,50\n"
        "USL,2026-08-05,CLV6,WTI CRUDE FUTURE OCT26,8.0%,4000000,4000000,51\n",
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


def test_uscf_labor_day_is_excluded_from_roll_lot_allocation(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    schedules_dir = root / "inputs" / "roll_schedules"
    holdings_dir.mkdir(parents=True)
    schedules_dir.mkdir(parents=True)
    (holdings_dir / "USO__2026-08-10__public_api.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "USO,2026-08-10,CLV6,WTI CRUDE FUTURE Oct26,90.0%,1900000000,1900000000,23264\n",
        encoding="utf-8",
    )
    (schedules_dir / "USCF__2026-01-01__public_roll_schedule.csv").write_text(
        "fund_ticker,product,roll_date,roll_start,roll_end,status,source_url\n"
        "USO,wti,,2026-09-01,2026-09-08,provider_announced,https://example.test/roll.csv\n",
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 11), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 11))

    uso = next(
        row
        for row in report.thirty_day_lot_projections
        if row.owner == "USO" and row.product == "wti"
    )
    assert uso.lots_by_date == {
        "2026-09-01": 4653,
        "2026-09-02": 4653,
        "2026-09-03": 4653,
        "2026-09-04": 4653,
        "2026-09-08": 4652,
    }
    assert "2026-09-07" not in uso.lots_by_date
    assert all(
        row.roll_date != "2026-09-07"
        for row in report.daily_product_roll_totals
    )
    uso_window = next(
        window
        for window in report.summary_windows
        if window.fund_ticker == "USO" and window.roll_start == "2026-09-01"
    )
    assert uso_window.estimated_lots_per_day == 4653


def test_nearest_lot_allocations_are_integral_and_reconcile_to_the_book():
    assert nearest_lot(10.49) == 10
    assert nearest_lot(10.5) == 11
    assert nearest_lot(-10.5) == -11
    allocations = allocate_nearest_lots(
        10,
        [("day-1", 25), ("day-2", 25), ("day-3", 25), ("day-4", 25)],
    )
    assert allocations == {"day-1": 3, "day-2": 3, "day-3": 2, "day-4": 2}
    assert sum(allocations.values()) == 10
    assert all(isinstance(value, int) for value in allocations.values())


def test_unl_announced_ladder_roll_moves_only_the_lead_contract_twelve_months(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    schedules_dir = root / "inputs" / "roll_schedules"
    holdings_dir.mkdir(parents=True)
    schedules_dir.mkdir(parents=True)
    (holdings_dir / "UNL__2026-08-05__public_api.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "UNL,2026-08-05,NGU26,NATURAL GAS FUTR SEP26,8.0%,1500000,1500000,42\n"
        "UNL,2026-08-05,NGV26,NATURAL GAS FUTR OCT26,8.0%,1500000,1500000,43\n",
        encoding="utf-8",
    )
    (schedules_dir / "USCF__2026-01-01__public_roll_schedule.csv").write_text(
        "fund_ticker,product,roll_date,roll_start,roll_end,status,source_url\n"
        "UNL,natural_gas,2026-08-13,,,provider_announced,https://example.test/roll.csv\n",
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 6), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 6))
    unl = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "UNL" and row.product == "natural_gas"
    )
    assert (unl.from_contract, unl.to_contract) == ("NGU26", "NGU27")
    assert unl.lots_by_date == {"2026-08-13": 42.0}
    unl_detail = next(fund for fund in report.funds if fund.ticker == "UNL")
    lead = next(line for line in unl_detail.mix if line.contract == "NGU26")
    deferred = next(line for line in unl_detail.mix if line.contract == "NGV26")
    assert "NGU26 -> NGU27" in lead.next_roll
    assert deferred.next_roll.startswith("Not outgoing this cycle")


def test_dynamic_index_fund_keeps_direct_lots_without_inventing_a_roll_date(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    (root / "inputs" / "roll_schedules").mkdir(parents=True)
    holdings_dir.mkdir(parents=True)
    path = holdings_dir / "KMLM__2026-08-05__official_public_csv_kraneshares.csv"
    path.write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "KMLM,2026-08-05,CLU6,WTI CRUDE FUTURE SEP26,6.2%,25000000,0,338\n"
        "KMLM,2026-08-05,HOU6,NY HARB ULSD FUT SEP26,6.5%,26400000,0,166\n",
        encoding="utf-8",
    )
    path.with_suffix(".csv.meta.json").write_text(
        json.dumps(
            {
                "provider_as_of": "2026-08-05",
                "source_url": "https://kraneshares.com/etf/kmlm/",
                "holding_status": "observed_holdings_calculated_weight",
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 6), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 6))
    kmlm = next(fund for fund in report.funds if fund.ticker == "KMLM")
    assert kmlm.certification_code == "B-DYNAMIC"
    assert kmlm.roll_status == "observed_from_holdings"
    assert {line.product: line.quantity_label for line in kmlm.mix} == {
        "wti": "338 lots",
        "ulsd": "166 lots",
    }
    assert all("Dynamic roll" in line.next_roll for line in kmlm.mix)
    assert not any(line.roll_lots_label for line in kmlm.mix)


def test_next_five_trading_day_lots_use_only_confirmed_direct_outgoing_books(tmp_path):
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
    (holdings_dir / "USL__2026-08-05__public_api.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "USL,2026-08-05,CLU6,WTI CRUDE FUTURE SEP26,8.0%,4000000,4000000,50\n"
        "USL,2026-08-05,CLV6,WTI CRUDE FUTURE OCT26,8.0%,4000000,4000000,51\n",
        encoding="utf-8",
    )
    (holdings_dir / "BCI__2026-08-05__official.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "BCI,2026-08-05,CLU6,WTI CRUDE FUTURE SEP26,4%,1000000,1000000,100\n"
        "BCI,2026-08-05,HOU6,NY HARB ULSD FUT SEP26,2%,500000,500000,50\n"
        "BCI,2026-08-05,RBU6,GASOLINE RBOB FUT SEP26,1%,250000,250000,25\n"
        "BCI,2026-08-05,LGOU6,LOW SU GASOIL SEP26,1%,100000,100000,10\n"
        "BCI,2026-08-05,LCOX6,BRENT CRUDE NOV26,4%,800000,800000,8\n",
        encoding="utf-8",
    )
    gsg_path = holdings_dir / "GSG__2026-08-04__official.csv"
    gsg_path.write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts,contract_expiry\n"
        "GSG,2026-08-04,BBU6,GSCI EXCESS RETRN SEP 26,99.85%,881259532,0,22343,2026-09-16\n",
        encoding="utf-8",
    )
    gsg_path.with_suffix(".csv.meta.json").write_text(
        json.dumps(
            {
                "provider_as_of": "2026-08-04",
                "source_url": "https://www.ishares.com/us/products/239757/ishares-sp-gsci-commodityindexed-trust-fund",
                "holding_status": "observed_index_future_overlay",
            }
        ),
        encoding="utf-8",
    )
    (holdings_dir / "COMT__2026-08-04__official.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "COMT,2026-08-04,CLU7,WTI CRUDE SEP27,15%,182375880,0,2671\n",
        encoding="utf-8",
    )
    (holdings_dir / "USCI__2026-08-05__official.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "USCI,2026-08-05,CLV6,WTI CRUDE FUTURE OCT26,7%,75000000,75000000,1000\n",
        encoding="utf-8",
    )
    (schedules_dir / "USCF__2026-01-01__public_roll_schedule.csv").write_text(
        "fund_ticker,product,roll_date,roll_start,roll_end,status,source_url\n"
        "USO,wti,,2026-08-03,2026-08-07,provider_announced,https://example.test/roll.csv\n"
        "USL,wti,,2026-08-06,2026-08-06,provider_announced,https://example.test/roll.csv\n"
        "USCI,wti,,2026-08-07,2026-08-13,provider_announced_fund_window,https://example.test/roll.csv\n",
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 6), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 6))
    assert report.next_trading_days == (
        "2026-08-07",
        "2026-08-10",
        "2026-08-11",
        "2026-08-12",
        "2026-08-13",
    )
    assert report.projection_dates == (
        "2026-08-06",
        "2026-08-07",
        "2026-08-10",
        "2026-08-11",
        "2026-08-12",
        "2026-08-13",
    )
    uso = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "USO" and row.product == "wti"
    )
    assert uso.lots_by_date == {"2026-08-06": 3756.0, "2026-08-07": 3756.0}
    usl = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "USL" and row.product == "wti"
    )
    assert usl.from_contract == "CLU26"
    assert usl.to_contract == "CLU27"
    assert usl.lots_by_date == {"2026-08-06": 50.0}
    bci_wti = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "BCI" and row.product == "wti"
    )
    assert bci_wti.lots_by_date["2026-08-10"] == 20.0
    summaries = aggregate_five_day_lot_projections(report)
    summary_order = [summary.owner for summary in summaries]
    assert summary_order.index("BCI") < summary_order.index("DBC")
    gsg = [
        row
        for row in report.five_day_lot_projections
        if row.owner == "S&P GSCI / GSG look-through"
    ]
    assert gsg and all(value is None for row in gsg for value in row.lots_by_date.values())
    assert {row.lot_basis for row in gsg} == {"not_applicable_index_future_overlay"}
    assert {row.fund_ticker for row in gsg} == {"GSG"}
    comt = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "COMT" and row.product == "wti"
    )
    assert comt.lot_basis == "not_projected_dynamic_destination_unconfirmed"
    assert all(value is None for value in comt.lots_by_date.values())
    brnt = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "BRNT" and row.product == "brent"
    )
    assert set(brnt.lots_by_date.values()) == {None}
    assert brnt.lot_basis == "not_applicable_synthetic_no_contract_change"
    usci = next(
        row
        for row in report.five_day_lot_projections
        if row.owner == "USCI" and row.product == "wti"
    )
    assert usci.from_contract == "CLV26"
    assert usci.to_contract == ""
    assert usci.lot_basis == "not_projected_dynamic_destination_unconfirmed"
    assert set(usci.lots_by_date.values()) == {None}
    brnt_detail = next(fund for fund in report.funds if fund.ticker == "BRNT")
    assert all(not line.roll_lots_label for line in brnt_detail.mix)
    bci_detail = next(fund for fund in report.funds if fund.ticker == "BCI")
    unchanged_brent = next(line for line in bci_detail.mix if line.contract == "LCOX26")
    assert unchanged_brent.roll_lots_label == ""
    gsci_windows = [row for row in report.summary_windows if row.index_id == "SPGSCI"]
    assert gsci_windows
    assert {row.owner for row in gsci_windows} == {
        "S&P GSCI / GSG look-through"
    }
    assert all(row.outgoing_lots is None for row in gsci_windows)


def test_multi_tenor_synthetic_sleeves_keep_distinct_contract_paths(tmp_path):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    holdings_dir.mkdir(parents=True)
    crud_path = holdings_dir / "CRUD__2026-07-27__official.csv"
    crud_path.write_text(
        "fund_ticker,as_of,ticker,description,weight,contracts,fund_assets,fund_assets_currency,fund_assets_as_of\n"
        "CRUD,2026-07-27,,WTI Multi-Tenor Sleeve 1 futures benchmark exposure,33.333333%,,1164743824,USD,2026-07-27\n"
        "CRUD,2026-07-27,,WTI Multi-Tenor Sleeve 2 futures benchmark exposure,33.333333%,,1164743824,USD,2026-07-27\n"
        "CRUD,2026-07-27,,WTI Multi-Tenor Sleeve 3 futures benchmark exposure,33.333334%,,1164743824,USD,2026-07-27\n",
        encoding="utf-8",
    )
    crud_path.with_suffix(".csv.meta.json").write_text(
        json.dumps(
            {
                "provider_as_of": "2026-07-27",
                "source_url": "https://www.wisdomtree.com/gb/products/commodities/wisdomtree-wti-crude-oil",
                "holding_status": "benchmark_component_weight_synthetic_replication",
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 6), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 6))
    crud = next(fund for fund in report.funds if fund.ticker == "CRUD")
    assert [line.component for line in crud.mix] == [
        "WTI Multi-Tenor Sleeve 1",
        "WTI Multi-Tenor Sleeve 2",
        "WTI Multi-Tenor Sleeve 3",
    ]
    assert [line.next_roll for line in crud.mix] == [
        "Aug 7-13, 2026; CLV26 -> CLX26 (Projected methodology)",
        "Aug 7-13, 2026; CLX26 -> CLZ26 (Projected methodology)",
        "Aug 7-13, 2026; CLZ26 -> CLF27 (Projected methodology)",
    ]
