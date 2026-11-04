"""Step 08: draw profile, size-distribution, and particle-image plots.

Input: Step 06 profile tables and Step 07 ranked particle images.
Output: PNG and PDF figures with consistent size-class colors and labels."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from matplotlib.ticker import FuncFormatter
from PIL import Image, ImageOps

from ..config import AnalysisConfig, slug
from ..processing import size_labels


SIZE_PALETTE = [
    "#D55E00",
    "#CC79A7",
    "#0072B2",
    "#56B4E9",
    "#009E73",
    "#E69F00",
    "#332288",
]
SERIES_PALETTE = [
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#332288",
]
AGGREGATE_COLOR = "#B2182B"


def _save(fig: plt.Figure, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(output.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)


def _ordered_unique(values: Iterable[object]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values))


def _aggregate_stars(
    particles: pd.DataFrame,
    concentration: pd.DataFrame,
    cutoff_um: float,
) -> pd.DataFrame:
    aggregate = particles[
        particles["equivalent_diameter_area"] > cutoff_um
    ].copy()
    if aggregate.empty:
        return aggregate
    aggregate["size_class"] = aggregate["size_class"].astype(str)
    lookup = concentration[
        ["series_key", "size_class", "depth_bin_lower_m", "value"]
    ].drop_duplicates()
    return aggregate.merge(
        lookup,
        how="left",
        on=["series_key", "size_class", "depth_bin_lower_m"],
    )


# 08.1 Plot concentration, mean size, or mean solidity against deployment depth.
def plot_profile_metric(
    profile: pd.DataFrame,
    particles: pd.DataFrame,
    concentration: pd.DataFrame,
    analysis: AnalysisConfig,
    metric: str,
    xlabel: str,
    title: str,
    output: Path,
    layout: str,
) -> None:
    classes = size_labels(analysis.size_edges_um)
    series = _ordered_unique(profile["series_key"])
    label_lookup = (
        profile[["series_key", "series_label"]]
        .drop_duplicates()
        .set_index("series_key")["series_label"]
        .to_dict()
    )
    if layout == "facet":
        nrows = len(series)
        fig, axes = plt.subplots(
            nrows,
            len(classes),
            figsize=(4.0 * len(classes), max(6.5, 5.0 * nrows)),
            sharey="row",
            squeeze=False,
        )
    else:
        nrows = 1
        fig, axes = plt.subplots(
            1,
            len(classes),
            figsize=(4.2 * len(classes), 7.0),
            sharey=True,
            squeeze=False,
        )
    stars = (
        _aggregate_stars(particles, concentration, analysis.aggregate_cutoff_um)
        if analysis.show_aggregate_stars and metric == "number_concentration"
        else pd.DataFrame()
    )

    for row_index in range(nrows):
        plotted_series = [series[row_index]] if layout == "facet" else series
        for class_index, size_class in enumerate(classes):
            axis = axes[row_index, class_index]
            for series_index, series_key in enumerate(plotted_series):
                data = profile[
                    profile["series_key"].astype(str).eq(series_key)
                    & profile["size_class"].astype(str).eq(size_class)
                ].sort_values("depth_bin_center_m")
                if data.empty:
                    continue
                color = (
                    SIZE_PALETTE[class_index % len(SIZE_PALETTE)]
                    if layout == "facet"
                    else SERIES_PALETTE[series.index(series_key) % len(SERIES_PALETTE)]
                )
                if "se" in data and data["se"].notna().any():
                    axis.errorbar(
                        data["value"],
                        data["depth_bin_center_m"],
                        xerr=data["se"],
                        fmt="none",
                        ecolor=color,
                        elinewidth=0.9,
                        capsize=2,
                        alpha=0.45,
                    )
                axis.plot(
                    data["value"],
                    data["depth_bin_center_m"],
                    color=color,
                    linewidth=2.1 if metric == "mean_solidity" else 1.7,
                    label=label_lookup.get(series_key, series_key),
                    zorder=2,
                )
                axis.scatter(
                    data["value"],
                    data["depth_bin_center_m"],
                    color=color,
                    edgecolor="white",
                    linewidth=0.35,
                    s=30,
                    zorder=3,
                )
                if not stars.empty:
                    star_data = stars[
                        stars["series_key"].astype(str).eq(series_key)
                        & stars["size_class"].astype(str).eq(size_class)
                    ]
                    axis.scatter(
                        star_data["value"],
                        star_data["depth_m"],
                        marker="*",
                        color=AGGREGATE_COLOR,
                        edgecolor="white",
                        linewidth=0.35,
                        s=62,
                        zorder=5,
                        label=(
                            f">{analysis.aggregate_cutoff_um:g} um particles"
                            if class_index == len(classes) - 1
                            else None
                        ),
                    )
            axis.set_title(f"{size_class} um", fontweight="bold")
            axis.set_xlabel(xlabel)
            axis.grid(axis="x", alpha=0.22, linewidth=0.7)
            axis.grid(axis="y", alpha=0.10, linewidth=0.5)
            if metric == "mean_solidity":
                axis.set_xlim(0, 1)
            if class_index == 0:
                ylabel = "Depth (m)"
                if layout == "facet":
                    ylabel = f"{label_lookup.get(plotted_series[0], plotted_series[0])}\nDepth (m)"
                axis.set_ylabel(ylabel, fontweight="bold" if layout == "facet" else None)
    for row_index in range(nrows):
        axes[row_index, 0].invert_yaxis()
    if layout == "overlay":
        handles, labels = axes[0, -1].get_legend_handles_labels()
        if handles:
            by_label = dict(zip(labels, handles))
            axes[0, -1].legend(
                by_label.values(), by_label.keys(), fontsize=8, loc="best", frameon=True
            )
    fig.suptitle(title, fontsize=17, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.965))
    _save(fig, output)


# 08.2 Show the particle-size distribution for the selected analysis series.
def plot_particle_distribution(
    particles: pd.DataFrame,
    analysis: AnalysisConfig,
    title: str,
    output: Path,
) -> None:
    series = _ordered_unique(particles["series_key"])
    fig, axis = plt.subplots(figsize=(9, 6.5))
    all_sizes = pd.to_numeric(particles["equivalent_diameter_area"], errors="coerce")
    all_sizes = all_sizes[np.isfinite(all_sizes) & (all_sizes > 0)]
    lower = max(1.0, float(all_sizes.min()))
    upper = max(float(all_sizes.max()), lower * 1.01)
    bins = np.geomspace(lower, upper, 60)
    for index, series_key in enumerate(series):
        data = particles[particles["series_key"].astype(str).eq(series_key)]
        label = str(data["series_label"].iloc[0])
        axis.hist(
            data["equivalent_diameter_area"],
            bins=bins,
            histtype="step",
            linewidth=1.8,
            color=SERIES_PALETTE[index % len(SERIES_PALETTE)],
            label=label,
        )
    for boundary in analysis.size_edges_um:
        axis.axvline(boundary, color="0.45", linestyle="--", linewidth=0.8)
    axis.axvline(
        analysis.aggregate_cutoff_um,
        color=AGGREGATE_COLOR,
        linestyle=":",
        linewidth=1.5,
        label=f"Aggregate threshold ({analysis.aggregate_cutoff_um:g} um)",
    )
    axis.set_xscale("log")
    axis.set_xlabel("Equivalent spherical diameter (um)")
    axis.set_ylabel("Particle count")
    axis.set_title(title, fontweight="bold")
    axis.grid(axis="y", alpha=0.22)
    axis.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}"))
    axis.legend(fontsize=8)
    fig.tight_layout()
    _save(fig, output)


def _thumbnail(path: str, max_px: int = 115) -> np.ndarray:
    with Image.open(path) as source:
        image = ImageOps.contain(
            source.convert("RGB"), (max_px, max_px), Image.Resampling.LANCZOS
        )
        return np.asarray(image)


def _jitter_thumbnail_positions(
    axis: plt.Axes,
    coordinates: list[tuple[float, float]],
    box_width: float = 0.16,
    box_height: float = 0.18,
) -> list[tuple[float, float]]:
    """Move colliding thumbnail centers in axes space, preserving nearby positions.

    The input coordinates remain the leader-line anchors. Returned coordinates are
    axes fractions, which makes collision spacing stable across linear and log axes.
    """
    if not coordinates:
        return []
    axis.figure.canvas.draw()
    data_coordinates = np.asarray(coordinates, dtype=float)
    original = axis.transAxes.inverted().transform(
        axis.transData.transform(data_coordinates)
    )
    x_margin = box_width / 2
    y_margin = box_height / 2
    offsets = sorted(
        ((x, y) for x in range(-6, 7) for y in range(-6, 7)),
        key=lambda pair: (pair[0] ** 2 + pair[1] ** 2, abs(pair[1]), abs(pair[0])),
    )
    placed: list[tuple[float, float]] = []
    for x_original, y_original in original:
        candidates: list[tuple[float, float, float]] = []
        for x_offset, y_offset in offsets:
            x = float(
                np.clip(
                    x_original + x_offset * box_width * 0.58,
                    x_margin,
                    1 - x_margin,
                )
            )
            y = float(
                np.clip(
                    y_original + y_offset * box_height * 0.58,
                    y_margin,
                    1 - y_margin,
                )
            )
            overlap = sum(
                max(0.0, 1 - abs(x - prior_x) / box_width)
                * max(0.0, 1 - abs(y - prior_y) / box_height)
                for prior_x, prior_y in placed
            )
            distance = (
                ((x - x_original) / box_width) ** 2
                + ((y - y_original) / box_height) ** 2
            )
            candidates.append((overlap * 1_000 + distance, x, y))
            if overlap == 0:
                break
        _, x_selected, y_selected = min(candidates)
        placed.append((x_selected, y_selected))
    return placed


def _add_thumbnail(
    axis: plt.Axes,
    row: pd.Series,
    anchor: tuple[float, float],
    position: tuple[float, float],
    label: str,
    zoom: float = 0.62,
) -> None:
    moved = not np.allclose(
        axis.transAxes.inverted().transform(axis.transData.transform(anchor)),
        position,
        atol=0.005,
    )
    image = OffsetImage(_thumbnail(row["crop_path"]), zoom=zoom)
    box = AnnotationBbox(
        image,
        anchor,
        xybox=position,
        xycoords="data",
        boxcoords=axis.transAxes,
        frameon=True,
        bboxprops={"edgecolor": "#333333", "linewidth": 0.7},
        arrowprops=(
            {
                "arrowstyle": "-",
                "color": "#555555",
                "linewidth": 0.7,
                "alpha": 0.75,
            }
            if moved
            else None
        ),
        pad=0.2,
        zorder=5,
    )
    axis.add_artist(box)
    axis.text(
        position[0],
        position[1],
        label,
        transform=axis.transAxes,
        ha="center",
        va="center",
        fontsize=7,
        fontweight="bold",
        color=AGGREGATE_COLOR,
        zorder=7,
    )


# 08.3 Place the largest particle thumbnails beside their observed depths.
def plot_largest_particle_images(
    particles: pd.DataFrame,
    selection: pd.DataFrame,
    analysis: AnalysisConfig,
    output_dir: Path,
) -> None:
    """Place top-particle thumbnails on a depth axis beside the size-depth plot."""
    if selection.empty:
        return
    for series_key, rows in selection.groupby("series_key", sort=False):
        top = rows[
            rows["crop_status"].eq("complete")
            & rows["rank"].le(analysis.top_depth_images_n)
        ].sort_values("rank")
        if top.empty:
            continue
        data = particles[particles["series_key"].astype(str).eq(str(series_key))]
        aggregates = data[
            data["equivalent_diameter_area"] > analysis.aggregate_cutoff_um
        ]
        fig, (left, right) = plt.subplots(
            1, 2, figsize=(12.5, 8.5), sharey=True, gridspec_kw={"width_ratios": [1.1, 1.9]}
        )
        left.scatter(
            data["equivalent_diameter_area"],
            data["depth_m"],
            s=8,
            alpha=0.13,
            color="#666666",
            rasterized=True,
            label="All particles",
        )
        left.scatter(
            aggregates["equivalent_diameter_area"],
            aggregates["depth_m"],
            marker="*",
            s=48,
            alpha=0.7,
            color=AGGREGATE_COLOR,
            label=f">{analysis.aggregate_cutoff_um:g} um",
        )
        left.scatter(
            top["equivalent_diameter_area"],
            top["depth_m"],
            marker="*",
            s=100,
            color="#E69F00",
            edgecolor="black",
            linewidth=0.5,
            label=f"Top {len(top)} pictured",
            zorder=5,
        )
        left.set_xscale("log")
        left.set_xlabel("Equivalent spherical diameter (um)")
        left.set_ylabel("Depth (m)")
        left.grid(alpha=0.2)
        left.legend(fontsize=8)

        columns = min(4, len(top))
        anchors = [
            (index % columns, float(row["depth_m"]))
            for index, (_, row) in enumerate(top.iterrows())
        ]
        right.set_xlim(-0.6, columns - 0.4)
        right.set_xticks([])
        right.set_xlabel("Largest-particle HoloView crops positioned at observed depth")
        right.grid(axis="y", alpha=0.2)
        depth_min = float(data["depth_m"].min())
        depth_max = float(data["depth_m"].max())
        depth_pad = max(0.5, (depth_max - depth_min) * 0.08)
        right.set_ylim(depth_max + depth_pad, depth_min - depth_pad)
        label = str(top["series_label"].iloc[0])
        fig.suptitle(f"{label}: largest particles by depth", fontsize=16, fontweight="bold")
        fig.tight_layout(rect=(0, 0, 1, 0.96))
        positions = _jitter_thumbnail_positions(right, anchors)
        right.scatter(
            [anchor[0] for anchor in anchors],
            [anchor[1] for anchor in anchors],
            s=12,
            color="#555555",
            zorder=3,
        )
        for (_, row), anchor, position in zip(top.iterrows(), anchors, positions):
            _add_thumbnail(
                right,
                row,
                anchor,
                position,
                f"#{int(row['rank'])}  {row['equivalent_diameter_area']:.0f} um",
            )
        _save(fig, output_dir / f"largest_particle_images_by_depth_{slug(str(series_key))}")


# 08.4 Compare particle size and solidity, with ranked images for visual review.
def plot_particle_size_solidity_images(
    particles: pd.DataFrame,
    selection: pd.DataFrame,
    analysis: AnalysisConfig,
    output_dir: Path,
) -> None:
    """Plot particle size against solidity and place ranked ROI crops nearby."""
    if selection.empty:
        return
    for series_key, rows in selection.groupby("series_key", sort=False):
        top = rows[
            rows["crop_status"].eq("complete")
            & rows["rank"].le(analysis.top_depth_images_n)
        ].copy()
        top["equivalent_diameter_area"] = pd.to_numeric(
            top["equivalent_diameter_area"], errors="coerce"
        )
        top["solidity"] = pd.to_numeric(top["solidity"], errors="coerce")
        top = top[
            np.isfinite(top["equivalent_diameter_area"])
            & (top["equivalent_diameter_area"] > 0)
            & np.isfinite(top["solidity"])
        ].sort_values("rank")
        if top.empty:
            continue
        data = particles[particles["series_key"].astype(str).eq(str(series_key))].copy()
        data["equivalent_diameter_area"] = pd.to_numeric(
            data["equivalent_diameter_area"], errors="coerce"
        )
        data["solidity"] = pd.to_numeric(data["solidity"], errors="coerce")
        data = data[
            np.isfinite(data["equivalent_diameter_area"])
            & (data["equivalent_diameter_area"] > 0)
            & np.isfinite(data["solidity"])
        ]

        fig, (left, right) = plt.subplots(
            1,
            2,
            figsize=(13.5, 8.0),
            sharey=True,
            gridspec_kw={"width_ratios": [1.05, 1.95]},
        )
        left.scatter(
            data["equivalent_diameter_area"],
            data["solidity"],
            s=9,
            alpha=0.16,
            color="#666666",
            rasterized=True,
            label="All particles",
        )
        left.scatter(
            top["equivalent_diameter_area"],
            top["solidity"],
            marker="*",
            s=100,
            color="#E69F00",
            edgecolor="black",
            linewidth=0.5,
            label=f"Top {len(top)} pictured",
            zorder=5,
        )
        left.set_xscale("log")
        left.set_ylim(0, 1)
        left.set_xlabel("Equivalent spherical diameter (um)")
        left.set_ylabel("Solidity")
        left.grid(alpha=0.2)
        left.legend(fontsize=8, loc="best")

        pictured_sizes = top["equivalent_diameter_area"].to_numpy(dtype=float)
        log_sizes = np.log10(pictured_sizes)
        log_span = float(log_sizes.max() - log_sizes.min())
        log_pad = max(0.08, log_span * 0.18)
        right.set_xscale("log")
        right.set_xlim(
            10 ** (float(log_sizes.min()) - log_pad),
            10 ** (float(log_sizes.max()) + log_pad),
        )
        right.set_ylim(0, 1)
        right.set_xlabel("Equivalent spherical diameter (um); pictured-particle range")
        right.grid(alpha=0.2)
        anchors = list(
            zip(
                top["equivalent_diameter_area"].astype(float),
                top["solidity"].astype(float),
            )
        )
        right.scatter(
            [anchor[0] for anchor in anchors],
            [anchor[1] for anchor in anchors],
            marker="*",
            s=36,
            color="#E69F00",
            edgecolor="black",
            linewidth=0.4,
            zorder=3,
        )
        label = str(top["series_label"].iloc[0])
        fig.suptitle(f"{label}: particle size vs. solidity", fontsize=16, fontweight="bold")
        fig.tight_layout(rect=(0, 0, 1, 0.96))
        positions = _jitter_thumbnail_positions(
            right, anchors, box_width=0.17, box_height=0.19
        )
        for (_, row), anchor, position in zip(top.iterrows(), anchors, positions):
            _add_thumbnail(
                right,
                row,
                anchor,
                position,
                (
                    f"#{int(row['rank'])}  {row['equivalent_diameter_area']:.0f} um\n"
                    f"solidity {row['solidity']:.2f}"
                ),
            )
        _save(fig, output_dir / f"particle_size_vs_solidity_{slug(str(series_key))}")


# 08.5 Export the standard profile/distribution suite in both PNG and PDF.
def plot_profile_suite(
    profiles: dict[str, pd.DataFrame],
    particles: pd.DataFrame,
    analysis: AnalysisConfig,
    output_dir: Path,
    title_prefix: str,
    layout: str,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    concentration = profiles["number_concentration"]
    settings = [
        (
            "number_concentration",
            "Number concentration (particles L^-1)",
            "Number concentration profiles",
        ),
        ("mean_size", "Mean particle size (um)", "Mean particle-size profiles"),
        ("mean_solidity", "Mean solidity +/- SE", "Mean solidity profiles"),
    ]
    for metric, xlabel, title in settings:
        plot_profile_metric(
            profiles[metric],
            particles,
            concentration,
            analysis,
            metric,
            xlabel,
            f"{title_prefix}: {title}",
            output_dir / f"{metric}_profiles_by_size_{layout}",
            layout,
        )
    plot_particle_distribution(
        particles,
        analysis,
        f"{title_prefix}: particle-size distribution",
        output_dir / "particle_size_distribution",
    )
