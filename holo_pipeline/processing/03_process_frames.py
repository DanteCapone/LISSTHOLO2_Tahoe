"""Step 03: process the selected frames serially and record resumable progress.

Input: the Step 01 manifest and raw PGMs.
Output: per-frame ROI tables, focused mosaics, and processing_status.csv.
The workflow follows this frame stage with Step 04 to compile the CSVs."""

from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from ..config import DeploymentConfig, WorkflowConfig
from ..pre_processing import load_or_index


Progress = Callable[[str], None]


def _dehydrate_box_file(path: Path) -> None:
    """Return a processed Cloud Files placeholder to online-only on Windows."""
    if os.name != "nt" or not path.exists():
        return
    subprocess.run(
        ["attrib", "-P", "+U", str(path)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _processor():
    """Import heavy HoloView dependencies only for the processing stage."""
    from . import process_one, rolling_background

    return process_one, rolling_background


def process_deployment(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    progress: Progress = print,
) -> pd.DataFrame:
    """Process only surface-filtered frames from the descent through turnaround."""
    process_one, rolling_background = _processor()
    indexed = load_or_index(config, deployment, progress)
    metadata_errors = indexed["metadata_error"].fillna("").ne("")
    if metadata_errors.any() and not config.processing.allow_metadata_errors:
        raise RuntimeError(
            f"{int(metadata_errors.sum()):,} PGM files have unreadable metadata. "
            "Make the raw deployment available offline in Box, rerun Index PGMs, "
            "and then process. Set allow_metadata_errors only for an intentional "
            "partial-cast test."
        )
    # 03.1 Use the indexed downcast selection and stop if metadata is unreadable.
    selected = indexed[indexed["selected_for_processing"]].copy()
    selected = selected.sort_values(["cast_id", "frame_sequence"], kind="mergesort")
    if selected.empty:
        raise RuntimeError(f"No frames selected for {deployment.display_label}")
    frames_dir = config.frames_dir(deployment)
    frames_dir.mkdir(parents=True, exist_ok=True)

    # 03.2 Keep background windows within the same acquisition session.
    all_groups: dict[str, list[Path]] = {}
    usable = indexed[indexed["metadata_error"].fillna("").eq("")]
    for cast_id, group in usable.groupby("cast_id", sort=False):
        ordered = group.sort_values("frame_sequence")
        all_groups[str(cast_id)] = [Path(value) for value in ordered["raw_path"]]

    log_path = config.summaries_dir(deployment) / "processing_status.csv"
    old_status: dict[str, dict[str, object]] = {}
    if log_path.exists():
        try:
            previous = pd.read_csv(log_path)
            old_status = {
                str(row["frame"]): row.to_dict() for _, row in previous.iterrows()
            }
        except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError):
            pass

    # 03.3 Resume at missing frame outputs unless overwrite was explicitly enabled.
    pending_rows = []
    for _, row in selected.iterrows():
        stats_path = frames_dir / f"{row['frame']}_roi_stats.csv"
        if stats_path.exists() and not config.processing.overwrite:
            old_status.setdefault(
                str(row["frame"]),
                {
                    "frame": row["frame"],
                    "raw_path": row["raw_path"],
                    "depth_m": row["depth_m"],
                    "status": "complete",
                    "outcome": "existing 0.5 mm output",
                    "error": "",
                },
            )
            continue
        pending_rows.append(row)
    if config.processing.max_frames is not None:
        pending_rows = pending_rows[: config.processing.max_frames]
    progress(
        f"{deployment.display_label}: {len(selected):,} selected; "
        f"{len(pending_rows):,} pending HoloView frames."
    )

    # 03.4 Reconstruct one frame at a time and checkpoint its success or failure.
    status = old_status.copy()
    for number, row in enumerate(pending_rows, start=1):
        raw_path = Path(row["raw_path"])
        group = all_groups[str(row["cast_id"])]
        try:
            source_index = group.index(raw_path)
        except ValueError as exc:
            raise RuntimeError(f"Frame is missing from its cast group: {raw_path}") from exc
        background = rolling_background(group, source_index)
        started = time.perf_counter()
        record = {
            "frame": row["frame"],
            "raw_path": str(raw_path),
            "depth_m": row["depth_m"],
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        try:
            outcome = process_one(
                raw_path,
                background,
                frames_dir,
                config.processing.min_z_mm,
                config.processing.max_z_mm,
                config.processing.step_z_mm,
                config.filters.surface_exclusion_m,
                config.processing.fft_workers,
                depth_override_m=float(row["depth_m"]),
                external_depth=deployment.external_depth is not None,
            )
            record["status"] = "complete"
            record["outcome"] = outcome
            record["error"] = ""
        except Exception as exc:
            record["status"] = "error"
            record["outcome"] = ""
            record["error"] = repr(exc)
            status[str(row["frame"])] = record
            pd.DataFrame(status.values()).to_csv(log_path, index=False)
            progress(f"[{number}/{len(pending_rows)}] {raw_path.name}: ERROR {exc}")
            raise
        record["elapsed_seconds"] = time.perf_counter() - started
        status[str(row["frame"])] = record
        pd.DataFrame(status.values()).to_csv(log_path, index=False)
        progress(
            f"[{number}/{len(pending_rows)}] {raw_path.name}: {record['outcome']} "
            f"({record['elapsed_seconds']:.1f} s)"
        )
        # 03.5 Release Box cache only after a frame leaves the background window.
        if config.processing.dehydrate_raw_after_processing:
            expired_index = source_index - 5
            if expired_index >= 0:
                _dehydrate_box_file(group[expired_index])
    if config.processing.dehydrate_raw_after_processing:
        for group in all_groups.values():
            for raw_path in group:
                _dehydrate_box_file(raw_path)
    if not status:
        status = {
            str(row["frame"]): {
                "frame": row["frame"],
                "status": "existing",
                "raw_path": row["raw_path"],
                "depth_m": row["depth_m"],
            }
            for _, row in selected.iterrows()
            if (frames_dir / f"{row['frame']}_roi_stats.csv").exists()
        }
    result = pd.DataFrame(status.values())
    if not result.empty:
        result.to_csv(log_path, index=False)
    return result
