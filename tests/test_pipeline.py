from __future__ import annotations

import copy
import json
import re
from datetime import date

import pytest
import matplotlib.pyplot as plt
from PIL import Image
from pypdf import PdfReader

from pace_of_roll import pipeline
from pace_of_roll.charts import (
    _contract_label,
    build_product_figure,
    open_interest_axis_limits,
    open_interest_axis_top,
    percentage_axis_spec,
)
from pace_of_roll.pipeline import ReportFreshnessError, run_pipeline, validate_report_freshness


def test_demo_pipeline_builds_catalog_sized_pdf_and_manifest(tmp_path, settings):
    result = run_pipeline(
        settings,
        as_of=date(2026, 8, 3),
        demo=True,
        email_mode="none",
        output_dir=tmp_path,
    )
    reader = PdfReader(result["pdf_path"])
    manifest = json.loads(result["manifest_path"].read_text(encoding="utf-8"))
    standalone_roll_report = json.loads(
        (result["roll_output_dir"] / "roll_intelligence_report.json").read_text(
            encoding="utf-8"
        )
    )
    product_count = len(settings.products)
    expected_page_count = (
        4
        + product_count
        + (manifest["public_roll"]["build"]["configured_funds"] + 1) // 2
    )
    assert len(reader.pages) == expected_page_count
    assert all(float(page.mediabox.height) > float(page.mediabox.width) for page in reader.pages)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Complete Roll Pull" in (reader.pages[0].extract_text() or "")
    assert "TODAY + NEXT 5 TRADING DAYS" in (reader.pages[0].extract_text() or "")
    assert "ROLL DATES IN THE NEXT 31 DAYS" in (reader.pages[0].extract_text() or "")
    assert "Top 15 Crude-Exposed Commodity Funds" in (reader.pages[1].extract_text() or "")
    assert "Front-Two Open Interest and Month-End Roll Pressure" in (
        reader.pages[2].extract_text() or ""
    )
    assert "Daily Product Roll Lots" in (reader.pages[3].extract_text() or "")
    assert "U BY EXPIRY" in (reader.pages[3].extract_text() or "")
    assert "ALL-IN NEED" in (reader.pages[3].extract_text() or "")
    assert "Fund Holdings and Roll Detail" in text
    compact_text = "".join(text.split())
    for product in settings.products:
        assert "".join(product.common_name.split()) in compact_text
    for report in json.loads(result["manifest_path"].read_text(encoding="utf-8"))["products"]:
        front = _contract_label(report["front_security"])
        deferred = _contract_label(report["deferred_security"])
        assert text.count(f"Share of combined {front} + {deferred} open interest") == 2
        assert text.count(f"Contracts aligned to {front} expiration date") == 2
        assert f"PERCENT COMPLETE ({deferred})" in text
        assert f"{front}% + {deferred}% = 100%" in text
        product = next(product for product in settings.products if product.key == report["product"])
        expected_history_count = product.effective_history_episodes(settings.report)
        compact_report_text = " ".join(text.split())
        compact_report_text_lower = compact_report_text.lower()
        if product.uses_recent_roll_history:
            assert (
                f"prior {expected_history_count} completed monthly front/second-month rolls"
            ) in compact_report_text
            assert "due to thinness in historical swap oi data" in compact_report_text_lower
        else:
            assert (
                f"completed {report['history_month_pair']} rolls only"
            ) in compact_report_text
        assert report["completed_episode_count"] == expected_history_count
        assert sum(
            record["status"] == "used" for record in report["history_episode_audit"]
        ) == expected_history_count
        used_month_pairs = {
            record["month_pair"]
            for record in report["history_episode_audit"]
            if record["status"] == "used"
        }
        if product.uses_recent_roll_history:
            assert len(used_month_pairs) > 1
        else:
            assert used_month_pairs == {report["history_month_pair"]}
    assert re.search(r"\bM1\b", text) is None
    assert re.search(r"\bM2\b", text) is None
    assert "Alex Hoffmann" not in text
    assert " pp" not in text
    wrapped_text = f"\n{text}\n"
    assert "\n0 %\n" not in wrapped_text
    assert "\n100 %\n" not in wrapped_text
    assert manifest["schema_version"] == 9
    assert (
        manifest["public_roll"]["summary"]["generated_at"]
        == standalone_roll_report["generated_at"]
    )
    assert "same front/deferred contract-month pair" in manifest["methodology"]["historical_reference"]
    assert "six most recent completed monthly front/second-month" in manifest["methodology"]["historical_reference"]
    assert manifest["report_order"] == [product.key for product in settings.products]
    assert manifest["email"]["status"] == "not requested"
    assert manifest["email"]["subject"].startswith("[DEMO]")
    assert manifest["source"] == "deterministic-demo"
    assert manifest["freshness"]["passed"] is True
    assert manifest["freshness"]["common_data_through"] == manifest["common_data_through"]
    assert manifest["asset_validation"]["passed"] is True
    assert manifest["asset_validation"]["pdf_pages"] == expected_page_count
    assert len(manifest["public_roll"]["summary"]["funds"]) == manifest["public_roll"]["build"]["configured_funds"]
    assert len(manifest["public_roll"]["summary"]["next_trading_days"]) == 5
    assert len(manifest["public_roll"]["summary"]["projection_dates"]) == 6
    assert manifest["public_roll"]["summary"]["projection_dates"][0] == "2026-08-03"
    assert manifest["public_roll"]["summary"]["five_day_lot_projections"]
    assert len(manifest["public_roll"]["summary"]["thirty_day_projection_dates"]) >= 20
    assert "daily_product_roll_totals" in manifest["public_roll"]["summary"]
    assert "top_crude_funds" in manifest["public_roll"]["summary"]
    assert "product_roll_pressure" in manifest["public_roll"]
    assert manifest["public_roll"]["product_roll_pressure"]["schema_version"] == 2
    assert manifest["public_roll"]["product_roll_pressure"]["evidence_classes"]["U"]
    assert manifest["public_roll"]["bloomberg_reference_enrichment"]["status"] == "demo_skipped"
    assert "data/bloomberg_roll_reference_snapshot.json" in manifest["files"]
    assert "data/product_roll_pressure.json" in manifest["files"]
    assert "data/product_roll_pressure.csv" in manifest["files"]
    assert manifest["public_roll"]["summary"]["summary_windows"]
    assert all(
        document["status"] == "demo_network_skipped"
        for document in manifest["public_roll"]["source_refresh"]["documents"]
    )
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    assert len(result["image_paths"]) == product_count
    metadata_text = " ".join(str(value) for value in (reader.metadata or {}).values())
    assert "Bloomberg" not in metadata_text
    assert "Alex Hoffmann" not in metadata_text
    for image_path in result["image_paths"].values():
        with Image.open(image_path) as image:
            assert image.format == "PNG"
            assert image.height > image.width
            assert image.width >= 1500
            assert image.height >= 2000


def test_manifest_records_outlook_retry_policy_and_attempts(tmp_path, settings, monkeypatch):
    observed = {}

    def fake_outlook_delivery(**kwargs):
        observed.update(kwargs)
        return 3

    monkeypatch.setattr(pipeline, "read_recipients", lambda _path: ["alex@example.com"])
    monkeypatch.setattr(pipeline, "_deliver_outlook_with_retry", fake_outlook_delivery)
    result = run_pipeline(
        settings,
        as_of=date(2026, 8, 3),
        demo=True,
        email_mode="send",
        output_dir=tmp_path,
    )
    manifest = json.loads(result["manifest_path"].read_text(encoding="utf-8"))
    assert observed["retry_count"] == 3
    assert observed["retry_seconds"] == 300
    assert observed["mode"] == "send"
    assert len(observed["roll_report"].funds) == manifest["public_roll"]["build"]["configured_funds"]
    assert manifest["email"]["status"] == "sent"
    assert manifest["email"]["outlook_attempts"] == 3
    assert manifest["email"]["outlook_retry_policy"] == {
        "retry_count": 3,
        "retry_seconds": 300,
    }


def test_percentage_axes_are_mirrored_best_fit_without_endpoint_ticks(demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    for report in reports:
        m1_limits, m1_ticks = percentage_axis_spec(report, "front_share")
        m2_limits, m2_ticks = percentage_axis_spec(report, "deferred_share")
        assert m2_limits == (100.0 - m1_limits[1], 100.0 - m1_limits[0])
        assert m1_limits[1] - m1_limits[0] == m2_limits[1] - m2_limits[0]
        assert not ({0, 100} & set(m1_ticks))
        assert not ({0, 100} & set(m2_ticks))
        assert m1_limits[0] <= report.current["front_share"].min()
        assert m1_limits[1] >= report.current["front_share"].max()
        assert m2_limits[0] <= report.current["deferred_share"].min()
        assert m2_limits[1] >= report.current["deferred_share"].max()


def test_contract_labels_use_specific_one_digit_year_tickers():
    assert _contract_label("QSQ26 Comdty") == "QSQ6"
    assert _contract_label("HOU6 Comdty") == "HOU6"


def test_product_figure_is_a_centered_equal_two_by_two_grid(settings, demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    report = reports[0]
    figure = build_product_figure(
        report,
        settings.report,
        demo=True,
        page_number=1,
        page_count=len(reports),
    )
    try:
        assert len(figure.axes) == 4
        m1_percent, m2_percent, m1_oi, m2_oi = figure.axes
        positions = [axis.get_position() for axis in figure.axes]
        assert max(position.width for position in positions) - min(position.width for position in positions) < 1e-9
        assert max(position.height for position in positions) - min(position.height for position in positions) < 1e-9
        assert abs(positions[0].x0 - positions[2].x0) < 1e-9
        assert abs(positions[1].x0 - positions[3].x0) < 1e-9
        assert abs((positions[0].x0 + positions[0].x1 + positions[1].x0 + positions[1].x1) / 2 - 1) < 1e-9
        assert [axis.title.get_ha() for axis in figure.axes] == ["center"] * 4
        front = _contract_label(report.front_security)
        deferred = _contract_label(report.deferred_security)
        assert m1_percent.get_title() == f"{front} Open Interest %"
        assert m2_percent.get_title() == f"{deferred} Open Interest %"
        assert m1_oi.get_title() == f"{front} Open Interest"
        assert m2_oi.get_title() == f"{deferred} Open Interest"
        m1_limits, _m1_ticks = percentage_axis_spec(report, "front_share")
        m2_limits, _m2_ticks = percentage_axis_spec(report, "deferred_share")
        assert m1_percent.get_ylim() == m1_limits
        assert m2_percent.get_ylim() == m2_limits
        assert not ({0, 100} & set(m1_percent.get_yticks()))
        assert not ({0, 100} & set(m2_percent.get_yticks()))
        assert m1_oi.get_ylim() == open_interest_axis_limits(report, "front_oi")
        assert m2_oi.get_ylim() == open_interest_axis_limits(report, "deferred_oi")
        if report.product.expects_fixed_front_open_interest:
            assert m1_oi.get_ylim() != m2_oi.get_ylim()
        else:
            assert m1_oi.get_ylim() == m2_oi.get_ylim()
    finally:
        plt.close(figure)


def test_standard_futures_oi_axis_keeps_zero_but_avoids_excess_headroom(demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    standards = [report for report in reports if not report.product.expects_fixed_front_open_interest]
    assert standards
    for report in standards:
        lower, upper = open_interest_axis_limits(report, "front_oi")
        observed_max = max(
            float(report.bands["front_oi"]["max"].max()),
            float(report.bands["deferred_oi"]["max"].max()),
            float(report.current["front_oi"].max()),
            float(report.current["deferred_oi"].max()),
        )
        assert lower == 0.0
        assert upper > observed_max
        assert upper <= observed_max * 1.10


def test_fixed_front_swap_oi_axes_are_panel_specific_and_tight(demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    swaps = [report for report in reports if report.product.expects_fixed_front_open_interest]
    assert swaps
    for report in swaps:
        front_limits = open_interest_axis_limits(report, "front_oi")
        deferred_limits = open_interest_axis_limits(report, "deferred_oi")
        assert front_limits != deferred_limits
        for metric, (lower, upper) in (
            ("front_oi", front_limits),
            ("deferred_oi", deferred_limits),
        ):
            positive = report.current.loc[report.current[metric] > 0, metric]
            band_max = float(report.bands[metric]["max"].max())
            observed_max = max(float(positive.max()), band_max)
            assert lower > 0
            assert lower <= float(positive.min())
            assert upper > observed_max
            assert upper <= observed_max * 1.12


def test_stale_common_open_interest_blocks_delivery(settings, demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    stale_reports = copy.deepcopy(reports)
    for report in stale_reports:
        report.as_of = date(2026, 7, 29)
    with pytest.raises(ReportFreshnessError, match="delivery is blocked"):
        validate_report_freshness(stale_reports, date(2026, 8, 3), settings.report)
