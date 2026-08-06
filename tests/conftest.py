from __future__ import annotations

from datetime import date

import pytest

from pace_of_roll.analytics import build_roll_reports
from pace_of_roll.config import DEFAULT_SETTINGS_PATH, load_settings
from pace_of_roll.demo import generate_demo_data


@pytest.fixture(scope="session")
def settings():
    return load_settings(DEFAULT_SETTINGS_PATH)


@pytest.fixture(scope="session")
def demo_bundle(settings):
    contracts, observations, warnings = generate_demo_data(settings, date(2026, 8, 3))
    reports = build_roll_reports(contracts, observations, settings)
    return contracts, observations, warnings, reports
