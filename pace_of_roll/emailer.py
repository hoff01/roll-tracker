from __future__ import annotations

import base64
import html
import logging
import platform
from datetime import date
from pathlib import Path
from typing import Any

from .models import ProductRollReport
from roll_tracking.reporting import (
    RollIntelligenceReport,
    aggregate_crude_distillate_windows,
    aggregate_five_day_lot_projections,
)


PR_ATTACH_CONTENT_ID = "http://schemas.microsoft.com/mapi/proptag/0x3712001F"
PR_ATTACH_MIME_TAG = "http://schemas.microsoft.com/mapi/proptag/0x370E001F"
PR_ATTACHMENT_HIDDEN = "http://schemas.microsoft.com/mapi/proptag/0x7FFE000B"
LOGGER = logging.getLogger(__name__)


class OutlookError(RuntimeError):
    """Outlook message creation or delivery failed."""


class OutlookUnavailableError(OutlookError):
    """Classic Outlook could not be reached before message creation."""

    def __init__(self, message: str, *, attempts: int = 1):
        super().__init__(message)
        self.attempts = attempts


def read_recipients(path: Path) -> list[str]:
    if not path.exists():
        raise OutlookError(f"Recipient file not found: {path}")
    recipients = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    invalid = [address for address in recipients if "@" not in address or any(char.isspace() for char in address)]
    if invalid:
        raise OutlookError(f"Invalid recipient address(es): {', '.join(invalid)}")
    if not recipients:
        raise OutlookError(f"No recipients are configured in {path}")
    return list(dict.fromkeys(recipients))


def content_id(product_key: str, as_of: str) -> str:
    return f"pace-of-roll-{product_key}-{as_of}@pace-of-roll-email"


def _roll_summary_html(roll_report: RollIntelligenceReport | None) -> str:
    if roll_report is None:
        return ""
    rows: list[str] = []
    for window in aggregate_crude_distillate_windows(roll_report.summary_windows):
        evidence_color = "#16883f" if window.status.startswith("provider_announced") else "#2d6fa8"
        rows.append(
            f"""
            <tr>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;font-weight:bold;">{html.escape(window.owner)}</td>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;">{html.escape(window.product_label)}</td>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;white-space:nowrap;">{html.escape(window.date_label)}</td>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;">{html.escape(window.contract_label)}</td>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;">{html.escape(window.lot_label)}</td>
              <td style="padding:8px;border-bottom:1px solid #e0e5eb;color:{evidence_color};font-weight:bold;">{html.escape(window.evidence_label)}</td>
            </tr>
            """
        )
    if not rows:
        rows.append(
            '<tr><td colspan="6" style="padding:12px;color:#5f6978;">No configured roll window falls within the next 31 days.</td></tr>'
        )
    return f"""
        <section style="margin:0 0 28px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Energy Roll Dates in the Next 31 Days</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">
            {html.escape(roll_report.as_of)} through {html.escape(roll_report.horizon_end)}. Focus is WTI, Brent, heating oil / ULSD, gasoil, RBOB gasoline, and natural gas. Projected methodology windows are not proof of fund execution.
          </p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:12px;line-height:1.35;">
            <thead>
              <tr style="background:#e8edf3;color:#44505f;text-align:left;">
                <th style="padding:8px;">Index / Fund</th>
                <th style="padding:8px;">Energy</th>
                <th style="padding:8px;">Roll Window</th>
                <th style="padding:8px;">Current &gt; Destination</th>
                <th style="padding:8px;">Current Book / Day</th>
                <th style="padding:8px;">Evidence</th>
              </tr>
            </thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>
    """


def _five_day_lot_summary_html(roll_report: RollIntelligenceReport | None) -> str:
    if roll_report is None:
        return ""
    summaries = aggregate_five_day_lot_projections(roll_report)
    date_headers = []
    for index, session in enumerate(roll_report.projection_dates):
        session_day = date.fromisoformat(session)
        today = "Today<br>" if index == 0 else ""
        label = f"{today}{session_day.strftime('%a')}<br>{session_day.strftime('%b')} {session_day.day}"
        date_headers.append(f'<th style="padding:7px;text-align:center;">{label}</th>')
    rows: list[str] = []
    for summary in summaries:
        cells = "".join(
            f'<td style="padding:7px;border-bottom:1px solid #e0e5eb;text-align:center;white-space:pre-line;">{html.escape(value)}</td>'
            for value in summary.daily_labels
        )
        rows.append(
            f"""
            <tr>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;font-weight:bold;">{html.escape(summary.owner)}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(summary.product_label)}</td>
              {cells}
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(summary.basis_label)}</td>
            </tr>
            """
        )
    if not rows:
        rows.append(
            f'<tr><td colspan="{3 + len(roll_report.projection_dates)}" style="padding:12px;color:#5f6978;">No configured energy roll window intersects today or the next five projected trading days.</td></tr>'
        )
    return f"""
        <section style="margin:0 0 18px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Projected Outgoing Lots — Today + Next 5 Trading Days</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">
            WTI, Brent, NY Harbor ULSD / heating oil, gasoil, RBOB, and natural gas. Values are indicative outgoing lots from the latest official book—not orders. TBD means a dynamic change or destination is unconfirmed; N/A means no direct component lots exist or are disclosed.
          </p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:11px;line-height:1.3;">
            <thead>
              <tr style="background:#e8edf3;color:#44505f;text-align:left;">
                <th style="padding:7px;">Fund</th>
                <th style="padding:7px;">Energy / Contract Path</th>
                {''.join(date_headers)}
                <th style="padding:7px;">Basis</th>
              </tr>
            </thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>
    """


def build_html(
    reports: list[ProductRollReport],
    image_sources: dict[str, str],
    *,
    title: str,
    roll_report: RollIntelligenceReport | None = None,
) -> str:
    if not reports:
        raise OutlookError("Cannot build an email without product reports")
    expected_keys = {report.product.key for report in reports}
    if set(image_sources) != expected_keys:
        raise OutlookError(
            f"Inline image coverage mismatch: expected {sorted(expected_keys)}, got {sorted(image_sources)}"
        )
    sections: list[str] = []
    for report in reports:
        source = image_sources[report.product.key]
        history_note = ""
        if report.product.uses_recent_roll_history:
            history_note = (
                '<p style="margin:0 0 10px 0;font-size:13px;line-height:1.4;color:#5f6978;">'
                f"Due to thinness in historical swap OI data, the bands use the {report.completed_episode_count} "
                "most recent completed monthly front/second-month rolls instead of same-month seasonality."
                "</p>"
            )
        sections.append(
            f"""
            <section style="margin:0 0 28px 0;padding:0;">
              <h2 style="margin:0 0 8px 0;font-size:20px;line-height:1.25;color:#172033;">
                {html.escape(report.product.display_name)}
              </h2>
              {history_note}
              <img src="{html.escape(source, quote=True)}"
                   alt="{html.escape(report.product.display_name)} pace-of-roll charts"
                   width="1400"
                   style="display:block;width:100%;max-width:1400px;height:auto;border:1px solid #d7dee8;border-radius:8px;background:#ffffff;" />
            </section>
            """
        )
    rendered = f"""<!doctype html>
<html>
  <body style="margin:0;padding:0;background:#f4f6f9;font-family:Arial,Helvetica,sans-serif;color:#172033;">
    <div style="max-width:1440px;margin:0 auto;padding:20px 12px;">
      <div style="background:#ffffff;border:1px solid #d7dee8;border-radius:10px;padding:20px;">
        <h1 style="margin:0 0 22px 0;font-size:26px;line-height:1.2;">{html.escape(title)}</h1>
        {_five_day_lot_summary_html(roll_report)}
        {_roll_summary_html(roll_report)}
        {''.join(sections)}
      </div>
    </div>
  </body>
</html>
"""
    return "\n".join(line.rstrip() for line in rendered.splitlines()) + "\n"


def write_html_preview(
    reports: list[ProductRollReport],
    image_paths: dict[str, Path],
    output_path: Path,
    *,
    title: str,
    roll_report: RollIntelligenceReport | None = None,
) -> None:
    sources = {
        key: "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        for key, path in image_paths.items()
    }
    output_path.write_text(
        build_html(reports, sources, title=title, roll_report=roll_report),
        encoding="utf-8",
    )


def _connect_outlook(client: Any) -> Any:
    """Attach to running Outlook first, then ask COM to start it."""

    try:
        outlook = client.GetActiveObject("Outlook.Application")
        # Resolve Session now so a stale Running Object Table entry is treated
        # as unavailable before any message is created.
        _ = outlook.Session
        LOGGER.info("Connected to an already-running Classic Outlook instance")
        return outlook
    except Exception:
        LOGGER.info("Classic Outlook is not currently reachable; asking Windows to start it")
    try:
        outlook = client.Dispatch("Outlook.Application")
        _ = outlook.Session
        LOGGER.info("Classic Outlook started and its COM session is ready")
        return outlook
    except Exception as exc:
        raise OutlookUnavailableError(
            "Classic Outlook is not open and could not be started. "
            "The new Outlook app does not expose the required COM API."
        ) from exc


def _load_outlook() -> Any:
    if platform.system() != "Windows":
        raise OutlookError("Outlook automation is available only on Windows")
    try:
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OutlookError("pywin32 is unavailable; rerun the BAT launcher to repair its environment") from exc
    return _connect_outlook(win32com.client)


def _set_account(mail: Any, outlook: Any, account_hint: str | None) -> None:
    if not account_hint:
        return
    wanted = account_hint.strip().lower()
    accounts = getattr(outlook.Session, "Accounts", None)
    if accounts is None:
        raise OutlookError("Outlook account collection is unavailable")
    for index in range(1, int(accounts.Count) + 1):
        account = accounts.Item(index)
        candidates = {
            str(getattr(account, "SmtpAddress", "") or "").strip().lower(),
            str(getattr(account, "DisplayName", "") or "").strip().lower(),
        }
        if wanted in candidates:
            mail.SendUsingAccount = account
            return
    raise OutlookError(f"Outlook account {account_hint!r} was not found")


def deliver_outlook(
    *,
    reports: list[ProductRollReport],
    image_paths: dict[str, Path],
    pdf_path: Path,
    recipients: list[str],
    subject: str,
    account_hint: str | None,
    mode: str,
    roll_report: RollIntelligenceReport | None = None,
) -> None:
    if mode not in {"send", "display"}:
        raise ValueError("Outlook mode must be 'send' or 'display'")
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)
    expected_keys = {report.product.key for report in reports}
    if set(image_paths) != expected_keys:
        raise OutlookError(
            f"Inline image coverage mismatch: expected {sorted(expected_keys)}, got {sorted(image_paths)}"
        )
    missing_images = [str(path) for path in image_paths.values() if not path.exists()]
    if missing_images:
        raise OutlookError(f"Inline image file(s) are missing: {', '.join(missing_images)}")
    outlook = _load_outlook()
    mail = outlook.CreateItem(0)
    mail.Subject = subject
    mail.BodyFormat = 2  # olFormatHTML
    for address in recipients:
        recipient = mail.Recipients.Add(address)
        recipient.Type = 1
    if not mail.Recipients.ResolveAll():
        unresolved: list[str] = []
        for index in range(1, int(mail.Recipients.Count) + 1):
            recipient = mail.Recipients.Item(index)
            if not bool(getattr(recipient, "Resolved", False)):
                unresolved.append(str(getattr(recipient, "Name", "") or getattr(recipient, "Address", "")))
        raise OutlookError(f"Outlook could not resolve recipient(s): {', '.join(unresolved) or 'unknown'}")
    _set_account(mail, outlook, account_hint)
    cid_sources = {
        report.product.key: f"cid:{content_id(report.product.key, report.as_of.isoformat())}"
        for report in reports
    }
    mail.HTMLBody = build_html(reports, cid_sources, title=subject, roll_report=roll_report)
    mail.Save()
    for report in reports:
        path = image_paths[report.product.key].resolve()
        attachment = mail.Attachments.Add(str(path), 1, 0, path.name)
        cid = content_id(report.product.key, report.as_of.isoformat())
        attachment.PropertyAccessor.SetProperty(PR_ATTACH_CONTENT_ID, cid)
        attachment.PropertyAccessor.SetProperty(PR_ATTACH_MIME_TAG, "image/png")
        attachment.PropertyAccessor.SetProperty(PR_ATTACHMENT_HIDDEN, True)
    mail.Attachments.Add(str(pdf_path.resolve()), 1)
    # Persist attachment properties before Display/Send so every cid reference
    # resolves to the exact validated PNG used in the HTML body.
    mail.Save()
    if mode == "display":
        mail.Display(False)
    else:
        # Production intentionally does not call Display before Send.
        mail.Send()
