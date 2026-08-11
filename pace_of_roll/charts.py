from __future__ import annotations

import math
import re
import textwrap
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib import patheffects
from matplotlib.ticker import FuncFormatter, MaxNLocator

from .config import ReportSettings
from .models import ProductRollReport
from .roll_pressure import ProductRollPressure
from roll_tracking.reporting import (
    PRODUCT_LABELS,
    ROLL_FOCUS_PRODUCTS,
    ROLL_FOCUS_SHORT_LABELS,
    FundHoldingDetail,
    RollFocusSummary,
    RollIntelligenceReport,
    aggregate_crude_distillate_windows,
    aggregate_five_day_lot_projections,
)


BLUE = "#3b8eea"
LIGHT_BLUE = "#dcebf8"
MID_BLUE = "#8dbbea"
GOLD = "#e7c400"
PURPLE = "#7b1fa2"
GREEN = "#16883f"
RED = "#c33a35"
GRID = "#d8dde5"
TEXT = "#171b22"
MUTED = "#666d77"
BORDER = "#bfc6cf"
NAVY = "#17324d"
PALE_BLUE = "#edf5fc"
PALE_GOLD = "#fff8dc"


def _oi_formatter(value: float, _position: int) -> str:
    absolute = abs(value)
    if absolute >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if absolute >= 1_000:
        return f"{value / 1_000:.0f}K"
    return f"{value:.0f}"


def _contract_label(security: str) -> str:
    label = security.replace(" Comdty", "").strip().upper()
    match = re.fullmatch(rf"(.+)([{re.escape('FGHJKMNQUVXZ')}])(\d{{2}})", label)
    if match:
        root, month_code, year = match.groups()
        return f"{root}{month_code}{year[-1]}"
    return label


def _series_min(report: ProductRollReport, metric: str) -> float:
    candidates: list[float] = []
    band = report.bands[metric]
    if not band.empty:
        candidates.append(float(band["min"].min()))
    if not report.current.empty:
        candidates.append(float(report.current[metric].min()))
    return min(candidates, default=0.0)


def _series_max(report: ProductRollReport, metric: str) -> float:
    candidates: list[float] = []
    band = report.bands[metric]
    if not band.empty:
        candidates.append(float(band["max"].max()))
    if not report.current.empty:
        candidates.append(float(report.current[metric].max()))
    return max(candidates, default=0.0)


def _interior_percentage_ticks(lower: float, upper: float) -> list[int]:
    first = int(math.ceil(lower / 10.0) * 10)
    last = int(math.floor(upper / 10.0) * 10)
    ticks = [value for value in range(first, last + 1, 10) if lower < value < upper and value not in {0, 100}]
    if ticks:
        return ticks
    midpoint = int(round(((lower + upper) / 2.0) / 5.0) * 5)
    return [min(95, max(5, midpoint))]


def percentage_axis_spec(
    report: ProductRollReport,
    metric: str,
) -> tuple[tuple[float, float], list[int]]:
    """Return mirrored best-fit front/deferred ranges without endpoint ticks."""

    if metric not in {"front_share", "deferred_share"}:
        raise ValueError("metric must be front_share or deferred_share")
    front_min = _series_min(report, "front_share")
    front_max = _series_max(report, "front_share")
    spread = max(1.0, front_max - front_min)
    padding = max(2.5, spread * 0.08)
    lower = max(0.0, math.floor((front_min - padding) / 5.0) * 5.0)
    upper = min(100.0, math.ceil((front_max + padding) / 5.0) * 5.0)
    if upper - lower < 30.0:
        midpoint = (upper + lower) / 2.0
        lower = max(0.0, math.floor((midpoint - 15.0) / 5.0) * 5.0)
        upper = min(100.0, lower + 30.0)
        lower = max(0.0, upper - 30.0)
    limits = (lower, upper) if metric == "front_share" else (100.0 - upper, 100.0 - lower)
    return limits, _interior_percentage_ticks(*limits)


def _nice_upper_bound(value: float) -> float:
    safe_value = max(1.0, float(value))
    magnitude = 10.0 ** math.floor(math.log10(safe_value))
    fraction = safe_value / magnitude
    for candidate in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if fraction <= candidate:
            return candidate * magnitude
    return 10.0 * magnitude


def _nice_axis_step(target: float) -> float:
    safe_target = max(1.0, float(target))
    magnitude = 10.0 ** math.floor(math.log10(safe_target))
    fraction = safe_target / magnitude
    for candidate in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 7.5, 10.0):
        if fraction <= candidate:
            return candidate * magnitude
    return 10.0 * magnitude


def _positive_metric_range(report: ProductRollReport, metric: str) -> tuple[float, float]:
    values: list[float] = []
    band = report.bands[metric]
    if not band.empty:
        for column in ("min", "q25", "mean", "q75", "max"):
            values.extend(
                float(value)
                for value in band[column].dropna().to_numpy(dtype=float)
                if float(value) > 0.0
            )
    if not report.current.empty:
        values.extend(
            float(value)
            for value in report.current[metric].dropna().to_numpy(dtype=float)
            if float(value) > 0.0
        )
    if not values:
        return 0.0, 1.0
    return min(values), max(values)


def _swap_open_interest_axis_limits(
    report: ProductRollReport,
    metric: str,
) -> tuple[float, float]:
    """Return a tight, non-zero raw-OI scale for one swap panel.

    UDS and WU front/deferred balances can have materially different levels.
    Scaling each panel independently prevents one side from creating excess
    headroom on the other while retaining every positive observation.
    """

    minimum, maximum = _positive_metric_range(report, metric)
    spread = max(1.0, maximum - minimum)
    lower_padding = max(spread * 0.06, maximum * 0.012)
    upper_padding = max(spread * 0.04, maximum * 0.018)
    raw_lower = max(0.0, minimum - lower_padding)
    raw_upper = maximum + upper_padding

    # Use a finer rounding interval than the tick locator. This avoids a
    # 9.8K maximum being rounded all the way to a 12K chart ceiling.
    bound_step = _nice_axis_step(max(1.0, spread / 8.0))
    lower = math.floor(raw_lower / bound_step) * bound_step
    upper = math.ceil(raw_upper / bound_step) * bound_step

    if lower <= 0.0 and minimum > 0.0:
        lower_step = _nice_axis_step(max(1.0, minimum / 5.0))
        lower = math.floor((minimum * 0.50) / lower_step) * lower_step
        if lower <= 0.0:
            lower = minimum * 0.25
    if upper <= maximum:
        upper = maximum + max(1.0, spread * 0.03)
    if upper <= lower:
        upper = lower + max(1.0, spread)
    return float(lower), float(upper)


def open_interest_axis_limits(
    report: ProductRollReport,
    metric: str | None = None,
) -> tuple[float, float]:
    """Return raw-OI chart limits.

    UDS/WU swaps use a separate best-fit range for each panel. Standard futures
    retain the shared zero-based scale used throughout the rest of the report.
    """

    if report.product.expects_fixed_front_open_interest and metric is not None:
        if metric not in {"front_oi", "deferred_oi"}:
            raise ValueError("metric must be front_oi or deferred_oi")
        return _swap_open_interest_axis_limits(report, metric)
    maximum = max(_series_max(report, "front_oi"), _series_max(report, "deferred_oi"))
    # Keep the shared zero-based scale for standard futures, but round with a
    # finer interval so a 350K maximum does not automatically become 400K.
    bound_step = _nice_axis_step(max(1.0, maximum / 12.0))
    upper = math.ceil((maximum * 1.025) / bound_step) * bound_step
    if upper <= maximum:
        upper = maximum + max(1.0, maximum * 0.025)
    return 0.0, float(upper)


def open_interest_axis_top(report: ProductRollReport) -> float:
    """Backwards-compatible shared ceiling for non-chart callers."""

    return open_interest_axis_limits(report)[1]

def _draw_history_and_current(ax: plt.Axes, report: ProductRollReport, metric: str) -> None:
    band = report.bands[metric].sort_values("days_to_expiry")
    current = report.current.sort_values("days_to_expiry")
    if not band.empty:
        x = band["days_to_expiry"].to_numpy(dtype=float)
        ax.fill_between(
            x,
            band["min"].to_numpy(dtype=float),
            band["max"].to_numpy(dtype=float),
            color=LIGHT_BLUE,
            alpha=0.88,
            edgecolor=MID_BLUE,
            linewidth=0.75,
            zorder=1,
        )
        ax.fill_between(
            x,
            band["q25"].to_numpy(dtype=float),
            band["q75"].to_numpy(dtype=float),
            color=MID_BLUE,
            alpha=0.82,
            edgecolor=BLUE,
            linewidth=0.8,
            zorder=2,
        )
        ax.plot(
            x,
            band["mean"].to_numpy(dtype=float),
            color=BLUE,
            linewidth=2.0,
            linestyle=(0, (4, 3)),
            zorder=3,
        )
    if not current.empty:
        ax.plot(
            current["days_to_expiry"].to_numpy(dtype=float),
            current[metric].to_numpy(dtype=float),
            color=GOLD,
            linewidth=2.8,
            marker="o",
            markersize=3.5,
            markeredgewidth=0,
            zorder=4,
        )


def _annotate_latest(ax: plt.Axes, report: ProductRollReport, metric: str, *, compact: bool) -> None:
    if report.current.empty:
        return
    latest = report.current.sort_values("trade_date").iloc[-1]
    x = float(latest["days_to_expiry"])
    y = float(latest[metric])
    ax.scatter([x], [y], s=46 if not compact else 34, color=PURPLE, edgecolor="white", linewidth=0.9, zorder=6)
    label = f"{y:.1f}%" if metric.endswith("share") else f"{y:,.0f}"
    near_right = x <= 2.0
    near_top = metric.endswith("share") and y >= 88.0
    offset = (-8, -18 if near_top else 8) if near_right else (7, 8)
    annotation = ax.annotate(
        label,
        (x, y),
        xytext=offset,
        textcoords="offset points",
        ha="right" if near_right else "left",
        va="center",
        fontsize=9.3 if not compact else 8.0,
        fontweight="bold",
        color=PURPLE,
        annotation_clip=False,
        zorder=7,
    )
    annotation.set_path_effects([patheffects.withStroke(linewidth=3.2, foreground="white")])


def _style_x_axis(ax: plt.Axes, max_trading_days: int) -> None:
    ax.set_xlim(max_trading_days, 0)
    ticks = list(range(0, max_trading_days + 1, 5))
    ax.set_xticks(ticks)
    ax.set_xlabel(
        "Trading Days to Expiration",
        fontsize=8.3,
        color=MUTED,
        labelpad=5,
    )
    ax.tick_params(axis="x", colors=MUTED, labelsize=7.8, length=0)


def _style_grid(ax: plt.Axes) -> None:
    ax.grid(axis="both", color=GRID, linestyle=(0, (1.5, 3.6)), linewidth=0.85, alpha=0.95)
    ax.set_axisbelow(True)
    for side in ("top",):
        ax.spines[side].set_visible(False)
    for side in ("bottom", "left", "right"):
        ax.spines[side].set_color(BORDER)
        ax.spines[side].set_linewidth(0.8)


def _place_y_axis(ax: plt.Axes, side: str) -> None:
    if side == "left":
        ax.yaxis.tick_left()
        ax.yaxis.set_label_position("left")
        ax.yaxis.label.set_rotation(90)
        ax.spines["left"].set_visible(True)
        ax.spines["right"].set_visible(False)
    elif side == "right":
        ax.yaxis.tick_right()
        ax.yaxis.set_label_position("right")
        ax.yaxis.label.set_rotation(270)
        ax.spines["left"].set_visible(False)
        ax.spines["right"].set_visible(True)
    else:
        raise ValueError("side must be left or right")


def _panel_heading(ax: plt.Axes, title: str, subtitle: str) -> None:
    ax.set_title(
        title,
        loc="center",
        fontsize=10.6,
        fontweight="bold",
        color=TEXT,
        pad=27,
    )
    ax.text(
        0.5,
        1.035,
        subtitle,
        transform=ax.transAxes,
        ha="center",
        va="bottom",
        fontsize=7.5,
        color=MUTED,
    )


def _plot_share(
    ax: plt.Axes,
    report: ProductRollReport,
    metric: str,
    security: str,
    side: str,
    max_trading_days: int,
) -> None:
    _draw_history_and_current(ax, report, metric)
    _annotate_latest(ax, report, metric, compact=True)
    y_limits, ticks = percentage_axis_spec(report, metric)
    ax.set_ylim(*y_limits)
    ax.set_yticks(ticks, [f"{value} %" for value in ticks])
    ax.tick_params(axis="y", colors=MUTED, labelsize=7.8, length=0, pad=6)
    contract = _contract_label(security)
    front_contract = _contract_label(report.front_security)
    deferred_contract = _contract_label(report.deferred_security)
    ax.set_ylabel(f"{contract} OI Percent", fontsize=8.3, color=MUTED, labelpad=7)
    _panel_heading(
        ax,
        f"{contract} Open Interest %",
        f"Share of combined {front_contract} + {deferred_contract} open interest",
    )
    _style_x_axis(ax, max_trading_days)
    _style_grid(ax)
    _place_y_axis(ax, side)


def _plot_open_interest(
    ax: plt.Axes,
    report: ProductRollReport,
    metric: str,
    security: str,
    side: str,
    max_trading_days: int,
    y_limits: tuple[float, float],
) -> None:
    _draw_history_and_current(ax, report, metric)
    _annotate_latest(ax, report, metric, compact=True)
    ax.set_ylim(*y_limits)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_formatter(FuncFormatter(_oi_formatter))
    ax.tick_params(axis="y", colors=MUTED, labelsize=7.8, length=0)
    ax.set_ylabel("Contracts", fontsize=8.5, color=MUTED, labelpad=5)
    contract = _contract_label(security)
    front_contract = _contract_label(report.front_security)
    _panel_heading(
        ax,
        f"{contract} Open Interest",
        f"Contracts aligned to {front_contract} expiration date",
    )
    _style_x_axis(ax, max_trading_days)
    _style_grid(ax)
    _place_y_axis(ax, side)


def _delta_text(value: float | int | None, *, percentage_points: bool) -> tuple[str, str]:
    if value is None:
        return "", MUTED
    numeric = float(value)
    text = f"{numeric:+.1f}" if percentage_points else f"{int(round(numeric)):+,}"
    return text, GREEN if numeric >= 0 else RED


def _summary_cell(
    fig: plt.Figure,
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    title: str,
    value: str,
    delta: tuple[str, str] | None = None,
) -> None:
    header_height = height * 0.42
    fig.add_artist(
        Rectangle(
            (x, y),
            width,
            height,
            transform=fig.transFigure,
            facecolor="white",
            edgecolor=BORDER,
            linewidth=0.8,
            zorder=0,
        )
    )
    fig.add_artist(
        Rectangle(
            (x, y + height - header_height),
            width,
            header_height,
            transform=fig.transFigure,
            facecolor="#f1f2f4",
            edgecolor=BORDER,
            linewidth=0.8,
            zorder=0,
        )
    )
    fig.text(
        x + width / 2,
        y + height - header_height / 2,
        title.upper(),
        ha="center",
        va="center",
        fontsize=7.8,
        fontweight="bold",
        color="#383d45",
    )
    if delta and delta[0]:
        fig.text(x + width * 0.43, y + height * 0.26, value, ha="right", va="center", fontsize=10.3, color=TEXT)
        fig.text(
            x + width * 0.47,
            y + height * 0.26,
            f"({delta[0]})",
            ha="left",
            va="center",
            fontsize=8.5,
            color=delta[1],
            fontweight="bold",
        )
    else:
        fig.text(x + width / 2, y + height * 0.26, value, ha="center", va="center", fontsize=10.3, color=TEXT)


def _summary_table(fig: plt.Figure, report: ProductRollReport) -> None:
    latest = report.latest
    front_contract = _contract_label(report.front_security)
    deferred_contract = _contract_label(report.deferred_security)
    left = 0.07
    full_width = 0.86
    top_y = 0.845
    bottom_y = 0.775
    height = 0.058
    top_width = full_width / 3.0
    _summary_cell(
        fig,
        x=left,
        y=top_y,
        width=top_width,
        height=height,
        title=f"Percent Complete ({deferred_contract})",
        value=f"{latest['deferred_share']:.1f}%",
        delta=_delta_text(latest.get("deferred_share_change"), percentage_points=True),
    )
    _summary_cell(
        fig,
        x=left + top_width,
        y=top_y,
        width=top_width,
        height=height,
        title="Latest Trade Data",
        value=latest["trade_date"],
    )
    _summary_cell(
        fig,
        x=left + 2 * top_width,
        y=top_y,
        width=top_width,
        height=height,
        title="Expiration Date",
        value=report.front_expiry.isoformat(),
    )
    bottom_width = full_width / 2.0
    _summary_cell(
        fig,
        x=left,
        y=bottom_y,
        width=bottom_width,
        height=height,
        title=f"{front_contract} Open Interest",
        value=f"{latest['front_oi']:,}",
        delta=_delta_text(latest.get("front_oi_change"), percentage_points=False),
    )
    _summary_cell(
        fig,
        x=left + bottom_width,
        y=bottom_y,
        width=bottom_width,
        height=height,
        title=f"{deferred_contract} Open Interest",
        value=f"{latest['deferred_oi']:,}",
        delta=_delta_text(latest.get("deferred_oi_change"), percentage_points=False),
    )


def build_product_figure(
    report: ProductRollReport,
    report_settings: ReportSettings,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    grid = fig.add_gridspec(
        2,
        2,
        left=0.095,
        right=0.905,
        bottom=0.14,
        top=0.635,
        height_ratios=(1.0, 1.0),
        hspace=0.55,
        wspace=0.34,
    )
    m1_percent_ax = fig.add_subplot(grid[0, 0])
    m2_percent_ax = fig.add_subplot(grid[0, 1])
    m1_oi_ax = fig.add_subplot(grid[1, 0])
    m2_oi_ax = fig.add_subplot(grid[1, 1])
    fig.text(
        0.5,
        0.961,
        f"{report.product.display_name} Pace of Roll",
        fontsize=19,
        fontweight="normal",
        color=TEXT,
        ha="center",
        va="top",
    )
    fig.text(
        0.5,
        0.928,
        (
            f"{_contract_label(report.front_security)} to "
            f"{_contract_label(report.deferred_security)}"
        ),
        fontsize=9.5,
        color=MUTED,
        ha="center",
        va="top",
    )
    if demo:
        fig.text(
            0.93,
            0.993,
            "SYNTHETIC SAMPLE",
            ha="right",
            va="top",
            fontsize=8.5,
            fontweight="bold",
            color="#9a5b00",
            bbox={"boxstyle": "round,pad=0.35", "facecolor": "#fff3cd", "edgecolor": "#e1bd64", "linewidth": 0.8},
        )
    _summary_table(fig, report)
    legend_handles = [
        Patch(facecolor=LIGHT_BLUE, edgecolor=MID_BLUE, label="Min/Max"),
        Patch(facecolor=MID_BLUE, edgecolor=BLUE, label="LQ/UQ"),
        Line2D([0], [0], color=BLUE, linestyle=(0, (4, 3)), linewidth=2.0, label="Average"),
        Line2D([0], [0], color=GOLD, marker="o", linewidth=2.6, markersize=4, label="Current Roll"),
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.735),
        ncol=4,
        frameon=False,
        fontsize=9.4,
        handlelength=2.4,
        columnspacing=1.8,
    )
    _plot_share(
        m1_percent_ax,
        report,
        "front_share",
        report.front_security,
        "left",
        report_settings.max_trading_days,
    )
    _plot_share(
        m2_percent_ax,
        report,
        "deferred_share",
        report.deferred_security,
        "right",
        report_settings.max_trading_days,
    )
    front_oi_axis_limits = open_interest_axis_limits(report, "front_oi")
    deferred_oi_axis_limits = open_interest_axis_limits(report, "deferred_oi")
    _plot_open_interest(
        m1_oi_ax,
        report,
        "front_oi",
        report.front_security,
        "left",
        report_settings.max_trading_days,
        front_oi_axis_limits,
    )
    _plot_open_interest(
        m2_oi_ax,
        report,
        "deferred_oi",
        report.deferred_security,
        "right",
        report_settings.max_trading_days,
        deferred_oi_axis_limits,
    )
    fig.align_titles()
    fig.align_ylabels()
    front_contract = _contract_label(report.front_security)
    deferred_contract = _contract_label(report.deferred_security)
    behavior_note = ""
    if report.product.expects_fixed_front_open_interest:
        behavior_note = (
            f"\nFor this up-down contract, {front_contract} OI may remain fixed while "
            f"{deferred_contract} OI builds; that pattern and legitimate zero deferred OI are retained."
        )
    if report.product.uses_recent_roll_history:
        history_note = (
            f"Historical bands use the prior {report.completed_episode_count} completed monthly "
            "front/second-month rolls instead of same-month seasonality.\n"
            "Due to thinness in historical swap OI data, selected consecutive pairs and exclusions "
            "are recorded in the run manifest."
        )
    else:
        history_note = (
            f"Historical bands use the prior {report.completed_episode_count} completed "
            f"{report.history_month_pair} rolls only; exclusions and backfills are recorded in the run manifest."
        )
    fig.text(
        0.07,
        0.058,
        (
            f"Method: {front_contract}% + {deferred_contract}% = 100% for every matched observation.\n"
            f"{history_note}\n"
            "Days are Monday-Friday sessions to the selected front contract's last-trade date; missing exchange sessions remain gaps."
            f"{behavior_note}"
        ),
        fontsize=6.5 if report.product.uses_recent_roll_history else (6.9 if behavior_note else 7.4),
        color=MUTED,
        ha="left",
        va="bottom",
    )
    fig.text(
        0.93,
        0.027,
        f"Page {page_number} of {page_count}",
        fontsize=7.4,
        color=MUTED,
        ha="right",
        va="bottom",
    )
    return fig


def _holdings_appendix_chunks(
    roll_report: RollIntelligenceReport,
) -> list[list[FundHoldingDetail]]:
    chunks: list[list[FundHoldingDetail]] = []
    pending: list[FundHoldingDetail] = []
    for fund in roll_report.funds:
        if len(fund.mix) > 6:
            if pending:
                chunks.append(pending)
                pending = []
            chunks.append([fund])
            continue
        pending.append(fund)
        if len(pending) == 2:
            chunks.append(pending)
            pending = []
    if pending:
        chunks.append(pending)
    return chunks or [[]]


def holdings_appendix_page_count(roll_report: RollIntelligenceReport) -> int:
    return len(_holdings_appendix_chunks(roll_report))


def _add_page_footer(fig: plt.Figure, page_number: int, page_count: int) -> None:
    fig.text(
        0.93,
        0.027,
        f"Page {page_number} of {page_count}",
        fontsize=7.4,
        color=MUTED,
        ha="right",
        va="bottom",
    )


def _summary_status_color(window: RollFocusSummary) -> str:
    if window.status.startswith("provider_announced"):
        return GREEN
    if window.status == "projected_no_contract_change":
        return MUTED
    return BLUE


def build_roll_summary_figure(
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    fig.add_artist(
        Rectangle((0, 0.90), 1, 0.10, transform=fig.transFigure, facecolor=NAVY, edgecolor=NAVY)
    )
    fig.text(
        0.07,
        0.958,
        "Complete Roll Pull",
        fontsize=22,
        color="white",
        fontweight="bold",
        ha="left",
        va="center",
    )
    fig.text(
        0.07,
        0.922,
        f"Upcoming roll calendar | {roll_report.as_of} through {roll_report.horizon_end}",
        fontsize=9.4,
        color="#d9e8f5",
        ha="left",
        va="center",
    )
    if demo:
        fig.text(
            0.93,
            0.958,
            "SYNTHETIC OI SAMPLE",
            fontsize=8.2,
            color="#704f00",
            fontweight="bold",
            ha="right",
            va="center",
            bbox={"boxstyle": "round,pad=0.35", "facecolor": "#fff3cd", "edgecolor": "#e1bd64"},
        )

    five_day_rows = aggregate_five_day_lot_projections(roll_report)
    windows = aggregate_crude_distillate_windows(roll_report.summary_windows)
    announced = sum(window.status.startswith("provider_announced") for window in windows)
    projected = sum(window.status.startswith("projected") for window in windows)
    kpis = (
        ("TODAY + 5 ROWS", str(len(five_day_rows))),
        ("PROVIDER ANNOUNCED", str(announced)),
        ("METHODOLOGY PROJECTED", str(projected)),
        ("FUNDS COVERED", str(len(roll_report.funds))),
    )
    left = 0.07
    width = 0.86 / len(kpis)
    for index, (label, value) in enumerate(kpis):
        x = left + index * width
        fig.add_artist(
            Rectangle(
                (x, 0.815),
                width,
                0.058,
                transform=fig.transFigure,
                facecolor=PALE_BLUE if index != 1 else PALE_GOLD,
                edgecolor=BORDER,
                linewidth=0.8,
            )
        )
        fig.text(x + 0.012, 0.853, label, fontsize=6.7, color=MUTED, fontweight="bold", ha="left")
        fig.text(x + 0.012, 0.826, value, fontsize=14, color=NAVY, fontweight="bold", ha="left")

    fig.text(
        0.07,
        0.785,
        "PROJECTED OUTGOING LOTS | TODAY + NEXT 5 TRADING DAYS",
        fontsize=9.2,
        color=NAVY,
        fontweight="bold",
    )
    five_columns = [
        (0.07, 0.075, "FUND"),
        (0.145, 0.185, "ENERGY / CONTRACT PATH"),
    ]
    daily_width = 0.49 / max(1, len(roll_report.projection_dates))
    for index, session in enumerate(roll_report.projection_dates):
        session_day = date.fromisoformat(session)
        prefix = "TODAY " if index == 0 else ""
        five_columns.append(
            (
                0.33 + index * daily_width,
                daily_width,
                f"{prefix}{session_day.strftime('%a').upper()}\n{session_day.strftime('%b').upper()} {session_day.day}",
            )
        )
    five_columns.append((0.82, 0.11, "BASIS"))
    five_header_y = 0.744
    fig.add_artist(
        Rectangle((0.07, five_header_y), 0.86, 0.034, transform=fig.transFigure, facecolor="#e8edf3", edgecolor=BORDER)
    )
    for x, _column_width, label in five_columns:
        fig.text(
            x + 0.004,
            five_header_y + 0.017,
            label,
            fontsize=5.4,
            color="#44505f",
            fontweight="bold",
            va="center",
            linespacing=0.9,
        )
    display_five_day = five_day_rows[:10]
    five_row_height = min(0.033, 0.30 / max(1, len(display_five_day)))
    for row_index, row in enumerate(display_five_day):
        y = five_header_y - (row_index + 1) * five_row_height
        background = "white" if row_index % 2 == 0 else "#f8fafc"
        fig.add_artist(
            Rectangle(
                (0.07, y),
                0.86,
                five_row_height,
                transform=fig.transFigure,
                facecolor=background,
                edgecolor="#e0e5eb",
                linewidth=0.5,
            )
        )
        values = (row.owner, row.product_label, *row.daily_labels, row.basis_label)
        wraps = (13, 29, *(10 for _session in roll_report.projection_dates), 20)
        max_lines = (3, 5, *(5 for _session in roll_report.projection_dates), 3)
        for (x, _column_width, _label), value, wrap_width, cell_max_lines in zip(
            five_columns,
            values,
            wraps,
            max_lines,
            strict=True,
        ):
            fig.text(
                x + 0.004,
                y + five_row_height / 2,
                _wrapped_cell(str(value), width=wrap_width, max_lines=cell_max_lines),
                fontsize=4.25 if len(display_five_day) > 8 else 4.65,
                color=TEXT,
                ha="left",
                va="center",
                linespacing=0.9,
            )

    five_bottom = five_header_y - len(display_five_day) * five_row_height
    next_title_y = five_bottom - 0.032
    fig.text(
        0.07,
        next_title_y,
        "ENERGY ROLL DATES IN THE NEXT 31 DAYS",
        fontsize=8.2,
        color=NAVY,
        fontweight="bold",
    )
    columns = (
        (0.07, 0.08, "FUND / INDEX"),
        (0.15, 0.13, "ENERGY"),
        (0.28, 0.12, "ROLL WINDOW"),
        (0.40, 0.21, "CURRENT > DESTINATION"),
        (0.61, 0.21, "CURRENT BOOK / DAY"),
        (0.82, 0.11, "EVIDENCE"),
    )
    header_y = next_title_y - 0.036
    fig.add_artist(
        Rectangle((0.07, header_y), 0.86, 0.029, transform=fig.transFigure, facecolor="#e8edf3", edgecolor=BORDER)
    )
    for x, _column_width, label in columns:
        fig.text(x + 0.006, header_y + 0.0145, label, fontsize=5.5, color="#44505f", fontweight="bold", va="center")

    display_windows = windows[:8]
    available_height = max(0.08, header_y - 0.125)
    row_height = min(0.034, available_height / max(1, len(display_windows)))
    for row_index, window in enumerate(display_windows):
        y = header_y - (row_index + 1) * row_height
        background = "white" if row_index % 2 == 0 else "#f8fafc"
        fig.add_artist(
            Rectangle((0.07, y), 0.86, row_height, transform=fig.transFigure, facecolor=background, edgecolor="#e0e5eb", linewidth=0.55)
        )
        values = (
            window.owner,
            window.product_label,
            window.date_label,
            window.contract_label,
            window.lot_label,
            window.evidence_label,
        )
        widths = (18, 17, 15, 45, 45, 16)
        for (x, _column_width, _label), value, wrap_width in zip(columns, values, widths, strict=True):
            wrapped = _wrapped_cell(str(value), width=wrap_width, max_lines=2)
            fig.text(
                x + 0.006,
                y + row_height / 2,
                wrapped,
                fontsize=4.85 if len(display_windows) > 6 else 5.35,
                color=_summary_status_color(window) if value == window.evidence_label else TEXT,
                ha="left",
                va="center",
                linespacing=1.1,
            )
    if len(windows) > len(display_windows):
        fig.text(
            0.07,
            0.103,
            f"{len(windows) - len(display_windows)} additional windows are listed in roll_intelligence_report.json.",
            fontsize=6.6,
            color=MUTED,
            ha="left",
        )
    fig.text(
        0.07,
        0.064,
        "Today-plus-five focus: WTI, Brent, NY Harbor ULSD / heating oil, gasoil, RBOB gasoline, and natural gas. Values are indicative outgoing lots, not orders. "
        "TBD means a dynamic change or destination is unconfirmed; N/A means an index overlay or synthetic exposure has no direct component lots.",
        fontsize=6.3,
        color=MUTED,
        ha="left",
        va="bottom",
        wrap=True,
    )
    _add_page_footer(fig, page_number, page_count)
    return fig


def _compact_aum(value: float, currency: str) -> str:
    prefix = "$" if currency.upper() == "USD" else f"{currency.upper()} "
    if abs(value) >= 1_000_000_000:
        return f"{prefix}{value / 1_000_000_000:.2f}bn"
    return f"{prefix}{value / 1_000_000:.1f}m"


def build_top_crude_funds_figure(
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    fig.text(0.07, 0.957, "Top 15 Crude-Exposed Commodity Funds", fontsize=18, color=NAVY, fontweight="bold", ha="left", va="top")
    fig.text(
        0.07,
        0.925,
        "Ranked by dated official USD AUM; the wider evidence universe remains in the holdings appendix.",
        fontsize=8.0,
        color=MUTED,
        ha="left",
        va="top",
    )
    if demo:
        fig.text(0.93, 0.978, "SYNTHETIC OI SAMPLE", fontsize=7.5, color="#704f00", fontweight="bold", ha="right", va="center", zorder=10, bbox={"boxstyle": "round,pad=0.25", "facecolor": "#fff3cd", "edgecolor": "#e1bd64"})
    if len(roll_report.top_crude_funds) < roll_report.top_crude_fund_target:
        fig.text(
            0.07,
            0.892,
            f"AUM COVERAGE GAP: {len(roll_report.top_crude_funds)} of {roll_report.top_crude_fund_target} requested ranks are currently supportable.",
            fontsize=7.2,
            color=RED,
            fontweight="bold",
            ha="left",
        )
    columns = (
        (0.07, "RANK", 0.035),
        (0.105, "FUND / PROVIDER", 0.18),
        (0.285, "OFFICIAL AUM", 0.13),
        (0.415, "CRUDE", 0.085),
        (0.50, "EVIDENCE", 0.15),
        (0.65, "PUBLISHED / OBSERVED ROLL LOGIC", 0.28),
    )
    header_y = 0.845
    row_height = 0.046
    fig.add_artist(Rectangle((0.07, header_y), 0.86, 0.034, transform=fig.transFigure, facecolor="#e8edf3", edgecolor=BORDER))
    for x, label, _width in columns:
        fig.text(x + 0.004, header_y + 0.017, label, fontsize=5.6, color="#44505f", fontweight="bold", va="center")
    status_labels = {
        "provider_announced": "Provider-announced schedule",
        "projected_methodology": "Published methodology calendar",
        "published_methodology_dynamic_destination": "Published methodology; destination dynamic",
        "observed_from_holdings": "Dynamic; observed in holdings",
        "observed_holdings_only": "Observed holdings only",
        "dynamic_holdings_history_required": "Dynamic; history required",
    }
    for index in range(roll_report.top_crude_fund_target):
        y = header_y - (index + 1) * row_height
        background = "white" if index % 2 == 0 else "#f8fafc"
        fig.add_artist(Rectangle((0.07, y), 0.86, row_height, transform=fig.transFigure, facecolor=background, edgecolor="#e0e5eb", linewidth=0.5))
        if index >= len(roll_report.top_crude_funds):
            fig.text(0.075, y + row_height / 2, str(index + 1), fontsize=6.0, color=MUTED, va="center")
            fig.text(0.109, y + row_height / 2, "Official comparable AUM required", fontsize=6.0, color=RED, va="center")
            continue
        fund = roll_report.top_crude_funds[index]
        crude = " + ".join(ROLL_FOCUS_SHORT_LABELS[product] for product in fund.crude_products)
        evidence = f"{fund.certification_code} | {fund.holdings_status.replace('_', ' ')}"
        roll_logic = status_labels.get(fund.roll_status, fund.roll_status.replace("_", " ").title())
        values = (
            str(fund.rank),
            f"{fund.ticker} | {fund.provider}\n{fund.management_style.replace('_', ' ')}: {fund.name}",
            f"{_compact_aum(fund.fund_assets, fund.fund_assets_currency)}\n{fund.fund_assets_as_of}",
            crude,
            evidence,
            f"{roll_logic}\n{fund.roll_policy}",
        )
        wraps = (4, 31, 18, 12, 26, 48)
        for (x, _label, _width), value, wrap_width in zip(columns, values, wraps, strict=True):
            fig.text(
                x + 0.004,
                y + row_height / 2,
                _wrapped_cell(value, width=wrap_width, max_lines=2),
                fontsize=5.25,
                color=TEXT,
                va="center",
                linespacing=1.05,
            )
    fig.text(
        0.07,
        0.091,
        "Active funds are included in the AUM rank. A/B rows can disclose component lots; an observed active/dynamic book with no published day enters U only when its exact contract expires in the horizon. Overlay and synthetic rows never receive inferred component lots.",
        fontsize=6.4,
        color=MUTED,
        ha="left",
        va="bottom",
        wrap=True,
    )
    _add_page_footer(fig, page_number, page_count)
    return fig


def build_product_roll_pressure_figure(
    pressure: list[ProductRollPressure],
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    fig.text(0.07, 0.957, "Front-Two Open Interest and Month-End Roll Pressure", fontsize=18, color=NAVY, fontweight="bold", ha="left", va="top")
    fig.text(
        0.07,
        0.925,
        f"Bloomberg market OI by exact contract; tracked top-{len(roll_report.top_crude_funds)} fund lots and gross scheduled outflow through month-end.",
        fontsize=8.0,
        color=MUTED,
        ha="left",
        va="top",
    )
    if demo:
        fig.text(0.93, 0.897, "SYNTHETIC OI SAMPLE", fontsize=7.5, color="#704f00", fontweight="bold", ha="right", va="center", zorder=10, bbox={"boxstyle": "round,pad=0.25", "facecolor": "#fff3cd", "edgecolor": "#e1bd64"})
    columns = (
        (0.07, "PRODUCT", 0.12),
        (0.19, "FRONT / EXPIRY", 0.13),
        (0.32, "FRONT OI", 0.08),
        (0.40, "TOP-15 FRONT LOTS", 0.12),
        (0.52, "SECOND / EXPIRY", 0.13),
        (0.65, "SECOND OI", 0.08),
        (0.73, "TOP-15 SECOND LOTS", 0.11),
        (0.84, "MONTH-END ROLL", 0.09),
    )
    header_y = 0.85
    row_height = min(0.078, 0.62 / max(1, len(pressure)))
    fig.add_artist(Rectangle((0.07, header_y), 0.86, 0.039, transform=fig.transFigure, facecolor="#e8edf3", edgecolor=BORDER))
    for x, label, _width in columns:
        fig.text(x + 0.003, header_y + 0.0195, _wrapped_cell(label, width=17, max_lines=2), fontsize=5.4, color="#44505f", fontweight="bold", va="center")
    for index, row in enumerate(pressure):
        y = header_y - (index + 1) * row_height
        fig.add_artist(Rectangle((0.07, y), 0.86, row_height, transform=fig.transFigure, facecolor="white" if index % 2 == 0 else "#f8fafc", edgecolor="#e0e5eb", linewidth=0.5))
        front_funds = f"{row.tracked_front_gross_lots:,.0f} gross\n{row.tracked_front_signed_lots:+,.0f} signed" if row.roll_product else "N/A"
        deferred_funds = f"{row.tracked_deferred_gross_lots:,.0f} gross\n{row.tracked_deferred_signed_lots:+,.0f} signed" if row.roll_product else "N/A"
        month_roll = (
            f"ALL {row.total_needed_lots_to_month_end:,.0f}\n"
            f"A {row.announced_lots_to_month_end:,.0f} | M {row.methodology_lots_to_month_end:,.0f}\n"
            f"U {row.observed_unscheduled_lots_to_month_end:,.0f} | ? {row.unknown_fund_count} / N.A. {row.not_applicable_fund_count}"
            if row.roll_product
            else "No ETF mapping"
        )
        values = (
            f"{row.display_name}\nOI {row.oi_as_of}",
            f"{row.front_contract} | {row.front_contract_month}\nexp {row.front_expiry}",
            f"{row.front_oi:,.0f}\n{row.front_oi_share_pct:.1f}% nearby",
            front_funds,
            f"{row.deferred_contract} | {row.deferred_contract_month}\nexp {row.deferred_expiry}",
            f"{row.deferred_oi:,.0f}\nnearby {row.nearby_oi:,.0f}",
            deferred_funds,
            month_roll,
        )
        wraps = (22, 20, 16, 18, 20, 16, 18, 19)
        for (x, _label, _width), value, wrap_width in zip(columns, values, wraps, strict=True):
            fig.text(x + 0.003, y + row_height / 2, _wrapped_cell(value, width=wrap_width, max_lines=3), fontsize=5.0, color=TEXT, va="center", linespacing=1.02)
    panel_y = max(0.15, header_y - len(pressure) * row_height - 0.16)
    linked = [row for row in pressure if row.roll_product]
    total_month = sum(row.total_needed_lots_to_month_end for row in linked)
    announced = sum(row.announced_lots_to_month_end for row in linked)
    methodology = sum(row.methodology_lots_to_month_end for row in linked)
    unscheduled = sum(row.observed_unscheduled_lots_to_month_end for row in linked)
    cards = (
        ("ALL-IN NEED TO MONTH-END", f"{total_month:,.0f}"),
        ("DATED A + M", f"{announced + methodology:,.0f}"),
        ("U: OBSERVED / UNSCHEDULED", f"{unscheduled:,.0f}"),
        ("UNQUANTIFIED / N.A. LINKS", f"{sum(row.unknown_fund_count for row in linked)} / {sum(row.not_applicable_fund_count for row in linked)}"),
    )
    card_width = 0.20
    for index, (label, value) in enumerate(cards):
        x = 0.07 + index * 0.215
        fig.add_artist(Rectangle((x, panel_y), card_width, 0.085, transform=fig.transFigure, facecolor=PALE_BLUE, edgecolor="#c9d6e3", linewidth=0.7))
        fig.text(x + 0.01, panel_y + 0.058, label, fontsize=5.4, color=MUTED, fontweight="bold", va="center")
        fig.text(x + 0.01, panel_y + 0.026, value, fontsize=12, color=NAVY, fontweight="bold", va="center")
    fig.text(
        0.07,
        0.079,
        "Market front OI is the open balance remaining before last trade - not an amount that must roll. A = provider-announced schedule estimate; M = published-methodology projection; U = dated direct fund inventory that must roll or exit by the shown contract expiry, but whose execution day is unpublished. ALL = A + M + residual U after contract-level de-duplication.",
        fontsize=6.25,
        color=MUTED,
        ha="left",
        va="bottom",
        wrap=True,
    )
    _add_page_footer(fig, page_number, page_count)
    return fig


def build_thirty_day_roll_totals_figure(
    roll_report: RollIntelligenceReport,
    pressure: list[ProductRollPressure],
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    start = date.fromisoformat(roll_report.as_of)
    end = start + timedelta(days=29)
    fig.text(0.07, 0.957, "Daily Product Roll Lots - Next 30 Calendar Days", fontsize=18, color=NAVY, fontweight="bold", ha="left", va="top")
    fig.text(
        0.07,
        0.925,
        f"{start.strftime('%b')} {start.day} through {end.strftime('%b')} {end.day}, {end.year} | Gross indicative outgoing lots across the ranked top-15 scope.",
        fontsize=8.0,
        color=MUTED,
        ha="left",
        va="top",
    )
    if demo:
        fig.text(0.93, 0.978, "SYNTHETIC OI SAMPLE", fontsize=7.5, color="#704f00", fontweight="bold", ha="right", va="center", zorder=10, bbox={"boxstyle": "round,pad=0.25", "facecolor": "#fff3cd", "edgecolor": "#e1bd64"})
    product_order = [product for product in ROLL_FOCUS_PRODUCTS]
    dates = sorted({row.roll_date for row in roll_report.daily_product_roll_totals})
    by_key = {(row.roll_date, row.product): row for row in roll_report.daily_product_roll_totals}
    columns = [(0.07, "DATE", 0.13)]
    for index, product in enumerate(product_order):
        columns.append((0.20 + index * 0.105, ROLL_FOCUS_SHORT_LABELS[product], 0.105))
    columns.append((0.83, "ALL ENERGY", 0.10))
    header_y = 0.855
    fig.add_artist(Rectangle((0.07, header_y), 0.86, 0.039, transform=fig.transFigure, facecolor="#e8edf3", edgecolor=BORDER))
    for x, label, _width in columns:
        fig.text(x + 0.004, header_y + 0.0195, label, fontsize=5.8, color="#44505f", fontweight="bold", va="center")
    row_height = min(0.032, 0.69 / max(1, len(dates) + 3))
    announced_totals = {product: 0.0 for product in product_order}
    methodology_totals = {product: 0.0 for product in product_order}
    for row_index, roll_date in enumerate(dates):
        y = header_y - (row_index + 1) * row_height
        fig.add_artist(Rectangle((0.07, y), 0.86, row_height, transform=fig.transFigure, facecolor="white" if row_index % 2 == 0 else "#f8fafc", edgecolor="#e0e5eb", linewidth=0.45))
        day = date.fromisoformat(roll_date)
        fig.text(0.075, y + row_height / 2, f"{day.strftime('%a %b')} {day.day}", fontsize=5.7, color=TEXT, va="center")
        all_energy = 0.0
        for product_index, product in enumerate(product_order):
            item = by_key.get((roll_date, product))
            value = item.total_lots if item else 0.0
            if item:
                announced_totals[product] += item.announced_lots
                methodology_totals[product] += item.methodology_lots
            all_energy += value
            if not item:
                label = "-"
            else:
                label = f"A {item.announced_lots:,.0f}\nM {item.methodology_lots:,.0f}"
            fig.text(0.204 + product_index * 0.105, y + row_height / 2, label, fontsize=5.0, color=TEXT, va="center", linespacing=0.9)
        fig.text(0.834, y + row_height / 2, f"{all_energy:,.0f}", fontsize=5.5, color=NAVY, fontweight="bold", va="center")
    total_y = header_y - (len(dates) + 1) * row_height
    fig.add_artist(Rectangle((0.07, total_y), 0.86, row_height, transform=fig.transFigure, facecolor=PALE_BLUE, edgecolor=NAVY, linewidth=0.75))
    fig.text(0.075, total_y + row_height / 2, "DATED A / M", fontsize=5.8, color=NAVY, fontweight="bold", va="center")
    for product_index, product in enumerate(product_order):
        fig.text(
            0.204 + product_index * 0.105,
            total_y + row_height / 2,
            f"A {announced_totals[product]:,.0f}\nM {methodology_totals[product]:,.0f}",
            fontsize=4.9,
            color=NAVY,
            fontweight="bold",
            va="center",
            linespacing=0.9,
        )
    scheduled_total = sum(announced_totals.values()) + sum(methodology_totals.values())
    fig.text(0.834, total_y + row_height / 2, f"{scheduled_total:,.0f}", fontsize=5.8, color=NAVY, fontweight="bold", va="center")

    pressure_by_product = {row.roll_product: row for row in pressure if row.roll_product}
    unscheduled_y = total_y - row_height
    fig.add_artist(Rectangle((0.07, unscheduled_y), 0.86, row_height, transform=fig.transFigure, facecolor="#fff8e8", edgecolor="#d8b25c", linewidth=0.65))
    fig.text(0.075, unscheduled_y + row_height / 2, "U BY EXPIRY", fontsize=5.8, color="#704f00", fontweight="bold", va="center")
    unscheduled_total = 0.0
    for product_index, product in enumerate(product_order):
        value = (
            pressure_by_product[product].observed_unscheduled_lots_next_30_days
            if product in pressure_by_product
            else 0.0
        )
        unscheduled_total += value
        fig.text(0.204 + product_index * 0.105, unscheduled_y + row_height / 2, f"U {value:,.0f}", fontsize=5.1, color="#704f00", fontweight="bold", va="center")
    fig.text(0.834, unscheduled_y + row_height / 2, f"{unscheduled_total:,.0f}", fontsize=5.8, color="#704f00", fontweight="bold", va="center")

    all_in_y = unscheduled_y - row_height
    fig.add_artist(Rectangle((0.07, all_in_y), 0.86, row_height, transform=fig.transFigure, facecolor=NAVY, edgecolor=NAVY, linewidth=0.75))
    fig.text(0.075, all_in_y + row_height / 2, "ALL-IN NEED", fontsize=5.8, color="white", fontweight="bold", va="center")
    all_in_total = 0.0
    for product_index, product in enumerate(product_order):
        dated = announced_totals[product] + methodology_totals[product]
        unscheduled_value = (
            pressure_by_product[product].observed_unscheduled_lots_next_30_days
            if product in pressure_by_product
            else 0.0
        )
        value = dated + unscheduled_value
        all_in_total += value
        fig.text(0.204 + product_index * 0.105, all_in_y + row_height / 2, f"{value:,.0f}", fontsize=5.2, color="white", fontweight="bold", va="center")
    fig.text(0.834, all_in_y + row_height / 2, f"{all_in_total:,.0f}", fontsize=5.8, color="white", fontweight="bold", va="center")
    unscheduled_positions = [
        item
        for row in pressure
        for item in row.observed_unscheduled_positions_next_30_days
    ]
    if unscheduled_positions:
        deadline_labels = [
            f"{item.fund_ticker} {item.contract} {item.residual_lots:,.0f} by {item.contract_expiry}"
            for item in unscheduled_positions[:6]
        ]
        if len(unscheduled_positions) > 6:
            deadline_labels.append(f"+{len(unscheduled_positions) - 6} more in JSON/CSV")
        fig.text(
            0.07,
            max(0.105, all_in_y - 0.020),
            "U deadlines: " + "; ".join(deadline_labels),
            fontsize=5.7,
            color="#704f00",
            ha="left",
            va="top",
            wrap=True,
        )
    if not dates:
        fig.text(0.50, 0.62, "No quantified announced or methodology-based roll lots fall in this 30-day window.", fontsize=9, color=MUTED, ha="center")
    fig.text(
        0.07,
        0.079,
        "Only dates with quantified A/M lots are listed. U is not assigned to a guessed trading day: it is residual dated direct inventory that must roll or exit by contract expiry inside the 30-day window. ALL-IN NEED = dated A + M + U after matching and deducting already scheduled lots by fund, product, and delivery month. Synthetic and swap counterparty hedge lots remain N/A.",
        fontsize=6.25,
        color=MUTED,
        ha="left",
        va="bottom",
        wrap=True,
    )
    _add_page_footer(fig, page_number, page_count)
    return fig


def _fund_status_color(fund: FundHoldingDetail) -> str:
    return (
        GREEN
        if fund.holdings_status.startswith("observed_")
        or fund.holdings_status == "benchmark_component_weight_synthetic_replication"
        else "#8a6100"
    )


def _wrapped_cell(value: str, *, width: int, max_lines: int = 4) -> str:
    lines: list[str] = []
    for segment in str(value).splitlines() or [""]:
        lines.extend(textwrap.wrap(segment, width=width) or [""])
        if len(lines) >= max_lines:
            break
    return "\n".join(lines[:max_lines])


def _fund_card(fig: plt.Figure, fund: FundHoldingDetail, *, x: float, y: float, width: float, height: float) -> None:
    fig.add_artist(
        Rectangle((x, y), width, height, transform=fig.transFigure, facecolor="white", edgecolor=BORDER, linewidth=0.9)
    )
    header_height = 0.055
    fig.add_artist(
        Rectangle((x, y + height - header_height), width, header_height, transform=fig.transFigure, facecolor=NAVY, edgecolor=NAVY)
    )
    fig.text(x + 0.014, y + height - 0.020, fund.ticker, fontsize=12.5, color="white", fontweight="bold", va="center")
    fig.text(
        x + 0.115,
        y + height - 0.020,
        textwrap.shorten(fund.name, width=72, placeholder="..."),
        fontsize=8.2,
        color="white",
        va="center",
    )
    fig.text(x + width - 0.014, y + height - 0.020, fund.provider, fontsize=7.3, color="#d9e8f5", ha="right", va="center")
    fig.text(
        x + 0.014,
        y + height - 0.078,
        textwrap.shorten(
            f"{fund.management_style.replace('_', ' ')} | {fund.benchmark_or_strategy}",
            width=112,
            placeholder="...",
        ),
        fontsize=7.0,
        color=TEXT,
        va="center",
    )
    fig.text(
        x + 0.014,
        y + height - 0.102,
        textwrap.shorten(
            f"{fund.certification_code}: {fund.certification_label}",
            width=92,
            placeholder="...",
        ),
        fontsize=6.5,
        color=_fund_status_color(fund),
        fontweight="bold",
        va="center",
    )
    if fund.fund_assets_label != "Fund AUM not reported":
        fig.text(
            x + width - 0.014,
            y + height - 0.102,
            fund.fund_assets_label,
            fontsize=6.0,
            color=TEXT,
            fontweight="bold",
            ha="right",
            va="center",
        )
    table_top = y + height - 0.126
    table_bottom = y + 0.052
    mix = list(fund.mix)
    row_height = min(0.045, (table_top - table_bottom) / (len(mix) + 1))
    headers = (
        (x + 0.014, "COMPONENT"),
        (x + width * 0.31, "WEIGHT / POSITION VALUE"),
        (x + width * 0.53, "CONTRACT / BOOK QTY"),
        (x + width * 0.69, "NEXT ROLL / INDICATIVE LOTS"),
    )
    fig.add_artist(
        Rectangle((x + 0.008, table_top - row_height), width - 0.016, row_height, transform=fig.transFigure, facecolor="#e8edf3", edgecolor="#d6dde5", linewidth=0.6)
    )
    for header_x, label in headers:
        fig.text(header_x, table_top - row_height / 2, label, fontsize=5.6, color="#44505f", fontweight="bold", va="center")
    for index, line in enumerate(mix):
        row_y = table_top - (index + 2) * row_height
        background = "white" if index % 2 == 0 else "#f8fafc"
        fig.add_artist(
            Rectangle((x + 0.008, row_y), width - 0.016, row_height, transform=fig.transFigure, facecolor=background, edgecolor="#e5e9ee", linewidth=0.45)
        )
        roll_detail = (
            f"{line.roll_lots_label}\n{line.next_roll}"
            if line.roll_lots_label
            else line.next_roll
        )
        values = (
            line.component,
            f"{line.weight_label} | {line.book_value_label}\n{line.basis}",
            f"{line.contract}\n{line.quantity_label}",
            roll_detail,
        )
        positions = (x + 0.014, x + width * 0.31, x + width * 0.53, x + width * 0.69)
        wraps = (24, 31, 23, 34)
        for column_x, value, wrap_width in zip(positions, values, wraps, strict=True):
            wrapped = _wrapped_cell(str(value), width=wrap_width)
            fig.text(column_x, row_y + row_height / 2, wrapped, fontsize=4.85, color=TEXT, va="center", linespacing=1.0)
    hostname = urlparse(fund.source_url).netloc or "No automatic public source"
    fig.text(
        x + 0.014,
        y + 0.026,
        f"Source: {hostname} | As of: {fund.holdings_as_of or 'not reported'} | "
        f"Holdings: {fund.holdings_status} | Roll: {fund.roll_status}",
        fontsize=5.6,
        color=MUTED,
        va="center",
    )


def build_holdings_appendix_figures(
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    first_page_number: int,
    page_count: int,
) -> Iterator[plt.Figure]:
    chunks = _holdings_appendix_chunks(roll_report)
    for page_offset, chunk in enumerate(chunks):
        figure = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
        figure.text(0.07, 0.957, "Fund Holdings and Roll Detail", fontsize=18, color=NAVY, fontweight="bold", ha="left", va="top")
        figure.text(
            0.07,
            0.925,
            "Observed fund holdings where available; otherwise official index targets or explicit coverage gaps.",
            fontsize=8.0,
            color=MUTED,
            ha="left",
            va="top",
        )
        if demo:
            figure.text(0.93, 0.985, "SYNTHETIC OI SAMPLE", fontsize=7.5, color="#8a6100", fontweight="bold", ha="right", va="top")
        dense_single = len(chunk) == 1 and len(chunk[0].mix) > 6
        if dense_single:
            _fund_card(figure, chunk[0], x=0.07, y=0.075, width=0.86, height=0.815)
        else:
            card_positions = (0.505, 0.075)
            for fund, card_y in zip(chunk, card_positions):
                _fund_card(figure, fund, x=0.07, y=card_y, width=0.86, height=0.385)
        page_number = first_page_number + page_offset
        _add_page_footer(figure, page_number, page_count)
        yield figure


def _ranked_product_projections(
    roll_report: RollIntelligenceReport,
    product: str,
) -> list:
    ranked_tickers = {fund.ticker for fund in roll_report.top_crude_funds}
    return [
        row
        for row in roll_report.thirty_day_lot_projections
        if row.product == product and row.fund_ticker in ranked_tickers
    ]


def _projection_evidence_label(projection) -> str:
    values = [
        abs(float(value))
        for value in projection.lots_by_date.values()
        if value is not None
    ]
    if any(value > 0 for value in values):
        return "A" if projection.status.startswith("provider_announced") else "M"
    if projection.lot_basis.startswith("not_applicable_"):
        return "N/A"
    if projection.lot_basis == "zero_no_effective_contract_change":
        return "NO CHANGE"
    return "TBD"


def _projection_date_label(projection) -> str:
    methodology_dates = sorted(projection.lots_by_date)
    if not methodology_dates:
        return "Unpublished"
    if len(methodology_dates) == 1:
        return methodology_dates[0]
    return f"{methodology_dates[0]} to {methodology_dates[-1]}"


def _projection_lot_total(projection) -> float | None:
    values = [
        abs(float(value))
        for value in projection.lots_by_date.values()
        if value is not None
    ]
    positive = [value for value in values if value > 0]
    return round(sum(positive), 6) if positive else None


def _projection_methodology_label(projection) -> str:
    evidence = _projection_evidence_label(projection)
    if evidence == "A":
        return "Provider-announced dates; current outgoing book allocated to the confirmed sessions"
    if evidence == "M":
        return "Published methodology; dated current-book roll projection"
    if evidence == "NO CHANGE":
        return "Published calculation window; no effective contract change"
    if evidence == "N/A":
        return "Synthetic or index overlay; direct component lots not applicable"
    if projection.status.startswith("provider_announced"):
        return "Provider dates published; current outgoing book or destination still unconfirmed"
    return "Published methodology window; outgoing book or destination still unconfirmed"


def build_front_three_summary_figure(
    reports: list[ProductRollReport],
    pressure: list[ProductRollPressure],
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    """Build the first-page inventory of front-three OI and known roll need."""

    figure = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    figure.text(
        0.06,
        0.962,
        "Front Three Contracts and Known Roll Need",
        fontsize=17.5,
        color=NAVY,
        fontweight="bold",
        ha="left",
        va="top",
    )
    figure.text(
        0.06,
        0.928,
        (
            f"Open interest outstanding as of each product's latest OI date; top-{roll_report.top_crude_fund_target} fund target "
            f"coverage is {len(roll_report.top_crude_funds)}/{roll_report.top_crude_fund_target}.\n"
            "Known ETF/fund outflow covers the next 30 calendar days."
        ),
        fontsize=7.6,
        color=MUTED,
        ha="left",
        va="top",
        linespacing=1.15,
    )
    if demo:
        figure.text(
            0.94,
            0.982,
            "SYNTHETIC OI SAMPLE",
            fontsize=7.2,
            color="#704f00",
            fontweight="bold",
            ha="right",
            va="top",
            bbox={
                "boxstyle": "round,pad=0.25",
                "facecolor": "#fff3cd",
                "edgecolor": "#e1bd64",
            },
        )
    columns = (
        (0.06, 0.115, "PRODUCT"),
        (0.175, 0.16, "FRONT"),
        (0.335, 0.16, "SECOND"),
        (0.495, 0.16, "THIRD"),
        (0.655, 0.18, "KNOWN 30-DAY NEED"),
        (0.835, 0.105, "METHODS"),
    )
    header_y = 0.86
    header_height = 0.038
    figure.add_artist(
        Rectangle(
            (0.06, header_y),
            0.88,
            header_height,
            transform=figure.transFigure,
            facecolor="#e8edf3",
            edgecolor=BORDER,
        )
    )
    for x, _width, label in columns:
        figure.text(
            x + 0.004,
            header_y + header_height / 2,
            label,
            fontsize=5.2,
            color="#44505f",
            fontweight="bold",
            va="center",
        )
    pressure_by_key = {row.product: row for row in pressure}
    row_height = min(0.0815, 0.652 / max(1, len(reports)))
    for row_index, report in enumerate(reports):
        item = pressure_by_key[report.product.key]
        y = header_y - (row_index + 1) * row_height
        figure.add_artist(
            Rectangle(
                (0.06, y),
                0.88,
                row_height,
                transform=figure.transFigure,
                facecolor="white" if row_index % 2 == 0 else "#f8fafc",
                edgecolor="#e0e5eb",
                linewidth=0.5,
            )
        )
        contract_cells: list[str] = []
        for contract in item.front_three_contracts:
            oi_label = f"{contract.open_interest:,.0f}" if contract.open_interest is not None else "OI unavailable"
            contract_cells.append(
                f"{contract.contract} | {contract.contract_month}\nexp {contract.contract_expiry}\nOI {oi_label} | funds {contract.tracked_gross_lots:,.0f}\nneed {contract.total_known_roll_need_next_30_days:,.0f}"
            )
        while len(contract_cells) < 3:
            contract_cells.append("Contract unavailable")
        projections = _ranked_product_projections(roll_report, item.roll_product)
        method_counts: dict[str, int] = {}
        for projection in projections:
            label = _projection_evidence_label(projection)
            method_counts[label] = method_counts.get(label, 0) + 1
        methods_label = " | ".join(
            f"{label} {count}"
            for label, count in method_counts.items()
        ) or "No mapped fund paths"
        need_label = (
            f"ALL {item.total_needed_lots_next_30_days:,.0f}\n"
            f"A {item.announced_lots_next_30_days:,.0f} | M {item.methodology_lots_next_30_days:,.0f}\n"
            f"U {item.observed_unscheduled_lots_next_30_days:,.0f}\n"
            f"? {item.unknown_fund_count_next_30_days} | N/A {item.not_applicable_fund_count_next_30_days}"
            if item.roll_product
            else "No ETF roll mapping"
        )
        values = (
            f"{report.product.common_name}\nOI {item.oi_as_of}",
            *contract_cells,
            need_label,
            methods_label,
        )
        wraps = (19, 27, 27, 27, 27, 15)
        max_lines = (3, 4, 4, 4, 4, 5)
        for (x, _width, _label), value, wrap_width, limit in zip(
            columns,
            values,
            wraps,
            max_lines,
            strict=True,
        ):
            figure.text(
                x + 0.004,
                y + row_height / 2,
                _wrapped_cell(value, width=wrap_width, max_lines=limit),
                fontsize=5.0 if len(reports) >= 8 else 5.2,
                color=TEXT,
                va="center",
                linespacing=0.98,
            )
    table_bottom = header_y - len(reports) * row_height
    total_all = sum(row.total_needed_lots_next_30_days for row in pressure if row.roll_product)
    total_a = sum(row.announced_lots_next_30_days for row in pressure if row.roll_product)
    total_m = sum(row.methodology_lots_next_30_days for row in pressure if row.roll_product)
    total_u = sum(
        row.observed_unscheduled_lots_next_30_days for row in pressure if row.roll_product
    )
    card_y = max(0.115, table_bottom - 0.115)
    cards = (
        ("TOTAL KNOWN 30-DAY NEED", f"{total_all:,.0f}"),
        ("ANNOUNCED A", f"{total_a:,.0f}"),
        ("METHODOLOGY M", f"{total_m:,.0f}"),
        ("UNSCHEDULED U", f"{total_u:,.0f}"),
    )
    for index, (label, value) in enumerate(cards):
        x = 0.06 + index * 0.222
        figure.add_artist(
            Rectangle(
                (x, card_y),
                0.205,
                0.074,
                transform=figure.transFigure,
                facecolor=PALE_BLUE if index < 3 else PALE_GOLD,
                edgecolor="#c9d6e3",
                linewidth=0.7,
            )
        )
        figure.text(x + 0.012, card_y + 0.050, label, fontsize=5.3, color=MUTED, fontweight="bold")
        figure.text(x + 0.012, card_y + 0.018, value, fontsize=12, color=NAVY, fontweight="bold")
    figure.text(
        0.06,
        0.065,
        (
            "OI is exchange-reported market inventory, not a roll forecast. A = provider-announced dated lots; "
            "M = dated published-methodology lots; U = observed direct fund inventory that must roll or exit by "
            "expiry but has no published execution day. ALL = A + M + residual U without double counting. "
            "Synthetic, overlay, and unavailable component books are never converted into lots."
        ),
        fontsize=6.0,
        color=MUTED,
        ha="left",
        va="bottom",
        wrap=True,
    )
    _add_page_footer(figure, page_number, page_count)
    return figure


def build_commodity_roll_figure(
    report: ProductRollReport,
    pressure: ProductRollPressure,
    roll_report: RollIntelligenceReport,
    *,
    demo: bool,
    page_number: int,
    page_count: int,
) -> plt.Figure:
    """Build one product page with contracts, methods, and daily known outflow."""

    figure = plt.figure(figsize=(8.5, 11), dpi=180, facecolor="white")
    figure.text(
        0.06,
        0.962,
        f"{report.product.common_name} — Roll Inventory",
        fontsize=17.2,
        color=NAVY,
        fontweight="bold",
        ha="left",
        va="top",
    )
    figure.text(
        0.06,
        0.929,
        (
            f"Front-three market OI as of {pressure.oi_as_of}; top-{roll_report.top_crude_fund_target} target "
            f"(coverage {len(roll_report.top_crude_funds)}/{roll_report.top_crude_fund_target}) methodologies and known outgoing lots through the next 30 calendar days."
        ),
        fontsize=7.4,
        color=MUTED,
        ha="left",
        va="top",
    )
    if demo:
        figure.text(
            0.94,
            0.982,
            "SYNTHETIC OI SAMPLE",
            fontsize=7.2,
            color="#704f00",
            fontweight="bold",
            ha="right",
            va="top",
        )

    figure.text(0.06, 0.892, "FRONT THREE CONTRACTS", fontsize=8.2, color=NAVY, fontweight="bold")
    contract_columns = (
        (0.06, "RANK"),
        (0.11, "CONTRACT / DELIVERY"),
        (0.29, "EXPIRY"),
        (0.41, "OPEN INTEREST"),
        (0.54, "TRACKED FUND LOTS"),
        (0.70, "KNOWN 30-DAY OUTFLOW"),
    )
    contract_header_y = 0.85
    contract_header_height = 0.032
    figure.add_artist(
        Rectangle((0.06, contract_header_y), 0.88, contract_header_height, transform=figure.transFigure, facecolor="#e8edf3", edgecolor=BORDER)
    )
    for x, label in contract_columns:
        figure.text(x + 0.004, contract_header_y + contract_header_height / 2, label, fontsize=5.3, color="#44505f", fontweight="bold", va="center")
    contract_row_height = 0.041
    for index in range(3):
        y = contract_header_y - (index + 1) * contract_row_height
        figure.add_artist(
            Rectangle((0.06, y), 0.88, contract_row_height, transform=figure.transFigure, facecolor="white" if index % 2 == 0 else "#f8fafc", edgecolor="#e0e5eb", linewidth=0.5)
        )
        if index >= len(pressure.front_three_contracts):
            values = (str(index + 1), "Unavailable", "-", "-", "-", "-")
        else:
            contract = pressure.front_three_contracts[index]
            oi_label = f"{contract.open_interest:,.0f}" if contract.open_interest is not None else "Unavailable"
            values = (
                str(contract.rank),
                f"{contract.contract} | {contract.contract_month}",
                contract.contract_expiry,
                oi_label,
                f"{contract.tracked_gross_lots:,.0f} gross | {contract.tracked_signed_lots:+,.0f} signed",
                (
                    f"ALL {contract.total_known_roll_need_next_30_days:,.0f} | "
                    f"A {contract.announced_outflow_next_30_days:,.0f} | "
                    f"M {contract.methodology_outflow_next_30_days:,.0f} | "
                    f"U {contract.observed_unscheduled_outflow_next_30_days:,.0f}"
                ),
            )
        wraps = (5, 29, 14, 15, 27, 38)
        for (x, _label), value, wrap_width in zip(contract_columns, values, wraps, strict=True):
            figure.text(x + 0.004, y + contract_row_height / 2, _wrapped_cell(value, width=wrap_width, max_lines=2), fontsize=5.3, color=TEXT, va="center", linespacing=0.98)

    daily_rows = [
        row for row in roll_report.daily_product_roll_totals if row.product == pressure.roll_product
    ]
    daily_title_y = 0.687
    figure.text(0.06, daily_title_y, "KNOWN DAILY OUTFLOW — NEXT 30 CALENDAR DAYS", fontsize=8.2, color=NAVY, fontweight="bold")
    daily_columns = (
        (0.06, "DATE"),
        (0.22, "ANNOUNCED A"),
        (0.36, "METHODOLOGY M"),
        (0.51, "KNOWN DAILY TOTAL"),
        (0.67, "CONTRIBUTING FUNDS"),
    )
    daily_header_y = daily_title_y - 0.041
    daily_header_height = 0.029
    figure.add_artist(
        Rectangle((0.06, daily_header_y), 0.88, daily_header_height, transform=figure.transFigure, facecolor="#e8edf3", edgecolor=BORDER)
    )
    for x, label in daily_columns:
        figure.text(x + 0.004, daily_header_y + daily_header_height / 2, label, fontsize=5.2, color="#44505f", fontweight="bold", va="center")
    daily_display_count = max(1, len(daily_rows))
    daily_row_height = min(0.027, 0.265 / (daily_display_count + 1))
    for index, row in enumerate(daily_rows):
        y = daily_header_y - (index + 1) * daily_row_height
        figure.add_artist(
            Rectangle((0.06, y), 0.88, daily_row_height, transform=figure.transFigure, facecolor="white" if index % 2 == 0 else "#f8fafc", edgecolor="#e0e5eb", linewidth=0.45)
        )
        values = (
            row.roll_date,
            f"{row.announced_lots:,.0f}",
            f"{row.methodology_lots:,.0f}",
            f"{row.total_lots:,.0f}",
            ", ".join(row.contributing_funds),
        )
        wraps = (14, 14, 16, 18, 43)
        for (x, _label), value, wrap_width in zip(daily_columns, values, wraps, strict=True):
            figure.text(x + 0.004, y + daily_row_height / 2, _wrapped_cell(value, width=wrap_width, max_lines=2), fontsize=4.9, color=TEXT, va="center")
    total_y = daily_header_y - (len(daily_rows) + 1) * daily_row_height
    figure.add_artist(
        Rectangle((0.06, total_y), 0.88, daily_row_height, transform=figure.transFigure, facecolor=NAVY, edgecolor=NAVY, linewidth=0.6)
    )
    total_values = (
        "TOTAL KNOWN OUTFLOW",
        f"{pressure.announced_lots_next_30_days:,.0f}",
        f"{pressure.methodology_lots_next_30_days:,.0f}",
        f"{pressure.scheduled_lots_next_30_days:,.0f}",
        f"U by expiry {pressure.observed_unscheduled_lots_next_30_days:,.0f} | ALL {pressure.total_needed_lots_next_30_days:,.0f}",
    )
    for (x, _label), value in zip(daily_columns, total_values, strict=True):
        figure.text(x + 0.004, total_y + daily_row_height / 2, value, fontsize=5.0, color="white", fontweight="bold", va="center")

    projections = _ranked_product_projections(roll_report, pressure.roll_product)
    methods_title_y = total_y - 0.036
    figure.text(0.06, methods_title_y, "ROLL METHODOLOGIES", fontsize=8.2, color=NAVY, fontweight="bold")
    method_columns = (
        (0.06, "FUND / INDEX"),
        (0.20, "CLASS"),
        (0.27, "PUBLISHED PATH"),
        (0.42, "KNOWN DATES"),
        (0.57, "KNOWN LOTS"),
        (0.66, "METHODOLOGY / EVIDENCE"),
    )
    method_header_y = methods_title_y - 0.039
    method_header_height = 0.027
    figure.add_artist(
        Rectangle((0.06, method_header_y), 0.88, method_header_height, transform=figure.transFigure, facecolor="#e8edf3", edgecolor=BORDER)
    )
    for x, label in method_columns:
        figure.text(x + 0.004, method_header_y + method_header_height / 2, label, fontsize=4.9, color="#44505f", fontweight="bold", va="center")
    available_height = max(0.08, method_header_y - 0.075)
    method_row_height = min(0.036, available_height / max(1, len(projections)))
    for index, projection in enumerate(projections):
        y = method_header_y - (index + 1) * method_row_height
        figure.add_artist(
            Rectangle((0.06, y), 0.88, method_row_height, transform=figure.transFigure, facecolor="white" if index % 2 == 0 else "#f8fafc", edgecolor="#e0e5eb", linewidth=0.4)
        )
        evidence = _projection_evidence_label(projection)
        known_lots = _projection_lot_total(projection)
        fund_label = projection.fund_ticker or projection.owner
        if projection.index_id:
            fund_label = f"{fund_label} | {projection.index_id}"
        path = (
            f"{projection.from_contract} > {projection.to_contract}"
            if projection.to_contract
            else f"{projection.from_contract or 'current'} > TBD"
        )
        values = (
            fund_label,
            evidence,
            path,
            _projection_date_label(projection),
            f"{known_lots:,.0f}" if known_lots is not None else ("0" if evidence == "NO CHANGE" else "-") ,
            _projection_methodology_label(projection),
        )
        wraps = (24, 10, 24, 22, 12, 50)
        for (x, _label), value, wrap_width in zip(method_columns, values, wraps, strict=True):
            figure.text(
                x + 0.004,
                y + method_row_height / 2,
                _wrapped_cell(value, width=wrap_width, max_lines=2),
                fontsize=4.45 if len(projections) > 10 else 5.0,
                color=GREEN if value == "A" else BLUE if value == "M" else TEXT,
                va="center",
                linespacing=0.92,
            )
    if not projections:
        figure.text(0.065, method_header_y - 0.025, "No top-15 ETF/fund roll methodology is mapped to this product.", fontsize=6.0, color=MUTED, va="center")
    deadline_text = "; ".join(
        f"{row.fund_ticker} {row.contract}: {row.residual_lots:,.0f} by {row.contract_expiry}"
        for row in pressure.observed_unscheduled_positions_next_30_days
    )
    if deadline_text:
        figure.text(0.06, 0.056, f"U deadlines (execution day unpublished): {deadline_text}", fontsize=5.3, color="#704f00", ha="left", va="bottom", wrap=True)
    else:
        figure.text(0.06, 0.056, "No quantified U deadline is present in this product's next-30-day ranked fund inventory.", fontsize=5.3, color=MUTED, ha="left", va="bottom")
    _add_page_footer(figure, page_number, page_count)
    return figure


def render_reports(
    reports: list[ProductRollReport],
    report_settings: ReportSettings,
    pdf_path: Path,
    image_dir: Path,
    *,
    demo: bool,
    roll_report: RollIntelligenceReport,
    product_roll_pressure: list[ProductRollPressure],
) -> dict[str, Path]:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    image_dir.mkdir(parents=True, exist_ok=True)
    image_paths: dict[str, Path] = {}
    metadata = {
        "Title": "Complete Roll Pull",
        "Subject": "Front-three futures open interest, fund roll methodologies, and dated roll-volume totals",
        "Keywords": "open interest, futures, fund holdings, roll methodology, daily roll volume",
    }
    appendix_pages = holdings_appendix_page_count(roll_report)
    summary_page_count = 1
    page_count = summary_page_count + len(reports) + appendix_pages
    with PdfPages(pdf_path, metadata=metadata) as pdf:
        summary_figure = build_front_three_summary_figure(
            reports,
            product_roll_pressure,
            roll_report,
            demo=demo,
            page_number=1,
            page_count=page_count,
        )
        pdf.savefig(summary_figure, facecolor="white")
        plt.close(summary_figure)
        pressure_by_key = {row.product: row for row in product_roll_pressure}
        for product_index, report in enumerate(reports, start=1):
            page_number = product_index + summary_page_count
            figure = build_commodity_roll_figure(
                report,
                pressure_by_key[report.product.key],
                roll_report,
                demo=demo,
                page_number=page_number,
                page_count=page_count,
            )
            image_path = image_dir / f"{product_index:02d}_{report.product.key}.png"
            figure.savefig(image_path, dpi=200, facecolor="white")
            pdf.savefig(figure, facecolor="white")
            plt.close(figure)
            image_paths[report.product.key] = image_path
        appendix_figures = build_holdings_appendix_figures(
            roll_report,
            demo=demo,
            first_page_number=summary_page_count + 1 + len(reports),
            page_count=page_count,
        )
        for figure in appendix_figures:
            pdf.savefig(figure, facecolor="white")
            plt.close(figure)
    return image_paths
