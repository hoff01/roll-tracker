from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest
from pypdf import PdfReader

from pace_of_roll import cli
from pace_of_roll.config import load_product_catalog
from pace_of_roll.pipeline import run_pipeline


def test_default_catalog_order_places_up_downs_after_brent_before_rbob(settings):
    assert [product.key for product in settings.products] == [
        "heating_oil",
        "gasoil",
        "brent",
        "gulf_coast_up_down",
        "gulf_coast_jet_up_down",
        "rbob",
        "natural_gas",
        "wti",
    ]
    swaps = [product for product in settings.products if product.uses_recent_roll_history]
    assert {product.key for product in swaps} == {
        "gulf_coast_up_down",
        "gulf_coast_jet_up_down",
    }
    assert all(product.uses_generic_pair_history for product in swaps)
    assert all(product.effective_history_episodes(settings.report) == 6 for product in swaps)


def test_catalog_file_is_enough_to_add_enabled_product(tmp_path):
    catalog = tmp_path / "products.toml"
    catalog.write_text(
        """
report_order = ["heating_oil", "propane", "wti"]

[products.heating_oil]
common_name = "Heating Oil"
generic_tickers = ["HO1 Comdty"]
contract_roots = ["HO"]

[products.propane]
common_name = "Propane"
generic_tickers = ["B0A1 Comdty"]
contract_roots = ["B0A"]
demo_open_interest_scale = 20000

[products.wti]
common_name = "WTI Crude"
generic_tickers = ["CL1 Comdty"]
contract_roots = ["CL"]
""",
        encoding="utf-8",
    )
    products = load_product_catalog(catalog)
    assert [product.key for product in products] == ["heating_oil", "propane", "wti"]
    assert products[1].common_name == "Propane"
    assert products[1].generic_tickers == ("B0A1 Comdty",)
    assert products[1].contract_roots == ("B0A",)
    assert products[1].demo_open_interest_scale == 20000
    assert products[1].history_selection == "same_month_pair"
    assert products[1].history_data_source == "dated_contracts"


CUSTOM_CATALOG = """
report_order = ["wti", "natural_gas", "heating_oil"]

[products.heating_oil]
common_name = "Heating Oil"
generic_tickers = ["HO1 Comdty"]
contract_roots = ["HO"]
demo_open_interest_scale = 115000

[products.disabled_product]
common_name = "Disabled Product"
generic_tickers = ["ZZ1 Comdty"]
contract_roots = ["ZZ"]

[products.natural_gas]
common_name = "Natural Gas"
generic_tickers = ["NG1 Comdty"]
contract_roots = ["NG"]

[products.wti]
common_name = "West Texas Intermediate"
generic_tickers = ["CL1 Comdty"]
contract_roots = ["CL"]
demo_open_interest_scale = 460000
demo_expiry_rule = "previous_month_25_minus_3bd"
"""


def test_catalog_addition_and_order_drive_pdf_email_and_manifest(tmp_path, settings):
    catalog_path = tmp_path / "products.toml"
    catalog_path.write_text(CUSTOM_CATALOG, encoding="utf-8")
    products = load_product_catalog(catalog_path)
    assert [product.key for product in products] == ["wti", "natural_gas", "heating_oil"]
    assert [product.common_name for product in products] == [
        "West Texas Intermediate",
        "Natural Gas",
        "Heating Oil",
    ]
    assert products[1].demo_open_interest_scale == 100_000
    assert products[1].demo_expiry_rule == "previous_month_end"
    assert products[1].deferred_generic_tickers == ()
    assert products[1].open_interest_profile == "standard_roll"
    assert products[1].history_selection == "same_month_pair"
    assert products[1].history_data_source == "dated_contracts"

    custom_settings = replace(
        settings,
        product_catalog_path=catalog_path,
        products=products,
    )
    output_dir = tmp_path / "output"
    result = run_pipeline(
        custom_settings,
        as_of=date(2026, 8, 3),
        demo=True,
        email_mode="none",
        output_dir=output_dir,
    )

    manifest = json.loads(result["manifest_path"].read_text(encoding="utf-8"))
    expected_pages = (
        4
        + len(products)
        + (manifest["public_roll"]["build"]["configured_funds"] + 1) // 2
    )
    assert len(PdfReader(result["pdf_path"]).pages) == expected_pages
    assert [path.name for path in result["image_paths"].values()] == [
        "01_wti.png",
        "02_natural_gas.png",
        "03_heating_oil.png",
    ]
    assert manifest["product_catalog"] == "products.toml"
    assert manifest["report_order"] == ["wti", "natural_gas", "heating_oil"]
    assert [product["common_name"] for product in manifest["products"]] == [
        "West Texas Intermediate",
        "Natural Gas",
        "Heating Oil",
    ]
    preview = result["preview_path"].read_text(encoding="utf-8")
    positions = [
        preview.index(f'alt="{name} pace-of-roll charts"')
        for name in ("West Texas Intermediate", "Natural Gas", "Heating Oil")
    ]
    assert positions == sorted(positions)
    assert "PDF is attached" not in preview
    assert "Projected Outgoing Lots — Today + Next 5 Trading Days" in preview
    assert "Top 15 Crude-Exposed Commodity Funds by Official AUM" in preview
    assert "Front-Two OI and Month-End Roll Pressure" in preview
    assert "Daily Product Roll Lots — Next 30 Calendar Days" in preview
    assert "U BY EXPIRY" in preview
    assert "ALL-IN NEED" in preview
    assert "Roll Dates in the Next 31 Days" in preview


@pytest.mark.parametrize(
    ("catalog", "message"),
    [
        (
            """
report_order = ["wti", "wti"]
[products.wti]
common_name = "WTI"
generic_tickers = ["CL1 Comdty"]
contract_roots = ["CL"]
""",
            "duplicate keys",
        ),
        (
            """
report_order = ["wti", "missing"]
[products.wti]
common_name = "WTI"
generic_tickers = ["CL1 Comdty"]
contract_roots = ["CL"]
""",
            "undefined product key",
        ),
        (
            """
report_order = ["gasoil"]
[products.gasoil]
common_name = "Gasoil"
generic_tickers = ["QS1 Comdty", "GO1 Comdty"]
contract_roots = ["QS"]
""",
            "positionally pair",
        ),
        (
            """
report_order = ["up_down"]
[products.up_down]
common_name = "Up-Down"
generic_tickers = ["UDS1 Comdty"]
deferred_generic_tickers = ["UDS2 Comdty", "UDS3 Comdty"]
contract_roots = ["UDS"]
""",
            "deferred_generic_ticker",
        ),
        (
            """
report_order = ["up_down"]
[products.up_down]
common_name = "Up-Down"
generic_tickers = ["UDS1 Comdty"]
deferred_generic_tickers = ["UDS2 Comdty"]
contract_roots = ["UDS"]
open_interest_profile = "force_front_lower"
""",
            "open_interest_profile",
        ),
        (
            """
report_order = ["up_down"]
[products.up_down]
common_name = "Up-Down"
generic_tickers = ["UDS1 Comdty"]
deferred_generic_tickers = ["UDS2 Comdty"]
contract_roots = ["UDS"]
history_selection = "seasonal_guess"
""",
            "history_selection",
        ),
        (
            """
report_order = ["up_down"]
[products.up_down]
common_name = "Up-Down"
generic_tickers = ["UDS1 Comdty"]
contract_roots = ["UDS"]
history_data_source = "explicit_generic_pair"
""",
            "requires deferred_generic_tickers",
        ),
        (
            """
report_order = ["up_down"]
[products.up_down]
common_name = "Up-Down"
generic_tickers = ["UDS1 Comdty"]
deferred_generic_tickers = ["UDS2 Comdty"]
contract_roots = ["UDS"]
history_episodes = 6
minimum_history_episodes = 7
""",
            "cannot exceed",
        ),
    ],
)
def test_catalog_validation_fails_before_a_report_run(tmp_path, catalog, message):
    catalog_path = tmp_path / "invalid-products.toml"
    catalog_path.write_text(catalog, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_product_catalog(catalog_path)


def test_list_products_validates_without_running_bloomberg_or_outlook(
    monkeypatch,
    tmp_path,
    capsys,
    settings,
):
    monkeypatch.setattr(cli, "_configure_logging", lambda: tmp_path / "catalog-check.log")

    def unexpected_pipeline(*_args, **_kwargs):
        raise AssertionError("catalog-only validation must not run the report pipeline")

    monkeypatch.setattr(cli, "run_pipeline", unexpected_pipeline)
    assert cli.main(["--list-products"]) == 0
    output = capsys.readouterr().out
    assert "PDF/email order:" in output
    first = settings.products[0]
    assert f"1. {first.common_name} [{first.key}]" in output
    assert f"Catalog valid: {len(settings.products)} product(s) enabled." in output
