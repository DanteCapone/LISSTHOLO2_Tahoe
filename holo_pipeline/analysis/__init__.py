"""Run the analysis steps and preserve the existing analysis command API."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Callable

import pandas as pd

from ..config import DeploymentConfig, WorkflowConfig
from ..ecotaxa import export_ecotaxa_rois
from ..processing import compile_particles

# The numbered files hold the scientific steps; this package coordinates them.
artifacts = import_module(".05_filter_artifacts", __name__)
profiles = import_module(".06_calculate_profiles", __name__)
images = import_module(".07_particle_images", __name__)
plots = import_module(".08_plot_results", __name__)
classify_artifacts = artifacts.classify_artifacts
apply_manual_exclusions = artifacts.apply_manual_exclusions
build_profiles = profiles.build_profiles
export_analysis_tables = profiles.export_analysis_tables
extract_ranked_particles = images.extract_ranked_particles
plot_largest_particle_images = plots.plot_largest_particle_images
plot_particle_size_solidity_images = plots.plot_particle_size_solidity_images
plot_profile_suite = plots.plot_profile_suite


Progress = Callable[[str], None]


def analyze_deployment(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
    *,
    compiled_tables: tuple[pd.DataFrame, pd.DataFrame] | None = None,
) -> dict[str, object]:
    # Read the processing outputs, then run Steps 05-08 in their numbered order.
    if compiled_tables is None:
        all_particles, all_frames = compile_particles(config, deployment, progress)
    else:
        # Metadata/QC-only refreshes can reuse the complete, audited measurements.
        # The caller must supply all detections and their processed-frame table.
        all_particles, all_frames = (table.copy() for table in compiled_tables)
        if all_particles.duplicated(["frame", "roi_index"]).any():
            raise ValueError("Compiled measurements contain duplicate frame/ROI identities")
        if not set(all_particles["frame"]).issubset(set(all_frames["frame"])):
            raise ValueError("Compiled particles reference frames absent from the frame table")
    manual_exclusions = config.summaries_dir(deployment) / "manual_artifact_exclusions.csv"
    qc_enabled = config.analysis.artifact_filter_enabled or manual_exclusions.exists()
    if config.analysis.artifact_filter_enabled:
        all_particles = classify_artifacts(
            all_particles,
            edge_margin_px=config.analysis.artifact_edge_margin_px,
            frame_roi_count_threshold=config.analysis.artifact_frame_roi_count_threshold,
            texture_min_diameter_um=config.analysis.artifact_texture_min_diameter_um,
            texture_edge_density_threshold=(
                config.analysis.artifact_texture_edge_density_threshold
            ),
            texture_high_frequency_threshold=(
                config.analysis.artifact_texture_high_frequency_threshold
            ),
            texture_contrast_threshold=(
                config.analysis.artifact_texture_contrast_threshold
            ),
            progress=progress,
        )
    if qc_enabled:
        all_particles = apply_manual_exclusions(all_particles, manual_exclusions, progress)
        particles = all_particles[all_particles["artifact_keep"]].copy()
        burst_frames = set(
            all_particles.loc[all_particles["artifact_frame_burst"], "frame"].astype(str)
        )
        all_frames = all_frames.copy()
        all_frames["artifact_frame_excluded"] = all_frames["frame"].astype(str).isin(
            burst_frames
        )
        frames = all_frames[~all_frames["artifact_frame_excluded"]].copy()
    else:
        particles = all_particles
        frames = all_frames
    # Remove rejected burst frames from sampled volume before computing statistics.
    profiles = build_profiles(particles, frames, config)
    export_analysis_tables(
        config,
        deployment,
        particles,
        frames,
        profiles,
        all_particles=all_particles if qc_enabled else None,
        all_frames=all_frames if qc_enabled else None,
    )
    selection = extract_ranked_particles(config, deployment, particles, progress)
    artifact_selection = pd.DataFrame()
    if qc_enabled:
        rejected = all_particles[~all_particles["artifact_keep"]].copy()
        if not rejected.empty:
            artifact_selection = extract_ranked_particles(
                config,
                deployment,
                rejected,
                progress,
                image_root_name="artifact_review",
            )
    figure_dir = config.figure_dir(deployment)
    plot_profile_suite(
        profiles,
        particles,
        config.analysis,
        figure_dir / "plots",
        deployment.display_label,
        "facet",
    )
    plot_largest_particle_images(
        particles,
        selection,
        config.analysis,
        figure_dir / "plots",
    )
    plot_particle_size_solidity_images(
        particles,
        selection,
        config.analysis,
        figure_dir / "plots",
    )
    # Step 10 follows the analysis figures when automatic EcoTaxa export is enabled.
    ecotaxa_exports: dict[str, dict[str, object]] = {}
    if config.analysis.ecotaxa_export_enabled:
        ecotaxa_exports = export_ecotaxa_rois(
            config,
            deployment,
            all_particles,
            progress,
        )
    # Preserve the analysis settings and counts alongside the final tables.
    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "deployment_key": deployment.key,
        "label": deployment.display_label,
        "n_retained_frames": int(len(frames)),
        "n_frames_before_artifact_filter": int(len(all_frames)),
        "n_artifact_frames_removed": int(len(all_frames) - len(frames)),
        "n_processed_frames_with_particles": int(particles["frame"].nunique()),
        "n_particles": int(len(particles)),
        "n_particles_before_artifact_filter": int(len(all_particles)),
        "n_artifacts_removed": int(len(all_particles) - len(particles)),
        "n_aggregates": int(
            (
                particles["equivalent_diameter_area"]
                > config.analysis.aggregate_cutoff_um
            ).sum()
        ),
        "size_edges_um": config.analysis.size_edges_um,
        "depth_bin_m": config.analysis.depth_bin_m,
        "depth_spike_threshold_m": config.filters.depth_spike_threshold_m,
        "depth_spike_window_frames": config.filters.depth_spike_window_frames,
        "aggregate_cutoff_um": config.analysis.aggregate_cutoff_um,
        "artifact_filter_enabled": config.analysis.artifact_filter_enabled,
        "manual_artifact_exclusions_path": (
            str(manual_exclusions.resolve()) if manual_exclusions.exists() else None
        ),
        "n_manual_artifact_exclusions": int(
            all_particles.get("artifact_manual_exclusion", pd.Series(False, index=all_particles.index)).sum()
        ),
        "artifact_filter_settings": {
            "edge_margin_px": config.analysis.artifact_edge_margin_px,
            "minimum_frame_roi_count_threshold": (
                config.analysis.artifact_frame_roi_count_threshold
            ),
            "texture_min_diameter_um": (
                config.analysis.artifact_texture_min_diameter_um
            ),
            "texture_edge_density_threshold": (
                config.analysis.artifact_texture_edge_density_threshold
            ),
            "texture_high_frequency_threshold": (
                config.analysis.artifact_texture_high_frequency_threshold
            ),
            "texture_contrast_threshold": (
                config.analysis.artifact_texture_contrast_threshold
            ),
        },
        "top_mosaic_n": config.analysis.top_mosaic_n,
        "top_depth_images_n": config.analysis.top_depth_images_n,
        "ecotaxa_export_enabled": config.analysis.ecotaxa_export_enabled,
        "ecotaxa_crop_padding_px": config.analysis.ecotaxa_crop_padding_px,
        "ecotaxa_make_zip": config.analysis.ecotaxa_make_zip,
        "ecotaxa_exports": ecotaxa_exports,
        "figure_dir": str(figure_dir.resolve()),
    }
    (config.summaries_dir(deployment) / "analysis_run.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    progress(
        f"Analysis complete for {deployment.display_label}: "
        f"{manifest['n_particles']:,} retained particles, "
        f"{manifest['n_artifacts_removed']:,} artifacts removed, "
        f"{manifest['n_aggregates']:,} "
        f">{config.analysis.aggregate_cutoff_um:g} um particles."
    )
    return {
        "deployment": deployment,
        "particles": particles,
        "frames": frames,
        "profiles": profiles,
        "selection": selection,
        "artifact_selection": artifact_selection,
        "ecotaxa_exports": ecotaxa_exports,
        "all_particles": all_particles,
        "all_frames": all_frames,
        "manifest": manifest,
    }


def compare_results(
    config: WorkflowConfig,
    results: list[dict[str, object]],
    progress: Progress = print,
) -> Path | None:
    if len(results) < 2:
        return None
    particles = pd.concat(
        [result["particles"] for result in results], ignore_index=True, sort=False
    )
    frames = pd.concat(
        [result["frames"] for result in results], ignore_index=True, sort=False
    )
    profiles = build_profiles(particles, frames, config)
    output = config.comparison_dir() / (
        "__".join(deployment.key for deployment in config.deployments)
    )
    output.mkdir(parents=True, exist_ok=True)
    title = "HOLO deployment comparison"
    plot_profile_suite(
        profiles,
        particles,
        config.analysis,
        output,
        title,
        config.analysis.comparison_layout,
    )
    bin_tag = f"{config.analysis.depth_bin_m:g}m".replace(".", "p")
    for name, table in profiles.items():
        table.to_csv(output / f"comparison_{name}_{bin_tag}.csv", index=False)
    progress(
        f"Saved {config.analysis.comparison_layout} comparison plots for "
        f"{len(results)} deployments -> {output}"
    )
    return output
