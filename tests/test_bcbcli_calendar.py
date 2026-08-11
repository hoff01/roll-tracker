from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from roll_tracking.calendars import generate_methodology_events
from roll_tracking.pipeline import build, load_catalog
from roll_tracking.reporting import build_roll_intelligence


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROLL_ROOT = ROOT / "public_roll"
METHODOLOGY_URL = (
    "https://assets.bbhub.io/professional/sites/27/"
    "Bloomberg-Commodity-Balanced-WTI-Crude-Oil-Index-Methodology.pdf"
)


def _bcbcli_events(*, as_of: date, months: int = 1):
    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    return [
        row
        for row in generate_methodology_events(indexes, as_of=as_of, months=months)
        if row.index_id == "BCBCLI"
    ]


def test_bcbcli_uses_official_methodology_and_exact_september_sleeves():
    config = json.loads(
        (PUBLIC_ROLL_ROOT / "config" / "index_methodologies.json").read_text(
            encoding="utf-8"
        )
    )
    index = next(row for row in config["indexes"] if row["id"] == "BCBCLI")
    assert index["source_url"] == METHODOLOGY_URL
    assert index["supporting_source_urls"] == [
        "https://www.proshares.com/our-etfs/leveraged-and-inverse/UCO",
        "https://www.proshares.com/our-etfs/leveraged-and-inverse/SCO",
    ]
    assert index["roll_business_days"] == [2, 3]
    assert index["cumulative_roll_in_pct"] == [50, 100]
    assert index["calendar_id"] == "nymex_projected"

    events = _bcbcli_events(as_of=date(2026, 9, 1))
    assert len(events) == 6
    by_sleeve = {
        sleeve: [row for row in events if row.sleeve == sleeve]
        for sleeve in ("monthly", "june_annual", "december_annual")
    }
    assert {row.roll_date for row in events} == {"2026-09-02", "2026-09-03"}
    assert {
        sleeve: (rows[0].from_contract, rows[0].to_contract)
        for sleeve, rows in by_sleeve.items()
    } == {
        "monthly": ("CLX26", "CLZ26"),
        "june_annual": ("CLM27", "CLM27"),
        "december_annual": ("CLZ26", "CLZ27"),
    }
    assert [row.target_roll_in_pct for row in by_sleeve["monthly"]] == [50, 100]
    assert {row.status for row in by_sleeve["monthly"]} == {
        "projected_methodology"
    }
    assert {
        row.status
        for sleeve in ("june_annual",)
        for row in by_sleeve[sleeve]
    } == {"projected_no_contract_change"}
    assert {row.status for row in by_sleeve["december_annual"]} == {
        "projected_methodology"
    }


def test_bcbcli_annual_sleeves_are_explicit_in_change_and_no_change_months():
    march = _bcbcli_events(as_of=date(2026, 3, 1))
    march_june = [row for row in march if row.sleeve == "june_annual"]
    march_december = [row for row in march if row.sleeve == "december_annual"]
    assert (march_june[0].from_contract, march_june[0].to_contract) == (
        "CLM26",
        "CLM27",
    )
    assert {row.status for row in march_june} == {"projected_methodology"}
    assert (march_december[0].from_contract, march_december[0].to_contract) == (
        "CLZ26",
        "CLZ26",
    )
    assert {row.status for row in march_december} == {
        "projected_no_contract_change"
    }

    september = _bcbcli_events(as_of=date(2026, 9, 1))
    september_december = [row for row in september if row.sleeve == "december_annual"]
    assert (september_december[0].from_contract, september_december[0].to_contract) == (
        "CLZ26",
        "CLZ27",
    )
    assert {row.status for row in september_december} == {"projected_methodology"}

    october = _bcbcli_events(as_of=date(2026, 10, 1))
    october_december = [row for row in october if row.sleeve == "december_annual"]
    assert (october_december[0].from_contract, october_december[0].to_contract) == (
        "CLZ27",
        "CLZ27",
    )
    assert {row.status for row in october_december} == {
        "projected_no_contract_change"
    }


def test_new_bloomberg_tracker_sources_remain_reference_only_without_fund_mapping():
    _funds, indexes = load_catalog(PUBLIC_ROLL_ROOT)
    reference_ids = {
        "GCOM_FUTURE_TRACKER_ENERGY",
        "GCOM_US_ENERGY_3D",
        "BCEWS_PRE",
        "BCOMEWS_STD",
    }
    configured = {row["id"]: row for row in indexes if row["id"] in reference_ids}
    assert set(configured) == reference_ids
    assert {row["calendar_type"] for row in configured.values()} == {"reference_only"}
    assert all("No configured fund" in row["mapping_note"] or "Benchmark calendar only" in row["mapping_note"] for row in configured.values())
    generated_ids = {
        row.index_id
        for row in generate_methodology_events(
            indexes,
            as_of=date(2026, 8, 1),
            months=2,
        )
    }
    assert not (reference_ids & generated_ids)


def test_current_uco_and_sco_books_project_september_monthly_and_december_sleeves(
    tmp_path: Path,
):
    root = tmp_path / "public_roll"
    shutil.copytree(PUBLIC_ROLL_ROOT / "config", root / "config")
    holdings_dir = root / "inputs" / "holdings"
    (root / "inputs" / "roll_schedules").mkdir(parents=True)
    holdings_dir.mkdir(parents=True)
    (holdings_dir / "UCO__2026-08-06__official_public_html.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "UCO,2026-08-06,CLX6,WTI CRUDE FUTURE NOV26,18.62%,71539050,0,955\n"
        "UCO,2026-08-06,CLZ6,WTI CRUDE FUTURE DEC26,19.71%,75734400,0,1029\n"
        "UCO,2026-08-06,CLM7,WTI CRUDE FUTURE JUN27,19.26%,73984800,0,1063\n",
        encoding="utf-8",
    )
    (holdings_dir / "SCO__2026-08-06__official_public_html.csv").write_text(
        "fund_ticker,as_of,ticker,description,weight,exposure_value,market_value,contracts\n"
        "SCO,2026-08-06,CLX6,WTI CRUDE FUTURE NOV26,-64.66%,-434777640,0,-5804\n"
        "SCO,2026-08-06,CLZ6,WTI CRUDE FUTURE DEC26,-68.45%,-460294400,0,-6254\n"
        "SCO,2026-08-06,CLM7,WTI CRUDE FUTURE JUN27,-66.88%,-449755200,0,-6462\n",
        encoding="utf-8",
    )

    output = tmp_path / "output"
    build(root, as_of=date(2026, 8, 7), months=2, output_dir=output)
    report = build_roll_intelligence(output, as_of=date(2026, 8, 7))
    projections = [
        row
        for row in report.thirty_day_lot_projections
        if row.owner in {"UCO", "SCO"} and row.product == "wti"
    ]
    active = {
        (row.owner, row.from_contract): row
        for row in projections
        if row.from_contract != row.to_contract
    }
    assert set(active) == {
        ("UCO", "CLX26"),
        ("UCO", "CLZ26"),
        ("SCO", "CLX26"),
        ("SCO", "CLZ26"),
    }
    assert active[("UCO", "CLX26")].lots_by_date == {
        "2026-09-02": pytest.approx(477.5),
        "2026-09-03": pytest.approx(477.5),
    }
    assert active[("UCO", "CLZ26")].lots_by_date == {
        "2026-09-02": pytest.approx(514.5),
        "2026-09-03": pytest.approx(514.5),
    }
    assert active[("SCO", "CLX26")].lots_by_date == {
        "2026-09-02": pytest.approx(2902.0),
        "2026-09-03": pytest.approx(2902.0),
    }
    assert active[("SCO", "CLZ26")].lots_by_date == {
        "2026-09-02": pytest.approx(3127.0),
        "2026-09-03": pytest.approx(3127.0),
    }
    assert sum(
        value or 0.0
        for key, row in active.items()
        if key[0] == "UCO"
        for value in row.lots_by_date.values()
    ) == 1984
    assert sum(
        value or 0.0
        for key, row in active.items()
        if key[0] == "SCO"
        for value in row.lots_by_date.values()
    ) == 12058

    unchanged = [
        row
        for row in projections
        if row.from_contract == row.to_contract
        and row.from_contract == "CLM27"
    ]
    assert len(unchanged) == 2
    assert {row.lot_basis for row in unchanged} == {"zero_no_effective_contract_change"}
    assert all(value == 0 for row in unchanged for value in row.lots_by_date.values())
