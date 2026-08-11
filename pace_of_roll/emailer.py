from __future__ import annotations

import base64
import html
import logging
import platform
from datetime import date
from pathlib import Path
from typing import Any

from .models import ProductRollReport
from .roll_pressure import ProductRollPressure
from roll_tracking.reporting import (
    ROLL_FOCUS_PRODUCTS,
    ROLL_FOCUS_SHORT_LABELS,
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


def _top_crude_funds_html(roll_report: RollIntelligenceReport | None) -> str:
    if roll_report is None:
        return ""
    rows: list[str] = []
    for fund in roll_report.top_crude_funds:
        aum = (
            f"${fund.fund_assets / 1_000_000_000:.2f}bn"
            if fund.fund_assets >= 1_000_000_000
            else f"${fund.fund_assets / 1_000_000:.1f}m"
        )
        source_url = html.escape(fund.fund_assets_source_url or fund.source_url, quote=True)
        fund_label = html.escape(fund.ticker)
        if source_url:
            fund_label = (
                f'<a href="{source_url}" style="color:#17324d;text-decoration:underline;">'
                f"{fund_label}</a>"
            )
        rows.append(
            f"""
            <tr>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;text-align:center;">{fund.rank}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;font-weight:bold;">{fund_label}<br><span style="font-weight:normal;color:#5f6978;">{html.escape(fund.provider)} | {html.escape(fund.management_style.replace('_', ' '))}</span></td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;white-space:nowrap;">{aum}<br><span style="color:#5f6978;">{html.escape(fund.fund_assets_as_of)}</span></td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(' + '.join(ROLL_FOCUS_SHORT_LABELS[p] for p in fund.crude_products))}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(fund.certification_code)} | {html.escape(fund.holdings_status.replace('_', ' '))}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(fund.roll_status.replace('_', ' '))}<br><span style="color:#5f6978;">{html.escape(fund.roll_policy)}</span></td>
            </tr>
            """
        )
    return f"""
        <section style="margin:0 0 18px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Top 15 Crude-Exposed Commodity Funds by Official AUM</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">Dated official USD AUM only. Active funds remain in scope: dated direct positions with no published day enter U when their exact contract expires inside the horizon. Overlay and synthetic structures do not receive inferred component lots.</p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:11px;line-height:1.3;">
            <thead><tr style="background:#e8edf3;color:#44505f;text-align:left;"><th style="padding:7px;">#</th><th style="padding:7px;">Fund</th><th style="padding:7px;">AUM / As Of</th><th style="padding:7px;">Crude</th><th style="padding:7px;">Evidence</th><th style="padding:7px;">Roll Logic</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>
    """


def _product_roll_pressure_html(
    product_roll_pressure: list[ProductRollPressure] | None,
) -> str:
    if not product_roll_pressure:
        return ""
    rows: list[str] = []
    for item in product_roll_pressure:
        rows.append(
            f"""
            <tr>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;font-weight:bold;">{html.escape(item.display_name)}<br><span style="font-weight:normal;color:#5f6978;">OI {html.escape(item.oi_as_of)}</span></td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(item.front_contract)} | {html.escape(item.front_contract_month)}<br>exp {html.escape(item.front_expiry)}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{item.front_oi:,.0f}<br>{item.front_oi_share_pct:.1f}% nearby</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{item.tracked_front_gross_lots:,.0f} gross<br>{item.tracked_front_signed_lots:+,.0f} signed</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{html.escape(item.deferred_contract)} | {html.escape(item.deferred_contract_month)}<br>exp {html.escape(item.deferred_expiry)}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{item.deferred_oi:,.0f}</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">{item.tracked_deferred_gross_lots:,.0f} gross<br>{item.tracked_deferred_signed_lots:+,.0f} signed</td>
              <td style="padding:7px;border-bottom:1px solid #e0e5eb;">ALL {item.total_needed_lots_to_month_end:,.0f}<br>A {item.announced_lots_to_month_end:,.0f} | M {item.methodology_lots_to_month_end:,.0f}<br>U {item.observed_unscheduled_lots_to_month_end:,.0f} | ? {item.unknown_fund_count} / N.A. {item.not_applicable_fund_count}</td>
            </tr>
            """
        )
    return f"""
        <section style="margin:0 0 18px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Front-Two OI and Month-End Roll Pressure</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">Market front OI is not an amount that must roll. A = provider-announced schedule estimate; M = published-methodology projection; U = observed direct inventory that must roll or exit by expiry but has no published execution day. ALL is de-duplicated A + M + residual U.</p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:10px;line-height:1.3;">
            <thead><tr style="background:#e8edf3;color:#44505f;text-align:left;"><th style="padding:7px;">Product</th><th style="padding:7px;">Front / Expiry</th><th style="padding:7px;">Front OI</th><th style="padding:7px;">Top-15 Front Lots</th><th style="padding:7px;">Second / Expiry</th><th style="padding:7px;">Second OI</th><th style="padding:7px;">Top-15 Second Lots</th><th style="padding:7px;">Month-End Roll</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>
    """


def _thirty_day_product_totals_html(
    roll_report: RollIntelligenceReport | None,
    product_roll_pressure: list[ProductRollPressure] | None,
) -> str:
    if roll_report is None:
        return ""
    dates = sorted({row.roll_date for row in roll_report.daily_product_roll_totals})
    by_key = {(row.roll_date, row.product): row for row in roll_report.daily_product_roll_totals}
    announced_totals = {product: 0.0 for product in ROLL_FOCUS_PRODUCTS}
    methodology_totals = {product: 0.0 for product in ROLL_FOCUS_PRODUCTS}
    rows: list[str] = []
    for roll_date in dates:
        cells: list[str] = []
        day_total = 0.0
        for product in ROLL_FOCUS_PRODUCTS:
            item = by_key.get((roll_date, product))
            if item is None:
                cells.append('<td style="padding:6px;border-bottom:1px solid #e0e5eb;text-align:right;">-</td>')
                continue
            announced_totals[product] += item.announced_lots
            methodology_totals[product] += item.methodology_lots
            day_total += item.total_lots
            cells.append(
                '<td style="padding:6px;border-bottom:1px solid #e0e5eb;text-align:right;white-space:nowrap;">'
                f"A {item.announced_lots:,.0f}<br>M {item.methodology_lots:,.0f}</td>"
            )
        rows.append(f'<tr><td style="padding:6px;border-bottom:1px solid #e0e5eb;white-space:nowrap;">{html.escape(roll_date)}</td>{"".join(cells)}<td style="padding:6px;border-bottom:1px solid #e0e5eb;text-align:right;font-weight:bold;">{day_total:,.0f}</td></tr>')
    dated_cells = "".join(
        '<td style="padding:7px;text-align:right;font-weight:bold;white-space:nowrap;">'
        f"A {announced_totals[product]:,.0f}<br>M {methodology_totals[product]:,.0f}</td>"
        for product in ROLL_FOCUS_PRODUCTS
    )
    scheduled_total = sum(announced_totals.values()) + sum(methodology_totals.values())
    rows.append(f'<tr style="background:#edf5fc;color:#17324d;"><td style="padding:7px;font-weight:bold;">DATED A / M</td>{dated_cells}<td style="padding:7px;text-align:right;font-weight:bold;">{scheduled_total:,.0f}</td></tr>')
    pressure_by_product = {
        item.roll_product: item
        for item in (product_roll_pressure or [])
        if item.roll_product
    }
    unscheduled_by_product = {
        product: (
            pressure_by_product[product].observed_unscheduled_lots_next_30_days
            if product in pressure_by_product
            else 0.0
        )
        for product in ROLL_FOCUS_PRODUCTS
    }
    unscheduled_cells = "".join(
        '<td style="padding:7px;text-align:right;font-weight:bold;white-space:nowrap;">'
        f"U {unscheduled_by_product[product]:,.0f}</td>"
        for product in ROLL_FOCUS_PRODUCTS
    )
    unscheduled_total = sum(unscheduled_by_product.values())
    rows.append(f'<tr style="background:#fff8e8;color:#704f00;"><td style="padding:7px;font-weight:bold;">U BY EXPIRY</td>{unscheduled_cells}<td style="padding:7px;text-align:right;font-weight:bold;">{unscheduled_total:,.0f}</td></tr>')
    all_in_by_product = {
        product: announced_totals[product] + methodology_totals[product] + unscheduled_by_product[product]
        for product in ROLL_FOCUS_PRODUCTS
    }
    all_in_cells = "".join(
        '<td style="padding:7px;text-align:right;font-weight:bold;white-space:nowrap;">'
        f"{all_in_by_product[product]:,.0f}</td>"
        for product in ROLL_FOCUS_PRODUCTS
    )
    rows.append(f'<tr style="background:#17324d;color:#ffffff;"><td style="padding:7px;font-weight:bold;">ALL-IN NEED</td>{all_in_cells}<td style="padding:7px;text-align:right;font-weight:bold;">{sum(all_in_by_product.values()):,.0f}</td></tr>')
    unscheduled_positions = [
        position
        for item in (product_roll_pressure or [])
        for position in item.observed_unscheduled_positions_next_30_days
    ]
    deadline_note = ""
    if unscheduled_positions:
        deadline_note = "<p style=\"margin:10px 0 0 0;font-size:11px;line-height:1.4;color:#704f00;\"><strong>U deadlines:</strong> " + html.escape(
            "; ".join(
                f"{item.fund_ticker} {item.contract} {item.residual_lots:,.0f} by {item.contract_expiry}"
                for item in unscheduled_positions
            )
        ) + "</p>"
    headers = "".join(f'<th style="padding:6px;text-align:right;">{html.escape(ROLL_FOCUS_SHORT_LABELS[product])}</th>' for product in ROLL_FOCUS_PRODUCTS)
    return f"""
        <section style="margin:0 0 18px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Daily Product Roll Lots — Next 30 Calendar Days</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">Gross indicative outgoing lots across the ranked top-15 scope. Daily rows contain only dated A/M volume. U is counted in the 30-day all-in need but stays on its contract-expiry deadline because its execution day is unpublished.</p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:10px;line-height:1.25;">
            <thead><tr style="background:#e8edf3;color:#44505f;text-align:left;"><th style="padding:6px;">Date</th>{headers}<th style="padding:6px;text-align:right;">All Energy</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
          {deadline_note}
        </section>
    """


def _front_three_summary_html(
    reports: list[ProductRollReport],
    roll_report: RollIntelligenceReport | None,
    product_roll_pressure: list[ProductRollPressure] | None,
) -> str:
    if roll_report is None or not product_roll_pressure:
        return ""
    pressure_by_key = {row.product: row for row in product_roll_pressure}
    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    rows: list[str] = []
    for report in reports:
        item = pressure_by_key[report.product.key]
        contracts: list[str] = []
        for contract in item.front_three_contracts:
            oi_label = f"{contract.open_interest:,.0f}" if contract.open_interest is not None else "unavailable"
            contracts.append(
                f"<strong>{html.escape(contract.contract)}</strong> | {html.escape(contract.contract_month)}<br>"
                f"exp {html.escape(contract.contract_expiry)}<br>"
                f"OI {oi_label} | tracked {contract.tracked_gross_lots:,.0f}<br>"
                f"known need {contract.total_known_roll_need_next_30_days:,.0f}"
            )
        while len(contracts) < 3:
            contracts.append("Contract unavailable")
        projections = [
            row
            for row in roll_report.thirty_day_lot_projections
            if row.product == item.roll_product and row.fund_ticker in ranked_tickers
        ]
        need = (
            f"<strong>ALL {item.total_needed_lots_next_30_days:,.0f}</strong><br>"
            f"A {item.announced_lots_next_30_days:,.0f} | M {item.methodology_lots_next_30_days:,.0f}<br>"
            f"U {item.observed_unscheduled_lots_next_30_days:,.0f}"
            if item.roll_product
            else "No ETF roll mapping"
        )
        rows.append(
            "<tr>"
            f'<td style="padding:7px;border-bottom:1px solid #e0e5eb;font-weight:bold;">{html.escape(report.product.common_name)}<br><span style="font-weight:normal;color:#5f6978;">OI {html.escape(item.oi_as_of)}</span></td>'
            + "".join(
                f'<td style="padding:7px;border-bottom:1px solid #e0e5eb;">{contract}</td>'
                for contract in contracts
            )
            + f'<td style="padding:7px;border-bottom:1px solid #e0e5eb;">{need}</td>'
            + f'<td style="padding:7px;border-bottom:1px solid #e0e5eb;">{len(projections)}</td>'
            + "</tr>"
        )
    linked = [row for row in product_roll_pressure if row.roll_product]
    total_a = sum(row.announced_lots_next_30_days for row in linked)
    total_m = sum(row.methodology_lots_next_30_days for row in linked)
    total_u = sum(row.observed_unscheduled_lots_next_30_days for row in linked)
    rows.append(
        '<tr style="background:#17324d;color:#ffffff;">'
        '<td colspan="4" style="padding:8px;font-weight:bold;">TOTAL KNOWN 30-DAY NEED</td>'
        f'<td style="padding:8px;font-weight:bold;">ALL {total_a + total_m + total_u:,.0f}<br>A {total_a:,.0f} | M {total_m:,.0f} | U {total_u:,.0f}</td>'
        '<td style="padding:8px;">Detailed below</td>'
        '</tr>'
    )
    return f"""
        <section style="margin:0 0 22px 0;padding:18px;border:1px solid #c9d6e3;border-radius:9px;background:#f7fbff;">
          <h2 style="margin:0 0 5px 0;font-size:20px;line-height:1.25;color:#17324d;">Front Three Contracts and Known Roll Need</h2>
          <p style="margin:0 0 14px 0;font-size:13px;line-height:1.4;color:#5f6978;">Open interest outstanding for the first three unexpired contracts in each configured product. Known need covers the top-{roll_report.top_crude_fund_target} fund target (current coverage {len(roll_report.top_crude_funds)}/{roll_report.top_crude_fund_target}) over the next 30 calendar days. A and M have dates; U remains on its expiry deadline because the execution day is unpublished.</p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #d7dee8;font-size:10px;line-height:1.3;">
            <thead><tr style="background:#e8edf3;color:#44505f;text-align:left;"><th style="padding:7px;">Product</th><th style="padding:7px;">Front</th><th style="padding:7px;">Second</th><th style="padding:7px;">Third</th><th style="padding:7px;">Known 30-Day Need</th><th style="padding:7px;">Method Paths</th></tr></thead>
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
    product_roll_pressure: list[ProductRollPressure] | None = None,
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
        sections.append(
            f"""
            <section style="margin:0 0 28px 0;padding:0;">
              <h2 style="margin:0 0 8px 0;font-size:20px;line-height:1.25;color:#172033;">
                {html.escape(report.product.common_name)} Roll Inventory
              </h2>
              <img src="{html.escape(source, quote=True)}"
                   alt="{html.escape(report.product.common_name)} roll inventory page"
                   width="1400"
                   style="display:block;width:100%;max-width:1400px;height:auto;border:1px solid #d7dee8;border-radius:8px;background:#ffffff;" />
            </section>
            """
        )
    rendered = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <link rel="icon" href="data:," />
    <title>{html.escape(title)}</title>
  </head>
  <body style="margin:0;padding:0;background:#f4f6f9;font-family:Arial,Helvetica,sans-serif;color:#172033;">
    <div style="max-width:1440px;margin:0 auto;padding:20px 12px;">
      <div style="background:#ffffff;border:1px solid #d7dee8;border-radius:10px;padding:20px;">
        <h1 style="margin:0 0 22px 0;font-size:26px;line-height:1.2;">{html.escape(title)}</h1>
        {_front_three_summary_html(reports, roll_report, product_roll_pressure)}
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
    product_roll_pressure: list[ProductRollPressure] | None = None,
) -> None:
    sources = {
        key: "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        for key, path in image_paths.items()
    }
    output_path.write_text(
        build_html(
            reports,
            sources,
            title=title,
            roll_report=roll_report,
            product_roll_pressure=product_roll_pressure,
        ),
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
    product_roll_pressure: list[ProductRollPressure] | None = None,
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
    mail.HTMLBody = build_html(
        reports,
        cid_sources,
        title=subject,
        roll_report=roll_report,
        product_roll_pressure=product_roll_pressure,
    )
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
