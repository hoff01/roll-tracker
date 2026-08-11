from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from roll_tracking.public_sources import (
    normalize_invesco_ucits_factsheet_text,
    normalize_invesco_ucits_key_stats,
    normalize_invesco_ucits_swap_counterparties,
    refresh_public_documents,
)


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROLL_ROOT = ROOT / "public_roll"
CMOD_ISIN = "IE00BD6FTQ80"
CMOD_FACTSHEET_TEXT = """
As of 30 June 2026
Invesco Bloomberg Commodity UCITS ETF CMOD
An investment in this fund is an acquisition of units in a passively managed,
index tracking fund rather than in the underlying assets owned by the fund.
Index Bloomberg Commodity Index
Index Bloomberg ticker BCOMTR
Replication method Synthetic
Domicile Ireland
ISIN code IE00BD6FTQ80
Bloomberg ticker CMOD LN
Fund size USD 3,845.79m
Index composition (%) Energy 34.80 Grains 21.20
Top exposures (%)
Intercontinental Exchange Europe Brent Crude Electronic Quaterly Energy Future 9.46
NYMEX New York Mercantile Exchange Light Sweet Crude Oil (WTI) Electronic Energy Future 7.66
NYMEX New York Mercantile Exchange Henry Hub Natural Gas Electronic Energy Future 7.34
Intercontinental Exchange Europe Low Sulphur Gasoil Energy Future 3.97
"""


def _cmod_config() -> dict[str, object]:
    payload = json.loads((PUBLIC_ROLL_ROOT / "config" / "funds.json").read_text())
    return next(fund for fund in payload["funds"] if fund["ticker"] == "CMOD")


def test_cmod_is_a_non_us_synthetic_evidence_vehicle_not_a_ranked_lot_book():
    fund = _cmod_config()
    assert fund["provider"] == "Invesco"
    assert fund["listing_country"] == "IE"
    assert fund["aum_ranking_eligible"] is False
    assert fund["aum_ranking_exclusion_reason"] == "non_us_listed_ucits_vehicle"
    assert fund["management_style"] == "passive_index_tracking"
    assert fund["position_structure"] == "synthetic_replication"
    assert fund["replication_method"] == "synthetic_unfunded_swap"
    assert fund["quantity_disclosure"] == "not_applicable_synthetic_replication"
    assert fund["index_id"] == "BCOM"
    assert fund["benchmark_or_strategy"] == "Bloomberg Commodity Index Total Return"
    assert fund["isin"] == CMOD_ISIN
    assert fund["bloomberg_security"] == "CMOD LN Equity"
    assert fund["holdings_source_url"].startswith(
        "https://www.invesco.com/ch/en/financial-products/etfs/"
    )
    assert fund["holdings_data_url"].endswith(
        "/IE00BD6FTQ80_factsheet_en.pdf"
    )
    assert "keyStats?idType=isin" in fund["fund_assets_data_url"]
    assert "variationType=counterParties" in fund["swap_counterparties_data_url"]
    assert "counterparty hedge lots" in str(fund["notes"])


def test_cmod_official_api_parsers_are_dated_and_fail_closed():
    key_stats = normalize_invesco_ucits_key_stats(
        "CMOD",
        {
            "lastModified": "2026-08-06T16:37:41Z",
            "isin": CMOD_ISIN,
            "currency": "USD",
            "keyStats": [
                {
                    "name": "assetsUnderManagement",
                    "value": 4_150_441_797.17,
                    "asOfDate": "2026-08-05",
                }
            ],
        },
        expected_isin=CMOD_ISIN,
    )
    assert key_stats == {
        "fund_assets": 4_150_441_797.17,
        "fund_assets_currency": "USD",
        "fund_assets_as_of": "2026-08-05",
        "aum_acquisition": "official_invesco_key_stats_api",
    }
    swaps = normalize_invesco_ucits_swap_counterparties(
        "CMOD",
        {
            "isin": CMOD_ISIN,
            "effectiveDate": "2026-08-04",
            "swapsCounterParties": [
                {"name": "Goldman Sachs", "weight": 50},
                {"name": "JP Morgan Chase Bank", "weight": 50},
            ],
        },
        expected_isin=CMOD_ISIN,
    )
    assert swaps["swap_effective_date"] == "2026-08-04"
    assert swaps["swap_counterparty_weight_pct"] == 100
    assert swaps["swap_counterparties"] == [
        {"name": "Goldman Sachs", "weight_pct": 50.0},
        {"name": "JP Morgan Chase Bank", "weight_pct": 50.0},
    ]
    assert "no direct fund or counterparty hedge futures lots" in swaps[
        "swap_quantity_basis"
    ].casefold()

    with pytest.raises(ValueError, match="did not match"):
        normalize_invesco_ucits_key_stats(
            "CMOD",
            {
                "isin": "WRONG",
                "currency": "USD",
                "keyStats": [],
            },
            expected_isin=CMOD_ISIN,
        )
    with pytest.raises(ValueError, match="sum to"):
        normalize_invesco_ucits_swap_counterparties(
            "CMOD",
            {
                "isin": CMOD_ISIN,
                "effectiveDate": "2026-08-04",
                "swapsCounterParties": [{"name": "Goldman Sachs", "weight": 99}],
            },
            expected_isin=CMOD_ISIN,
        )


def test_cmod_factsheet_normalizer_preserves_partial_energy_disclosure_and_no_lots():
    live_aum = {
        "fund_assets": 4_150_441_797.17,
        "fund_assets_currency": "USD",
        "fund_assets_as_of": "2026-08-05",
        "aum_acquisition": "official_invesco_key_stats_api",
    }
    provider_as_of, rows, metrics = normalize_invesco_ucits_factsheet_text(
        "CMOD",
        CMOD_FACTSHEET_TEXT,
        metrics=live_aum,
        expected_isin=CMOD_ISIN,
    )
    assert provider_as_of == "2026-06-30"
    assert [row["weight"] for row in rows] == [
        "9.46000000%",
        "7.66000000%",
        "7.34000000%",
        "3.97000000%",
    ]
    assert all(row["contracts"] == "" for row in rows)
    assert all(row["ticker"] == "" for row in rows)
    assert all("no direct fund or counterparty hedge futures lots" in row["description"] for row in rows)
    assert all(row["fund_assets"] == 4_150_441_797.17 for row in rows)
    assert all(row["fund_assets_as_of"] == "2026-08-05" for row in rows)
    assert metrics["replication_type"] == "synthetic_unfunded_swap"
    assert metrics["benchmark_ticker"] == "BCOMTR"
    assert metrics["energy_weight_pct"] == 34.80
    assert metrics["disclosed_energy_weight_pct"] == pytest.approx(28.43)
    assert metrics["energy_weight_not_itemized_in_top_exposures_pct"] == pytest.approx(6.37)
    assert metrics["direct_futures_lots"] is None
    assert metrics["counterparty_hedge_futures_lots"] is None

    with pytest.raises(ValueError, match="omitted required marker"):
        normalize_invesco_ucits_factsheet_text(
            "CMOD",
            CMOD_FACTSHEET_TEXT.replace("Replication method Synthetic", ""),
            expected_isin=CMOD_ISIN,
        )


def test_cmod_connector_is_registered_in_network_skipped_manifest(tmp_path):
    payload = refresh_public_documents(
        PUBLIC_ROLL_ROOT,
        tmp_path / "public_sources",
        as_of=date(2026, 8, 6),
        network_enabled=False,
    )
    cmod = next(row for row in payload["provider_holdings"] if row["ticker"] == "CMOD")
    assert cmod["provider"] == "Invesco"
    assert cmod["status"] == "demo_network_skipped"
    assert cmod["source_url"] == _cmod_config()["holdings_source_url"]
