"""Step 02: reconstruct and focus the particles in one hologram.

Input: one PGM, neighboring background PGMs, and reconstruction settings.
Output: a particle measurement CSV and a focused image mosaic.
HoloView itself is imported from the separate holo_processing checkout."""

from __future__ import annotations

import gc
import importlib
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np


APP_ROOT = Path(__file__).resolve().parents[2]
ROI_PROPERTIES = (
    "area",
    "area_convex",
    "area_filled",
    "axis_major_length",
    "axis_minor_length",
    "bbox",
    "centroid",
    "eccentricity",
    "equivalent_diameter_area",
    "orientation",
    "intensity_mean",
    "intensity_std",
    "perimeter",
    "perimeter_crofton",
    "solidity",
    "coords",
)


def _candidate_source_dirs() -> list[Path]:
    """Return configured and conventional HoloView source locations."""
    candidates: list[Path] = []
    configured = os.environ.get("HOLOVIEW_SOURCE_DIR")
    if configured:
        candidates.append(Path(configured).expanduser())

    # Support both this working project and a typical pair of sibling clones.
    candidates.extend(
        [
            APP_ROOT / "holo_processing" / "scripts" / "hologram_processing",
            APP_ROOT / "holo_processing",
            APP_ROOT.parent / "holo_processing" / "scripts" / "hologram_processing",
            APP_ROOT.parent / "holo_processing",
            APP_ROOT.parent
            / "CascadeProjects"
            / "windsurf-project"
            / "scripts"
            / "hologram_processing",
        ]
    )
    return candidates


def resolve_holoview_class() -> type[Any]:
    """Load HoloView from Python or a configured source checkout."""
    try:
        return importlib.import_module("HoloView").HoloView
    except (ImportError, AttributeError):
        pass

    checked: list[str] = []
    for source_dir in _candidate_source_dirs():
        source_dir = source_dir.resolve()
        checked.append(str(source_dir))
        if not (source_dir / "HoloView.py").is_file():
            continue
        source = str(source_dir)
        if source not in sys.path:
            sys.path.insert(0, source)
        try:
            return importlib.import_module("HoloView").HoloView
        except (ImportError, AttributeError) as exc:
            raise RuntimeError(
                f"Found HoloView.py in {source_dir}, but it could not be imported. "
                "Install the HoloView dependencies with `pip install -e .[holoview]`."
            ) from exc

    locations = "\n  - ".join(checked)
    raise RuntimeError(
        "HoloView.py was not found. Clone the holo_processing repository next "
        "to this repository, or set HOLOVIEW_SOURCE_DIR to the directory that "
        "contains HoloView.py. Checked:\n  - "
        + locations
    )


def rolling_background(images: list[Path], index: int) -> list[Path]:
    """Select up to ten neighboring frames for background correction."""
    if len(images) <= 10:
        return images
    if 5 < index < len(images) - 5:
        return images[index - 5 : index + 5]
    if index <= 5:
        return images[:10]
    return images[-10:]


def corrected_image(image: Path, background_paths: list[Path]) -> np.ndarray:
    """Load one frame and apply the established rolling-background correction."""
    try:
        import pyopia.background
        import pyopia.instrument.holo as holo
    except ImportError as exc:
        raise RuntimeError(
            "PyOPIA is required for HoloView processing. Install this project "
            "with `pip install -e .[holoview]`."
        ) from exc

    def load_ready(path: Path) -> np.ndarray:
        """Wait for a cloud placeholder to become a readable complete PGM."""
        attempts = 12
        for attempt in range(attempts):
            try:
                with path.open("rb") as handle:
                    prefix = handle.read(16)
                if not prefix.startswith(b"P5"):
                    raise OSError(f"Incomplete PGM header in {path.name}")
                return holo.load_image(str(path)).astype(np.float32, copy=False)
            except OSError:
                if attempt == attempts - 1:
                    raise
                time.sleep(5)
        raise AssertionError("unreachable")

    # 02.1 Remove the mean background from nearby frames in the same cast.
    raw = load_ready(image)
    background_stack = [load_ready(path) for path in background_paths]
    background = np.mean(
        np.stack(background_stack), axis=0, dtype=np.float32
    )
    del background_stack
    result = pyopia.background.correct_im_accurate(background, raw).astype(
        np.float32, copy=False
    )
    del background, raw
    return result


def reconstruct_float32(
    corrected: np.ndarray,
    min_z_mm: float,
    max_z_mm: float,
    step_z_mm: float,
    fft_workers: int,
) -> np.ndarray:
    """Reconstruct one hologram plane at a time using float32 storage."""
    from scipy import fft

    height, width = corrected.shape
    # 02.2 Reconstruct the configured optical distances, one plane at a time.
    z_values = np.arange(
        min_z_mm,
        max_z_mm + step_z_mm * 0.5,
        step_z_mm,
        dtype=np.float32,
    )
    stack = np.empty((height, width, len(z_values)), dtype=np.float32)
    image_fft = fft.fft2(corrected, workers=fft_workers).astype(
        np.complex64, copy=False
    )
    image_fft[:, 0] = 0
    image_fft[0, :] = 0
    image_fft = fft.fftshift(image_fft)
    del corrected

    center_x = width / 2
    center_y = height / 2
    x = ((np.arange(width, dtype=np.float32) - center_x) / center_x)[None, :]
    y = ((np.arange(height, dtype=np.float32) - center_y) / center_y)[:, None]
    frequency_squared = (
        (np.float32(np.pi) / np.float32(4.4e-6)) ** 2 * (x * x + y * y)
    ).astype(np.float32, copy=False)
    wave_number = np.float32(2 * np.pi / 658e-9)

    for plane_index, z_mm in enumerate(z_values):
        propagation_m = np.float32(z_mm * 1e-3 / 1.331 + 27e-3)
        phase = frequency_squared * (propagation_m / (2 * wave_number))
        kernel = np.exp((-1j * phase).astype(np.complex64))
        propagated = fft.ifft2(image_fft * kernel, workers=fft_workers).real
        stack[:, :, plane_index] = np.square(propagated, dtype=np.float32)
        del phase, kernel, propagated
    return stack


def process_one(
    image: Path,
    background_paths: list[Path],
    output_dir: Path,
    min_z_mm: float,
    max_z_mm: float,
    step_z_mm: float,
    depth_min_m: float,
    fft_workers: int,
    *,
    depth_override_m: float | None = None,
    external_depth: bool = False,
) -> str:
    """Process one PGM and write its ROI table and focused mosaic."""
    import pandas as pd
    import skimage
    from skimage.measure._regionprops import _props_to_dict

    HoloView = resolve_holoview_class()
    output_csv = output_dir / f"{image.stem}_roi_stats.csv"
    output_mosaic = output_dir / f"{image.stem}_mosaic.png"
    processor = HoloView(
        images=[str(image)],
        bg_files=[[str(path) for path in background_paths]],
        min_z=min_z_mm,
        max_z=max_z_mm,
        step_z=step_z_mm,
        interactive=False,
    )
    if external_depth:
        # HoloView's fixed-line reader requires a numeric Depth trailer even
        # when an external measurement has already supplied the frame depth.
        from ..pre_processing import read_pgm_metadata

        fields = read_pgm_metadata(image)
        processor.metadata = {
            "depth": fields["depth_m"],
            "temp": fields["temperature_c"],
            "timestamp": pd.Timestamp(fields["timestamp"]).tz_localize(None),
        }
    else:
        processor.read_pgm_metadata(str(image))
    raw_depth_m = processor.metadata["depth"]
    if depth_override_m is not None:
        processor.metadata["depth"] = float(depth_override_m)
    if processor.metadata["depth"] <= depth_min_m:
        pd.DataFrame().to_csv(output_csv, index=False)
        return f"depth-skip ({processor.metadata['depth']:.2f} m)"

    processor.corr_img = corrected_image(image, background_paths)
    processor.plane_stack = reconstruct_float32(
        processor.corr_img,
        min_z_mm,
        max_z_mm,
        step_z_mm,
        fft_workers,
    )
    processor.corr_img = None
    # 02.3 Detect particle regions and choose each region's sharpest focal plane.
    processor.get_rois(stacksummary_function="max_map")
    processor.focus(
        focus_function="find_focus_sobel",
        discard_end_slices=False,
        saved_mosaic_name=str(output_mosaic),
    )
    if not len(processor.rois):
        pd.DataFrame().to_csv(output_csv, index=False)
        return "no ROIs"

    # 02.4 Measure the focused regions using the instrument's pixel calibration.
    regions = skimage.measure.regionprops(
        skimage.morphology.label(processor.binary_mask > 0),
        intensity_image=processor.focused_img,
        spacing=processor.pixel_size,
        cache=False,
    )
    table = pd.DataFrame(_props_to_dict(regions, properties=ROI_PROPERTIES))
    # 02.5 Attach instrument metadata and save this frame's particle measurements.
    table["depth"] = processor.metadata["depth"]
    table["raw_depth_m"] = raw_depth_m
    table["temp"] = processor.metadata["temp"]
    table["timestamp"] = processor.metadata["timestamp"]
    table.to_csv(output_csv, index=False)
    count = len(table)
    del table, regions, processor
    gc.collect()
    return f"{count} ROIs"
