from __future__ import annotations

import math
import re
import textwrap
from datetime import date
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
from roll_tracking.reporting import (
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
        textwrap.shorten(fund.benchmark_or_strategy, width=112, placeholder="..."),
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
) -> list[plt.Figure]:
    pages: list[plt.Figure] = []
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
            figure.text(0.93, 0.957, "SYNTHETIC OI SAMPLE", fontsize=7.5, color="#8a6100", fontweight="bold", ha="right", va="top")
        dense_single = len(chunk) == 1 and len(chunk[0].mix) > 6
        if dense_single:
            _fund_card(figure, chunk[0], x=0.07, y=0.075, width=0.86, height=0.815)
        else:
            card_positions = (0.505, 0.075)
            for fund, card_y in zip(chunk, card_positions):
                _fund_card(figure, fund, x=0.07, y=card_y, width=0.86, height=0.385)
        page_number = first_page_number + page_offset
        _add_page_footer(figure, page_number, page_count)
        pages.append(figure)
    return pages


def render_reports(
    reports: list[ProductRollReport],
    report_settings: ReportSettings,
    pdf_path: Path,
    image_dir: Path,
    *,
    demo: bool,
    roll_report: RollIntelligenceReport,
) -> dict[str, Path]:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    image_dir.mkdir(parents=True, exist_ok=True)
    image_paths: dict[str, Path] = {}
    metadata = {
        "Title": "Complete Roll Pull",
        "Subject": "Public index roll calendar, fund holdings context, and futures open-interest migration",
        "Keywords": "open interest, futures, pace of roll, index holdings, roll calendar",
    }
    appendix_pages = holdings_appendix_page_count(roll_report)
    page_count = 1 + len(reports) + appendix_pages
    with PdfPages(pdf_path, metadata=metadata) as pdf:
        summary_figure = build_roll_summary_figure(
            roll_report,
            demo=demo,
            page_number=1,
            page_count=page_count,
        )
        pdf.savefig(summary_figure, facecolor="white")
        plt.close(summary_figure)
        for product_index, report in enumerate(reports, start=1):
            page_number = product_index + 1
            figure = build_product_figure(
                report,
                report_settings,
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
            first_page_number=2 + len(reports),
            page_count=page_count,
        )
        for figure in appendix_figures:
            pdf.savefig(figure, facecolor="white")
            plt.close(figure)
    return image_paths
