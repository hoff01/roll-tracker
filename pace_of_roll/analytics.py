from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from .config import Settings
from .models import ContractOpenInterestSnapshot, METRICS, ProductRollReport


class RollAnalyticsError(RuntimeError):
    """Input data cannot produce a trustworthy roll report."""


MONTH_CODES = "FGHJKMNQUVXZ"
HISTORY_CANDIDATE_MULTIPLIER = 2
HISTORY_MIN_UNIQUE_DAYS = 10
HISTORY_MIN_EARLY_DAY = 15
HISTORY_MAX_LATE_DAY = 5
HISTORY_OUTLIER_MIN_PEERS = 5
HISTORY_OUTLIER_MIN_GAP_PP = 12.0
HISTORY_OUTLIER_MIN_ABS_DEVIATION_PP = 15.0
HISTORY_OUTLIER_MIN_ROBUST_Z = 4.0
HISTORY_OUTLIER_MIN_POINTS = 5
HISTORY_OUTLIER_MIN_FRACTION = 0.25


def _delivery_month(contract: pd.Series, *, reference_year: int) -> str:
    published = str(contract.get("delivery_month") or "").strip()
    if published:
        parsed = pd.to_datetime(published, errors="coerce")
        if not pd.isna(parsed):
            return pd.Timestamp(parsed).strftime("%Y-%m")
    security = str(contract.get("security") or "").split()[0]
    match = re.search(rf"([{MONTH_CODES}])(\d{{1,2}})$", security)
    if not match:
        return ""
    month = MONTH_CODES.index(match.group(1)) + 1
    year_text = match.group(2)
    if len(year_text) == 2:
        year = 2000 + int(year_text)
    else:
        year = (reference_year // 10) * 10 + int(year_text)
        if year < reference_year - 5:
            year += 10
        elif year > reference_year + 5:
            year -= 10
    return f"{year:04d}-{month:02d}"


def _is_consecutive_monthly_pair(front: pd.Series, deferred: pd.Series) -> bool:
    """Reject a front/deferred pair when a monthly contract is missing.

    All products in this report are monthly futures.  A gap longer than 45
    calendar days indicates that contract discovery skipped at least one month;
    pairing across that gap would compare the front contract with M3 or later.
    """

    front_expiry = pd.Timestamp(front["expiry"])
    deferred_expiry = pd.Timestamp(deferred["expiry"])
    gap_days = int((deferred_expiry - front_expiry).days)
    return 14 <= gap_days <= 45


def trading_days_to_expiry(trade_date: date, expiry: date) -> int:
    """Count Monday-Friday sessions in [trade_date, expiry).

    Exact last-trade dates remain product/contract specific. Missing exchange
    holidays appear as gaps rather than fabricated observations.
    """

    return int(np.busday_count(np.datetime64(trade_date), np.datetime64(expiry)))


def _trading_day_axis(trade_dates: pd.Series, expiry: date) -> pd.Series:
    """Return a guaranteed integer business-day axis for market-data dates.

    Do not rely on ``Series.map`` dtype inference here. Source dates can be
    represented at second resolution, and the report must never allow a
    datetime-like result to reach the numeric chart filters.
    """

    parsed = pd.to_datetime(trade_dates, errors="coerce")
    if parsed.isna().any():
        raise RollAnalyticsError("Open-interest history contains an invalid trade date")
    trade_day_values = parsed.to_numpy(dtype="datetime64[D]")
    counts = np.busday_count(trade_day_values, np.datetime64(expiry, "D"))
    return pd.Series(counts, index=trade_dates.index, dtype="int64")


def _choose_contract_per_expiry(
    contracts: pd.DataFrame, observations: pd.DataFrame
) -> pd.DataFrame:
    counts = (
        observations.groupby("security", as_index=False)
        .size()
        .rename(columns={"size": "observation_count"})
    )
    ranked = contracts.merge(counts, on="security", how="left")
    ranked["observation_count"] = ranked["observation_count"].fillna(0).astype(int)
    if "candidate_order" not in ranked:
        ranked["candidate_order"] = np.arange(len(ranked))
    ranked = ranked.sort_values(
        ["expiry", "observation_count", "candidate_order", "security"],
        ascending=[True, False, True, True],
    )
    # Multiple aliases can resolve to the same monthly expiry (notably ICE
    # gasoil). Use the alias with the deepest returned OI history.
    return ranked.drop_duplicates(subset=["expiry"], keep="first").sort_values("expiry").reset_index(drop=True)


def _episode(
    front: pd.Series,
    deferred: pd.Series,
    observations: pd.DataFrame,
    max_trading_days: int,
    *,
    active_on_or_after: date | None = None,
    allow_zero_deferred_oi: bool = False,
) -> pd.DataFrame:
    front_rows = observations.loc[
        observations["security"] == front["security"], ["trade_date", "open_interest"]
    ].rename(columns={"open_interest": "front_oi"})
    front_rows = front_rows.sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    deferred_rows = observations.loc[
        observations["security"] == deferred["security"], ["trade_date", "open_interest"]
    ].rename(columns={"open_interest": "deferred_oi"})
    deferred_rows = deferred_rows.sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    aligned = front_rows.merge(deferred_rows, on="trade_date", how="inner")
    if aligned.empty:
        return aligned
    expiry = pd.Timestamp(front["expiry"]).date()
    aligned = aligned.loc[aligned["trade_date"].dt.date <= expiry].copy()
    if active_on_or_after is not None:
        # Do not let the pair enter the chart before it became the active
        # front/deferred pair. The prior contract's last-trade date is the
        # earliest valid start for the next episode.
        aligned = aligned.loc[aligned["trade_date"].dt.date >= active_on_or_after].copy()
    aligned["days_to_expiry"] = _trading_day_axis(aligned["trade_date"], expiry)
    aligned = aligned.loc[
        (aligned["days_to_expiry"] >= 0)
        & (aligned["days_to_expiry"] <= max_trading_days)
    ].copy()
    # A zero deferred OI reading is normally a missing/stale contract
    # observation rather than a real roll state.  Explicit fixed-front
    # products are the exception: their deferred contract can legitimately
    # begin at zero and build while M1 remains unchanged.  Keep a legitimate
    # zero front balance only on the actual expiry date for every product.
    deferred_is_valid = (
        aligned["deferred_oi"] >= 0
        if allow_zero_deferred_oi
        else aligned["deferred_oi"] > 0
    )
    valid_pair = deferred_is_valid & (
        (aligned["front_oi"] > 0) | (aligned["days_to_expiry"] == 0)
    )
    aligned = aligned.loc[valid_pair].copy()
    denominator = aligned["front_oi"] + aligned["deferred_oi"]
    aligned = aligned.loc[denominator > 0].copy()
    denominator = aligned["front_oi"] + aligned["deferred_oi"]
    aligned["front_share"] = 100.0 * aligned["front_oi"] / denominator
    aligned["deferred_share"] = 100.0 * aligned["deferred_oi"] / denominator
    aligned["front_security"] = str(front["security"])
    aligned["deferred_security"] = str(deferred["security"])
    aligned["front_expiry"] = pd.Timestamp(front["expiry"])
    aligned["deferred_expiry"] = pd.Timestamp(deferred["expiry"])
    return aligned.sort_values("trade_date").reset_index(drop=True)


def _type7(values: pd.Series, probability: float) -> float:
    return float(np.quantile(values.to_numpy(dtype=float), probability, method="linear"))


def _bands(episodes: list[pd.DataFrame], metric: str) -> pd.DataFrame:
    pieces: list[pd.DataFrame] = []
    for episode_number, episode in enumerate(episodes):
        if episode.empty:
            continue
        piece = episode[["days_to_expiry", metric]].copy()
        piece["episode"] = episode_number
        pieces.append(piece)
    if not pieces:
        return pd.DataFrame(columns=["days_to_expiry", "min", "q25", "mean", "q75", "max", "n"])
    history = pd.concat(pieces, ignore_index=True)
    rows: list[dict[str, Any]] = []
    for days, group in history.groupby("days_to_expiry", sort=True):
        values = group[metric].dropna().astype(float)
        if values.empty:
            continue
        rows.append(
            {
                "days_to_expiry": int(days),
                "min": float(values.min()),
                "q25": _type7(values, 0.25),
                "mean": float(values.mean()),
                "q75": _type7(values, 0.75),
                "max": float(values.max()),
                "n": int(group["episode"].nunique()),
            }
        )
    return pd.DataFrame(rows).sort_values("days_to_expiry").reset_index(drop=True)


def _contract_month_code(security: str) -> str | None:
    """Extract the futures month code from a dated outright ticker."""

    label = str(security).replace(" Comdty", "").strip().upper()
    match = re.fullmatch(rf".+?([{MONTH_CODES}])\d{{1,2}}", label)
    return match.group(1) if match else None


def _episode_month_pair(episode: pd.DataFrame) -> tuple[str, str] | None:
    if episode.empty:
        front_security = str(episode.attrs.get("front_security", ""))
        deferred_security = str(episode.attrs.get("deferred_security", ""))
    else:
        front_security = str(episode["front_security"].iloc[0])
        deferred_security = str(episode["deferred_security"].iloc[0])
    front_code = _contract_month_code(front_security)
    deferred_code = _contract_month_code(deferred_security)
    if front_code is None or deferred_code is None:
        return None
    return front_code, deferred_code


def _episode_identity(episode: pd.DataFrame) -> dict[str, Any]:
    if episode.empty:
        month_pair = _episode_month_pair(episode)
        front_expiry = episode.attrs.get("front_expiry")
        return {
            "front_security": str(episode.attrs.get("front_security", "")),
            "deferred_security": str(episode.attrs.get("deferred_security", "")),
            "front_expiry": (
                pd.Timestamp(front_expiry).date().isoformat() if front_expiry is not None else ""
            ),
            "month_pair": "/".join(month_pair) if month_pair else "",
        }
    first = episode.iloc[0]
    month_pair = _episode_month_pair(episode)
    return {
        "front_security": str(first["front_security"]),
        "deferred_security": str(first["deferred_security"]),
        "front_expiry": pd.Timestamp(first["front_expiry"]).date().isoformat(),
        "month_pair": "/".join(month_pair) if month_pair else "",
    }


def _history_episode_is_complete(
    episode: pd.DataFrame,
    max_trading_days: int,
) -> tuple[bool, str]:
    """Require enough early-to-late coverage for a completed roll path."""

    if episode.empty:
        return False, "no matched observations"
    days = (
        pd.to_numeric(episode["days_to_expiry"], errors="coerce")
        .dropna()
        .astype(int)
        .drop_duplicates()
    )
    if days.empty:
        return False, "no valid trading-day offsets"
    required_unique_days = min(
        max_trading_days + 1,
        max(HISTORY_MIN_UNIQUE_DAYS, int(math.ceil((max_trading_days + 1) * 0.45))),
    )
    if len(days) < required_unique_days:
        return False, f"only {len(days)} distinct roll-window observations"
    early_threshold = min(HISTORY_MIN_EARLY_DAY, max_trading_days)
    if int(days.max()) < early_threshold:
        return False, f"no observation at {early_threshold} or more trading days to expiry"
    if int(days.min()) > HISTORY_MAX_LATE_DAY:
        return False, f"no observation inside the final {HISTORY_MAX_LATE_DAY} trading days"
    return True, ""


def _history_outlier_stats(
    episodes: list[pd.DataFrame],
) -> dict[int, dict[str, Any]]:
    """Flag a malformed trajectory that uniquely dominates the range.

    The report keeps true min/max values. It removes an entire historical roll
    only when that path is the unique outer envelope by a large margin on many
    days. This catches stale near-zero deferred OI without winsorizing normal
    historical variation.
    """

    stats: dict[int, dict[str, Any]] = {
        index: {
            "comparable_points": 0,
            "dominant_outlier_points": 0,
            "dominant_gaps_pp": [],
            "absolute_deviations_pp": [],
            "robust_z_scores": [],
        }
        for index in range(len(episodes))
    }
    pieces: list[pd.DataFrame] = []
    for episode_index, episode in enumerate(episodes):
        piece = episode[["days_to_expiry", "front_share"]].copy()
        piece["episode_index"] = episode_index
        piece = piece.dropna(subset=["days_to_expiry", "front_share"])
        piece = piece.sort_values("days_to_expiry").drop_duplicates(
            "days_to_expiry", keep="last"
        )
        pieces.append(piece)
    if not pieces:
        return stats
    history = pd.concat(pieces, ignore_index=True)
    for _days, group in history.groupby("days_to_expiry", sort=True):
        group = group[["episode_index", "front_share"]].dropna().copy()
        if len(group) < HISTORY_OUTLIER_MIN_PEERS:
            continue
        values = group["front_share"].astype(float)
        median = float(values.median())
        q25 = _type7(values, 0.25)
        q75 = _type7(values, 0.75)
        robust_scale = max((q75 - q25) / 1.349, 2.5)
        ordered = group.sort_values(["front_share", "episode_index"]).reset_index(drop=True)
        for episode_index in ordered["episode_index"].astype(int).tolist():
            stats[episode_index]["comparable_points"] += 1
        edge_rows: list[tuple[pd.Series, float]] = []
        minimum_row = ordered.iloc[0]
        maximum_row = ordered.iloc[-1]
        minimum_gap = float(ordered.iloc[1]["front_share"] - minimum_row["front_share"])
        maximum_gap = float(maximum_row["front_share"] - ordered.iloc[-2]["front_share"])
        edge_rows.append((minimum_row, minimum_gap))
        if int(maximum_row["episode_index"]) != int(minimum_row["episode_index"]):
            edge_rows.append((maximum_row, maximum_gap))
        for row, envelope_gap in edge_rows:
            episode_index = int(row["episode_index"])
            value = float(row["front_share"])
            absolute_deviation = abs(value - median)
            robust_z = absolute_deviation / robust_scale
            if (
                envelope_gap >= HISTORY_OUTLIER_MIN_GAP_PP
                and absolute_deviation >= HISTORY_OUTLIER_MIN_ABS_DEVIATION_PP
                and robust_z >= HISTORY_OUTLIER_MIN_ROBUST_Z
            ):
                stats[episode_index]["dominant_outlier_points"] += 1
                stats[episode_index]["dominant_gaps_pp"].append(envelope_gap)
                stats[episode_index]["absolute_deviations_pp"].append(absolute_deviation)
                stats[episode_index]["robust_z_scores"].append(robust_z)
    for record in stats.values():
        comparable = int(record["comparable_points"])
        dominant = int(record["dominant_outlier_points"])
        record["dominant_outlier_fraction"] = dominant / comparable if comparable else 0.0
        record["median_dominant_gap_pp"] = (
            float(np.median(record["dominant_gaps_pp"]))
            if record["dominant_gaps_pp"]
            else 0.0
        )
        record["median_abs_deviation_pp"] = (
            float(np.median(record["absolute_deviations_pp"]))
            if record["absolute_deviations_pp"]
            else 0.0
        )
        record["median_robust_z"] = (
            float(np.median(record["robust_z_scores"]))
            if record["robust_z_scores"]
            else 0.0
        )
        record["flagged"] = bool(
            dominant >= HISTORY_OUTLIER_MIN_POINTS
            and record["dominant_outlier_fraction"] >= HISTORY_OUTLIER_MIN_FRACTION
        )
    return stats


def _select_history_episodes(
    completed_candidates: list[pd.DataFrame],
    *,
    current_month_pair: tuple[str, str],
    target_count: int,
    minimum_count: int,
    max_trading_days: int,
    filter_dominant_outlier: bool = True,
) -> tuple[list[pd.DataFrame], list[dict[str, Any]], int]:
    """Select prior years of the same front/deferred contract-month pair."""

    matching = [
        episode
        for episode in completed_candidates
        if _episode_month_pair(episode) == current_month_pair
    ]
    candidate_limit = max(target_count + 2, target_count * HISTORY_CANDIDATE_MULTIPLIER)
    candidates = matching[-candidate_limit:]
    audit: list[dict[str, Any]] = []
    eligible: list[pd.DataFrame] = []
    eligible_candidate_indexes: list[int] = []
    for candidate_index, episode in enumerate(candidates):
        identity = _episode_identity(episode)
        complete, reason = _history_episode_is_complete(episode, max_trading_days)
        record = {
            "candidate_index": candidate_index,
            **identity,
            "observation_count": int(len(episode)),
            "distinct_day_count": int(episode["days_to_expiry"].nunique()) if not episode.empty else 0,
            "status": "eligible" if complete else "excluded_incomplete",
            "reason": reason,
            "comparable_points": 0,
            "dominant_outlier_points": 0,
            "dominant_outlier_fraction": 0.0,
            "median_dominant_gap_pp": 0.0,
            "median_abs_deviation_pp": 0.0,
            "median_robust_z": 0.0,
        }
        audit.append(record)
        if complete:
            eligible.append(episode)
            eligible_candidate_indexes.append(candidate_index)

    outlier_stats = _history_outlier_stats(eligible) if filter_dominant_outlier else {}
    flagged: list[tuple[float, int]] = []
    for eligible_index, stats in outlier_stats.items():
        candidate_index = eligible_candidate_indexes[eligible_index]
        audit_record = audit[candidate_index]
        for field in (
            "comparable_points",
            "dominant_outlier_points",
            "dominant_outlier_fraction",
            "median_dominant_gap_pp",
            "median_abs_deviation_pp",
            "median_robust_z",
        ):
            value = stats[field]
            audit_record[field] = round(float(value), 4) if isinstance(value, float) else int(value)
        if stats["flagged"]:
            score = (
                float(stats["dominant_outlier_points"])
                * float(stats["median_dominant_gap_pp"])
                * max(1.0, float(stats["median_robust_z"]))
            )
            flagged.append((score, eligible_index))

    # With an eight-year same-month reference set, exclude at most one malformed
    # trajectory and preserve at least the configured minimum history.
    maximum_exclusions = (
        max(0, min(1, len(eligible) - minimum_count))
        if filter_dominant_outlier
        else 0
    )
    excluded_eligible_indexes = {
        eligible_index
        for _score, eligible_index in sorted(flagged, reverse=True)[:maximum_exclusions]
    }
    validated: list[pd.DataFrame] = []
    validated_candidate_indexes: list[int] = []
    for eligible_index, episode in enumerate(eligible):
        candidate_index = eligible_candidate_indexes[eligible_index]
        if eligible_index in excluded_eligible_indexes:
            record = audit[candidate_index]
            record["status"] = "excluded_anomalous"
            record["reason"] = (
                "single episode dominated the historical envelope on "
                f"{record['dominant_outlier_points']} of {record['comparable_points']} comparable days"
            )
            continue
        validated.append(episode)
        validated_candidate_indexes.append(candidate_index)

    selected = validated[-target_count:]
    selected_candidate_indexes = set(validated_candidate_indexes[-len(selected) :])
    for record in audit:
        if record["status"] == "eligible":
            record["status"] = (
                "used" if int(record["candidate_index"]) in selected_candidate_indexes else "valid_backfill"
            )
            record["reason"] = ""
        record["selected"] = record["status"] == "used"
        record["dominant_outlier_fraction"] = round(
            float(record["dominant_outlier_fraction"]), 4
        )

    if len(selected) < minimum_count:
        pair_label = "/".join(current_month_pair)
        raise RollAnalyticsError(
            f"only {len(selected)} validated prior {pair_label} roll episodes were available; "
            f"at least {minimum_count} are required"
        )
    return selected, audit, len(matching)


def _select_recent_history_episodes(
    recent_candidates: list[pd.DataFrame],
    *,
    target_count: int,
    minimum_count: int,
    max_trading_days: int,
    filter_dominant_outlier: bool = True,
) -> tuple[list[pd.DataFrame], list[dict[str, Any]], int]:
    """Select consecutive recent monthly roll episodes without seasonality.

    The candidate universe is intentionally limited by the caller to the most
    recent ``target_count`` completed front/second-month windows. Older months
    are not used as seasonal or backfill substitutes.
    """

    candidates = recent_candidates[-target_count:]
    audit: list[dict[str, Any]] = []
    eligible: list[pd.DataFrame] = []
    eligible_candidate_indexes: list[int] = []
    for candidate_index, episode in enumerate(candidates):
        identity = _episode_identity(episode)
        complete, reason = _history_episode_is_complete(episode, max_trading_days)
        record = {
            "candidate_index": candidate_index,
            **identity,
            "observation_count": int(len(episode)),
            "distinct_day_count": int(episode["days_to_expiry"].nunique()) if not episode.empty else 0,
            "status": "eligible" if complete else "excluded_incomplete",
            "reason": reason,
            "comparable_points": 0,
            "dominant_outlier_points": 0,
            "dominant_outlier_fraction": 0.0,
            "median_dominant_gap_pp": 0.0,
            "median_abs_deviation_pp": 0.0,
            "median_robust_z": 0.0,
        }
        audit.append(record)
        if complete:
            eligible.append(episode)
            eligible_candidate_indexes.append(candidate_index)

    outlier_stats = _history_outlier_stats(eligible) if filter_dominant_outlier else {}
    flagged: list[tuple[float, int]] = []
    for eligible_index, stats in outlier_stats.items():
        candidate_index = eligible_candidate_indexes[eligible_index]
        audit_record = audit[candidate_index]
        for field in (
            "comparable_points",
            "dominant_outlier_points",
            "dominant_outlier_fraction",
            "median_dominant_gap_pp",
            "median_abs_deviation_pp",
            "median_robust_z",
        ):
            value = stats[field]
            audit_record[field] = round(float(value), 4) if isinstance(value, float) else int(value)
        if stats["flagged"]:
            score = (
                float(stats["dominant_outlier_points"])
                * float(stats["median_dominant_gap_pp"])
                * max(1.0, float(stats["median_robust_z"]))
            )
            flagged.append((score, eligible_index))

    maximum_exclusions = (
        max(0, min(1, len(eligible) - minimum_count))
        if filter_dominant_outlier
        else 0
    )
    excluded_eligible_indexes = {
        eligible_index
        for _score, eligible_index in sorted(flagged, reverse=True)[:maximum_exclusions]
    }
    selected: list[pd.DataFrame] = []
    selected_candidate_indexes: set[int] = set()
    for eligible_index, episode in enumerate(eligible):
        candidate_index = eligible_candidate_indexes[eligible_index]
        if eligible_index in excluded_eligible_indexes:
            record = audit[candidate_index]
            record["status"] = "excluded_anomalous"
            record["reason"] = (
                "single episode dominated the historical envelope on "
                f"{record['dominant_outlier_points']} of {record['comparable_points']} comparable days"
            )
            continue
        selected.append(episode)
        selected_candidate_indexes.add(candidate_index)

    for record in audit:
        if record["status"] == "eligible":
            record["status"] = (
                "used" if int(record["candidate_index"]) in selected_candidate_indexes else "not_selected"
            )
            record["reason"] = ""
        record["selected"] = record["status"] == "used"
        record["dominant_outlier_fraction"] = round(
            float(record["dominant_outlier_fraction"]), 4
        )

    if len(selected) < minimum_count:
        raise RollAnalyticsError(
            f"only {len(selected)} validated recent monthly roll episodes were available; "
            f"at least {minimum_count} are required"
        )
    return selected[-target_count:], audit, len(candidates)


def build_roll_reports(
    contracts: pd.DataFrame,
    observations: pd.DataFrame,
    settings: Settings,
) -> list[ProductRollReport]:
    required_contract_columns = {"product", "security", "expiry"}
    required_observation_columns = {"product", "security", "trade_date", "open_interest"}
    if not required_contract_columns.issubset(contracts.columns):
        missing = sorted(required_contract_columns - set(contracts.columns))
        raise RollAnalyticsError(f"Contract data is missing columns: {', '.join(missing)}")
    if not required_observation_columns.issubset(observations.columns):
        missing = sorted(required_observation_columns - set(observations.columns))
        raise RollAnalyticsError(f"Open-interest data is missing columns: {', '.join(missing)}")
    contracts = contracts.copy()
    observations = observations.copy()
    contracts["expiry"] = pd.to_datetime(contracts["expiry"], errors="coerce")
    observations["trade_date"] = pd.to_datetime(observations["trade_date"], errors="coerce")
    observations["open_interest"] = pd.to_numeric(observations["open_interest"], errors="coerce")
    contracts = contracts.dropna(subset=["expiry", "security", "product"])
    observations = observations.dropna(subset=["trade_date", "security", "product", "open_interest"])
    observations = observations.loc[observations["open_interest"] >= 0]
    reports: list[ProductRollReport] = []
    for product in settings.products:
        product_contracts = contracts.loc[contracts["product"] == product.key].copy()
        product_observations = observations.loc[observations["product"] == product.key].copy()
        if product_contracts.empty or product_observations.empty:
            raise RollAnalyticsError(f"{product.display_name}: no usable open-interest data")
        product_contracts = _choose_contract_per_expiry(product_contracts, product_observations)
        if len(product_contracts) < 2:
            raise RollAnalyticsError(f"{product.display_name}: fewer than two dated contracts")
        selection_as_of = product_observations["trade_date"].max().date()
        live_indexes = product_contracts.index[product_contracts["expiry"].dt.date >= selection_as_of].tolist()
        if not live_indexes:
            raise RollAnalyticsError(
                f"{product.display_name}: no front contract has an expiry on or after {selection_as_of.isoformat()}"
            )
        current_index = live_indexes[0]
        if current_index >= len(product_contracts) - 1:
            raise RollAnalyticsError(f"{product.display_name}: no deferred contract follows the front contract")
        episodes: list[pd.DataFrame] = []
        for index in range(len(product_contracts) - 1):
            front_contract = product_contracts.iloc[index]
            deferred_contract = product_contracts.iloc[index + 1]
            if not _is_consecutive_monthly_pair(front_contract, deferred_contract):
                empty_episode = pd.DataFrame()
                empty_episode.attrs.update(
                    {
                        "front_security": str(front_contract["security"]),
                        "deferred_security": str(deferred_contract["security"]),
                        "front_expiry": pd.Timestamp(front_contract["expiry"]),
                    }
                )
                episodes.append(empty_episode)
                continue
            if index > 0 and not _is_consecutive_monthly_pair(
                product_contracts.iloc[index - 1], front_contract
            ):
                empty_episode = pd.DataFrame()
                empty_episode.attrs.update(
                    {
                        "front_security": str(front_contract["security"]),
                        "deferred_security": str(deferred_contract["security"]),
                        "front_expiry": pd.Timestamp(front_contract["expiry"]),
                    }
                )
                episodes.append(empty_episode)
                continue
            active_on_or_after = (
                pd.Timestamp(product_contracts.iloc[index - 1]["expiry"]).date()
                if index > 0
                else None
            )
            episode = _episode(
                front_contract,
                deferred_contract,
                product_observations,
                settings.report.max_trading_days,
                active_on_or_after=active_on_or_after,
                allow_zero_deferred_oi=product.allows_zero_deferred_open_interest,
            )
            episode.attrs.update(
                {
                    "front_security": str(front_contract["security"]),
                    "deferred_security": str(deferred_contract["security"]),
                    "front_expiry": pd.Timestamp(front_contract["expiry"]),
                }
            )
            episodes.append(episode)
        current = episodes[current_index]
        if current.empty:
            front_contract = product_contracts.iloc[current_index]
            deferred_contract = product_contracts.iloc[current_index + 1]
            if not _is_consecutive_monthly_pair(front_contract, deferred_contract):
                raise RollAnalyticsError(
                    f"{product.display_name}: the selected front contract is not followed by a consecutive "
                    "monthly contract; contract discovery likely skipped a delivery month"
                )
            if current_index > 0 and not _is_consecutive_monthly_pair(
                product_contracts.iloc[current_index - 1], front_contract
            ):
                raise RollAnalyticsError(
                    f"{product.display_name}: the contract preceding the selected front month is missing; "
                    "the active roll window cannot be validated"
                )
            raise RollAnalyticsError(
                f"{product.display_name}: front/deferred OI does not overlap inside the report window"
            )
        current_month_pair = _episode_month_pair(current)
        if current_month_pair is None:
            raise RollAnalyticsError(
                f"{product.display_name}: could not identify the current contract-month pair"
            )
        history_target = product.effective_history_episodes(settings.report)
        history_minimum = product.effective_minimum_history_episodes(settings.report)
        try:
            if product.uses_recent_roll_history:
                recent_start = max(0, current_index - history_target)
                completed, history_episode_audit, history_candidate_count = (
                    _select_recent_history_episodes(
                        episodes[recent_start:current_index],
                        target_count=history_target,
                        minimum_count=history_minimum,
                        max_trading_days=settings.report.max_trading_days,
                        filter_dominant_outlier=not product.expects_fixed_front_open_interest,
                    )
                )
            else:
                completed_candidates = [
                    episode for episode in episodes[:current_index] if not episode.empty
                ]
                completed, history_episode_audit, history_candidate_count = _select_history_episodes(
                    completed_candidates,
                    current_month_pair=current_month_pair,
                    target_count=history_target,
                    minimum_count=history_minimum,
                    max_trading_days=settings.report.max_trading_days,
                    filter_dominant_outlier=not product.expects_fixed_front_open_interest,
                )
        except RollAnalyticsError as exc:
            raise RollAnalyticsError(f"{product.display_name}: {exc}") from exc
        bands = {metric: _bands(completed, metric) for metric in METRICS}
        ordered_current = current.sort_values("trade_date")
        latest_row = ordered_current.iloc[-1]
        previous_row = ordered_current.iloc[-2] if len(ordered_current) >= 2 else None

        def change(field: str) -> float | int | None:
            if previous_row is None:
                return None
            value = float(latest_row[field]) - float(previous_row[field])
            return int(round(value)) if field.endswith("_oi") else round(value, 4)

        report_as_of = pd.Timestamp(latest_row["trade_date"]).date()
        front_three_contracts: list[ContractOpenInterestSnapshot] = []
        for rank, contract_index in enumerate(
            range(current_index, min(current_index + 3, len(product_contracts))),
            start=1,
        ):
            contract = product_contracts.iloc[contract_index]
            security = str(contract["security"])
            current_observation = product_observations.loc[
                (product_observations["security"] == security)
                & (product_observations["trade_date"].dt.date == report_as_of),
                "open_interest",
            ]
            open_interest = (
                int(round(float(current_observation.iloc[-1])))
                if not current_observation.empty
                else None
            )
            front_three_contracts.append(
                ContractOpenInterestSnapshot(
                    rank=rank,
                    security=security,
                    contract_month=_delivery_month(
                        contract,
                        reference_year=selection_as_of.year,
                    ),
                    expiry=pd.Timestamp(contract["expiry"]).date(),
                    open_interest=open_interest,
                )
            )
        latest = {
            "trade_date": report_as_of.isoformat(),
            "previous_trade_date": (
                pd.Timestamp(previous_row["trade_date"]).date().isoformat()
                if previous_row is not None
                else None
            ),
            "days_to_expiry": int(latest_row["days_to_expiry"]),
            "front_oi": int(round(float(latest_row["front_oi"]))),
            "deferred_oi": int(round(float(latest_row["deferred_oi"]))),
            "front_share": round(float(latest_row["front_share"]), 4),
            "deferred_share": round(float(latest_row["deferred_share"]), 4),
            "front_oi_change": change("front_oi"),
            "deferred_oi_change": change("deferred_oi"),
            "front_share_change": change("front_share"),
            "deferred_share_change": change("deferred_share"),
        }
        reports.append(
            ProductRollReport(
                product=product,
                as_of=report_as_of,
                front_security=str(product_contracts.iloc[current_index]["security"]),
                deferred_security=str(product_contracts.iloc[current_index + 1]["security"]),
                front_expiry=pd.Timestamp(product_contracts.iloc[current_index]["expiry"]).date(),
                deferred_expiry=pd.Timestamp(
                    product_contracts.iloc[current_index + 1]["expiry"]
                ).date(),
                front_contract_month=_delivery_month(
                    product_contracts.iloc[current_index],
                    reference_year=selection_as_of.year,
                ),
                deferred_contract_month=_delivery_month(
                    product_contracts.iloc[current_index + 1],
                    reference_year=selection_as_of.year,
                ),
                current=current,
                bands=bands,
                completed_episode_count=len(completed),
                history_month_pair="/".join(current_month_pair),
                history_candidate_count=history_candidate_count,
                history_episode_audit=history_episode_audit,
                latest=latest,
                front_three_contracts=tuple(front_three_contracts),
            )
        )
    return reports
