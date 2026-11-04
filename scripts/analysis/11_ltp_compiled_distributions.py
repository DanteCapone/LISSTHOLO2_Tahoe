#!/usr/bin/env python
"""Step 11 (optional): compare completed LTP profiles across sampling dates.

Input: completed LTP 1 m profile tables.
Output: compiled CSVs and time-series violin, density, and depth plots.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FuncFormatter
from scipy.stats import gaussian_kde


PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = PROJECT_ROOT
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from holo_pipeline.plots import SIZE_PALETTE  # noqa: E402


SIZE_CLASSES = ["20-50", "50-100", "100-200", ">200"]
DATE_LINESTYLES = ["-", "--", ":", "-."]
MAX_PLOT_DEPTH_M = 150.0
PROFILE_MAX_DEPTH_M = 140.0
PROFILE_BIN_WIDTHS_M = {
    "20-50": 10.0,
    "50-100": 10.0,
    "100-200": 10.0,
    ">200": 25.0,
}
METRICS = {
    "mean_size": {
        "source": "mean_size_profiles_1m.csv",
        "title": "Mean particle size",
        "axis_label": "Mean particle size (um; log scale)",
        "transform": "log10",
    },
    "number_concentration": {
        "source": "number_concentration_profiles_1m.csv",
        "title": "Number concentration",
        "axis_label": "Number concentration (particles L^-1; log scale)",
        "transform": "log10p1",
    },
    "mean_solidity": {
        "source": "mean_solidity_profiles_1m.csv",
        "title": "Mean solidity",
        "axis_label": "Mean solidity",
        "transform": "identity",
    },
}


def _date_label(value: pd.Timestamp, multiline: bool = False) -> str:
    separator = "\n" if multiline else ", "
    return f"{value:%b} {value.day}{separator}{value:%Y}"


def _finite(values: pd.Series | np.ndarray) -> np.ndarray:
    numeric = pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(dtype=float)
    return numeric[np.isfinite(numeric)]


def _transform(values: pd.Series | np.ndarray, method: str) -> np.ndarray:
    numeric = _finite(values)
    if method == "log10":
        return np.log10(numeric[numeric > 0])
    if method == "log10p1":
        return np.log10(numeric[numeric >= 0] + 1)
    return numeric


def _transform_preserving_missing(
    values: pd.Series | np.ndarray,
    method: str,
) -> np.ndarray:
    numeric = pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(dtype=float)
    result = np.full(numeric.shape, np.nan, dtype=float)
    if method == "log10":
        usable = np.isfinite(numeric) & (numeric > 0)
        result[usable] = np.log10(numeric[usable])
    elif method == "log10p1":
        usable = np.isfinite(numeric) & (numeric >= 0)
        result[usable] = np.log10(numeric[usable] + 1)
    else:
        result[np.isfinite(numeric)] = numeric[np.isfinite(numeric)]
    return result


def _plain_number(value: float) -> str:
    if value >= 10_000:
        return f"{value / 1_000:.0f}k"
    if value >= 1_000:
        return f"{value / 1_000:g}k"
    if value >= 10:
        return f"{value:.0f}"
    return f"{value:g}"


def _metric_formatter(method: str) -> FuncFormatter | None:
    if method == "log10":
        return FuncFormatter(lambda value, _: _plain_number(10**value))
    if method == "log10p1":
        return FuncFormatter(lambda value, _: _plain_number(max(0, 10**value - 1)))
    return None


def _set_concentration_ticks(axis: plt.Axes, dimension: str) -> None:
    raw_ticks = np.asarray([0, 1, 10, 100, 1_000, 10_000, 100_000], dtype=float)
    positions = np.log10(raw_ticks + 1)
    lower, upper = axis.get_ylim() if dimension == "y" else axis.get_xlim()
    keep = (positions >= lower) & (positions <= upper)
    selected_positions = positions[keep]
    selected_labels = [_plain_number(value) for value in raw_ticks[keep]]
    if dimension == "y":
        axis.set_yticks(selected_positions, selected_labels)
    else:
        axis.set_xticks(selected_positions, selected_labels)


def load_profiles(processed_root: Path) -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    """Read dates with all three analyzed 1 m profile tables."""
    records: list[pd.DataFrame] = []
    dates: list[pd.Timestamp] = []
    for date_dir in sorted(path for path in processed_root.iterdir() if path.is_dir()):
        try:
            date = pd.to_datetime(date_dir.name, format="%Y%m%d")
        except ValueError:
            continue
        summaries = date_dir / "summaries"
        required = [summaries / settings["source"] for settings in METRICS.values()]
        if not all(path.is_file() for path in required):
            continue
        dates.append(date)
        for metric, settings in METRICS.items():
            table = pd.read_csv(
                summaries / settings["source"],
                usecols=["depth_bin_center_m", "size_class", "value"],
            )
            table["date"] = date
            table["metric"] = metric
            records.append(table)
    if not records:
        raise FileNotFoundError(f"No complete analyzed LTP summaries under {processed_root}")
    compiled = pd.concat(records, ignore_index=True)
    compiled = compiled[compiled["size_class"].isin(SIZE_CLASSES)].copy()
    compiled["size_class"] = pd.Categorical(
        compiled["size_class"], categories=SIZE_CLASSES, ordered=True
    )
    return compiled, sorted(set(dates))


def _save(fig: plt.Figure, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(output.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)


def _save_pdf(fig: plt.Figure, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)


def _save_png(fig: plt.Figure, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_violin(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    metric: str,
    output_dir: Path,
) -> None:
    settings = METRICS[metric]
    transform = settings["transform"]
    data = compiled[compiled["metric"].eq(metric)]
    fig, axis = plt.subplots(figsize=(10.5, 6.8))
    centers = np.arange(len(dates), dtype=float)
    offsets = np.linspace(-0.27, 0.27, len(SIZE_CLASSES))
    width = 0.16
    for class_index, size_class in enumerate(SIZE_CLASSES):
        distributions: list[np.ndarray] = []
        positions: list[float] = []
        for date_index, date in enumerate(dates):
            subset = data[
                data["date"].eq(date) & data["size_class"].eq(size_class)
            ]
            values = _transform(subset["value"], transform)
            if len(values) < 2:
                continue
            distributions.append(values)
            positions.append(centers[date_index] + offsets[class_index])
        if not distributions:
            continue
        violin = axis.violinplot(
            distributions,
            positions=positions,
            widths=width,
            showmeans=False,
            showmedians=True,
            showextrema=False,
            points=200,
            bw_method="scott",
        )
        color = SIZE_PALETTE[class_index % len(SIZE_PALETTE)]
        for body in violin["bodies"]:
            body.set_facecolor(color)
            body.set_edgecolor("#333333")
            body.set_linewidth(0.65)
            body.set_alpha(0.78)
        violin["cmedians"].set_color("white")
        violin["cmedians"].set_linewidth(1.4)

    axis.set_xticks(centers, [_date_label(date, multiline=True) for date in dates])
    axis.set_xlim(-0.55, len(dates) - 0.45)
    axis.set_ylabel(settings["axis_label"])
    axis.set_xlabel("LTP deployment date")
    axis.set_title(
        f"LTP {settings['title'].lower()} distributions over time",
        fontsize=15,
        fontweight="bold",
        pad=12,
    )
    formatter = _metric_formatter(transform)
    if formatter is not None:
        axis.yaxis.set_major_formatter(formatter)
    if transform == "log10p1":
        _set_concentration_ticks(axis, "y")
    if transform == "identity" and metric == "mean_solidity":
        axis.set_ylim(0, 1.02)
    axis.grid(axis="y", alpha=0.22, linewidth=0.7)
    axis.legend(
        handles=[
            Patch(
                facecolor=SIZE_PALETTE[index],
                edgecolor="#333333",
                label=f"{size_class} um",
            )
            for index, size_class in enumerate(SIZE_CLASSES)
        ],
        title="Size class",
        fontsize=8,
        title_fontsize=9,
        ncol=2,
        loc="upper right",
    )
    fig.text(
        0.5,
        0.012,
        "Violins show distributions across analyzed 1 m depth bins; white bars mark medians.",
        ha="center",
        fontsize=8.5,
        color="#444444",
    )
    fig.tight_layout(rect=(0, 0.035, 1, 1))
    _save(fig, output_dir / f"ltp_violin_{metric}_over_time")


def _density(values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    if len(values) < 2:
        return np.zeros_like(grid)
    if np.isclose(float(np.std(values)), 0):
        spread = max(abs(float(values[0])) * 0.01, 0.01)
        density = np.exp(-0.5 * ((grid - values[0]) / spread) ** 2)
    else:
        density = gaussian_kde(values, bw_method="scott")(grid)
    area = float(np.trapezoid(density, grid))
    return density / area if area > 0 else density


def _density_grid(
    values: np.ndarray,
    transform: str,
    metric: str,
) -> np.ndarray:
    lower = float(values.min())
    upper = float(values.max())
    span = upper - lower
    pad = max(span * 0.10, 0.02 if transform == "identity" else 0.04)
    if transform == "log10p1":
        lower = max(0.0, lower - pad)
    elif transform == "identity" and metric == "mean_solidity":
        lower = max(0.0, lower - pad)
        upper = min(1.0, upper + pad)
    else:
        lower -= pad
    if not (transform == "identity" and metric == "mean_solidity"):
        upper += pad
    return np.linspace(lower, upper, 320)


def _date_shades(base_color: str, count: int) -> list[tuple[float, float, float]]:
    """Return chronologically darker shades while retaining the size-class hue."""
    base = np.asarray(to_rgb(base_color), dtype=float)
    shades: list[tuple[float, float, float]] = []
    for position in np.linspace(0, 1, count):
        white_mix = 0.58 * (1 - position)
        black_mix = 0.12 * position
        shade = base * (1 - white_mix - black_mix) + white_mix
        shades.append(tuple(np.clip(shade, 0, 1)))
    return shades


def plot_density_facets(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    metric: str,
    output_dir: Path,
) -> None:
    settings = METRICS[metric]
    transform = settings["transform"]
    data = compiled[compiled["metric"].eq(metric)]
    fig, axes = plt.subplots(
        len(SIZE_CLASSES),
        len(dates),
        figsize=(4.25 * len(dates), 2.75 * len(SIZE_CLASSES)),
        sharex="row",
        sharey="row",
        squeeze=False,
    )
    formatter = _metric_formatter(transform)
    for row_index, size_class in enumerate(SIZE_CLASSES):
        row_values = _transform(data[data["size_class"].eq(size_class)]["value"], transform)
        grid = _density_grid(row_values, transform, metric)
        color = SIZE_PALETTE[row_index % len(SIZE_PALETTE)]
        for column_index, date in enumerate(dates):
            axis = axes[row_index, column_index]
            subset = data[
                data["date"].eq(date) & data["size_class"].eq(size_class)
            ]
            values = _transform(subset["value"], transform)
            density = _density(values, grid)
            axis.fill_between(grid, density, color=color, alpha=0.36)
            axis.plot(grid, density, color=color, linewidth=1.8)
            if len(values):
                axis.axvline(
                    float(np.median(values)),
                    color=color,
                    linestyle="--",
                    linewidth=1.1,
                    alpha=0.95,
                )
            axis.grid(alpha=0.16, linewidth=0.6)
            axis.set_ylim(bottom=0)
            if formatter is not None:
                axis.xaxis.set_major_formatter(formatter)
            if row_index == 0:
                axis.set_title(_date_label(date), fontsize=11, fontweight="bold")
            if column_index == 0:
                axis.set_ylabel(f"{size_class} um\nProbability density", fontsize=9)
            if row_index == len(SIZE_CLASSES) - 1:
                axis.set_xlabel(settings["axis_label"], fontsize=9)
        if transform == "log10p1":
            for axis in axes[row_index, :]:
                _set_concentration_ticks(axis, "x")

    fig.suptitle(
        f"LTP {settings['title'].lower()} probability densities",
        fontsize=16,
        fontweight="bold",
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    _save(fig, output_dir / f"ltp_density_{metric}_by_size_class_and_date")


def plot_density_dates_overlaid(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    metric: str,
    output_dir: Path,
) -> None:
    """Overlay dates within one density facet per size class."""
    settings = METRICS[metric]
    transform = settings["transform"]
    data = compiled[compiled["metric"].eq(metric)]
    fig, axes = plt.subplots(
        len(SIZE_CLASSES),
        1,
        figsize=(10.5, 2.55 * len(SIZE_CLASSES)),
        squeeze=False,
    )
    formatter = _metric_formatter(transform)
    for row_index, size_class in enumerate(SIZE_CLASSES):
        axis = axes[row_index, 0]
        row_values = _transform(data[data["size_class"].eq(size_class)]["value"], transform)
        grid = _density_grid(row_values, transform, metric)
        base_color = SIZE_PALETTE[row_index % len(SIZE_PALETTE)]
        shades = _date_shades(base_color, len(dates))
        for date, color in zip(dates, shades):
            subset = data[
                data["date"].eq(date) & data["size_class"].eq(size_class)
            ]
            values = _transform(subset["value"], transform)
            density = _density(values, grid)
            label = _date_label(date)
            axis.fill_between(grid, density, color=color, alpha=0.13)
            axis.plot(grid, density, color=color, linewidth=2.0, label=label)
            if len(values):
                axis.axvline(
                    float(np.median(values)),
                    color=color,
                    linestyle="--",
                    linewidth=1.25,
                    alpha=0.95,
                )
        axis.set_title(
            f"{size_class} um",
            loc="left",
            fontsize=10.5,
            fontweight="bold",
            color=shades[-1],
        )
        axis.set_ylabel("Probability density", fontsize=9)
        axis.set_ylim(bottom=0)
        axis.grid(alpha=0.16, linewidth=0.6)
        if formatter is not None:
            axis.xaxis.set_major_formatter(formatter)
        if transform == "log10p1":
            _set_concentration_ticks(axis, "x")
        axis.legend(
            title="Deployment date",
            loc="upper right",
            fontsize=8,
            title_fontsize=8.5,
            frameon=True,
        )
    axes[-1, 0].set_xlabel(settings["axis_label"], fontsize=10)
    fig.suptitle(
        f"LTP {settings['title'].lower()} probability densities over time",
        fontsize=16,
        fontweight="bold",
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    _save(fig, output_dir / f"ltp_density_{metric}_dates_overlaid_by_size_class")


def plot_depth_profiles_dates_overlaid(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    metric: str,
    output_dir: Path,
) -> None:
    """Overlay dated property profiles on an inverted depth axis."""
    settings = METRICS[metric]
    transform = settings["transform"]
    data = compiled[compiled["metric"].eq(metric)]
    depth = _finite(data["depth_bin_center_m"])
    depth_pad = max(0.5, (float(depth.max()) - float(depth.min())) * 0.015)
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 10.0), sharey=True, squeeze=False)
    formatter = _metric_formatter(transform)
    for class_index, size_class in enumerate(SIZE_CLASSES):
        row_index, column_index = divmod(class_index, 2)
        axis = axes[row_index, column_index]
        base_color = SIZE_PALETTE[class_index % len(SIZE_PALETTE)]
        shades = _date_shades(base_color, len(dates))
        for date, color in zip(dates, shades):
            subset = data[
                data["date"].eq(date) & data["size_class"].eq(size_class)
            ].sort_values("depth_bin_center_m")
            raw_values = _transform_preserving_missing(subset["value"], transform)
            smoothed_values = pd.to_numeric(
                subset["value"], errors="coerce"
            ).rolling(window=5, center=True, min_periods=2).mean()
            smoothed_values = _transform_preserving_missing(smoothed_values, transform)
            axis.scatter(
                raw_values,
                subset["depth_bin_center_m"],
                s=8,
                color=color,
                alpha=0.16,
                linewidth=0,
                rasterized=True,
            )
            axis.plot(
                smoothed_values,
                subset["depth_bin_center_m"],
                color=color,
                linewidth=2.0,
                alpha=0.95,
                label=_date_label(date),
            )
        axis.set_title(
            f"{size_class} um",
            loc="left",
            fontsize=11,
            fontweight="bold",
            color=shades[-1],
        )
        axis.set_ylim(float(depth.max()) + depth_pad, float(depth.min()) - depth_pad)
        axis.grid(alpha=0.18, linewidth=0.6)
        if formatter is not None:
            axis.xaxis.set_major_formatter(formatter)
        if transform == "log10p1":
            _set_concentration_ticks(axis, "x")
        if column_index == 0:
            axis.set_ylabel("Depth (m)")
        if row_index == 1:
            axis.set_xlabel(settings["axis_label"])
        axis.legend(
            title="Deployment date",
            loc="best",
            fontsize=7.5,
            title_fontsize=8,
            frameon=True,
        )
    fig.suptitle(
        f"LTP {settings['title'].lower()} depth profiles over time (5 m moving mean)",
        fontsize=16,
        fontweight="bold",
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    _save(fig, output_dir / f"ltp_depth_profiles_{metric}_dates_overlaid_by_size_class")


def _weighted_depth_density(
    depth: np.ndarray,
    weights: np.ndarray,
    grid: np.ndarray,
) -> np.ndarray:
    usable = np.isfinite(depth) & np.isfinite(weights) & (weights > 0)
    depth = depth[usable]
    weights = weights[usable]
    if len(np.unique(depth)) < 2 or float(weights.sum()) <= 0:
        return np.zeros_like(grid)
    density = gaussian_kde(depth, weights=weights, bw_method="scott")(grid)
    area = float(np.trapezoid(density, grid))
    return density / area if area > 0 else density


def plot_concentration_weighted_depth_ridgelines(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    output_dir: Path,
) -> None:
    """Plot date ridgelines of particle depth weighted by number concentration."""
    data = compiled[compiled["metric"].eq("number_concentration")]
    all_depths = _finite(data["depth_bin_center_m"])
    depth_pad = max(0.5, (float(all_depths.max()) - float(all_depths.min())) * 0.025)
    grid = np.linspace(
        max(0.0, float(all_depths.min()) - depth_pad),
        float(all_depths.max()) + depth_pad,
        500,
    )
    baselines = np.arange(len(dates), dtype=float)
    fig, axes = plt.subplots(2, 2, figsize=(12.0, 8.5), sharex=True, sharey=True)
    for class_index, size_class in enumerate(SIZE_CLASSES):
        row_index, column_index = divmod(class_index, 2)
        axis = axes[row_index, column_index]
        base_color = SIZE_PALETTE[class_index % len(SIZE_PALETTE)]
        shades = _date_shades(base_color, len(dates))
        for baseline, date, color in zip(baselines, dates, shades):
            subset = data[
                data["date"].eq(date) & data["size_class"].eq(size_class)
            ].sort_values("depth_bin_center_m")
            density = _weighted_depth_density(
                pd.to_numeric(
                    subset["depth_bin_center_m"], errors="coerce"
                ).to_numpy(dtype=float),
                pd.to_numeric(subset["value"], errors="coerce").to_numpy(dtype=float),
                grid,
            )
            ridge = density / density.max() * 0.78 if density.max() > 0 else density
            axis.fill_between(
                grid,
                baseline,
                baseline + ridge,
                color=color,
                alpha=0.30,
                linewidth=0,
            )
            axis.plot(grid, baseline + ridge, color=color, linewidth=1.9)
            axis.axhline(baseline, color=color, linewidth=0.55, alpha=0.55)
        axis.set_title(
            f"{size_class} um",
            loc="left",
            fontsize=11,
            fontweight="bold",
            color=shades[-1],
        )
        axis.set_yticks(baselines, [_date_label(date) for date in dates])
        axis.set_ylim(-0.08, baselines[-1] + 0.88)
        axis.grid(axis="x", alpha=0.18, linewidth=0.6)
        if row_index == 1:
            axis.set_xlabel("Depth (m)")
        if column_index == 0:
            axis.set_ylabel("Deployment date")
    fig.suptitle(
        "LTP concentration-weighted particle depth distributions",
        fontsize=16,
        fontweight="bold",
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    _save(fig, output_dir / "ltp_depth_ridgelines_concentration_weighted_by_size_class")


def plot_depth_profiles_faceted(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    metric: str,
    output_dir: Path,
) -> None:
    """Plot dates by columns and size classes by rows for one property."""
    settings = METRICS[metric]
    axis_label = settings["axis_label"].replace("; log scale", "")
    metric_data = compiled[compiled["metric"].eq(metric)].copy()
    metric_data = metric_data[
        pd.to_numeric(metric_data["depth_bin_center_m"], errors="coerce")
        <= PROFILE_MAX_DEPTH_M
    ]
    fig, axes = plt.subplots(
        len(SIZE_CLASSES),
        len(dates),
        figsize=(13.5, 13.5),
        sharex="row",
        sharey=True,
        squeeze=False,
    )
    for row_index, size_class in enumerate(SIZE_CLASSES):
        color = SIZE_PALETTE[row_index % len(SIZE_PALETTE)]
        bin_width = PROFILE_BIN_WIDTHS_M[size_class]
        for column_index, date in enumerate(dates):
            axis = axes[row_index, column_index]
            subset = metric_data[
                metric_data["size_class"].eq(size_class)
                & metric_data["date"].eq(date)
            ].copy()
            subset["depth"] = pd.to_numeric(
                subset["depth_bin_center_m"], errors="coerce"
            )
            subset["numeric_value"] = pd.to_numeric(
                subset["value"], errors="coerce"
            )
            subset = subset.dropna(subset=["depth", "numeric_value"]).sort_values(
                "depth"
            )
            axis.scatter(
                subset["numeric_value"],
                subset["depth"],
                s=11,
                color=color,
                alpha=0.45,
                linewidth=0,
                rasterized=True,
            )
            subset["depth_bin"] = np.floor(subset["depth"] / bin_width) * bin_width
            summary = (
                subset.groupby("depth_bin", observed=True)["numeric_value"]
                .agg(["mean", "std"])
                .reset_index()
            )
            summary["depth"] = summary["depth_bin"] + bin_width / 2
            summary["std"] = summary["std"].fillna(0)
            lower = summary["mean"] - summary["std"]
            upper = summary["mean"] + summary["std"]
            if metric in {"mean_size", "number_concentration"}:
                lower = lower.clip(lower=0)
            elif metric == "mean_solidity":
                lower = lower.clip(lower=0)
                upper = upper.clip(upper=1)
            axis.fill_betweenx(
                summary["depth"],
                lower,
                upper,
                color=color,
                alpha=0.18,
                linewidth=0,
            )
            axis.plot(
                summary["mean"],
                summary["depth"],
                color=color,
                linewidth=2.1,
                marker="o",
                markersize=3.5,
            )
            axis.set_ylim(PROFILE_MAX_DEPTH_M, 0)
            axis.grid(alpha=0.18, linewidth=0.6)
            if row_index == 0:
                axis.set_title(
                    _date_label(date), fontsize=11, fontweight="bold", pad=25
                )
            if column_index == 0:
                axis.set_ylabel("Depth (m)")
                axis.text(
                    0.0,
                    1.025,
                    f"{size_class} um",
                    transform=axis.transAxes,
                    ha="left",
                    va="bottom",
                    fontsize=10.5,
                    fontweight="bold",
                    color=color,
                )
    fig.suptitle(
        f"LTP {settings['title'].lower()} depth profiles",
        fontsize=16,
        fontweight="bold",
        y=0.995,
    )
    fig.supxlabel(axis_label, fontsize=11)
    fig.tight_layout(rect=(0.025, 0.035, 1, 0.97))
    _save_png(fig, output_dir / f"ltp_depth_profiles_{metric}_by_size_class_and_date")


def _depth_probability_tables(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    bin_width_m: float = 25.0,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    data = compiled[compiled["metric"].eq("number_concentration")].copy()
    depth = pd.to_numeric(data["depth_bin_center_m"], errors="coerce")
    upper = float(np.ceil(depth.max() / bin_width_m) * bin_width_m)
    edges = np.arange(0.0, upper + bin_width_m, bin_width_m)
    labels = [f"{left:g}-{right:g}" for left, right in zip(edges[:-1], edges[1:])]
    data["depth_25m"] = pd.cut(
        depth,
        bins=edges,
        labels=labels,
        include_lowest=True,
        right=False,
    )
    tables: dict[str, pd.DataFrame] = {}
    for size_class in SIZE_CLASSES:
        subset = data[data["size_class"].eq(size_class)]
        mass = (
            subset.groupby(["depth_25m", "date"], observed=True)["value"]
            .sum()
            .unstack("date")
            .reindex(index=labels, columns=dates)
        )
        probabilities = mass.divide(mass.sum(axis=0).replace(0, np.nan), axis=1)
        pooled = probabilities.mean(axis=1, skipna=True)
        pooled = pooled / pooled.sum() if pooled.sum() > 0 else pooled
        probabilities["All dates"] = pooled
        tables[size_class] = probabilities
    return tables, labels


def plot_depth_probability_heatmap(
    compiled: pd.DataFrame,
    dates: list[pd.Timestamp],
    output_dir: Path,
) -> None:
    """Plot 25 m concentration-weighted depth probabilities by date and size class."""
    tables, depth_labels = _depth_probability_tables(compiled, dates)
    finite_values = np.concatenate(
        [table.to_numpy(dtype=float).ravel() for table in tables.values()]
    )
    vmax = float(np.nanmax(finite_values))
    norm = Normalize(vmin=0, vmax=vmax)
    fig, axes = plt.subplots(1, 4, figsize=(18.0, 4.8), sharex=True, sharey=True)
    xlabels = [_date_label(date, multiline=True) for date in dates] + ["All\ndates"]
    for class_index, size_class in enumerate(SIZE_CLASSES):
        axis = axes[class_index]
        color = SIZE_PALETTE[class_index % len(SIZE_PALETTE)]
        cmap = LinearSegmentedColormap.from_list(
            f"{size_class}_probability", ["#FFFFFF", color]
        )
        cmap.set_bad("#D9D9D9")
        values = tables[size_class].to_numpy(dtype=float)
        image = axis.imshow(values, aspect="auto", cmap=cmap, norm=norm, origin="upper")
        axis.set_title(
            f"{size_class} um",
            loc="left",
            fontsize=11,
            fontweight="bold",
            color=color,
        )
        axis.set_xticks(np.arange(len(xlabels)), xlabels)
        axis.set_yticks(np.arange(len(depth_labels)), depth_labels)
        axis.tick_params(axis="y", labelleft=True)
        axis.set_ylabel("Depth bin (m)")
        axis.set_xlabel("Deployment date")
        all_dates_index = len(xlabels) - 1
        axis.add_patch(
            Rectangle(
                (all_dates_index - 0.5, -0.5),
                1,
                len(depth_labels),
                fill=False,
                edgecolor="black",
                linewidth=1.6,
                zorder=5,
            )
        )
    fig.subplots_adjust(left=0.055, right=0.99, bottom=0.28, top=0.80, wspace=0.34)
    panel_width = axes[0].get_position().width
    colorbar_axis = fig.add_axes(
        [(1 - panel_width) / 2, 0.095, panel_width, 0.035]
    )
    colorbar = fig.colorbar(image, cax=colorbar_axis, orientation="horizontal")
    colorbar.set_label("Depth probability")
    colorbar.ax.xaxis.set_major_formatter(
        FuncFormatter(lambda value, _: f"{value:.0%}")
    )
    fig.suptitle(
        "LTP depth probability",
        fontsize=16,
        fontweight="bold",
        y=0.98,
    )
    _save(fig, output_dir / "ltp_depth_probability_heatmap_25m_by_size_class")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--processed-root",
        type=Path,
        default=PROJECT_ROOT / "processed_data" / "tahoe" / "ltp",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "figures" / "ltp" / "compiled_plots",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    compiled, dates = load_profiles(args.processed_root)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    compiled.assign(date=compiled["date"].dt.strftime("%Y-%m-%d")).to_csv(
        args.output_dir / "ltp_compiled_1m_profile_values.csv", index=False
    )
    plot_data = compiled[
        pd.to_numeric(compiled["depth_bin_center_m"], errors="coerce")
        <= MAX_PLOT_DEPTH_M
    ].copy()
    for metric in METRICS:
        plot_density_dates_overlaid(plot_data, dates, metric, args.output_dir)
        plot_depth_profiles_faceted(plot_data, dates, metric, args.output_dir)
    plot_depth_probability_heatmap(plot_data, dates, args.output_dir)
    print(
        f"Saved 3 overlaid densities, 3 faceted profile PNGs, and 1 heatmap for "
        f"{', '.join(date.strftime('%Y-%m-%d') for date in dates)} -> {args.output_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
