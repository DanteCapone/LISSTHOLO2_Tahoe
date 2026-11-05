from __future__ import annotations

import importlib
import json
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from holo_pipeline.artifacts import classify_artifacts
from holo_pipeline.config import (
    AnalysisConfig,
    DeploymentConfig,
    ProcessingConfig,
    WorkflowConfig,
)
from holo_pipeline.ecotaxa import export_ecotaxa_rois, export_existing_analysis
from holo_pipeline.images import extract_ranked_particles
from holo_pipeline.labeling import build_labeling_dataset
from holo_pipeline.metadata import (
    _mark_downcast,
    _split_acquisition_sessions,
    load_or_index,
    pgm_files,
    read_pgm_metadata,
)
from holo_pipeline.plots import (
    plot_largest_particle_images,
    plot_particle_size_solidity_images,
    plot_profile_suite,
)
from holo_pipeline.profiles import GROUP_COLUMNS, add_size_classes, build_profiles
from holo_pipeline import workflow


def test_reads_lisst_pgm_metadata_without_loading_pixels(tmp_path: Path) -> None:
    path = tmp_path / "071-0007.pgm"
    timestamp = int(datetime(2026, 9, 15, tzinfo=timezone.utc).timestamp())
    trailer = (
        b"Depth     12.3 meters (100).\n"
        b"Temperature    17.5&deg; C.\n"
        b"Input voltage 15.59 volts.\n"
        b"Camera gain 5.\n"
        b"Laser power 180.\n"
    )
    path.write_bytes(
        b"P5\n4 3 255\n" + bytes(range(12)) + struct.pack("<i", timestamp) + trailer
    )
    metadata = read_pgm_metadata(path)
    assert metadata["depth_m"] == 12.3
    assert metadata["temperature_c"] == 17.5
    assert metadata["cast_id"] == "071"
    assert metadata["frame_number"] == 7


def test_splits_acquisition_gap_and_truncates_at_turnaround() -> None:
    times = pd.to_datetime(
        [
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:01Z",
            "2026-01-01T02:00:00Z",
            "2026-01-01T02:00:01Z",
            "2026-01-01T02:00:02Z",
            "2026-01-01T02:00:03Z",
        ]
    )
    data = pd.DataFrame(
        {
            "timestamp": times,
            "frame_number": range(6),
            "frame": [f"071-{i:04d}" for i in range(6)],
            "frame_prefix": "071",
            "depth_m": [0, 0.2, 1.2, 3.0, 5.0, 4.0],
        }
    )
    split = _split_acquisition_sessions(data)
    assert split["cast_id"].nunique() == 2
    second = split[split["cast_id"].eq("071_s02")]
    marked = _mark_downcast(second, smoothing_frames=1)
    assert marked.loc[marked["is_downcast"], "frame"].tolist() == [
        "071-0002",
        "071-0003",
        "071-0004",
    ]


def test_pgm_file_prefix_filter_avoids_other_profiles(tmp_path: Path) -> None:
    for name in ("058-0001.pgm", "058-0002.pgm", "060-0001.pgm"):
        (tmp_path / name).touch()
    selected = pgm_files(tmp_path, ["058"])
    assert [path.name for path in selected] == ["058-0001.pgm", "058-0002.pgm"]


def test_load_or_index_prefers_small_index_settings_sidecar(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    deployment = DeploymentConfig(raw, "test", "site", "20260101", "001")
    config = WorkflowConfig(
        [deployment],
        processed_root=tmp_path / "processed",
        figure_root=tmp_path / "figures",
    )
    summaries = config.summaries_dir(deployment)
    summaries.mkdir(parents=True)
    pd.DataFrame(
        [{
            "timestamp": "2026-01-01T00:00:00Z",
            "selected_for_processing": True,
            "is_downcast": True,
            "surface_excluded": False,
        }]
    ).to_csv(summaries / "frame_metadata.csv", index=False)
    (summaries / "index_settings.json").write_text(
        json.dumps(
            {
                "index_method_version": 2,
                "surface_exclusion_m": config.filters.surface_exclusion_m,
                "turnaround_smoothing_frames": config.filters.turnaround_smoothing_frames,
                "raw_dir": str(raw.resolve()),
            }
        ),
        encoding="utf-8",
    )
    (config.processed_dir(deployment) / "deployment.json").write_text(
        "not valid JSON", encoding="utf-8"
    )

    loaded = load_or_index(config, deployment, progress=lambda _message: None)

    assert len(loaded) == 1
    assert bool(loaded.loc[0, "selected_for_processing"])


def _synthetic_tables(tmp_path: Path) -> tuple[WorkflowConfig, DeploymentConfig, pd.DataFrame, pd.DataFrame]:
    raw = tmp_path / "raw"
    raw.mkdir()
    deployment = DeploymentConfig(raw, "test", "site_a", "20260101", "001", "Site A")
    analysis = AnalysisConfig(
        size_edges_um=[20, 50, 100, 200],
        depth_bin_m=1,
        aggregate_cutoff_um=500,
        top_mosaic_n=4,
        top_depth_images_n=3,
    )
    config = WorkflowConfig(
        [deployment],
        analysis=analysis,
        processed_root=tmp_path / "processed",
        figure_root=tmp_path / "figures",
    )
    common = {
        "deployment_key": deployment.key,
        "deployment_label": deployment.display_label,
        "series_key": f"{deployment.key}::071",
        "series_label": deployment.display_label,
        "system": "test",
        "site": "site_a",
        "deployment_date": "20260101",
        "deployment_id": "001",
        "cast_id": "071",
    }
    frames = pd.DataFrame(
        [
            common | {"frame": "071-0001", "depth_m": 1.2, "depth_bin_lower_m": 1.0, "depth_bin_center_m": 1.5},
            common | {"frame": "071-0002", "depth_m": 1.8, "depth_bin_lower_m": 1.0, "depth_bin_center_m": 1.5},
            common | {"frame": "071-0003", "depth_m": 2.2, "depth_bin_lower_m": 2.0, "depth_bin_center_m": 2.5},
        ]
    )
    mosaic = tmp_path / "focused_mosaic.png"
    image = np.full((220, 220, 3), 245, dtype=np.uint8)
    image[20:190, 20:190] = [80, 110, 140]
    Image.fromarray(image).save(mosaic)
    particle_rows = []
    for index, (frame, depth, diameter, solidity) in enumerate(
        [
            ("071-0001", 1.2, 30.0, 0.82),
            ("071-0002", 1.8, 75.0, 0.73),
            ("071-0003", 2.2, 250.0, 0.61),
            ("071-0003", 2.25, 650.0, 0.52),
        ]
    ):
        metadata = frames[frames["frame"].eq(frame)].iloc[0].to_dict()
        particle_rows.append(
            metadata
            | {
                "roi_index": index,
                "depth_m": depth,
                "equivalent_diameter_area": diameter,
                "solidity": solidity,
                "bbox-0": 25 + index * 20,
                "bbox-1": 30 + index * 20,
                "bbox-2": 65 + index * 20,
                "bbox-3": 70 + index * 20,
                "mosaic_path": str(mosaic),
            }
        )
    particles = add_size_classes(pd.DataFrame(particle_rows), analysis.size_edges_um)
    return config, deployment, particles, frames


def test_profiles_use_all_retained_frames_in_denominator(tmp_path: Path) -> None:
    config, _, particles, frames = _synthetic_tables(tmp_path)
    profiles = build_profiles(particles, frames, config)
    small = profiles["number_concentration"]
    row = small[
        small["size_class"].eq("20-50")
        & small["depth_bin_lower_m"].eq(1.0)
    ].iloc[0]
    assert row["n_holograms"] == 2
    assert row["n_particles"] == 1
    assert np.isclose(row["value"], 1 / (2 * config.analysis.hologram_volume_l))


def test_processing_step_defaults_to_half_millimeter() -> None:
    assert ProcessingConfig().step_z_mm == 0.5


def test_manual_labeling_dataset_includes_all_detections_over_100um(
    tmp_path: Path,
) -> None:
    config, deployment, particles, _ = _synthetic_tables(tmp_path)
    summaries = config.summaries_dir(deployment)
    summaries.mkdir(parents=True)
    particles.assign(
        artifact_flag=[False, False, True, False],
        artifact_reason=["", "", "sensor_edge", ""],
    ).to_csv(summaries / "particles_compiled_downcast_all.csv", index=False)

    output_dir = tmp_path / "manual_labels"
    manifest = build_labeling_dataset(
        config, output_dir, progress=lambda _message: None
    )

    assert manifest["equivalent_diameter_area"].tolist() == [250.0, 650.0]
    assert manifest["suggested_size_bin"].tolist() == [
        "aggregate_200_500um",
        "aggregate_gt500um",
    ]
    assert manifest["image_name"].is_unique
    assert len(list((output_dir / "to_classify").glob("*.png"))) == 2
    assert (output_dir / "labels" / "phytoplankton").is_dir()
    assert (output_dir / "labels" / "reconstruction_artifact").is_dir()
    assert (output_dir / "manifest.csv").is_file()
    assert (output_dir / "README.md").is_file()


def test_ecotaxa_export_writes_all_rois_metadata_and_cast_zip(
    tmp_path: Path,
) -> None:
    config, deployment, particles, _ = _synthetic_tables(tmp_path)
    particles = particles.copy()
    particles["artifact_flag"] = [False, True, False, False]
    particles["artifact_keep"] = ~particles["artifact_flag"]
    particles["artifact_reason"] = [
        "retained",
        "sensor_edge",
        "retained",
        "retained",
    ]
    exports = export_ecotaxa_rois(
        config,
        deployment,
        particles,
        progress=lambda _message: None,
    )

    cast_dir = config.ecotaxa_dir(deployment) / "071"
    tsv_path = next(cast_dir.glob("ecotaxa_*.tsv"))
    archive_path = next(cast_dir.glob("ecotaxa_*.zip"))
    images = sorted(cast_dir.glob("*.png"))
    assert len(images) == len(particles)
    assert exports["071"]["n_objects"] == len(particles)
    assert exports["071"]["n_failed"] == 0

    exported = pd.read_csv(tsv_path, sep="\t", dtype=str, keep_default_na=False)
    assert exported.iloc[0]["img_file_name"] == "[t]"
    assert exported.iloc[0]["img_rank"] == "[f]"
    assert exported.iloc[0]["object_date"] == "[f]"
    assert exported.iloc[0]["object_time"] == "[f]"
    objects = exported.iloc[1:].reset_index(drop=True)
    assert len(objects) == len(particles)
    assert objects["object_id"].is_unique
    assert objects["img_rank"].eq("0").all()
    assert objects["img_file_name"].map(lambda name: "/" not in name).all()
    assert all((cast_dir / name).is_file() for name in objects["img_file_name"])
    assert objects["acq_instrument"].eq("LISST-Holo").all()
    assert objects["object_depth_min"].tolist() == ["1.2", "1.8", "2.2", "2.25"]
    assert objects["object_analysis_status"].tolist() == [
        "retained",
        "artifact_filtered",
        "retained",
        "retained",
    ]
    assert objects["object_artifact_reason"].tolist()[1] == "sensor_edge"
    assert objects["object_artifact_flag"].tolist() == ["0.0", "1.0", "0.0", "0.0"]

    with zipfile.ZipFile(archive_path) as bundle:
        members = set(bundle.namelist())
    assert tsv_path.name in members
    assert set(objects["img_file_name"]).issubset(members)


def test_existing_ecotaxa_export_prefers_complete_detection_table(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config, deployment, particles, _ = _synthetic_tables(tmp_path)
    summaries = config.summaries_dir(deployment)
    summaries.mkdir(parents=True)
    particles.iloc[:1].to_csv(
        summaries / "particles_compiled_downcast.csv", index=False
    )
    particles.to_csv(
        summaries / "particles_compiled_downcast_all.csv", index=False
    )
    captured: dict[str, int] = {}

    def capture_export(_config, _deployment, table, _progress):
        captured["n_rows"] = len(table)
        return {}

    monkeypatch.setattr(
        "holo_pipeline.ecotaxa.export_ecotaxa_rois",
        capture_export,
    )
    export_existing_analysis(config, deployment, progress=lambda _message: None)
    assert captured["n_rows"] == len(particles)


def test_artifact_classifier_flags_sensor_edges_and_repetitive_texture(
    tmp_path: Path,
) -> None:
    mosaic = np.full((180, 220), 128, dtype=np.uint8)
    stripe_x = np.arange(80)
    stripes = 128 + 90 * np.sin(2 * np.pi * stripe_x / 6)
    mosaic[50:130, 70:150] = np.tile(stripes, (80, 1)).astype(np.uint8)
    path = tmp_path / "mosaic.png"
    Image.fromarray(mosaic).save(path)
    particles = pd.DataFrame(
        [
            {
                "frame": "001-0001",
                "mosaic_path": str(path),
                "equivalent_diameter_area": 40.0,
                "bbox-0": 20,
                "bbox-1": 2,
                "bbox-2": 40,
                "bbox-3": 22,
            },
            {
                "frame": "001-0001",
                "mosaic_path": str(path),
                "equivalent_diameter_area": 200.0,
                "bbox-0": 50,
                "bbox-1": 70,
                "bbox-2": 130,
                "bbox-3": 150,
            },
            {
                "frame": "001-0001",
                "mosaic_path": str(path),
                "equivalent_diameter_area": 40.0,
                "bbox-0": 130,
                "bbox-1": 170,
                "bbox-2": 150,
                "bbox-3": 190,
            },
        ]
    )
    classified = classify_artifacts(
        particles,
        frame_roi_count_threshold=1_000,
        progress=lambda _: None,
    )
    assert bool(classified.loc[0, "artifact_edge"])
    assert bool(classified.loc[1, "artifact_reconstruction_texture"])
    assert bool(classified.loc[2, "artifact_keep"])


def test_image_and_plot_suite_smoke(tmp_path: Path) -> None:
    config, deployment, particles, frames = _synthetic_tables(tmp_path)
    profiles = build_profiles(particles, frames, config)
    selection = extract_ranked_particles(config, deployment, particles, progress=lambda _: None)
    plot_dir = config.figure_dir(deployment) / "plots"
    plot_profile_suite(
        profiles, particles, config.analysis, plot_dir, "Synthetic", "facet"
    )
    plot_largest_particle_images(
        particles, selection, config.analysis, plot_dir
    )
    plot_particle_size_solidity_images(
        particles, selection, config.analysis, plot_dir
    )
    assert (plot_dir / "mean_solidity_profiles_by_size_facet.png").exists()
    assert list(plot_dir.glob("largest_particle_images_by_depth_*.png"))
    assert list(plot_dir.glob("particle_size_vs_solidity_*.png"))
    assert list((config.figure_dir(deployment) / "particle_images").rglob("largest_top_4.png"))


def test_all_stage_runs_in_order(tmp_path: Path, monkeypatch) -> None:
    config, deployment, _, _ = _synthetic_tables(tmp_path)
    events: list[str] = []

    monkeypatch.setattr(
        workflow,
        "index_deployment",
        lambda *_args, **_kwargs: events.append("index"),
    )
    monkeypatch.setattr(
        workflow,
        "process_deployment",
        lambda *_args, **_kwargs: events.append("process"),
    )
    monkeypatch.setattr(
        workflow,
        "compile_deployment",
        lambda *_args, **_kwargs: events.append("compile"),
    )

    result = {
        "deployment": deployment,
        "particles": pd.DataFrame(),
        "frames": pd.DataFrame(),
        "profiles": {},
        "selection": pd.DataFrame(),
        "manifest": {},
    }
    monkeypatch.setattr(
        workflow,
        "analyze_deployment",
        lambda *_args, **_kwargs: events.append("analyze") or result,
    )
    monkeypatch.setattr(
        workflow,
        "compare_results",
        lambda *_args, **_kwargs: events.append("compare"),
    )

    workflow.run_stage(config, "all", [deployment])
    assert events == ["index", "process", "compile", "analyze", "compare"]


def test_ecotaxa_stage_backfills_existing_analysis(tmp_path: Path, monkeypatch) -> None:
    config, deployment, _, _ = _synthetic_tables(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(
        workflow,
        "export_existing_analysis",
        lambda *_args, **_kwargs: events.append("ecotaxa"),
    )
    workflow.run_stage(config, "ecotaxa", [deployment])
    assert events == ["ecotaxa"]


def test_processing_finishes_with_compilation_before_analysis(tmp_path: Path, monkeypatch) -> None:
    config, deployment, _, _ = _synthetic_tables(tmp_path)
    events = []
    monkeypatch.setattr(workflow, "process_deployment", lambda *_: events.append("frames"))
    monkeypatch.setattr(workflow, "compile_deployment", lambda *_: events.append("csv"))
    monkeypatch.setattr(workflow, "analyze_deployment", lambda *_: events.append("analysis"))

    workflow.run_stage(config, "process", [deployment])
    assert events == ["frames", "csv"]

    events.clear()
    workflow.run_stage(config, "compile", [deployment])
    assert events == ["csv"]


def test_compiled_processing_csv_preserves_empty_frame_volume(tmp_path: Path, monkeypatch) -> None:
    from holo_pipeline.processing import compilation

    config, deployment, particles, frames = _synthetic_tables(tmp_path)
    frames["timestamp"] = "2026-01-01T00:00:00Z"
    frames["raw_depth_m"] = [99.0, 1.8, 2.2]
    frames["depth_spike_corrected"] = [True, False, False]
    frames["depth_median_m"] = [1.2, 1.8, 2.2]
    frames["raw_path"] = frames["frame"].map(lambda name: str(deployment.raw_dir / f"{name}.pgm"))
    monkeypatch.setattr(compilation, "retained_frames", lambda *_: frames)
    output = config.frames_dir(deployment)
    output.mkdir(parents=True)
    # One populated frame, one successfully processed empty frame, and one unfinished frame.
    particles.iloc[:1].to_csv(output / "071-0001_roi_stats.csv", index=False)
    (output / "071-0002_roi_stats.csv").write_text("\n", encoding="utf-8")

    compiled, sampled = compilation.compile_deployment(config, deployment, progress=lambda _: None)

    summaries = config.summaries_dir(deployment)
    raw = pd.read_csv(summaries / "particles_compiled_downcast_raw.csv")
    saved_frames = pd.read_csv(summaries / "frames_processed_downcast.csv")
    assert len(raw) == len(compiled) == 1
    assert sampled["frame"].tolist() == ["071-0001", "071-0002"]
    assert saved_frames["frame"].tolist() == sampled["frame"].tolist()
    assert "artifact_keep" not in raw.columns
    assert raw.loc[0, "depth"] == raw.loc[0, "depth_m"] == 1.2
    assert raw.loc[0, "raw_depth_m"] == 99.0
    assert bool(raw.loc[0, "depth_spike_corrected"])
    assert not (summaries / "particles_compiled_downcast.csv").exists()
    profile = build_profiles(compiled, sampled, config)["number_concentration"]
    small = profile[profile["size_class"].eq("20-50")].iloc[0]
    assert np.isclose(small["value"], 1 / (2 * config.analysis.hologram_volume_l))


def test_existing_imports_resolve_to_numbered_steps() -> None:
    from holo_pipeline import metadata, holoview_processor, labeling
    from holo_pipeline.pre_processing import read_pgm_metadata as grouped_read

    assert metadata.read_pgm_metadata is grouped_read
    assert holoview_processor.APP_ROOT == Path(__file__).resolve().parents[1]
    assert labeling.build_labeling_dataset is build_labeling_dataset
    numbered = importlib.import_module("holo_pipeline.processing.02_reconstruct_holograms")
    assert numbered.process_one is holoview_processor.process_one


def test_depth_despiking_preserves_raw_values_and_uses_strict_threshold() -> None:
    group = pd.DataFrame({
        "timestamp": pd.date_range("2026-10-21", periods=7, freq="s", tz="UTC"),
        "frame_number": range(7),
        "frame": [f"072-{i:04d}" for i in range(7)],
        "depth_m": [5.0, 5.0, 7.0, 5.0, 8.0, 5.0, 5.0],
    })
    corrected = _mark_downcast(group, 1, depth_spike_threshold_m=2.0, depth_spike_window_frames=7)
    assert corrected["raw_depth_m"].tolist() == group["depth_m"].tolist()
    assert corrected["depth_m"].tolist() == [5, 5, 7, 5, 5, 5, 5]
    assert corrected["depth_spike_corrected"].tolist() == [False, False, False, False, True, False, False]
    assert corrected.loc[corrected["is_downcast"], "frame"].iloc[-1] == "072-0002"
    uncorrected = _mark_downcast(group, 1)
    assert uncorrected["depth_m"].tolist() == group["depth_m"].tolist()


def test_depth_despiking_prevents_clustered_upcast_spikes_moving_turnaround() -> None:
    depths = np.r_[np.arange(0, 10.5, 0.5), np.arange(10, 0, -0.5)]
    depths[27:30] += 50
    group = pd.DataFrame({
        "timestamp": pd.date_range("2026-10-21", periods=len(depths), freq="s", tz="UTC"),
        "frame_number": range(len(depths)),
        "frame": [f"072-{i:04d}" for i in range(len(depths))],
        "depth_m": depths,
    })
    corrected = _mark_downcast(group, 5, 2.0, 11)
    assert corrected.loc[27:29, "depth_spike_corrected"].all()
    assert corrected["smoothed_depth_m"].max() <= 10
    assert corrected["turnaround_sequence"].iloc[0] < 27


def test_cached_reindex_uses_original_sensor_depth_without_opening_pgms(tmp_path, monkeypatch) -> None:
    from holo_pipeline.pre_processing import metadata
    from holo_pipeline.config import FilterConfig

    raw = tmp_path / "raw"
    raw.mkdir()
    rows = []
    for number, depth in enumerate([10, 10, 80, 10, 10]):
        path = raw / f"072-{number:04d}.pgm"
        path.touch()
        rows.append({"raw_path": str(path.resolve()), "frame": path.stem,
                     "frame_number": number, "cast_id": "072", "depth_m": depth,
                     "timestamp": f"2026-10-21T00:00:0{number}Z", "metadata_error": ""})
    dep = DeploymentConfig(raw, "test", "site", "20261021", "1788")
    config = WorkflowConfig([dep], filters=FilterConfig(depth_spike_threshold_m=2,
        depth_spike_window_frames=5), processed_root=tmp_path / "processed",
        figure_root=tmp_path / "figures")

    def unexpected_read(*args):
        raise AssertionError("Cached reindex must not download or read PGMs")

    monkeypatch.setattr(metadata, "read_pgm_metadata", unexpected_read)
    first = metadata.index_deployment(config, dep, progress=lambda _: None, cached_metadata=pd.DataFrame(rows))
    second = metadata.index_deployment(config, dep, progress=lambda _: None, cached_metadata=first)
    assert first["depth_m"].tolist() == second["depth_m"].tolist() == [10] * 5
    assert second.loc[2, "raw_depth_m"] == 80
    assert len(pd.read_csv(config.summaries_dir(dep) / "depth_corrections.csv")) == 1


def test_manual_artifact_exclusion_preserves_detection_and_reason(tmp_path) -> None:
    from holo_pipeline.analysis import apply_manual_exclusions

    particles = pd.DataFrame({"frame": ["071-2332", "071-2332"], "roi_index": [9, 10]})
    path = tmp_path / "manual_artifact_exclusions.csv"
    pd.DataFrame([{"frame": "071-2332", "roi_index": 10, "reason": "bubble_like_concentric_rings"}]).to_csv(path, index=False)
    result = apply_manual_exclusions(particles, path, progress=lambda _: None)
    assert len(result) == len(particles)
    assert result["artifact_keep"].tolist() == [True, False]
    assert result["artifact_frame_burst"].tolist() == [False, False]
    assert result.loc[1, "artifact_manual_exclusion"]
    assert result.loc[1, "artifact_reason"] == "manual_review:bubble_like_concentric_rings"


def test_manual_artifact_review_rejects_an_unmatched_identity(tmp_path) -> None:
    from holo_pipeline.analysis import apply_manual_exclusions

    particles = pd.DataFrame({"frame": ["071-2332"], "roi_index": [10]})
    path = tmp_path / "manual_artifact_exclusions.csv"
    pd.DataFrame([{"frame": "071-2332", "roi_index": 99, "reason": "bubble"}]).to_csv(path, index=False)
    with pytest.raises(ValueError, match="exactly one detection"):
        apply_manual_exclusions(particles, path, progress=lambda _: None)


def test_analysis_can_refresh_complete_saved_measurements_without_frame_reads(tmp_path, monkeypatch) -> None:
    from holo_pipeline import analysis

    config, dep, particles, frames = _synthetic_tables(tmp_path)
    config.analysis.ecotaxa_export_enabled = False

    def unexpected_compile(*args):
        raise AssertionError("Refreshing complete saved tables must not re-read frame CSVs")

    monkeypatch.setattr(analysis, "compile_particles", unexpected_compile)
    monkeypatch.setattr(analysis, "extract_ranked_particles", lambda *args: pd.DataFrame())
    monkeypatch.setattr(analysis, "plot_profile_suite", lambda *args: None)
    monkeypatch.setattr(analysis, "plot_largest_particle_images", lambda *args: None)
    monkeypatch.setattr(analysis, "plot_particle_size_solidity_images", lambda *args: None)
    result = analysis.analyze_deployment(config, dep, progress=lambda _: None, compiled_tables=(particles, frames))
    assert result["manifest"]["n_particles"] == 4
    assert result["manifest"]["n_retained_frames"] == 3
    assert (config.summaries_dir(dep) / "analysis_run.json").exists()


def test_config_roundtrip_preserves_depth_correction_settings(tmp_path) -> None:
    from holo_pipeline.config import load_config, save_config

    config, _, _, _ = _synthetic_tables(tmp_path)
    config.filters.depth_spike_threshold_m = 2.0
    config.filters.depth_spike_window_frames = 11
    output = tmp_path / "workflow.json"
    save_config(config, output)
    assert load_config(output).filters == config.filters
    config.filters.depth_spike_threshold_m = None
    save_config(config, output)
    assert load_config(output).filters.depth_spike_threshold_m is None


def test_analysis_keeps_all_rois_despite_legacy_flags_and_manual_exclusions(tmp_path, monkeypatch) -> None:
    from holo_pipeline import analysis

    config, dep, particles, frames = _synthetic_tables(tmp_path)
    # Simulate a saved table and settings from an older, filtered analysis.
    config.analysis.artifact_filter_enabled = True
    particles["artifact_keep"] = [True, False, False, True]
    particles["artifact_flag"] = ~particles["artifact_keep"]
    particles["artifact_reason"] = ["", "sensor_edge", "frame_roi_burst", ""]
    frames["artifact_frame_excluded"] = [False, False, True]
    summaries = config.summaries_dir(dep)
    summaries.mkdir(parents=True)
    pd.DataFrame([{"frame": "071-0003", "roi_index": 3, "reason": "bubble"}]).to_csv(
        summaries / "manual_artifact_exclusions.csv", index=False
    )

    def no_artifact_review(*args, **kwargs):
        raise AssertionError("Routine analysis must not classify or reject artifacts")

    monkeypatch.setattr(analysis, "classify_artifacts", no_artifact_review)
    monkeypatch.setattr(analysis, "apply_manual_exclusions", no_artifact_review)
    monkeypatch.setattr(analysis, "extract_ranked_particles", lambda *args: pd.DataFrame())
    monkeypatch.setattr(analysis, "plot_profile_suite", lambda *args: None)
    monkeypatch.setattr(analysis, "plot_largest_particle_images", lambda *args: None)
    monkeypatch.setattr(analysis, "plot_particle_size_solidity_images", lambda *args: None)
    result = analysis.analyze_deployment(
        config, dep, progress=lambda _: None, compiled_tables=(particles, frames)
    )
    assert len(result["particles"]) == 4
    assert len(result["frames"]) == 3
    assert result["manifest"]["n_artifacts_removed"] == 0
    assert result["manifest"]["n_artifact_frames_removed"] == 0
    assert result["artifact_selection"].empty
    assert not any(name.startswith("artifact_") for name in result["particles"])
    assert not any(name.startswith("artifact_") for name in result["frames"])
    for name in ("particles_compiled_downcast.csv", "particles_compiled_downcast_all.csv"):
        assert len(pd.read_csv(summaries / name)) == 4
    assert not (summaries / "artifact_classification.csv").exists()
    assert not (config.figure_dir(dep) / "artifact_review").exists()
    export = result["ecotaxa_exports"]["071"]
    objects = pd.read_csv(export["tsv_path"], sep="\t", skiprows=[1])
    assert len(objects) == 4
    assert set(objects["object_analysis_status"]) == {"retained"}
    concentration = result["profiles"]["number_concentration"]
    assert concentration.groupby("depth_bin_center_m")["n_holograms"].first().sum() == 3


def test_old_config_cannot_reenable_artifact_exclusion() -> None:
    analysis = AnalysisConfig(artifact_filter_enabled=True)
    analysis.validate()
    assert analysis.artifact_filter_enabled is False


def test_r_analysis_runner_uses_packaged_script_and_selected_deployments(tmp_path, monkeypatch) -> None:
    config, deployment, _, _ = _synthetic_tables(tmp_path)
    calls = []
    monkeypatch.setattr(workflow.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    workflow._run_r_analysis(tmp_path / "workflow.json", [deployment], tmp_path / "Rscript")
    command, options = calls[0]
    assert command[1] == "--vanilla"
    assert Path(command[2]).is_file()
    assert command[-2:] == ["--only", deployment.key]
    assert options["check"] is True


def test_r_cli_analysis_does_not_run_python_plots(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace
    config, deployment, _, _ = _synthetic_tables(tmp_path)
    config.analysis.ecotaxa_export_enabled = False
    calls = []
    monkeypatch.setattr(workflow, "parse_args", lambda: SimpleNamespace(config=tmp_path / "config.json",
        only=[], stage="analyze", analysis_language="r", rscript=None))
    monkeypatch.setattr(workflow, "load_config", lambda _: config)
    compiled = []
    monkeypatch.setattr(workflow, "compile_deployment", lambda cfg, dep: compiled.append(dep))
    monkeypatch.setattr(workflow, "_run_r_analysis", lambda *args: calls.append(args))
    def no_python_analysis(*args):
        raise AssertionError("The R analysis engine must not invoke Python analysis")
    monkeypatch.setattr(workflow, "run_stage", no_python_analysis)
    assert workflow.main() == 0
    assert calls[0][1] == [deployment]
    assert compiled == [deployment]
