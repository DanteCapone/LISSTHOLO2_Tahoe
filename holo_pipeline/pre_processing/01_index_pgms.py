"""Step 01: index raw PGMs and select the usable downcast frames.

Input: deployment PGMs and selection settings.
Output: frame metadata, the downcast manifest, and turnaround QC figures."""

from __future__ import annotations

import json
import re
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from ..config import DeploymentConfig, WorkflowConfig
from .external_depth import attach_depth, depth_signature


Progress = Callable[[str], None]
INDEX_METHOD_VERSION = 2
FIELD_PATTERNS = {
    "depth_m": re.compile(r"Depth\s+([-+0-9.eE]+)\s*meters", re.IGNORECASE),
    "temperature_c": re.compile(
        r"Temperature\s+([-+0-9.eE]+)\s*&?deg", re.IGNORECASE
    ),
    "input_voltage_v": re.compile(
        r"Input voltage\s+([-+0-9.eE]+)\s*volts", re.IGNORECASE
    ),
    "camera_gain": re.compile(r"Camera gain\s+([-+0-9.eE]+)", re.IGNORECASE),
    "laser_power": re.compile(r"Laser power\s+([-+0-9.eE]+)", re.IGNORECASE),
}


def frame_parts(path: Path) -> tuple[str, int]:
    match = re.match(r"^(.*?)-(\d+)$", path.stem)
    if match:
        return match.group(1), int(match.group(2))
    return path.stem, -1


def pgm_files(
    raw_dir: Path, include_frame_prefixes: list[str] | None = None
) -> list[Path]:
    files = [path for path in raw_dir.rglob("*") if path.suffix.lower() == ".pgm"]
    if include_frame_prefixes is not None:
        allowed = set(include_frame_prefixes)
        files = [path for path in files if frame_parts(path)[0] in allowed]
    return sorted(files, key=lambda path: (*frame_parts(path), path.name.lower()))


def read_pgm_metadata(path: Path) -> dict[str, object]:
    """Read LISST metadata without materializing the approximately 2 MB image."""
    # 01.1 Read the header and metadata trailer without loading the image array.
    with path.open("rb") as handle:
        if handle.readline().strip() != b"P5":
            raise ValueError("not a binary P5 PGM")
        header = handle.readline().split()
        if len(header) == 3:
            width, height, bitdepth = map(int, header)
        elif len(header) == 2:
            width, height = map(int, header)
            bitdepth = int(handle.readline())
        else:
            raise ValueError("unrecognized PGM dimensions line")
        bytes_per_pixel = 1 if bitdepth <= 255 else 2
        handle.seek(width * height * bytes_per_pixel, 1)
        stamp_bytes = handle.read(4)
        if len(stamp_bytes) != 4:
            raise ValueError("missing embedded timestamp")
        epoch_seconds = struct.unpack("<i", stamp_bytes)[0]
        tail = handle.read().decode("latin1", errors="ignore").replace("\x00", "")

    prefix, frame_number = frame_parts(path)
    timestamp = datetime.fromtimestamp(epoch_seconds, tz=timezone.utc)
    if frame_number >= 0:
        timestamp += timedelta(microseconds=frame_number)
    values: dict[str, object] = {
        "raw_path": str(path.resolve()),
        "frame": path.stem,
        "cast_id": prefix,
        "frame_number": frame_number,
        "timestamp": timestamp.isoformat(),
        "width_px": width,
        "height_px": height,
        "bitdepth": bitdepth,
    }
    for name, pattern in FIELD_PATTERNS.items():
        match = pattern.search(tail)
        try:
            value = float(match.group(1)) if match else np.nan
        except ValueError:
            value = np.nan
        values[name] = value if np.isfinite(value) else np.nan
    return values


def _mark_downcast(
    group: pd.DataFrame,
    smoothing_frames: int,
    depth_spike_threshold_m: float | None = None,
    depth_spike_window_frames: int = 11,
) -> pd.DataFrame:
    group = group.sort_values(
        ["timestamp", "frame_number", "frame"], kind="mergesort"
    ).reset_index(drop=True)
    group["frame_sequence"] = np.arange(len(group), dtype=int)
    # Preserve sensor readings; replace only excursions strictly beyond the threshold.
    group["raw_depth_m"] = group["depth_m"]
    group["depth_median_m"] = group["raw_depth_m"].rolling(
        depth_spike_window_frames, center=True, min_periods=1
    ).median()
    group["depth_spike_deviation_m"] = group["raw_depth_m"] - group["depth_median_m"]
    group["depth_spike_corrected"] = False
    if depth_spike_threshold_m is not None:
        group["depth_spike_corrected"] = group["depth_spike_deviation_m"].abs().gt(
            depth_spike_threshold_m
        )
        group["depth_m"] = group["raw_depth_m"].mask(
            group["depth_spike_corrected"], group["depth_median_m"]
        )
    # 01.3 Smooth pressure noise and keep the descent through maximum depth.
    group["smoothed_depth_m"] = group["depth_m"].rolling(
        smoothing_frames, center=True, min_periods=1
    ).median()
    valid = group["smoothed_depth_m"].dropna()
    if valid.empty:
        group["turnaround_sequence"] = np.nan
        group["is_downcast"] = False
        return group
    turnaround_sequence = int(valid.idxmax())
    group["turnaround_sequence"] = turnaround_sequence
    group["is_downcast"] = group["frame_sequence"] <= turnaround_sequence
    return group


def _split_acquisition_sessions(group: pd.DataFrame) -> pd.DataFrame:
    """Split one filename prefix at gaps large relative to its sampling interval."""
    group = group.sort_values(
        ["timestamp", "frame_number", "frame"], kind="mergesort"
    ).copy()
    # 01.2 Separate instrument acquisition sessions before finding each turnaround.
    seconds = group["timestamp"].diff().dt.total_seconds()
    positive = seconds[(seconds > 0) & np.isfinite(seconds)]
    typical_seconds = float(positive.median()) if not positive.empty else 1.0
    # This scales to sampling frequency while still recognizing instrument-off
    # gaps for high-frequency casts. Sixty seconds is a conservative floor.
    gap_threshold_seconds = max(60.0, 20.0 * typical_seconds)
    session_number = seconds.gt(gap_threshold_seconds).cumsum().astype(int) + 1
    group["session_number"] = session_number
    group["session_gap_threshold_seconds"] = gap_threshold_seconds
    if session_number.max() > 1:
        group["cast_id"] = [
            f"{prefix}_s{session:02d}"
            for prefix, session in zip(group["frame_prefix"], session_number)
        ]
    else:
        group["cast_id"] = group["frame_prefix"]
    return group


def _save_turnaround_plots(
    table: pd.DataFrame,
    output_dir: Path,
    deployment_label: str,
    surface_exclusion_m: float,
) -> None:
    import matplotlib.pyplot as plt

    output_dir.mkdir(parents=True, exist_ok=True)
    valid = table[table["metadata_error"].eq("") & table["depth_m"].notna()].copy()
    for cast_id, cast in valid.groupby("cast_id", sort=True):
        cast = cast.sort_values("frame_sequence")
        downcast = cast[cast["is_downcast"]]
        if downcast.empty:
            continue
        turnaround = downcast.iloc[-1]
        selected = cast[cast["selected_for_processing"]]
        fig, axis = plt.subplots(figsize=(10, 4.8))
        axis.plot(
            cast["frame_sequence"], cast.get("raw_depth_m", cast["depth_m"]),
            color="#7F8C8D", linewidth=0.8, alpha=0.45, label="Raw depth",
        )
        axis.plot(
            cast["frame_sequence"], cast["smoothed_depth_m"],
            color="#0072B2", linewidth=2.0, label="Rolling-median depth",
        )
        axis.scatter(
            selected["frame_sequence"], selected["depth_m"],
            color="#009E73", s=13, alpha=0.7, label="Selected descent frames",
        )
        corrected = cast[cast.get("depth_spike_corrected", pd.Series(False, index=cast.index))]
        if not corrected.empty:
            axis.scatter(
                corrected["frame_sequence"], corrected["depth_m"],
                color="#E69F00", marker="x", s=20, label="Median-replaced depths",
            )
        axis.scatter(
            [turnaround["frame_sequence"]], [turnaround["depth_m"]],
            marker="*", color="#B2182B", edgecolor="black", linewidth=0.4,
            s=145, zorder=5, label="Turnaround",
        )
        axis.axhspan(
            0,
            surface_exclusion_m,
            color="#E69F00",
            alpha=0.08,
            label="Surface exclusion",
        )
        axis.invert_yaxis()
        axis.set_xlabel("Frame sequence within acquisition session")
        axis.set_ylabel("Depth (m)")
        axis.set_title(
            f"{deployment_label} / cast {cast_id}: descent selection",
            fontweight="bold",
        )
        axis.grid(alpha=0.2)
        axis.legend(fontsize=8, ncol=2)
        fig.tight_layout()
        safe_cast = re.sub(r"[^A-Za-z0-9._-]+", "_", str(cast_id))
        stem = output_dir / f"turnaround_selection_{safe_cast}"
        fig.savefig(stem.with_suffix(".png"), dpi=200, bbox_inches="tight")
        plt.close(fig)


def index_deployment(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
    *,
    cached_metadata: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Index all PGMs, exclude the surface, and retain each cast through max depth."""
    files = pgm_files(deployment.raw_dir, deployment.include_frame_prefixes)
    if not files:
        raise RuntimeError(f"No PGM files found below {deployment.raw_dir}")
    progress(f"Indexing {len(files):,} PGM files for {deployment.display_label}...")
    records: list[dict[str, object]] = []
    cached_rows = None
    if cached_metadata is not None:
        # Re-select from previously read sensor metadata without re-downloading PGMs.
        required = {"frame", "raw_path", "depth_m", "metadata_error", "timestamp"}
        if not required.issubset(cached_metadata.columns):
            raise ValueError(f"Cached metadata lacks: {sorted(required - set(cached_metadata))}")
        if cached_metadata["frame"].duplicated().any():
            raise ValueError("Cached metadata has duplicate frame identifiers")
        cached_rows = cached_metadata.set_index("frame", drop=False)
        if set(cached_rows.index) != {path.stem for path in files}:
            raise ValueError("Cached metadata does not match the current raw PGM inventory")
        progress("Re-selecting frames from saved raw-depth metadata; PGMs remain untouched.")
    for number, path in enumerate(files, start=1):
        try:
            if cached_rows is None:
                record = read_pgm_metadata(path)
                record["metadata_error"] = ""
            else:
                saved = cached_rows.loc[path.stem]
                if Path(saved["raw_path"]).resolve() != path.resolve():
                    raise ValueError(f"Cached source path differs for {path.stem}")
                keys = {"raw_path", "frame", "frame_number", "timestamp", "width_px",
                        "height_px", "bitdepth", "metadata_error", *FIELD_PATTERNS}
                record = {key: saved[key] for key in keys if key in saved.index}
                record["cast_id"], record["frame_number"] = frame_parts(path)
                record["depth_m"] = saved.get(
                    "embedded_depth_m", saved.get("raw_depth_m", saved["depth_m"])
                )
                record["metadata_error"] = (
                    "" if pd.isna(record["metadata_error"]) else record["metadata_error"]
                )
        except Exception as exc:  # preserve the audit row and continue scanning
            prefix, frame_number = frame_parts(path)
            record = {
                "raw_path": str(path.resolve()),
                "frame": path.stem,
                "cast_id": prefix,
                "frame_number": frame_number,
                "metadata_error": str(exc),
            }
        records.append(record)
        if number % 500 == 0:
            progress(f"  indexed {number:,}/{len(files):,}")

    table = pd.DataFrame(records)
    for column in ("depth_m", "temperature_c", "input_voltage_v"):
        table[column] = pd.to_numeric(table.get(column), errors="coerce")
    table["timestamp"] = pd.to_datetime(
        table.get("timestamp"), format="ISO8601", utc=True, errors="coerce"
    )
    table["frame_prefix"] = table["cast_id"]
    signature = depth_signature(deployment.external_depth)
    if deployment.external_depth is not None:
        attach_depth(table, deployment.external_depth)
        counts = table["depth_source"].value_counts()
        progress(
            f"Depth source: {counts.get('external', 0)} external, "
            f"{counts.get('embedded', 0)} embedded, "
            f"{counts.get('unmatched', 0)} unmatched (excluded)."
        )
        if not counts.get("external", 0) and counts.get("unmatched", 0):
            raise ValueError("No external depths matched. Check frame IDs or clock_offset_s.")
    valid = table[table["metadata_error"].eq("") & table["depth_m"].notna()].copy()
    invalid = table.loc[~table.index.isin(valid.index)].copy()
    if valid.empty:
        raise RuntimeError(
            "No PGM files had readable depth metadata. Check raw file access or "
            "configure external_depth.source_csv in the deployment."
        )
    session_tables = [
        _split_acquisition_sessions(group)
        for _, group in valid.groupby("frame_prefix", sort=True)
    ]
    valid = pd.concat(session_tables, ignore_index=True, sort=False)
    marked = pd.concat(
        [
            _mark_downcast(
                group,
                config.filters.turnaround_smoothing_frames,
                config.filters.depth_spike_threshold_m,
                config.filters.depth_spike_window_frames,
            )
            for _, group in valid.groupby("cast_id", sort=True)
        ],
        ignore_index=True,
        sort=False,
    )
    if not invalid.empty:
        invalid["session_number"] = np.nan
        invalid["session_gap_threshold_seconds"] = np.nan
        invalid["frame_sequence"] = np.nan
        invalid["smoothed_depth_m"] = np.nan
        invalid["turnaround_sequence"] = np.nan
        invalid["is_downcast"] = False
        invalid["raw_depth_m"] = invalid["depth_m"]
        invalid["depth_spike_corrected"] = False
        marked = pd.concat([marked, invalid], ignore_index=True, sort=False)

    # 01.4 Exclude the surface interval, where deployment and air artifacts occur.
    marked["surface_excluded"] = marked["depth_m"].le(
        config.filters.surface_exclusion_m
    ).fillna(True)
    marked["selected_for_processing"] = (
        marked["is_downcast"].fillna(False) & ~marked["surface_excluded"]
    )
    if deployment.external_depth is not None:
        # Preserve the instrument reading even when the logger supplies the profile.
        marked["raw_depth_m"] = marked["embedded_depth_m"]
    marked["system"] = deployment.system.lower()
    marked["site"] = deployment.site.lower()
    marked["deployment_date"] = deployment.date
    marked["deployment_id"] = deployment.deployment_id
    marked["deployment_key"] = deployment.key
    marked["deployment_label"] = deployment.display_label

    processed_dir = config.processed_dir(deployment)
    summaries_dir = config.summaries_dir(deployment)
    config.frames_dir(deployment).mkdir(parents=True, exist_ok=True)
    summaries_dir.mkdir(parents=True, exist_ok=True)
    config.figure_dir(deployment).mkdir(parents=True, exist_ok=True)
    # 01.5 Save every frame's selection decision and the QC/provenance products.
    metadata_path = summaries_dir / "frame_metadata.csv"
    selected_path = summaries_dir / "downcast_manifest.csv"
    marked.to_csv(metadata_path, index=False)
    marked.loc[marked["selected_for_processing"]].to_csv(selected_path, index=False)
    correction_columns = [
        "frame", "cast_id", "timestamp", "raw_depth_m", "depth_median_m",
        "depth_spike_deviation_m", "depth_m", "depth_spike_corrected",
        "is_downcast", "selected_for_processing",
    ]
    marked.loc[marked["depth_spike_corrected"], correction_columns].to_csv(
        summaries_dir / "depth_corrections.csv", index=False
    )

    turnarounds = []
    for cast_id, cast in marked[marked["metadata_error"].eq("")].groupby("cast_id"):
        downcast = cast[cast["is_downcast"]]
        if downcast.empty:
            continue
        row = downcast.sort_values("frame_sequence").iloc[-1]
        turnarounds.append(
            {
                "cast_id": cast_id,
                "turnaround_frame": row["frame"],
                "turnaround_timestamp": row["timestamp"],
                "turnaround_depth_m": row["depth_m"],
                "turnaround_raw_depth_m": row["raw_depth_m"],
                "turnaround_smoothed_depth_m": row["smoothed_depth_m"],
                "total_frames": int(len(cast)),
                "selected_downcast_frames": int(cast["selected_for_processing"].sum()),
                "depth_spikes_corrected": int(cast["depth_spike_corrected"].sum()),
            }
        )
    pd.DataFrame(turnarounds).to_csv(
        summaries_dir / "turnaround_summary.csv", index=False
    )
    _save_turnaround_plots(
        marked,
        config.figure_dir(deployment) / "quality_control",
        deployment.display_label,
        config.filters.surface_exclusion_m,
    )
    manifest = {
        "system": deployment.system.lower(),
        "site": deployment.site.lower(),
        "date": deployment.date,
        "deployment_id": deployment.deployment_id,
        "label": deployment.display_label,
        "raw_dir": str(deployment.raw_dir.resolve()),
        "processed_dir": str(processed_dir.resolve()),
        "frames_dir": str(config.frames_dir(deployment).resolve()),
        "summaries_dir": str(summaries_dir.resolve()),
        "figure_dir": str(config.figure_dir(deployment).resolve()),
        "surface_exclusion_m": config.filters.surface_exclusion_m,
        "turnaround_smoothing_frames": config.filters.turnaround_smoothing_frames,
        "depth_spike_threshold_m": config.filters.depth_spike_threshold_m,
        "depth_spike_window_frames": config.filters.depth_spike_window_frames,
        "depth_spikes_corrected": int(marked["depth_spike_corrected"].sum()),
        "index_method_version": INDEX_METHOD_VERSION,
        "pgm_count": len(files),
        "selected_frame_count": int(marked["selected_for_processing"].sum()),
        "metadata_error_count": int(marked["metadata_error"].ne("").sum()),
        "indexed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    index_settings = {
        "index_method_version": INDEX_METHOD_VERSION,
        "surface_exclusion_m": config.filters.surface_exclusion_m,
        "turnaround_smoothing_frames": config.filters.turnaround_smoothing_frames,
        "depth_spike_threshold_m": config.filters.depth_spike_threshold_m,
        "depth_spike_window_frames": config.filters.depth_spike_window_frames,
        "raw_dir": str(deployment.raw_dir.resolve()),
    }
    if signature is not None:
        manifest["external_depth"] = signature
        index_settings["external_depth"] = signature
    (summaries_dir / "index_settings.json").write_text(
        json.dumps(index_settings, indent=2) + "\n", encoding="utf-8"
    )
    (processed_dir / "deployment.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    progress(
        f"Selected {manifest['selected_frame_count']:,}/{len(files):,} frames "
        f"after >{config.filters.surface_exclusion_m:g} m and turnaround filters."
    )
    if manifest["metadata_error_count"]:
        progress(
            f"WARNING: {manifest['metadata_error_count']:,} PGM files could not be read. "
            "They may be Box online-only placeholders; HoloView processing will stop "
            "until they are available offline."
        )
    return marked


def load_or_index(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> pd.DataFrame:
    path = config.summaries_dir(deployment) / "frame_metadata.csv"
    if not path.exists():
        return index_deployment(config, deployment, progress)
    settings_manifest = config.summaries_dir(deployment) / "index_settings.json"
    deployment_manifest = config.processed_dir(deployment) / "deployment.json"
    try:
        manifest_path = settings_manifest if settings_manifest.exists() else deployment_manifest
        saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = {}
    settings_match = (
        saved.get("index_method_version") == INDEX_METHOD_VERSION
        and saved.get("external_depth") == depth_signature(deployment.external_depth)
        and saved.get("surface_exclusion_m") == config.filters.surface_exclusion_m
        and saved.get("turnaround_smoothing_frames")
        == config.filters.turnaround_smoothing_frames
        and saved.get("raw_dir") == str(deployment.raw_dir.resolve())
        and saved.get("depth_spike_threshold_m") == config.filters.depth_spike_threshold_m
        and (
            config.filters.depth_spike_threshold_m is None
            or saved.get("depth_spike_window_frames") == config.filters.depth_spike_window_frames
        )
    )
    if not settings_match:
        progress("Index settings changed or are from an older workflow; re-indexing PGMs.")
        return index_deployment(config, deployment, progress)
    table = pd.read_csv(path, low_memory=False)
    table["timestamp"] = pd.to_datetime(
        table["timestamp"], format="ISO8601", utc=True, errors="coerce"
    )
    if "metadata_error" in table:
        readable = table["metadata_error"].fillna("").eq("")
        if table.loc[readable, "timestamp"].isna().any():
            progress("Cached metadata is missing frame timestamps; re-indexing PGMs.")
            return index_deployment(config, deployment, progress)
    for column in ("selected_for_processing", "is_downcast", "surface_excluded", "depth_spike_corrected"):
        if column in table:
            table[column] = table[column].astype(str).str.lower().eq("true")
    return table
