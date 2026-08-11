from __future__ import annotations

from datetime import date

from pace_of_roll.bloomberg import (
    _is_monthly_outright,
    _overlay_explicit_generic_pair,
    _select_trading_expiry,
)
from pace_of_roll.config import ProductSettings


def test_monthly_outright_filter_keeps_only_configured_contract_family():
    assert _is_monthly_outright("HOU6 Comdty", ("HO",))
    assert _is_monthly_outright("QSQ26 Comdty", ("QS",))
    assert not _is_monthly_outright("HO1 Comdty", ("HO",))
    assert not _is_monthly_outright("HOU6-HOV6 Comdty", ("HO",))
    assert not _is_monthly_outright("HOU6 Comdty", ("QS",))


def test_trading_expiry_never_falls_back_to_last_delivery_date():
    expiry, field = _select_trading_expiry(
        {
            "FUT_LAST_TRADE_DT": date(2026, 8, 31),
            "FUT_DLV_DT_LAST": date(2026, 9, 30),
        },
        ("FUT_LAST_TRADE_DT", "LAST_TRADEABLE_DT", "FUT_DLV_DT_LAST"),
    )
    assert expiry == date(2026, 8, 31)
    assert field == "FUT_LAST_TRADE_DT"

    delivery_only_expiry, delivery_only_field = _select_trading_expiry(
        {"FUT_DLV_DT_LAST": date(2026, 9, 30)},
        ("FUT_LAST_TRADE_DT", "LAST_TRADEABLE_DT", "FUT_DLV_DT_LAST"),
    )
    assert delivery_only_expiry is None
    assert delivery_only_field is None


def test_explicit_generic_pair_maps_the_last_six_completed_rolls_and_current_window():
    product = ProductSettings(
        key="generic_pair_test",
        common_name="Generic Pair Test",
        generic_tickers=("UDS1 Comdty",),
        deferred_generic_tickers=("UDS2 Comdty",),
        contract_roots=("UDS",),
        demo_open_interest_scale=10_000,
        demo_expiry_rule="previous_month_end",
        open_interest_profile="fixed_front_building_deferred",
        history_selection="recent_rolls",
        history_data_source="explicit_generic_pair",
        history_episodes=6,
        minimum_history_episodes=3,
    )

    roll_dates = [
        date(2026, 2, 2),
        date(2026, 3, 2),
        date(2026, 4, 1),
        date(2026, 5, 1),
        date(2026, 6, 1),
        date(2026, 7, 1),
        date(2026, 8, 3),
    ]

    class FakeClient:
        def historical_data(self, securities, field, start_date, end_date):
            assert tuple(securities) == ("UDS1 Comdty", "UDS2 Comdty")
            assert field == "OPEN_INT"
            assert start_date == date(2026, 2, 2)
            assert end_date == date(2026, 8, 5)
            rows = []
            for index, trade_date in enumerate(roll_dates):
                rows.extend(
                    [
                        {
                            "security": "UDS1 Comdty",
                            "trade_date": trade_date,
                            "open_interest": 10_000,
                        },
                        {
                            "security": "UDS2 Comdty",
                            "trade_date": trade_date,
                            "open_interest": 200 + index * 700,
                        },
                    ]
                )
            return rows, []

    product_contracts = [
        {"product": product.key, "security": "UDSZ25 Comdty", "expiry": date(2025, 12, 31)},
        {"product": product.key, "security": "UDSF26 Comdty", "expiry": date(2026, 1, 30)},
        {"product": product.key, "security": "UDSG26 Comdty", "expiry": date(2026, 2, 27)},
        {"product": product.key, "security": "UDSH26 Comdty", "expiry": date(2026, 3, 31)},
        {"product": product.key, "security": "UDSJ26 Comdty", "expiry": date(2026, 4, 30)},
        {"product": product.key, "security": "UDSK26 Comdty", "expiry": date(2026, 5, 29)},
        {"product": product.key, "security": "UDSM26 Comdty", "expiry": date(2026, 6, 30)},
        {"product": product.key, "security": "UDSN26 Comdty", "expiry": date(2026, 7, 31)},
        {"product": product.key, "security": "UDSQ26 Comdty", "expiry": date(2026, 8, 31)},
        {"product": product.key, "security": "UDSU26 Comdty", "expiry": date(2026, 9, 30)},
    ]
    observation_rows = [
        {
            "product": product.key,
            "security": "UDSG26 Comdty",
            "trade_date": date(2026, 1, 20),
            "open_interest": 7_500,
        },
        {
            "product": product.key,
            "security": "UDSQ26 Comdty",
            "trade_date": date(2026, 8, 3),
            "open_interest": 8_000,
        },
        {
            "product": "heating_oil",
            "security": "HOU26 Comdty",
            "trade_date": date(2026, 8, 3),
            "open_interest": 100_000,
        },
    ]
    generic_references = {
        "UDS1 Comdty": {"FUT_LAST_TRADE_DT": date(2026, 8, 31)},
        "UDS2 Comdty": {"FUT_LAST_TRADE_DT": date(2026, 9, 30)},
    }

    result, warnings = _overlay_explicit_generic_pair(
        client=FakeClient(),
        product=product,
        selected_generics=("UDS1 Comdty", "UDS2 Comdty"),
        generic_references=generic_references,
        product_contracts=product_contracts,
        observation_rows=observation_rows,
        open_interest_field="OPEN_INT",
        configured_expiry_fields=("FUT_LAST_TRADE_DT", "LAST_TRADEABLE_DT"),
        as_of=date(2026, 8, 5),
        history_start=date(2017, 1, 1),
        history_episode_count=6,
    )

    expected_fronts = [
        "UDSG26 Comdty",
        "UDSH26 Comdty",
        "UDSJ26 Comdty",
        "UDSK26 Comdty",
        "UDSM26 Comdty",
        "UDSN26 Comdty",
        "UDSQ26 Comdty",
    ]
    expected_deferred = [
        "UDSH26 Comdty",
        "UDSJ26 Comdty",
        "UDSK26 Comdty",
        "UDSM26 Comdty",
        "UDSN26 Comdty",
        "UDSQ26 Comdty",
        "UDSU26 Comdty",
    ]
    for trade_date, front_security, deferred_security in zip(
        roll_dates, expected_fronts, expected_deferred, strict=True
    ):
        mapped_front = next(
            row
            for row in result
            if row.get("security") == front_security
            and row.get("trade_date") == trade_date
            and row.get("source_security") == "UDS1 Comdty"
        )
        mapped_deferred = next(
            row
            for row in result
            if row.get("security") == deferred_security
            and row.get("trade_date") == trade_date
            and row.get("source_security") == "UDS2 Comdty"
        )
        assert mapped_front["observation_source"] == "explicit_generic_pair"
        assert mapped_deferred["observation_source"] == "explicit_generic_pair"
        assert mapped_front["generic_pair_front_security"] == front_security
        assert mapped_deferred["generic_pair_deferred_security"] == deferred_security

    assert any(
        row.get("security") == "UDSG26 Comdty"
        and row.get("trade_date") == date(2026, 1, 20)
        and row.get("open_interest") == 7_500
        for row in result
    )
    assert any(row.get("product") == "heating_oil" for row in result)
    assert any(
        "prior 6 completed monthly front/second-month roll observations" in warning
        and "thinness in historical swap open-interest data" in warning
        for warning in warnings
    )
