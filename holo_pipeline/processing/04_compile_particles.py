"""Step 04: compile selected frame ROI tables into an unfiltered particle CSV.

Input: the downcast manifest and Step 03 per-frame outputs.
Output: particles_compiled_downcast_raw.csv and frames_processed_downcast.csv.
Keep processed empty frames in the sampled volume; exclude unfinished frames."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from ..config import DeploymentConfig, WorkflowConfig
from ..pre_processing import load_or_index


Progress = Callable[[str], None]
PARTICLE_COLUMNS = [
    "area",
    "area_convex",
    "area_filled",
    "axis_major_length",
    "axis_minor_length",
    "bbox-0",
    "bbox-1",
    "bbox-2",
    "bbox-3",
    "centroid-0",
    "centroid-1",
    "eccentricity",
    "equivalent_diameter_area",
    "orientation",
    "intensity_mean",
    "intensity_std",
    "perimeter",
    "perimeter_crofton",
    "solidity",
    "depth",
    "temp",
    "timestamp",
]
GROUP_COLUMNS = [
    "deployment_key",
    "deployment_label",
    "series_key",
    "series_label",
    "system",
    "site",
    "deployment_date",
    "deployment_id",
    "cast_id",
]


def size_labels(edges: list[float]) -> list[str]:
    labels = [
        f"{left:g}-{right:g}"
        for left, right in zip(edges[:-1], edges[1:])
    ]
    labels.append(f">{edges[-1]:g}")
    return labels


def add_size_classes(table: pd.DataFrame, edges: list[float]) -> pd.DataFrame:
    result = table.copy()
    result["size_class"] = pd.cut(
        pd.to_numeric(result["equivalent_diameter_area"], errors="coerce"),
        bins=[*edges, np.inf],
        labels=size_labels(edges),
        right=True,
        include_lowest=True,
    )
    return result


def _series_columns(frames: pd.DataFrame) -> pd.DataFrame:
    frames = frames.copy()
    cast_counts = frames.groupby("deployment_key")["cast_id"].transform("nunique")
    frames["series_key"] = (
        frames["deployment_key"].astype(str) + "::" + frames["cast_id"].astype(str)
    )
    frames["series_label"] = frames["deployment_label"].astype(str)
    multiple = cast_counts > 1
    frames.loc[multiple, "series_label"] = (
        frames.loc[multiple, "deployment_label"].astype(str)
        + " / cast "
        + frames.loc[multiple, "cast_id"].astype(str)
    )
    return frames


def retained_frames(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> pd.DataFrame:
    indexed = load_or_index(config, deployment, progress)
    frames = indexed[indexed["selected_for_processing"]].copy()
    if frames.empty:
        raise RuntimeError(f"No selected downcast frames for {deployment.display_label}")
    frames = _series_columns(frames)
    size = config.analysis.depth_bin_m
    frames["depth_m"] = pd.to_numeric(frames["depth_m"], errors="coerce")
    # 04.1 Attach cast identity and depth bins from the authoritative frame manifest.
    frames["depth_bin_lower_m"] = np.floor(frames["depth_m"] / size) * size
    frames["depth_bin_center_m"] = frames["depth_bin_lower_m"] + size / 2
    return frames


def compile_particles(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Combine selected per-frame ROI tables while preserving source identity."""
    frames = retained_frames(config, deployment, progress)
    frame_lookup = frames.set_index("frame", drop=False)
    tables: list[pd.DataFrame] = []
    processed_frame_names: list[str] = []
    empty_frames = 0
    missing_frames = 0
    # 04.2 Join available particle tables, keeping an audit count of empty/missing frames.
    for frame, metadata in frame_lookup.iterrows():
        stats_path = config.frames_dir(deployment) / f"{frame}_roi_stats.csv"
        if not stats_path.exists():
            missing_frames += 1
            continue
        processed_frame_names.append(str(frame))
        try:
            table = pd.read_csv(
                stats_path,
                usecols=lambda column: column in PARTICLE_COLUMNS,
                low_memory=False,
            )
        except (pd.errors.EmptyDataError, pd.errors.ParserError, OSError):
            empty_frames += 1
            continue
        if table.empty or "equivalent_diameter_area" not in table:
            empty_frames += 1
            continue
        table = table.reset_index(drop=True)
        table["roi_index"] = np.arange(len(table), dtype=int)
        # Manifest metadata is authoritative for trimming and denominators.
        table["frame"] = frame
        for column in GROUP_COLUMNS + [
            "depth_m",
            "depth_bin_lower_m",
            "depth_bin_center_m",
        ]:
            table[column] = metadata[column]
        table["frame_timestamp"] = metadata["timestamp"]
        # Analysis and EcoTaxa use corrected depth; keep the original sensor value.
        table["raw_depth_m"] = metadata.get("raw_depth_m", metadata["depth_m"])
        table["depth_spike_corrected"] = metadata.get("depth_spike_corrected", False)
        table["depth_median_m"] = metadata.get("depth_median_m", np.nan)
        if "depth_source" in metadata:
            table["depth_source"] = metadata["depth_source"]
            table["external_depth_m"] = metadata["external_depth_m"]
        table["depth"] = metadata["depth_m"]
        table["temperature_c"] = metadata.get("temperature_c", np.nan)
        table["raw_path"] = metadata["raw_path"]
        table["stats_path"] = str(stats_path.resolve())
        table["mosaic_path"] = str(
            (config.frames_dir(deployment) / f"{frame}_mosaic.png").resolve()
        )
        tables.append(table)

    if not tables:
        raise RuntimeError(
            f"No usable ROI tables found for {deployment.display_label}; "
            "run the HoloView processing stage first."
        )
    particles = pd.concat(tables, ignore_index=True, sort=False)
    for column in (
        "equivalent_diameter_area",
        "solidity",
        "area",
        "axis_major_length",
        "axis_minor_length",
        "eccentricity",
    ):
        if column in particles:
            particles[column] = pd.to_numeric(particles[column], errors="coerce")
    particles = particles[
        np.isfinite(particles["equivalent_diameter_area"])
        & (particles["equivalent_diameter_area"] > 0)
    ].copy()
    # 04.3 Add configured size classes while retaining valid detections below those bins.
    particles = add_size_classes(particles, config.analysis.size_edges_um)
    analyzed_frames = frames[frames["frame"].astype(str).isin(processed_frame_names)].copy()
    progress(
        f"Compiled {len(particles):,} particles from "
        f"{len(analyzed_frames):,} processed frame outputs "
        f"({empty_frames} empty, {missing_frames} not yet processed)."
    )
    if missing_frames:
        progress(
            "WARNING: analysis is partial. Unprocessed frames are excluded from both "
            "particle counts and sampled-volume denominators."
        )
    return particles, analyzed_frames


def compile_deployment(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Finish processing by saving detections before analysis artifact filtering."""
    particles, frames = compile_particles(config, deployment, progress)
    summaries = config.summaries_dir(deployment)
    summaries.mkdir(parents=True, exist_ok=True)
    # 04.4 Save a stable processing output; analysis writes its own QC-filtered table.
    output = summaries / "particles_compiled_downcast_raw.csv"
    particles.assign(size_class=particles["size_class"].astype(str)).to_csv(
        output, index=False
    )
    frames.to_csv(summaries / "frames_processed_downcast.csv", index=False)
    progress(
        f"Step 04 complete for {deployment.display_label}: "
        f"{len(particles):,} particles from {len(frames):,} processed frames -> {output}"
    )
    return particles, frames
