"""Step 06: calculate depth profiles and export analysis tables.

Input: retained particles and processed frames after Step 05 artifact QC.
Output: concentrations, size/solidity statistics, relative abundance, and QC tables.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import DeploymentConfig, WorkflowConfig
from ..processing import (
    GROUP_COLUMNS,
    PARTICLE_COLUMNS,
    add_size_classes,
    compile_particles,
    retained_frames,
    size_labels,
)


def _sampled_frames(frames: pd.DataFrame) -> pd.DataFrame:
    return (
        frames.groupby(GROUP_COLUMNS + ["depth_bin_lower_m", "depth_bin_center_m"])
        .size()
        .rename("n_holograms")
        .reset_index()
    )


def build_profiles(
    particles: pd.DataFrame,
    frames: pd.DataFrame,
    config: WorkflowConfig,
) -> dict[str, pd.DataFrame]:
    """Build concentration, mean-size, mean-solidity, and abundance profiles."""
    labels = size_labels(config.analysis.size_edges_um)
    # 06.1 Count analyzed holograms in every cast/depth bin, including empty frames.
    sampled = _sampled_frames(frames)
    sized = particles.dropna(subset=["size_class"]).copy()
    sized["size_class"] = sized["size_class"].astype(str)

    grid = sampled.merge(pd.DataFrame({"size_class": labels}), how="cross")
    count_keys = GROUP_COLUMNS + [
        "depth_bin_lower_m",
        "depth_bin_center_m",
        "size_class",
    ]
    counts = (
        sized.groupby(count_keys, observed=True)
        .size()
        .rename("n_particles")
        .reset_index()
    )
    concentration = grid.merge(counts, how="left", on=count_keys)
    concentration["n_particles"] = concentration["n_particles"].fillna(0).astype(int)
    # 06.2 Normalize particle counts by the actual sampled water volume.
    concentration["sampled_volume_l"] = (
        concentration["n_holograms"] * config.analysis.hologram_volume_l
    )
    concentration["value"] = (
        concentration["n_particles"] / concentration["sampled_volume_l"]
    )
    concentration["sd"] = np.nan
    concentration["se"] = np.nan

    # 06.3 Calculate mean diameter and solidity, with standard deviation and SE.
    grouped = sized.groupby(count_keys, observed=True)
    mean_size_values = grouped["equivalent_diameter_area"].agg(
        value="mean", sd="std", n_particles="size"
    ).reset_index()
    mean_solidity_values = grouped["solidity"].agg(
        value="mean", sd="std", n_particles="count"
    ).reset_index()
    for table in (mean_size_values, mean_solidity_values):
        table["se"] = table["sd"] / np.sqrt(table["n_particles"])
    mean_size = grid.merge(mean_size_values, how="left", on=count_keys)
    mean_solidity = grid.merge(mean_solidity_values, how="left", on=count_keys)

    # 06.4 Summarize relative abundance and the configured large-particle fraction.
    abundance = counts.copy()
    abundance["value"] = abundance.groupby(
        GROUP_COLUMNS + ["depth_bin_lower_m"], observed=True
    )["n_particles"].transform(lambda values: 100.0 * values / values.sum())

    aggregate = particles[
        particles["equivalent_diameter_area"] > config.analysis.aggregate_cutoff_um
    ].copy()
    aggregate_counts = (
        aggregate.groupby(
            GROUP_COLUMNS + ["depth_bin_lower_m", "depth_bin_center_m"],
            observed=True,
        )
        .agg(
            n_particles=("equivalent_diameter_area", "size"),
            mean_size_um=("equivalent_diameter_area", "mean"),
            max_size_um=("equivalent_diameter_area", "max"),
            mean_solidity=("solidity", "mean"),
        )
        .reset_index()
    )
    aggregate_profile = sampled.merge(
        aggregate_counts,
        how="left",
        on=GROUP_COLUMNS + ["depth_bin_lower_m", "depth_bin_center_m"],
    )
    aggregate_profile["n_particles"] = (
        aggregate_profile["n_particles"].fillna(0).astype(int)
    )
    aggregate_profile["sampled_volume_l"] = (
        aggregate_profile["n_holograms"] * config.analysis.hologram_volume_l
    )
    aggregate_profile["number_concentration_l"] = (
        aggregate_profile["n_particles"] / aggregate_profile["sampled_volume_l"]
    )
    return {
        "number_concentration": concentration,
        "mean_size": mean_size,
        "mean_solidity": mean_solidity,
        "relative_abundance": abundance,
        "aggregate": aggregate_profile,
    }


def export_analysis_tables(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    particles: pd.DataFrame,
    frames: pd.DataFrame,
    profiles: dict[str, pd.DataFrame],
    all_particles: pd.DataFrame | None = None,
    all_frames: pd.DataFrame | None = None,
) -> None:
    # 06.5 Save retained detections, complete QC records, frame counts, and profiles.
    summaries = config.summaries_dir(deployment)
    summaries.mkdir(parents=True, exist_ok=True)
    particles.assign(size_class=particles["size_class"].astype(str)).to_csv(
        summaries / "particles_compiled_downcast.csv", index=False
    )
    if all_particles is not None:
        complete = all_particles.assign(size_class=all_particles["size_class"].astype(str))
        complete.to_csv(summaries / "particles_compiled_downcast_all.csv", index=False)
        qc_columns = [
            "deployment_key",
            "series_key",
            "frame",
            "roi_index",
            "depth_m",
            "equivalent_diameter_area",
            "artifact_frame_roi_count",
            "artifact_frame_threshold_used",
            "artifact_edge",
            "artifact_frame_burst",
            "artifact_reconstruction_texture",
            "artifact_manual_exclusion",
            "artifact_manual_reason",
            "artifact_flag",
            "artifact_reason",
            "artifact_keep",
            "artifact_texture_contrast",
            "artifact_gradient_rms",
            "artifact_edge_density",
            "artifact_gradient_coherence",
            "artifact_spectral_anisotropy",
            "artifact_high_frequency_fraction",
            "artifact_radial_peak_ratio",
            "artifact_radial_explained_fraction",
            "artifact_radial_oscillation",
        ]
        complete[[column for column in qc_columns if column in complete]].to_csv(
            summaries / "artifact_classification.csv", index=False
        )
        (
            complete.groupby("artifact_reason", dropna=False)
            .agg(
                n_detections=("artifact_keep", "size"),
                n_frames=("frame", "nunique"),
                min_depth_m=("depth_m", "min"),
                max_depth_m=("depth_m", "max"),
                mean_size_um=("equivalent_diameter_area", "mean"),
                max_size_um=("equivalent_diameter_area", "max"),
            )
            .reset_index()
            .sort_values("n_detections", ascending=False)
            .to_csv(summaries / "artifact_qc_summary.csv", index=False)
        )
    frames.to_csv(summaries / "frames_in_analysis_downcast.csv", index=False)
    if all_frames is not None:
        all_frames.to_csv(summaries / "frames_in_analysis_downcast_all.csv", index=False)
    bin_tag = f"{config.analysis.depth_bin_m:g}m".replace(".", "p")
    for name, table in profiles.items():
        table.to_csv(summaries / f"{name}_profiles_{bin_tag}.csv", index=False)
