"""Step 10: assemble EcoTaxa images, metadata, and upload archives.

Input: complete analyzed detections, QC status, and focused mosaics.
Output: cast-level grayscale ROI PNGs, typed metadata TSVs, export logs, and ZIPs.
Export packages include retained and artifact-filtered detections."""

from __future__ import annotations

import importlib.metadata
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from PIL import Image

from ..config import DeploymentConfig, WorkflowConfig, slug


Progress = Callable[[str], None]
BBOX_COLUMNS = ("bbox-0", "bbox-1", "bbox-2", "bbox-3")
FEATURE_COLUMNS = (
    "area",
    "area_convex",
    "area_filled",
    "axis_major_length",
    "axis_minor_length",
    "eccentricity",
    "equivalent_diameter_area",
    "orientation",
    "intensity_mean",
    "intensity_std",
    "perimeter",
    "perimeter_crofton",
    "solidity",
)
TEXT_COLUMNS = {
    "img_file_name",
    "object_id",
    "object_source_frame",
    "object_size_class",
    "object_analysis_status",
    "object_artifact_reason",
    "sample_id",
    "sample_station",
    "sample_cast",
    "sample_date",
    "acq_id",
    "acq_instrument",
    "process_id",
    "process_software",
    "process_script_version",
}
ARTIFACT_NUMERIC_COLUMNS = (
    "artifact_frame_roi_count",
    "artifact_frame_threshold_used",
    "artifact_edge",
    "artifact_frame_burst",
    "artifact_reconstruction_texture",
    "artifact_manual_exclusion",
    "artifact_flag",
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
)
WINDOWS_OFFLINE_FLAGS = 0x1000 | 0x40000 | 0x400000


@lru_cache(maxsize=1)
def _pipeline_version() -> str:
    try:
        return importlib.metadata.version("lisst-holo-pipeline")
    except importlib.metadata.PackageNotFoundError:
        return "development"


def _crop_box(
    row: pd.Series,
    image: Image.Image,
    padding_px: int,
) -> tuple[int, int, int, int]:
    top = max(0, int(float(row["bbox-0"])) - padding_px)
    left = max(0, int(float(row["bbox-1"])) - padding_px)
    bottom = min(image.height, int(float(row["bbox-2"])) + padding_px)
    right = min(image.width, int(float(row["bbox-3"])) + padding_px)
    if bottom <= top or right <= left:
        raise ValueError("invalid ROI bounding box")
    return left, top, right, bottom


def _object_timestamp(row: pd.Series, deployment: DeploymentConfig) -> tuple[str, str]:
    for column in ("frame_timestamp", "timestamp"):
        value = row.get(column)
        if value is None or pd.isna(value) or str(value).strip() == "":
            continue
        timestamp = pd.to_datetime(value, errors="coerce", utc=True)
        if not pd.isna(timestamp):
            return timestamp.strftime("%Y%m%d"), timestamp.strftime("%H%M%S")
    return deployment.date, ""


def _number(row: pd.Series, column: str) -> float:
    try:
        value = float(row.get(column))
    except (TypeError, ValueError):
        return np.nan
    return value if np.isfinite(value) else np.nan


# 10.1 Build each object's acquisition, sample, measurement, and artifact metadata.
def _metadata_row(
    row: pd.Series,
    deployment: DeploymentConfig,
    object_id: str,
    image_name: str,
) -> dict[str, object]:
    object_date, object_time = _object_timestamp(row, deployment)
    cast_id = str(row["cast_id"])
    frame = str(row["frame"])
    artifact_keep = row.get("artifact_keep")
    if artifact_keep is None or pd.isna(artifact_keep):
        analysis_status = "not_classified"
    else:
        analysis_status = "retained" if bool(artifact_keep) else "artifact_filtered"
    artifact_reason = row.get("artifact_reason", "")
    if artifact_reason is None or pd.isna(artifact_reason):
        artifact_reason = ""
    metadata: dict[str, object] = {
        "img_file_name": image_name,
        "img_rank": 0,
        "object_id": object_id,
        "object_date": object_date,
        "object_time": object_time,
        "object_depth_min": _number(row, "depth_m"),
        "object_depth_max": _number(row, "depth_m"),
        "object_depth_raw_m": _number(row, "raw_depth_m"),
        "object_depth_median_m": _number(row, "depth_median_m"),
        "object_depth_spike_corrected": _number(row, "depth_spike_corrected"),
        "object_temperature_c": _number(row, "temperature_c"),
        "object_source_frame": frame,
        "object_source_roi_index": int(row["roi_index"]),
        "object_size_class": str(row.get("size_class", "")),
        "object_analysis_status": analysis_status,
        "object_artifact_reason": str(artifact_reason),
        "sample_id": f"{deployment.key}__{slug(cast_id)}",
        "sample_station": deployment.site,
        "sample_cast": cast_id,
        "sample_date": deployment.date,
        "acq_id": f"{deployment.key}__{slug(cast_id)}__{slug(frame)}",
        "acq_instrument": "LISST-Holo",
        "process_id": f"{deployment.key}__holoview_0p5mm",
        "process_software": "HoloView / lisst-holo-pipeline",
        "process_script_version": _pipeline_version(),
    }
    for column in FEATURE_COLUMNS:
        metadata[f"object_{column}"] = _number(row, column)
    for column in BBOX_COLUMNS:
        metadata[f"object_{column.replace('-', '_')}_px"] = _number(row, column)
    for column in ARTIFACT_NUMERIC_COLUMNS:
        metadata[f"object_{column}"] = _number(row, column)
    return metadata


# 10.2 Write EcoTaxa column names and type codes before the object records.
def _write_ecotaxa_tsv(table: pd.DataFrame, output: Path) -> None:
    type_row = {
        column: "[t]" if column in TEXT_COLUMNS else "[f]"
        for column in table.columns
    }
    contents = pd.concat([pd.DataFrame([type_row]), table], ignore_index=True)
    contents.to_csv(output, sep="\t", index=False, encoding="utf-8", lineterminator="\n")


# 10.3 Bundle the TSV and its referenced images at the same ZIP archive level.
def _write_archive(
    cast_dir: Path,
    tsv_path: Path,
    image_paths: list[Path],
) -> Path:
    archive = cast_dir / f"{tsv_path.stem}.zip"
    temporary = archive.with_suffix(".zip.tmp")
    with zipfile.ZipFile(
        temporary,
        mode="w",
        compression=zipfile.ZIP_STORED,
        allowZip64=True,
    ) as bundle:
        bundle.write(tsv_path, arcname=tsv_path.name)
        for image_path in image_paths:
            bundle.write(image_path, arcname=image_path.name)
    temporary.replace(archive)
    return archive


def _offline_cloud_files(paths: pd.Series) -> list[Path]:
    offline: list[Path] = []
    for value in paths.dropna().astype(str).unique():
        path = Path(value)
        if not path.exists():
            continue
        try:
            attributes = getattr(path.stat(), "st_file_attributes", 0)
        except OSError:
            continue
        if attributes & WINDOWS_OFFLINE_FLAGS:
            offline.append(path)
    return offline


# 10.4 Crop every detection from its focused mosaic and record any export failure.
def export_ecotaxa_rois(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    particles: pd.DataFrame,
    progress: Progress = print,
) -> dict[str, dict[str, object]]:
    """Crop every supplied ROI and create one EcoTaxa package per cast."""
    required = {
        "cast_id",
        "frame",
        "roi_index",
        "mosaic_path",
        *BBOX_COLUMNS,
    }
    missing = required - set(particles.columns)
    if missing:
        raise ValueError(f"Particle table lacks EcoTaxa export columns: {sorted(missing)}")

    offline = _offline_cloud_files(particles["mosaic_path"])
    if offline:
        frames_dir = config.frames_dir(deployment)
        raise RuntimeError(
            f"{len(offline):,} focused mosaic files are cloud placeholders. "
            f"Make {frames_dir} available offline, then rerun the EcoTaxa stage."
        )

    export_root = config.ecotaxa_dir(deployment)
    export_root.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, object]] = {}
    ordered = particles.sort_values(
        ["cast_id", "frame", "roi_index"], kind="mergesort"
    )
    for cast_id, cast_rows in ordered.groupby("cast_id", sort=False):
        cast_name = slug(str(cast_id))
        cast_dir = export_root / cast_name
        cast_dir.mkdir(parents=True, exist_ok=True)
        metadata_rows: list[dict[str, object]] = []
        status_rows: list[dict[str, object]] = []
        image_paths: list[Path] = []
        total = len(cast_rows)
        for mosaic_value, frame_rows in cast_rows.groupby("mosaic_path", sort=False):
            mosaic_path = Path(str(mosaic_value))
            if not mosaic_path.exists():
                for _, row in frame_rows.iterrows():
                    status_rows.append(
                        {
                            "frame": row["frame"],
                            "roi_index": int(row["roi_index"]),
                            "status": "mosaic_missing",
                            "image_path": "",
                        }
                    )
                continue
            try:
                with Image.open(mosaic_path) as source:
                    for _, row in frame_rows.iterrows():
                        frame = str(row["frame"])
                        roi_index = int(row["roi_index"])
                        object_id = (
                            f"{deployment.key}__{cast_name}__{slug(frame)}__"
                            f"r{roi_index:05d}"
                        )
                        image_name = f"{object_id}.png"
                        image_path = cast_dir / image_name
                        try:
                            if not image_path.exists():
                                crop = source.crop(
                                    _crop_box(
                                        row,
                                        source,
                                        config.analysis.ecotaxa_crop_padding_px,
                                    )
                                ).convert("L")
                                crop.save(image_path, compress_level=1)
                            metadata_rows.append(
                                _metadata_row(
                                    row,
                                    deployment,
                                    object_id,
                                    image_name,
                                )
                            )
                            image_paths.append(image_path)
                            status = "complete"
                        except (OSError, TypeError, ValueError) as exc:
                            status = f"error: {exc}"
                        status_rows.append(
                            {
                                "frame": frame,
                                "roi_index": roi_index,
                                "status": status,
                                "image_path": str(image_path),
                            }
                        )
            except OSError as exc:
                for _, row in frame_rows.iterrows():
                    status_rows.append(
                        {
                            "frame": row["frame"],
                            "roi_index": int(row["roi_index"]),
                            "status": f"mosaic_error: {exc}",
                            "image_path": "",
                        }
                    )
            if len(status_rows) % 1000 < len(frame_rows):
                progress(
                    f"EcoTaxa {deployment.display_label} cast {cast_id}: "
                    f"{len(status_rows):,}/{total:,} ROI rows examined."
                )

        table = pd.DataFrame(metadata_rows)
        tsv_path = cast_dir / f"ecotaxa_{deployment.key}__{cast_name}.tsv"
        if table.empty:
            table = pd.DataFrame(columns=["img_file_name", "img_rank", "object_id"])
        _write_ecotaxa_tsv(table, tsv_path)
        status = pd.DataFrame(status_rows)
        status.to_csv(cast_dir / "export_status.csv", index=False)
        archive: Path | None = None
        if config.analysis.ecotaxa_make_zip:
            archive = _write_archive(cast_dir, tsv_path, image_paths)
        results[str(cast_id)] = {
            "cast_dir": str(cast_dir.resolve()),
            "tsv_path": str(tsv_path.resolve()),
            "archive_path": str(archive.resolve()) if archive else None,
            "n_objects": int(len(table)),
            "n_failed": int(len(status) - len(table)),
        }
        progress(
            f"EcoTaxa {deployment.display_label} cast {cast_id}: "
            f"{len(table):,}/{total:,} ROI images ready -> {cast_dir}"
        )
    return results


def export_existing_analysis(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> dict[str, dict[str, object]]:
    """Export every detection from a prior analysis without rerunning plots."""
    # Use the public package export so callers can substitute the export handler.
    from . import export_ecotaxa_rois
    summaries = config.summaries_dir(deployment)
    all_particles_path = summaries / "particles_compiled_downcast_all.csv"
    retained_particles_path = (
        summaries / "particles_compiled_downcast.csv"
    )
    particles_path = (
        all_particles_path if all_particles_path.exists() else retained_particles_path
    )
    if not particles_path.exists():
        raise FileNotFoundError(
            f"Compiled particle table is missing: {particles_path}. "
            "Run the analyze stage first."
        )
    if particles_path == retained_particles_path:
        progress(
            f"WARNING: complete ROI table is unavailable for {deployment.display_label}; "
            "exporting the retained analysis detections only."
        )
    else:
        progress(
            f"EcoTaxa {deployment.display_label}: exporting all detections from "
            f"{particles_path.name}."
        )
    particles = pd.read_csv(particles_path, low_memory=False)
    return export_ecotaxa_rois(config, deployment, particles, progress)
