from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from pace_of_roll import emailer
from roll_tracking.pipeline import build as build_roll_tracking
from roll_tracking.reporting import build_roll_intelligence


PUBLIC_ROLL_ROOT = Path(__file__).resolve().parents[1] / "public_roll"


class FakePropertyAccessor:
    def __init__(self):
        self.values = {}

    def SetProperty(self, key, value):
        self.values[key] = value


class FakeAttachment:
    def __init__(self):
        self.PropertyAccessor = FakePropertyAccessor()


class FakeAttachments:
    def __init__(self):
        self.items = []

    def Add(self, *args):
        attachment = FakeAttachment()
        self.items.append((args, attachment))
        return attachment


class FakeRecipient:
    Type = None


class FakeRecipients:
    def __init__(self):
        self.addresses = []

    def Add(self, address):
        self.addresses.append(address)
        return FakeRecipient()

    def ResolveAll(self):
        return True


class FakeMail:
    def __init__(self):
        self.Recipients = FakeRecipients()
        self.Attachments = FakeAttachments()
        self.saved = False
        self.save_count = 0
        self.sent = False
        self.displayed = False

    def Save(self):
        self.saved = True
        self.save_count += 1

    def Send(self):
        self.sent = True

    def Display(self, modal):
        self.displayed = True


class FakeOutlook:
    def __init__(self):
        self.Session = object()
        self.mail = FakeMail()

    def CreateItem(self, item_type):
        assert item_type == 0
        return self.mail


def _artifact_paths(tmp_path: Path, reports):
    pdf_path = tmp_path / "report.pdf"
    pdf_path.write_bytes(b"%PDF-demo")
    image_paths = {}
    for report in reports:
        image_path = tmp_path / f"{report.product.key}.png"
        image_path.write_bytes(b"PNG-demo")
        image_paths[report.product.key] = image_path
    return pdf_path, image_paths


class FakeOutlookClient:
    def __init__(self, *, running=None, started=None):
        self.running = running
        self.started = started
        self.active_checks = 0
        self.start_attempts = 0

    def GetActiveObject(self, _progid):
        self.active_checks += 1
        if self.running is None:
            raise RuntimeError("not running")
        return self.running

    def Dispatch(self, _progid):
        self.start_attempts += 1
        if self.started is None:
            raise RuntimeError("cannot start")
        return self.started


def test_outlook_uses_running_instance_before_trying_to_start_one():
    running = FakeOutlook()
    client = FakeOutlookClient(running=running)
    assert emailer._connect_outlook(client) is running
    assert client.active_checks == 1
    assert client.start_attempts == 0


def test_outlook_starts_classic_app_when_it_is_not_running():
    started = FakeOutlook()
    client = FakeOutlookClient(started=started)
    assert emailer._connect_outlook(client) is started
    assert client.active_checks == 1
    assert client.start_attempts == 1


def test_outlook_unavailable_error_occurs_before_message_creation():
    client = FakeOutlookClient()
    with pytest.raises(emailer.OutlookUnavailableError, match="not open and could not be started"):
        emailer._connect_outlook(client)
    assert client.active_checks == 1
    assert client.start_attempts == 1


def test_email_html_preserves_product_order(demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    sources = {report.product.key: f"cid:{report.product.key}" for report in reports}
    body = emailer.build_html(
        reports,
        sources,
        title="Test",
    )
    positions = [body.index(report.product.display_name) for report in reports]
    assert positions == sorted(positions)
    assert "width:100%" in body
    assert "Bloomberg" not in body
    assert "PDF is attached" not in body
    lower_body = body.lower()
    assert lower_body.count("due to thinness in historical swap oi data") == 2
    assert lower_body.count("6 most recent completed monthly front/second-month rolls") == 2


def test_email_places_upcoming_roll_summary_before_product_charts(tmp_path, demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    roll_output = tmp_path / "roll_data"
    build_roll_tracking(
        PUBLIC_ROLL_ROOT,
        as_of=date(2026, 8, 3),
        months=3,
        output_dir=roll_output,
    )
    roll_report = build_roll_intelligence(roll_output, as_of=date(2026, 8, 3))
    sources = {report.product.key: f"cid:{report.product.key}" for report in reports}
    body = emailer.build_html(reports, sources, title="Test", roll_report=roll_report)
    five_day_position = body.index("Projected Outgoing Lots — Today + Next 5 Trading Days")
    summary_position = body.index("Roll Dates in the Next 31 Days")
    first_chart_position = body.index(reports[0].product.display_name)
    assert five_day_position < summary_position
    assert summary_position < first_chart_position
    assert "GSG benchmark" in body
    assert "BCI" in body
    assert "RBOB" in body
    assert "TBD" in body
    assert "N/A" in body
    assert "Projected methodology" in body
    assert "Current Book / Day" in body


def test_display_mode_never_sends(monkeypatch, tmp_path, demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    fake = FakeOutlook()
    monkeypatch.setattr(emailer, "_load_outlook", lambda: fake)
    pdf_path, image_paths = _artifact_paths(tmp_path, reports)
    emailer.deliver_outlook(
        reports=reports,
        image_paths=image_paths,
        pdf_path=pdf_path,
        recipients=["alex@example.com"],
        subject="Test",
        account_hint=None,
        mode="display",
    )
    assert fake.mail.saved
    assert fake.mail.save_count == 2
    assert fake.mail.displayed
    assert not fake.mail.sent
    assert len(fake.mail.Attachments.items) == len(reports) + 1
    for report, (_args, attachment) in zip(
        reports,
        fake.mail.Attachments.items[: len(reports)],
        strict=True,
    ):
        cid = emailer.content_id(report.product.key, report.as_of.isoformat())
        assert f"cid:{cid}" in fake.mail.HTMLBody
        assert attachment.PropertyAccessor.values[emailer.PR_ATTACH_CONTENT_ID] == cid
        assert attachment.PropertyAccessor.values[emailer.PR_ATTACH_MIME_TAG] == "image/png"
        assert attachment.PropertyAccessor.values[emailer.PR_ATTACHMENT_HIDDEN] is True


def test_send_mode_never_displays(monkeypatch, tmp_path, demo_bundle):
    _contracts, _observations, _warnings, reports = demo_bundle
    fake = FakeOutlook()
    monkeypatch.setattr(emailer, "_load_outlook", lambda: fake)
    pdf_path, image_paths = _artifact_paths(tmp_path, reports)
    emailer.deliver_outlook(
        reports=reports,
        image_paths=image_paths,
        pdf_path=pdf_path,
        recipients=["alex@example.com"],
        subject="Test",
        account_hint=None,
        mode="send",
    )
    assert fake.mail.saved
    assert fake.mail.save_count == 2
    assert fake.mail.sent
    assert not fake.mail.displayed
    assert len(fake.mail.Attachments.items) == len(reports) + 1
