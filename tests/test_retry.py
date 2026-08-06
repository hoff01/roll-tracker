from __future__ import annotations

from datetime import date

import pytest

from pace_of_roll import pipeline
from pace_of_roll.bloomberg import BloombergUnavailableError
from pace_of_roll.emailer import OutlookError, OutlookUnavailableError


def test_bloomberg_retry_waits_between_failed_attempts(monkeypatch, settings):
    attempts = []
    sleeps = []

    def fake_pull(_settings, _as_of):
        attempts.append(1)
        if len(attempts) < 3:
            raise BloombergUnavailableError("closed")
        return "contracts", "observations", []

    monkeypatch.setattr(pipeline, "pull_bloomberg_data", fake_pull)
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: sleeps.append(seconds))
    result = pipeline._pull_with_retry(
        settings,
        date(2026, 8, 3),
        retry_count=3,
        retry_seconds=600,
    )
    assert result == ("contracts", "observations", [])
    assert len(attempts) == 3
    assert sleeps == [600, 600]


def test_bloomberg_retry_stops_after_configured_retries(monkeypatch, settings):
    attempts = []
    monkeypatch.setattr(
        pipeline,
        "pull_bloomberg_data",
        lambda _settings, _as_of: attempts.append(1) or (_ for _ in ()).throw(BloombergUnavailableError("closed")),
    )
    monkeypatch.setattr(pipeline.time, "sleep", lambda _seconds: None)
    with pytest.raises(BloombergUnavailableError):
        pipeline._pull_with_retry(
            settings,
            date(2026, 8, 3),
            retry_count=3,
            retry_seconds=0,
        )
    assert len(attempts) == 4


def test_outlook_retries_three_times_at_five_minute_intervals(monkeypatch, settings):
    attempts = []
    sleeps = []

    def fake_delivery(**_kwargs):
        attempts.append(1)
        if len(attempts) < 4:
            raise OutlookUnavailableError("Outlook closed")

    monkeypatch.setattr(pipeline, "deliver_outlook", fake_delivery)
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: sleeps.append(seconds))
    result = pipeline._deliver_outlook_with_retry(
        retry_count=settings.email.outlook_retry_count,
        retry_seconds=settings.email.outlook_retry_seconds,
        mode="send",
    )
    assert result == 4
    assert len(attempts) == 4
    assert sleeps == [300, 300, 300]


def test_outlook_failure_reports_four_total_attempts(monkeypatch, settings):
    attempts = []
    sleeps = []

    def unavailable(**_kwargs):
        attempts.append(1)
        raise OutlookUnavailableError("Outlook closed")

    monkeypatch.setattr(pipeline, "deliver_outlook", unavailable)
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: sleeps.append(seconds))
    with pytest.raises(OutlookUnavailableError, match="after 4 attempts") as captured:
        pipeline._deliver_outlook_with_retry(
            retry_count=settings.email.outlook_retry_count,
            retry_seconds=settings.email.outlook_retry_seconds,
            mode="send",
        )
    assert captured.value.attempts == 4
    assert len(attempts) == 4
    assert sleeps == [300, 300, 300]


def test_outlook_does_not_retry_other_delivery_errors(monkeypatch, settings):
    attempts = []
    sleeps = []

    def ambiguous_send_failure(**_kwargs):
        attempts.append(1)
        raise OutlookError("Send result is unconfirmed")

    monkeypatch.setattr(pipeline, "deliver_outlook", ambiguous_send_failure)
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: sleeps.append(seconds))
    with pytest.raises(OutlookError, match="unconfirmed"):
        pipeline._deliver_outlook_with_retry(
            retry_count=settings.email.outlook_retry_count,
            retry_seconds=settings.email.outlook_retry_seconds,
            mode="send",
        )
    assert len(attempts) == 1
    assert sleeps == []
