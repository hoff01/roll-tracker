from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from pace_of_roll.analytics import (
    _contract_month_code,
    _episode,
    _episode_month_pair,
    _is_consecutive_monthly_pair,
    _select_history_episodes,
    _select_recent_history_episodes,
    _trading_day_axis,
    build_roll_reports,
    trading_days_to_expiry,
)
from pace_of_roll.demo import generate_demo_data


def test_reports_capture_exact_front_three_contracts_on_one_as_of_date(
    demo_bundle,
):
    _contracts, _observations, _warnings, reports = demo_bundle
    for report in reports:
        snapshots = report.front_three_contracts
        assert len(snapshots) == 3
        assert [snapshot.rank for snapshot in snapshots] == [1, 2, 3]
        assert snapshots[0].security == report.front_security
        assert snapshots[1].security == report.deferred_security
        assert snapshots[0].open_interest == report.latest["front_oi"]
        assert snapshots[1].open_interest == report.latest["deferred_oi"]
        assert all(snapshot.open_interest is not None for snapshot in snapshots)
        assert [snapshot.expiry for snapshot in snapshots] == sorted(
            snapshot.expiry for snapshot in snapshots
        )


def test_missing_third_contract_observation_is_explicit_not_backfilled(settings):
    contracts, observations, _warnings = generate_demo_data(settings, date(2026, 8, 3))
    baseline = build_roll_reports(contracts, observations, settings)
    target = baseline[0]
    third = target.front_three_contracts[2]
    filtered = observations.loc[
        ~(
            (observations["product"] == target.product.key)
            & (observations["security"] == third.security)
            & (observations["trade_date"].dt.date == target.as_of)
        )
    ].copy()

    rebuilt = build_roll_reports(contracts, filtered, settings)
    rebuilt_target = next(row for row in rebuilt if row.product.key == target.product.key)

    assert rebuilt_target.front_three_contracts[2].security == third.security
    assert rebuilt_target.front_three_contracts[2].open_interest is None

def _synthetic_episode(
    *,
    front_root: str,
    front_month: str,
    deferred_month: str,
    year: int,
    front_shares: list[float],
) -> pd.DataFrame:
    if len(front_shares) != 23:
        raise ValueError("front_shares must contain day 22 through day 0")
    expiry = pd.Timestamp(year=year, month=8, day=31)
    trade_dates = pd.bdate_range(end=expiry, periods=23)
    days = list(range(22, -1, -1))
    total_oi = 100_000
    rows = []
    for trade_date, day, raw_share in zip(trade_dates, days, front_shares, strict=True):
        front_share = min(99.5, max(0.5, float(raw_share)))
        front_oi = int(round(total_oi * front_share / 100.0))
        deferred_oi = total_oi - front_oi
        rows.append(
            {
                "trade_date": trade_date,
                "days_to_expiry": day,
                "front_oi": front_oi,
                "deferred_oi": deferred_oi,
                "front_share": 100.0 * front_oi / total_oi,
                "deferred_share": 100.0 * deferred_oi / total_oi,
                "front_security": f"{front_root}{front_month}{year % 100:02d} Comdty",
                "deferred_security": f"{front_root}{deferred_month}{year % 100:02d} Comdty",
                "front_expiry": expiry,
                "deferred_expiry": expiry + pd.Timedelta(days=30),
            }
        )
    return pd.DataFrame(rows)


def _normal_front_curve(offset: float = 0.0) -> list[float]:
    return [3.0 + 2.7 * day + offset for day in range(22, -1, -1)]


def test_product_order_and_four_metric_contract(settings, demo_bundle):
    _contracts, _observations, warnings, reports = demo_bundle
    assert [report.product.key for report in reports] == [product.key for product in settings.products]
    assert warnings and "DEMO MODE" in warnings[0]
    for report in reports:
        expected_history_count = report.product.effective_history_episodes(settings.report)
        assert report.completed_episode_count == expected_history_count
        assert report.history_month_pair == "/".join(_episode_month_pair(report.current))
        used_history = [
            record for record in report.history_episode_audit if record["status"] == "used"
        ]
        assert len(used_history) == report.completed_episode_count
        if report.product.uses_recent_roll_history:
            assert report.completed_episode_count == 6
            assert len({record["month_pair"] for record in used_history}) > 1
            assert [record["front_expiry"] for record in used_history] == sorted(
                record["front_expiry"] for record in used_history
            )
        else:
            assert {record["month_pair"] for record in used_history} == {report.history_month_pair}
        assert set(report.bands) == {"front_share", "deferred_share", "front_oi", "deferred_oi"}
        assert report.current["days_to_expiry"].between(0, settings.report.max_trading_days).all()
        np.testing.assert_allclose(
            report.current["front_share"] + report.current["deferred_share"],
            100.0,
            rtol=0,
            atol=1e-9,
        )
        chronological = report.current.sort_values("trade_date")
        assert chronological["front_share"].iloc[-1] < chronological["front_share"].iloc[0]
        assert chronological["deferred_share"].iloc[-1] > chronological["deferred_share"].iloc[0]
        historical = report.bands["front_share"][["days_to_expiry", "mean"]].merge(
            report.bands["deferred_share"][["days_to_expiry", "mean"]],
            on="days_to_expiry",
            suffixes=("_m1", "_m2"),
        )
        np.testing.assert_allclose(historical["mean_m1"] + historical["mean_m2"], 100.0, atol=1e-9)
        assert report.latest["front_oi"] >= 0
        assert report.latest["deferred_oi"] >= 0
        assert report.latest["previous_trade_date"] < report.latest["trade_date"]
        assert report.latest["front_oi_change"] is not None
        assert report.latest["deferred_oi_change"] is not None


def test_product_expiries_are_independent(demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    expiries = {report.product.key: report.front_expiry for report in reports}
    assert len(expiries) == len(reports)
    if {"gasoil", "wti"}.issubset(expiries):
        assert expiries["gasoil"] != expiries["wti"]


def test_trading_days_to_expiry():
    assert trading_days_to_expiry(date(2026, 7, 31), date(2026, 8, 3)) == 1
    assert trading_days_to_expiry(date(2026, 8, 3), date(2026, 8, 3)) == 0
    assert trading_days_to_expiry(date(2026, 8, 3), date(2026, 8, 10)) == 5


def test_monthly_pair_validation_rejects_a_skipped_contract():
    front = pd.Series({"expiry": pd.Timestamp("2026-08-31")})
    next_month = pd.Series({"expiry": pd.Timestamp("2026-09-30")})
    skipped_month = pd.Series({"expiry": pd.Timestamp("2026-10-30")})

    assert _is_consecutive_monthly_pair(front, next_month)
    assert not _is_consecutive_monthly_pair(front, skipped_month)


def test_trading_day_axis_is_integer_for_second_resolution_dates():
    trade_dates = pd.Series(
        np.array(["2026-07-31", "2026-08-03"], dtype="datetime64[s]")
    )

    result = _trading_day_axis(trade_dates, date(2026, 8, 10))

    assert result.dtype == np.dtype("int64")
    assert result.tolist() == [6, 5]
    assert result.ge(0).all()


def test_episode_keeps_bloomberg_second_resolution_axis_numeric():
    trade_dates = np.array(["2026-07-31", "2026-08-03"], dtype="datetime64[s]")
    observations = pd.DataFrame(
        {
            "security": [
                "HOQ26 Comdty",
                "HOQ26 Comdty",
                "HOU26 Comdty",
                "HOU26 Comdty",
            ],
            "trade_date": np.tile(trade_dates, 2),
            "open_interest": [120_000, 90_000, 40_000, 70_000],
        }
    )
    front = pd.Series(
        {"security": "HOQ26 Comdty", "expiry": pd.Timestamp("2026-08-10")}
    )
    deferred = pd.Series(
        {"security": "HOU26 Comdty", "expiry": pd.Timestamp("2026-09-10")}
    )

    result = _episode(front, deferred, observations, max_trading_days=20)

    assert result["days_to_expiry"].dtype == np.dtype("int64")
    assert result["days_to_expiry"].tolist() == [6, 5]
    np.testing.assert_allclose(result["front_share"] + result["deferred_share"], 100.0)


def test_episode_excludes_pre_front_dates_and_zero_oi_artifacts():
    trade_dates = pd.to_datetime(
        ["2026-07-30", "2026-07-31", "2026-08-03", "2026-08-04", "2026-08-31"]
    )
    observations = pd.DataFrame(
        {
            "security": ["HOU26 Comdty"] * 5 + ["HOV26 Comdty"] * 5,
            "trade_date": list(trade_dates) * 2,
            "open_interest": [
                110_000,
                105_000,
                0,
                92_000,
                0,
                30_000,
                0,
                45_000,
                52_000,
                130_000,
            ],
        }
    )
    front = pd.Series(
        {"security": "HOU26 Comdty", "expiry": pd.Timestamp("2026-08-31")}
    )
    deferred = pd.Series(
        {"security": "HOV26 Comdty", "expiry": pd.Timestamp("2026-09-30")}
    )

    result = _episode(
        front,
        deferred,
        observations,
        max_trading_days=22,
        active_on_or_after=date(2026, 7, 31),
    )

    # 7/30 is before the contract became front, 7/31 has zero deferred OI,
    # and 8/3 has zero front OI before expiry.  The valid 8/4 row and the
    # legitimate zero-front expiry row remain.
    assert result["trade_date"].dt.date.tolist() == [date(2026, 8, 4), date(2026, 8, 31)]
    assert result.loc[result["days_to_expiry"] > 0, "front_share"].between(0, 100, inclusive="neither").all()
    assert result.loc[result["days_to_expiry"] > 0, "deferred_share"].between(0, 100, inclusive="neither").all()


def test_fixed_front_profile_retains_legitimate_zero_deferred_open_interest():
    trade_dates = pd.to_datetime(["2026-08-03", "2026-08-04", "2026-08-05"])
    observations = pd.DataFrame(
        {
            "security": ["UDSQ26 Comdty"] * 3 + ["UDSU26 Comdty"] * 3,
            "trade_date": list(trade_dates) * 2,
            "open_interest": [10_000, 10_000, 10_000, 0, 800, 1_900],
        }
    )
    front = pd.Series(
        {"security": "UDSQ26 Comdty", "expiry": pd.Timestamp("2026-08-31")}
    )
    deferred = pd.Series(
        {"security": "UDSU26 Comdty", "expiry": pd.Timestamp("2026-09-30")}
    )

    standard = _episode(front, deferred, observations, max_trading_days=22)
    fixed_front = _episode(
        front,
        deferred,
        observations,
        max_trading_days=22,
        allow_zero_deferred_oi=True,
    )

    assert standard["trade_date"].dt.date.tolist() == [date(2026, 8, 4), date(2026, 8, 5)]
    assert fixed_front["trade_date"].dt.date.tolist() == [
        date(2026, 8, 3),
        date(2026, 8, 4),
        date(2026, 8, 5),
    ]
    assert fixed_front.iloc[0]["front_share"] == 100.0
    assert fixed_front.iloc[0]["deferred_share"] == 0.0


def test_fixed_front_demo_keeps_front_flat_while_deferred_builds(settings):
    contracts, observations, _warnings = generate_demo_data(settings, date(2026, 8, 24))
    reports = build_roll_reports(contracts, observations, settings)
    fixed_reports = [
        report for report in reports if report.product.expects_fixed_front_open_interest
    ]

    assert {report.product.key for report in fixed_reports} == {
        "gulf_coast_up_down",
        "gulf_coast_jet_up_down",
    }
    for report in fixed_reports:
        current = report.current.sort_values("trade_date")
        front_mean = float(current["front_oi"].mean())
        assert front_mean > 0
        assert float(current["front_oi"].max() - current["front_oi"].min()) / front_mean < 0.01
        assert float(current["deferred_oi"].iloc[-1]) > float(current["deferred_oi"].iloc[0]) * 2.0
        assert float(current["deferred_share"].iloc[-1]) > float(current["deferred_share"].iloc[0])


def test_fixed_front_history_does_not_remove_a_legitimate_early_100pct_path():
    episodes = [
        _synthetic_episode(
            front_root="UDS",
            front_month="Q",
            deferred_month="U",
            year=year,
            front_shares=(
                [99.5] * 8 + [95.0 - 4.5 * step for step in range(15)]
                if year == 2024
                else _normal_front_curve(offset=(year - 2018) * 0.4)
            ),
        )
        for year in range(2015, 2025)
    ]

    selected, audit, matching_count = _select_history_episodes(
        episodes,
        current_month_pair=("Q", "U"),
        target_count=8,
        minimum_count=8,
        max_trading_days=22,
        filter_dominant_outlier=False,
    )

    assert matching_count == 10
    assert len(selected) == 8
    assert "UDSQ24 Comdty" in {
        str(episode["front_security"].iloc[0]) for episode in selected
    }
    assert not any(record["status"] == "excluded_anomalous" for record in audit)


def test_contract_month_code_handles_one_and_two_digit_years():
    assert _contract_month_code("HOU6 Comdty") == "U"
    assert _contract_month_code("HOU26 Comdty") == "U"
    assert _contract_month_code("QSQ26 Comdty") == "Q"
    assert _contract_month_code("HO1 Comdty") is None


def test_history_selection_uses_only_the_current_contract_month_pair():
    episodes = [
        _synthetic_episode(
            front_root="HO",
            front_month="U",
            deferred_month="V",
            year=year,
            front_shares=_normal_front_curve(offset=float(year - 2018)),
        )
        for year in range(2015, 2025)
    ]
    # This path is intentionally extreme, but it belongs to a different Z/F
    # seasonal roll and must never affect an active U/V historical envelope.
    episodes.insert(4, _synthetic_episode(
        front_root="HO",
        front_month="Z",
        deferred_month="F",
        year=2020,
        front_shares=[99.0 - 2.0 * (22 - day) for day in range(22, -1, -1)],
    ))

    selected, audit, matching_count = _select_history_episodes(
        episodes,
        current_month_pair=("U", "V"),
        target_count=8,
        minimum_count=8,
        max_trading_days=22,
    )

    assert matching_count == 10
    assert len(selected) == 8
    assert {_episode_month_pair(episode) for episode in selected} == {("U", "V")}
    assert {record["month_pair"] for record in audit} == {"U/V"}


def test_recent_history_selection_uses_the_last_six_consecutive_rolls_without_seasonality():
    month_pairs = [
        ("F", "G"),
        ("G", "H"),
        ("H", "J"),
        ("J", "K"),
        ("K", "M"),
        ("M", "N"),
        ("N", "Q"),
        ("Q", "U"),
    ]
    episodes = [
        _synthetic_episode(
            front_root="UDS",
            front_month=front_month,
            deferred_month=deferred_month,
            year=2026,
            front_shares=_normal_front_curve(offset=float(index)),
        )
        for index, (front_month, deferred_month) in enumerate(month_pairs)
    ]

    selected, audit, candidate_count = _select_recent_history_episodes(
        episodes,
        target_count=6,
        minimum_count=6,
        max_trading_days=22,
        filter_dominant_outlier=False,
    )

    assert candidate_count == 6
    assert [_episode_month_pair(episode) for episode in selected] == month_pairs[-6:]
    assert [record["month_pair"] for record in audit if record["status"] == "used"] == [
        f"{front}/{deferred}" for front, deferred in month_pairs[-6:]
    ]


def test_persistently_malformed_same_month_history_is_removed_and_backfilled():
    episodes = [
        _synthetic_episode(
            front_root="HO",
            front_month="U",
            deferred_month="V",
            year=year,
            front_shares=_normal_front_curve(offset=(year - 2018) * 0.7),
        )
        for year in range(2015, 2024)
    ]
    malformed = _synthetic_episode(
        front_root="HO",
        front_month="U",
        deferred_month="V",
        year=2024,
        # A stale near-zero deferred series leaves the front contract near the
        # full combined OI range for the entire roll window.
        front_shares=[55.0 + 2.0 * day for day in range(22, -1, -1)],
    )
    episodes.append(malformed)

    selected, audit, matching_count = _select_history_episodes(
        episodes,
        current_month_pair=("U", "V"),
        target_count=8,
        minimum_count=8,
        max_trading_days=22,
    )

    assert matching_count == 10
    assert len(selected) == 8
    selected_fronts = {str(episode["front_security"].iloc[0]) for episode in selected}
    assert "HOU24 Comdty" not in selected_fronts
    anomalous = [record for record in audit if record["status"] == "excluded_anomalous"]
    assert len(anomalous) == 1
    assert anomalous[0]["front_security"] == "HOU24 Comdty"
    assert anomalous[0]["dominant_outlier_points"] >= 5
    assert sum(record["status"] == "used" for record in audit) == 8
