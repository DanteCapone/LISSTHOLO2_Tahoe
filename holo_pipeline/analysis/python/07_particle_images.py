"""Step 07: crop ranked particle images and assemble contact sheets.

Input: retained particle measurements and focused frame mosaics.
Output: up to 50 largest particle crops per cast, a selection CSV, and contact sheets."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

import pandas as pd
from PIL import Image, ImageDraw, ImageFont, ImageOps

from ...config import DeploymentConfig, WorkflowConfig, slug


Progress = Callable[[str], None]
BBOX_COLUMNS = ("bbox-0", "bbox-1", "bbox-2", "bbox-3")


def _crop_box(row: pd.Series, image: Image.Image, pad: int) -> tuple[int, int, int, int]:
    top = max(0, int(float(row["bbox-0"])) - pad)
    left = max(0, int(float(row["bbox-1"])) - pad)
    bottom = min(image.height, int(float(row["bbox-2"])) + pad)
    right = min(image.width, int(float(row["bbox-3"])) + pad)
    if bottom <= top or right <= left:
        raise ValueError("invalid particle bounding box")
    return left, top, right, bottom


def contact_sheet(
    rows: pd.DataFrame,
    output: Path,
    columns: int = 5,
    tile_size: int = 210,
) -> None:
    usable = rows[rows["crop_status"].eq("complete")].sort_values("rank")
    if usable.empty:
        return
    label_height = 45
    nrows = math.ceil(len(usable) / columns)
    sheet = Image.new(
        "RGB", (columns * tile_size, nrows * (tile_size + label_height)), "white"
    )
    font = ImageFont.load_default()
    for index, (_, row) in enumerate(usable.iterrows()):
        with Image.open(row["crop_path"]) as source:
            crop = source.convert("RGB")
        fitted = ImageOps.contain(
            crop, (tile_size - 10, tile_size - 10), Image.Resampling.LANCZOS
        )
        tile = Image.new("RGB", (tile_size, tile_size + label_height), "white")
        tile.paste(
            fitted,
            ((tile_size - fitted.width) // 2, label_height + (tile_size - fitted.height) // 2),
        )
        draw = ImageDraw.Draw(tile)
        draw.text(
            (5, 4),
            f"#{int(row['rank']):02d} {row['frame']} r{int(row['roi_index'])}",
            fill="black",
            font=font,
        )
        draw.text(
            (5, 21),
            f"{row['equivalent_diameter_area']:.0f} um, depth {row['depth_m']:.1f} m",
            fill="black",
            font=font,
        )
        sheet.paste(
            tile,
            ((index % columns) * tile_size, (index // columns) * (tile_size + label_height)),
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output)


def extract_ranked_particles(
    config: WorkflowConfig,
    deployment: DeploymentConfig,
    particles: pd.DataFrame,
    progress: Progress = print,
    pad_px: int = 20,
    image_root_name: str = "particle_images",
) -> pd.DataFrame:
    """Crop the largest particles (up to 50 per cast) and create contact sheets."""
    required = {"equivalent_diameter_area", "roi_index", "mosaic_path", *BBOX_COLUMNS}
    missing = required - set(particles.columns)
    if missing:
        raise ValueError(f"Particle table lacks crop columns: {sorted(missing)}")
    top_n = min(config.analysis.top_mosaic_n, 50)
    # 07.1 Rank particles by measured diameter separately for each cast.
    selected = (
        particles.sort_values(
            ["series_key", "equivalent_diameter_area", "solidity", "frame", "roi_index"],
            ascending=[True, False, False, True, True],
            kind="mergesort",
        )
        .groupby("series_key", group_keys=False)
        .head(top_n)
        .copy()
    )
    selected["rank"] = selected.groupby("series_key").cumcount() + 1
    image_root = config.figure_dir(deployment) / slug(image_root_name)
    rows: list[pd.Series] = []
    open_mosaic: Path | None = None
    image: Image.Image | None = None
    try:
        for _, row in selected.iterrows():
            row = row.copy()
            mosaic_path = Path(row["mosaic_path"])
            series_dir = image_root / slug(str(row["series_key"]))
            output = series_dir / "rois" / (
                f"largest_{int(row['rank']):03d}_{row['frame']}_"
                f"r{int(row['roi_index']):04d}.png"
            )
            row["crop_path"] = str(output.resolve())
            if not mosaic_path.exists():
                row["crop_status"] = "mosaic_missing"
                rows.append(row)
                continue
            try:
                if open_mosaic != mosaic_path:
                    if image is not None:
                        image.close()
                    image = Image.open(mosaic_path)
                    open_mosaic = mosaic_path
                assert image is not None
                # 07.2 Crop the existing focused mosaic with context around the particle.
                crop = image.crop(_crop_box(row, image, pad_px)).convert("RGB")
                output.parent.mkdir(parents=True, exist_ok=True)
                crop.save(output)
                row["crop_status"] = "complete"
            except (OSError, TypeError, ValueError) as exc:
                row["crop_status"] = f"error: {exc}"
            rows.append(row)
    finally:
        if image is not None:
            image.close()

    # 07.3 Record crop outcomes and assemble the labeled largest-particle sheets.
    manifest = pd.DataFrame(rows)
    image_root.mkdir(parents=True, exist_ok=True)
    manifest.assign(size_class=manifest["size_class"].astype(str)).to_csv(
        image_root / "selection_manifest.csv", index=False
    )
    for series_key, group in manifest.groupby("series_key", sort=False):
        output = (
            image_root
            / slug(str(series_key))
            / "mosaics"
            / f"largest_top_{top_n}.png"
        )
        contact_sheet(group, output)
        progress(
            f"{group['series_label'].iloc[0]}: "
            f"{group['crop_status'].eq('complete').sum()}/{len(group)} particle crops ready."
        )
    return manifest
