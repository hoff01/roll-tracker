from __future__ import annotations

import logging
from datetime import date
from types import SimpleNamespace

from pace_of_roll import bloomberg
from pace_of_roll.bloomberg import BloombergDesktopClient


class _RequestElement:
    def __init__(self) -> None:
        self.values: list[str] = []

    def appendValue(self, value: str) -> None:
        self.values.append(value)


class _Request:
    def __init__(self) -> None:
        self.elements = {
            "securities": _RequestElement(),
            "fields": _RequestElement(),
        }
        self.settings: dict[str, str] = {}

    def getElement(self, name: str) -> _RequestElement:
        return self.elements[name]

    def set(self, name: str, value: str) -> None:
        self.settings[name] = value


class _Service:
    def createRequest(self, _request_type: str) -> _Request:
        return _Request()


def test_session_start_applies_connection_timeout_and_reports_each_stage(
    monkeypatch, settings, caplog
):
    class FakeSessionOptions:
        latest = None

        def __init__(self) -> None:
            self.host = None
            self.port = None
            self.connect_timeout_ms = None
            FakeSessionOptions.latest = self

        def setServerHost(self, host):
            self.host = host

        def setServerPort(self, port):
            self.port = port

        def setConnectTimeout(self, timeout_ms):
            self.connect_timeout_ms = timeout_ms

    class FakeSession:
        def __init__(self, _options):
            self.stopped = False

        def start(self):
            return True

        def openService(self, service):
            return service == "//blp/refdata"

        def getService(self, _service):
            return _Service()

        def stop(self):
            self.stopped = True

    fake_blpapi = SimpleNamespace(SessionOptions=FakeSessionOptions, Session=FakeSession)
    monkeypatch.setattr(bloomberg.importlib, "import_module", lambda _name: fake_blpapi)

    caplog.set_level(logging.INFO)
    client = BloombergDesktopClient(settings.bloomberg)
    client.start()

    options = FakeSessionOptions.latest
    assert options.host == "localhost"
    assert options.port == 8194
    assert options.connect_timeout_ms == 10_000
    assert "Bloomberg session: connecting to localhost:8194 (10.0s timeout)" in caplog.text
    assert "Bloomberg session: connected; opening //blp/refdata" in caplog.text
    assert "Bloomberg session: //blp/refdata ready" in caplog.text


def test_requests_print_exact_bloomberg_securities_and_fields(settings, caplog):
    client = BloombergDesktopClient(settings.bloomberg)
    client._service = _Service()
    request_labels: list[str] = []

    def no_messages(_request, *, request_label):
        request_labels.append(request_label)
        return iter(())

    client._messages = no_messages
    caplog.set_level(logging.INFO)

    client.reference_data(
        ["HO1 Comdty", "HOU6 Comdty", "HOV6 Comdty"],
        ["FUT_CHAIN", "FUT_LAST_TRADE_DT"],
    )
    client.historical_data(
        ["HOU6 Comdty", "HOV6 Comdty", "HOX6 Comdty"],
        "OPEN_INT",
        date(2026, 8, 1),
        date(2026, 8, 11),
    )

    assert "BBG REF securities: HO1 Comdty, HOU6 Comdty, HOV6 Comdty" in caplog.text
    assert "BBG REF fields: FUT_CHAIN, FUT_LAST_TRADE_DT" in caplog.text
    assert "BBG HIST securities: HOU6 Comdty, HOV6 Comdty, HOX6 Comdty" in caplog.text
    assert "BBG HIST field/date range: OPEN_INT | 2026-08-01 to 2026-08-11" in caplog.text
    assert request_labels == [
        "Bloomberg REF request (3 securities)",
        "Bloomberg HIST request (3 securities)",
    ]


def test_request_wait_reports_progress_before_response(monkeypatch, settings, caplog):
    class FakeEvent:
        def __init__(self, event_type):
            self._event_type = event_type

        def eventType(self):
            return self._event_type

        def __iter__(self):
            return iter(())

    class FakeSession:
        def __init__(self):
            self.events = iter([FakeEvent(1), FakeEvent(2)])
            self.waits: list[int] = []

        def sendRequest(self, _request):
            return None

        def nextEvent(self, timeout_ms):
            self.waits.append(timeout_ms)
            return next(self.events)

    monotonic_values = iter([0.0, 0.0, 5.0, 5.0, 5.1, 5.2])
    monkeypatch.setattr(bloomberg.time, "monotonic", lambda: next(monotonic_values))
    client = BloombergDesktopClient(settings.bloomberg)
    client._session = FakeSession()
    client._blpapi = SimpleNamespace(
        Event=SimpleNamespace(TIMEOUT=1, RESPONSE=2, REQUEST_STATUS=3)
    )
    caplog.set_level(logging.INFO)

    assert list(client._messages(object(), request_label="Bloomberg HIST request (3 securities)")) == []
    assert client._session.waits == [5_000, 5_000]
    assert "still waiting: 5s elapsed / 120s timeout" in caplog.text
    assert "response started after 5.1s" in caplog.text
    assert "complete in 5.2s" in caplog.text
