from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from pace_of_roll.roll_pressure import build_product_roll_pressure
from roll_tracking.pipeline import build
from roll_tracking.reporting import (
    DailyProductRollTotal,
    FiveDayLotProjection,
    HoldingMixLine,
    aggregate_daily_product_roll_totals,
    aggregate_product_roll_horizon,
    build_roll_intelligence,
)


AS_OF = date(2026, 8, 6)
EXPECTED_TOP_15 = (
    ("PDBC", 6_330_000_000, "2026-08-05"),
    ("HGER", 3_693_000_000, "2026-08-06"),
    ("FTGC", 2_995_785_874.44, "2026-08-05"),
    ("BCI", 2_981_000_000, "2026-08-06"),
    ("USO", 1_670_000_000, "2026-08-06"),
    ("DBC", 1_661_000_000, "2026-08-05"),
    ("COMT", 1_182_000_000, "2026-08-06"),
    ("GSG", 903_630_000, "2026-08-06"),
    ("SCO", 669_460_000, "2026-08-06"),
    ("BNO", 598_650_000, "2026-08-06"),
    ("SDCI", 577_950_000, "2026-08-06"),
    ("CMDY", 558_590_000, "2026-08-06"),
    ("NBCM", 424_760_000, "2026-05-31"),
    ("BCD", 402_000_000, "2026-08-06"),
    ("UCO", 400_787_331, "2026-08-06"),
)


@pytest.fixture(scope="module")
def offline_roll_report(tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("offline-roll-pressure")
    root = Path(__file__).resolve().parents[1] / "public_roll"
    build(root, as_of=AS_OF, months=2, output_dir=output_dir)
    return build_roll_intelligence(output_dir, as_of=AS_OF)


def _projection(
    fund: str,
    *,
    status: str,
    lot_basis: str,
    lots: float | None,
    product: str = "wti",
    from_contract: str = "CLU6",
    lots_by_date: dict[str, float | None] | None = None,
) -> FiveDayLotProjection:
    return FiveDayLotProjection(
        owner=fund,
        index_id="",
        fund_ticker=fund,
        product=product,
        product_label=product.upper(),
        from_contract=from_contract,
        to_contract="CLV6",
        status=status,
        lot_basis=lot_basis,
        note="test fixture",
        lots_by_date=lots_by_date or {"2026-08-10": lots},
    )


def _holding_line(
    *,
    product: str,
    month: str,
    contracts: float | None,
    status: str = "observed_holdings",
    contract: str = "provider alias",
    contract_expiry: str = "",
) -> HoldingMixLine:
    return HoldingMixLine(
        component="test component",
        product=product,
        contract=contract,
        contract_month=month,
        contracts=contracts,
        holding_status=status,
        weight_pct=None,
        weight_label="",
        basis="test fixture",
        next_roll="",
        book_value_label="",
        quantity_label="",
        roll_lots_label="",
        contract_expiry=contract_expiry,
    )


def test_offline_config_build_has_exact_ranked_top_15_with_dated_usd_aum(
    offline_roll_report,
):
    ranked = offline_roll_report.top_crude_funds

    assert offline_roll_report.top_crude_fund_target == 15
    assert offline_roll_report.top_crude_fund_coverage == 15
    assert len(ranked) == 15
    assert tuple((row.ticker, row.fund_assets, row.fund_assets_as_of) for row in ranked) == (
        EXPECTED_TOP_15
    )
    assert [row.rank for row in ranked] == list(range(1, 16))
    assert {row.fund_assets_currency for row in ranked} == {"USD"}
    assert all(row.fund_assets_source_url for row in ranked)
    sdci = next(row for row in ranked if row.ticker == "SDCI")
    assert sdci.roll_status == "published_methodology_dynamic_destination"
    assert "dynamic selection" in sdci.roll_policy.lower()
    first_payload = offline_roll_report.as_dict()
    assert offline_roll_report.as_dict()["generated_at"] == first_payload["generated_at"]


def test_daily_totals_keep_evidence_layers_gross_and_exclude_unquantified_rows():
    projections = [
        _projection(
            "ANNOUNCED-LONG",
            status="provider_announced",
            lot_basis="reported_outgoing_book_by_published_step",
            lots=100.0,
        ),
        _projection(
            "ANNOUNCED-INVERSE",
            status="provider_announced_fund_window",
            lot_basis="reported_outgoing_book_by_published_step",
            lots=-40.0,
        ),
        _projection(
            "METHODOLOGY",
            status="projected_methodology",
            lot_basis="reported_outgoing_book_by_published_step",
            lots=25.0,
        ),
        _projection(
            "ACTIVE-UNKNOWN",
            status="provider_announced",
            lot_basis="not_projected_missing_outgoing_book",
            lots=None,
        ),
        _projection(
            "DYNAMIC",
            status="projected_methodology",
            lot_basis="not_projected_dynamic_destination_unconfirmed",
            lots=None,
        ),
        _projection(
            "OVERLAY",
            status="projected_methodology",
            lot_basis="not_applicable_index_future_overlay",
            lots=None,
        ),
        _projection(
            "SWAP-EQUIVALENT",
            status="projected_methodology",
            lot_basis="not_applicable_swap_or_index_equivalent",
            lots=None,
        ),
    ]

    totals = aggregate_daily_product_roll_totals(projections)

    assert len(totals) == 1
    total = totals[0]
    assert total.roll_date == "2026-08-10"
    assert total.product == "wti"
    assert total.announced_lots == 140.0
    assert total.methodology_lots == 25.0
    assert total.total_lots == 165.0
    assert total.contributing_funds == (
        "ANNOUNCED-INVERSE",
        "ANNOUNCED-LONG",
        "METHODOLOGY",
    )


def test_delivery_month_alias_join_and_month_end_cutoff(
    offline_roll_report,
    demo_bundle,
):
    _contracts, _observations, _warnings, demo_reports = demo_bundle
    heating_oil = next(report for report in demo_reports if report.product.key == "heating_oil")
    product_report = replace(
        heating_oil,
        as_of=AS_OF,
        front_security="HOU6 Comdty",
        deferred_security="HOV6 Comdty",
        front_expiry=date(2026, 8, 31),
        deferred_expiry=date(2026, 9, 30),
        front_contract_month="2026-09",
        deferred_contract_month="2026-10",
        latest={
            **heating_oil.latest,
            "trade_date": AS_OF.isoformat(),
            "front_oi": 1_000,
            "deferred_oi": 2_000,
            "front_share": 100.0 / 3.0,
        },
    )
    ranked = replace(
        offline_roll_report.funds[0],
        ticker="RANKED",
        mix=(
            _holding_line(product="ulsd", month="2026-09", contracts=100, contract="HOU6"),
            _holding_line(
                product="ulsd",
                month="2026-09",
                contracts=-30,
                contract="HO Sep 26",
                contract_expiry="2026-08-28",
            ),
            _holding_line(product="ulsd", month="2026-10", contracts=45, contract="HOV6"),
            _holding_line(product="wti", month="2026-09", contracts=900, contract="CLU6"),
            _holding_line(
                product="ulsd",
                month="2026-09",
                contracts=500,
                status="overlay_or_swap_equivalent",
            ),
        ),
    )
    outside_ranking = replace(
        ranked,
        ticker="OUTSIDE",
        mix=(_holding_line(product="ulsd", month="2026-09", contracts=700),),
    )
    ranked_summary = replace(offline_roll_report.top_crude_funds[0], ticker="RANKED")
    daily_totals = (
        DailyProductRollTotal(
            roll_date="2026-08-07",
            product="ulsd",
            product_label="ULSD / Heating Oil",
            announced_lots=10.0,
            methodology_lots=20.0,
            total_lots=30.0,
            contributing_funds=("RANKED",),
        ),
        DailyProductRollTotal(
            roll_date="2026-08-31",
            product="ulsd",
            product_label="ULSD / Heating Oil",
            announced_lots=5.0,
            methodology_lots=0.0,
            total_lots=5.0,
            contributing_funds=("RANKED",),
        ),
        DailyProductRollTotal(
            roll_date="2026-09-01",
            product="ulsd",
            product_label="ULSD / Heating Oil",
            announced_lots=99.0,
            methodology_lots=1.0,
            total_lots=100.0,
            contributing_funds=("RANKED",),
        ),
    )
    roll_report = replace(
        offline_roll_report,
        as_of=AS_OF.isoformat(),
        funds=(ranked, outside_ranking),
        top_crude_funds=(ranked_summary,),
        daily_product_roll_totals=daily_totals,
        month_end_daily_product_roll_totals=daily_totals,
        thirty_day_lot_projections=(
            _projection(
                "RANKED",
                status="provider_announced",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=15.0,
                product="ulsd",
                from_contract="HOU6",
            ),
            _projection(
                "RANKED",
                status="projected_methodology",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=20.0,
                product="ulsd",
                from_contract="HOU6",
            ),
            _projection(
                "RANKED",
                status="provider_announced",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=500.0,
                product="ulsd",
                from_contract="HOU6",
                lots_by_date={"2026-08-31": 500.0},
            ),
        ),
        month_end_lot_projections=(
            _projection(
                "RANKED",
                status="provider_announced",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=15.0,
                product="ulsd",
                from_contract="HOU6",
            ),
            _projection(
                "RANKED",
                status="projected_methodology",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=20.0,
                product="ulsd",
                from_contract="HOU6",
            ),
            _projection(
                "RANKED",
                status="provider_announced",
                lot_basis="reported_outgoing_book_by_published_step",
                lots=500.0,
                product="ulsd",
                from_contract="HOU6",
                lots_by_date={"2026-08-31": 500.0},
            ),
        ),
    )

    pressure = build_product_roll_pressure([product_report], roll_report)[0]

    assert pressure.roll_product == "ulsd"
    assert pressure.front_contract_month == "2026-09"
    assert pressure.tracked_front_gross_lots == 130.0
    assert pressure.tracked_front_signed_lots == 70.0
    assert pressure.deferred_contract_month == "2026-10"
    assert pressure.tracked_deferred_gross_lots == 45.0
    assert pressure.tracked_deferred_signed_lots == 45.0
    assert pressure.announced_lots_to_month_end == 15.0
    assert pressure.methodology_lots_to_month_end == 20.0
    assert pressure.scheduled_lots_to_month_end == 35.0
    assert pressure.observed_unscheduled_lots_to_month_end == 95.0
    assert pressure.observed_unscheduled_fund_count_to_month_end == 1
    assert pressure.observed_unscheduled_positions_to_month_end[0].fund_ticker == "RANKED"
    assert pressure.observed_unscheduled_positions_to_month_end[0].contract_expiry == "2026-08-28"
    assert pressure.total_needed_lots_to_month_end == 130.0
    assert pressure.total_lots_to_month_end == 130.0
    assert pressure.total_lots_pct_front_oi == 13.0
    assert pressure.observed_unscheduled_lots_next_30_days == 95.0
    assert pressure.scheduled_lots_next_30_days == 135.0
    assert pressure.total_needed_lots_next_30_days == 230.0

    horizon = aggregate_product_roll_horizon(roll_report, through=date(2026, 8, 31))
    assert horizon == {
        "ulsd": {
            "announced_lots": 15.0,
            "methodology_lots": 20.0,
            "total_lots": 35.0,
        }
    }


def test_month_end_projection_is_not_truncated_on_day_one(tmp_path):
    root = Path(__file__).resolve().parents[1] / "public_roll"
    build(root, as_of=date(2026, 8, 1), months=2, output_dir=tmp_path)
    report = build_roll_intelligence(tmp_path, as_of=date(2026, 8, 1))

    assert "2026-08-31" not in report.thirty_day_projection_dates
    assert "2026-08-31" in report.month_end_projection_dates


def test_ranked_active_funds_without_projection_rows_remain_visible_as_gaps(
    offline_roll_report,
    demo_bundle,
):
    _contracts, _observations, _warnings, demo_reports = demo_bundle
    pressure = build_product_roll_pressure(demo_reports, offline_roll_report)
    without_active_gaps = replace(
        offline_roll_report,
        funds=tuple(
            fund
            for fund in offline_roll_report.funds
            if fund.ticker not in {"NBCM", "HGER"}
        ),
    )
    pressure_without = build_product_roll_pressure(demo_reports, without_active_gaps)
    wti = next(row for row in pressure if row.roll_product == "wti")
    brent = next(row for row in pressure if row.roll_product == "brent")
    wti_without = next(row for row in pressure_without if row.roll_product == "wti")
    brent_without = next(row for row in pressure_without if row.roll_product == "brent")

    # NBCM is active with no current unrestricted holdings (unknown); HGER is
    # active but swap-based, so direct vehicle futures lots are not applicable.
    assert wti.unknown_fund_count == wti_without.unknown_fund_count + 1
    assert wti.not_applicable_fund_count == wti_without.not_applicable_fund_count + 1
    assert brent.unknown_fund_count == brent_without.unknown_fund_count + 1
    assert brent.not_applicable_fund_count == brent_without.not_applicable_fund_count + 1
    assert (
        wti.unknown_fund_count_next_30_days
        == wti_without.unknown_fund_count_next_30_days + 1
    )
    assert (
        wti.not_applicable_fund_count_next_30_days
        == wti_without.not_applicable_fund_count_next_30_days + 1
    )
    assert (
        brent.unknown_fund_count_next_30_days
        == brent_without.unknown_fund_count_next_30_days + 1
    )
    assert (
        brent.not_applicable_fund_count_next_30_days
        == brent_without.not_applicable_fund_count_next_30_days + 1
    )


def test_product_pressure_carries_three_contract_need_breakdowns(
    offline_roll_report,
    demo_bundle,
):
    _contracts, _observations, _warnings, demo_reports = demo_bundle
    rows = build_product_roll_pressure(demo_reports, offline_roll_report)

    assert len(rows) == len(demo_reports)
    for row, report in zip(rows, demo_reports, strict=True):
        assert len(row.front_three_contracts) == 3
        assert [contract.rank for contract in row.front_three_contracts] == [1, 2, 3]
        assert [contract.contract_month for contract in row.front_three_contracts] == [
            snapshot.contract_month for snapshot in report.front_three_contracts
        ]
        for contract in row.front_three_contracts:
            assert contract.total_known_roll_need_next_30_days == pytest.approx(
                contract.announced_outflow_next_30_days
                + contract.methodology_outflow_next_30_days
                + contract.observed_unscheduled_outflow_next_30_days
            )
        fund_tickers = [detail.fund_ticker for detail in row.fund_roll_details]
        assert fund_tickers
        assert len(fund_tickers) == len(set(fund_tickers))
        assert sum(
            detail.announced_lots_next_30_days for detail in row.fund_roll_details
        ) == pytest.approx(row.announced_lots_next_30_days)
        assert sum(
            detail.methodology_lots_next_30_days for detail in row.fund_roll_details
        ) == pytest.approx(row.methodology_lots_next_30_days)
        assert sum(
            detail.observed_unscheduled_lots_next_30_days
            for detail in row.fund_roll_details
        ) == pytest.approx(row.observed_unscheduled_lots_next_30_days)
        assert sum(
            detail.total_known_lots_next_30_days for detail in row.fund_roll_details
        ) == pytest.approx(row.total_needed_lots_next_30_days)
