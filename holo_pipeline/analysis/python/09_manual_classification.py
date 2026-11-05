"""Step 09 (optional): build an image library for manual classification.

Input: analyzed deployment tables and focused mosaics.
Output: particle crops, label folders, and a provenance manifest.
This step is optional and is not run by the standard analyze command."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable

import pandas as pd
from PIL import Image

from ...config import DeploymentConfig, WorkflowConfig, load_config, slug


LABEL_CATEGORIES = (
    "aggregate_100_200um",
    "aggregate_200_500um",
    "aggregate_gt500um",
    "phytoplankton",
    "copepod",
    "rotifer",
    "daphnia",
    "bosmina",
    "image_edge_artifact",
    "reconstruction_artifact",
    "other",
    "uncertain",
)
BBOX_COLUMNS = ("bbox-0", "bbox-1", "bbox-2", "bbox-3")


def _suggested_size_bin(size_um: float) -> str:
    if size_um <= 200:
        return "aggregate_100_200um"
    if size_um <= 500:
        return "aggregate_200_500um"
    return "aggregate_gt500um"


def _crop_box(
    row: pd.Series, image: Image.Image, padding_px: int
) -> tuple[int, int, int, int]:
    top = max(0, int(float(row["bbox-0"])) - padding_px)
    left = max(0, int(float(row["bbox-1"])) - padding_px)
    bottom = min(image.height, int(float(row["bbox-2"])) + padding_px)
    right = min(image.width, int(float(row["bbox-3"])) + padding_px)
    if bottom <= top or right <= left:
        raise ValueError("invalid particle bounding box")
    return left, top, right, bottom


def _image_name(deployment: DeploymentConfig, row: pd.Series) -> str:
    cast = slug(str(row.get("cast_id", "cast")))
    frame = slug(str(row["frame"]))
    roi = int(row["roi_index"])
    size_um = float(row["equivalent_diameter_area"])
    return (
        f"{deployment.key}__{cast}__{frame}__r{roi:05d}__"
        f"{size_um:07.1f}um.png"
    )


def _readme_text(threshold_um: float, deployments: Iterable[DeploymentConfig]) -> str:
    sources = "\n".join(
        f"- `{item.key}`: {item.display_label}" for item in deployments
    )
    categories = "\n".join(f"- `{name}`" for name in LABEL_CATEGORIES)
    return f"""# HOLO >{threshold_um:g} um manual-classification set

This folder combines focused HoloView crops across casts. Source identity is
preserved in every filename and in `manifest.csv`.

## Sources

{sources}

## Labeling workflow

1. Open `to_classify/` and inspect an image.
2. Move it into the appropriate folder below `labels/`.
3. Use `uncertain/` rather than forcing an ambiguous label.

The aggregate folders are size-aware suggestions, not automatic biological
labels. A crop may be moved to a biological or artifact class regardless of
its size. Automated artifact flags are included in the manifest only as review
metadata; they did not exclude images from this set.

## Label folders

{categories}

## Manifest fields

- `image_name`: unique crop filename;
- source deployment, cast, frame, and ROI fields: traceability to HoloView;
- `equivalent_diameter_area`: HoloView equivalent diameter in um;
- `suggested_size_bin`: aggregate bin based only on measured diameter;
- `artifact_*`: automated QC results for comparison with manual labels;
- `source_mosaic_path` and bounding-box fields: reproducible crop provenance.
"""


# 09.1 Collect detections above the requested size, retaining their source identities.
def build_labeling_dataset(
    config: WorkflowConfig,
    output_dir: Path,
    threshold_um: float = 100.0,
    padding_px: int = 20,
    progress=print,
) -> pd.DataFrame:
    """Crop every detection above the threshold without dropping artifacts."""
    output_dir = output_dir.resolve()
    queue_dir = output_dir / "to_classify"
    labels_dir = output_dir / "labels"
    queue_dir.mkdir(parents=True, exist_ok=True)
    for category in LABEL_CATEGORIES:
        (labels_dir / category).mkdir(parents=True, exist_ok=True)

    manifest_rows: list[dict[str, object]] = []
    for deployment in config.deployments:
        source_csv = (
            config.summaries_dir(deployment) / "particles_compiled_downcast_all.csv"
        )
        if not source_csv.exists():
            raise FileNotFoundError(
                f"Missing complete particle table for {deployment.display_label}: "
                f"{source_csv}. Run the analyze stage first."
            )
        particles = pd.read_csv(source_csv, low_memory=False)
        required = {
            "frame",
            "roi_index",
            "mosaic_path",
            "equivalent_diameter_area",
            *BBOX_COLUMNS,
        }
        missing = required - set(particles.columns)
        if missing:
            raise ValueError(f"{source_csv} lacks columns: {sorted(missing)}")
        particles["equivalent_diameter_area"] = pd.to_numeric(
            particles["equivalent_diameter_area"], errors="coerce"
        )
        selected = particles[
            particles["equivalent_diameter_area"] > float(threshold_um)
        ].copy()
        selected = selected.sort_values(
            ["frame", "roi_index"], kind="mergesort"
        )

        open_path: Path | None = None
        image: Image.Image | None = None
        written = 0
        try:
            for _, row in selected.iterrows():
                mosaic_path = Path(str(row["mosaic_path"]))
                if mosaic_path != open_path:
                    if image is not None:
                        image.close()
                    image = Image.open(mosaic_path) if mosaic_path.exists() else None
                    open_path = mosaic_path
                image_name = _image_name(deployment, row)
                output_path = queue_dir / image_name
                crop_status = "complete"
                if image is None:
                    crop_status = "mosaic_missing"
                else:
                    try:
                        crop = image.crop(_crop_box(row, image, padding_px)).convert("L")
                        crop.save(output_path)
                        written += 1
                    except (OSError, TypeError, ValueError) as exc:
                        crop_status = f"error: {exc}"

                record = {
                    "image_name": image_name,
                    "crop_status": crop_status,
                    "deployment_key": deployment.key,
                    "deployment_label": deployment.display_label,
                    "deployment_date": deployment.date,
                    "deployment_id": deployment.deployment_id,
                    "cast_id": row.get("cast_id", ""),
                    "frame": row["frame"],
                    "roi_index": int(row["roi_index"]),
                    "depth_m": row.get("depth_m", ""),
                    "equivalent_diameter_area": row["equivalent_diameter_area"],
                    "suggested_size_bin": _suggested_size_bin(
                        float(row["equivalent_diameter_area"])
                    ),
                    "manual_label": "",
                    "source_mosaic_path": str(mosaic_path),
                    "crop_path": str(output_path),
                }
                for column in (*BBOX_COLUMNS, "artifact_flag", "artifact_reason"):
                    record[column] = row.get(column, "")
                manifest_rows.append(record)
        finally:
            if image is not None:
                image.close()
        progress(
            f"{deployment.display_label}: wrote {written:,}/{len(selected):,} "
            f">{threshold_um:g} um crops."
        )

    manifest = pd.DataFrame(manifest_rows)
    manifest.to_csv(output_dir / "manifest.csv", index=False)
    (output_dir / "README.md").write_text(
        _readme_text(threshold_um, config.deployments), encoding="utf-8"
    )
    progress(f"Manual-labeling dataset ready: {len(manifest):,} rows -> {output_dir}")
    return manifest


# 09.2 Read the configuration and create the review library requested on the CLI.
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Workflow JSON used for the casts")
    parser.add_argument("output_dir", type=Path, help="Composite labeling folder")
    parser.add_argument("--threshold-um", type=float, default=100.0)
    parser.add_argument("--padding-px", type=int, default=20)
    args = parser.parse_args()
    build_labeling_dataset(
        load_config(args.config),
        args.output_dir,
        threshold_um=args.threshold_um,
        padding_px=args.padding_px,
    )


if __name__ == "__main__":
    main()
