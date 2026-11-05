"""Historical Step 05: stand-alone artifact diagnostics, outside the active pipeline.

Input: compiled detections and their focused mosaics.
Output: the same detections with QC flags, image features, and rejection reasons.
No detection is deleted here. Routine analysis no longer invokes this module
or applies its flags/manual exclusions to particle selection."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from PIL import Image


Progress = Callable[[str], None]
BBOX_COLUMNS = ("bbox-0", "bbox-1", "bbox-2", "bbox-3")


def _bbox(row: pd.Series, width: int, height: int) -> tuple[int, int, int, int]:
    top = max(0, int(float(row["bbox-0"])))
    left = max(0, int(float(row["bbox-1"])))
    bottom = min(height, int(float(row["bbox-2"])))
    right = min(width, int(float(row["bbox-3"])))
    return left, top, right, bottom


def texture_features(patch: np.ndarray) -> dict[str, float]:
    """Measure directional and periodic texture in a focused ROI image.

    Reconstruction fringes contain much more repeated, directionally coherent
    texture than biological silhouettes.  The features are scale-free so the
    same thresholds can be used for differently sized ROIs.
    """
    values = np.asarray(patch, dtype=np.float32)
    if values.ndim == 3:
        values = values[..., :3].mean(axis=2)
    if min(values.shape) < 8 or values.size < 100:
        return {
            "artifact_texture_contrast": np.nan,
            "artifact_gradient_rms": np.nan,
            "artifact_edge_density": np.nan,
            "artifact_gradient_coherence": np.nan,
            "artifact_spectral_anisotropy": np.nan,
            "artifact_high_frequency_fraction": np.nan,
            "artifact_radial_peak_ratio": np.nan,
            "artifact_radial_explained_fraction": np.nan,
            "artifact_radial_oscillation": np.nan,
        }

    # Bound the FFT cost while retaining the repeated bands responsible for
    # the artifacts.  PIL performs antialiased resizing for large ROIs.
    longest = max(values.shape)
    if longest > 256:
        scale = 256.0 / longest
        resized = Image.fromarray(np.clip(values, 0, 255).astype(np.uint8)).resize(
            (
                max(8, round(values.shape[1] * scale)),
                max(8, round(values.shape[0] * scale)),
            ),
            Image.Resampling.LANCZOS,
        )
        values = np.asarray(resized, dtype=np.float32)

    values /= 255.0 if values.max(initial=0.0) > 1.5 else 1.0
    contrast = float(np.std(values))
    centered = values - float(np.mean(values))
    gy, gx = np.gradient(centered)
    gxx = float(np.mean(gx * gx))
    gyy = float(np.mean(gy * gy))
    gxy = float(np.mean(gx * gy))
    gradient_rms = float(np.sqrt(gxx + gyy))
    edge_density = float((np.hypot(gx, gy) >= 0.08).mean())
    coherence = np.hypot(gxx - gyy, 2.0 * gxy) / (gxx + gyy + 1e-12)

    yy, xx = np.indices(values.shape, dtype=np.float32)
    rr = np.hypot(xx - (values.shape[1] - 1) / 2, yy - (values.shape[0] - 1) / 2)
    radial_index = np.floor(rr).astype(int)
    max_radius = max(4, min(values.shape) // 2)
    valid_radius = radial_index < max_radius
    sums = np.bincount(radial_index[valid_radius].ravel(), weights=values[valid_radius].ravel())
    counts = np.bincount(radial_index[valid_radius].ravel())
    radial_profile = sums / np.maximum(counts, 1)
    if len(radial_profile) >= 6:
        radial_smooth = np.convolve(radial_profile, [0.25, 0.5, 0.25], mode="valid")
        radial_oscillation = float(
            np.std(np.diff(radial_smooth, n=2)) / (contrast + 1e-12)
        )
        radial_model = radial_profile[radial_index[valid_radius]]
        radial_explained = float(
            np.var(radial_model) / (np.var(values[valid_radius]) + 1e-12)
        )
    else:
        radial_oscillation = np.nan
        radial_explained = np.nan

    window = np.outer(np.hanning(values.shape[0]), np.hanning(values.shape[1]))
    power = np.abs(np.fft.fftshift(np.fft.fft2(centered * window))) ** 2
    fy = np.fft.fftshift(np.fft.fftfreq(values.shape[0]))[:, None]
    fx = np.fft.fftshift(np.fft.fftfreq(values.shape[1]))[None, :]
    radius = np.hypot(fx, fy)
    band = (radius >= 0.03) & (radius <= 0.45)
    band_power = power[band]
    total = float(band_power.sum())
    if total <= 1e-12:
        anisotropy = np.nan
        high_frequency_fraction = np.nan
        radial_peak = np.nan
    else:
        # Directional stripes produce two opposing spectral lobes.  Fold the
        # angle over pi and compare the strongest sector with an even spectrum.
        angles = np.mod(
            np.arctan2(fy + np.zeros_like(fx), fx + np.zeros_like(fy)), np.pi
        )
        angular_bins = np.linspace(0.0, np.pi, 19)
        angular_power = np.array(
            [
                power[band & (angles >= lower) & (angles < upper)].sum()
                for lower, upper in zip(angular_bins[:-1], angular_bins[1:])
            ]
        )
        anisotropy = float(
            angular_power.max(initial=0.0) / (angular_power.mean() + 1e-12)
        )
        high_frequency_fraction = float(
            power[(radius >= 0.15) & (radius <= 0.45)].sum() / total
        )

        # Concentric rings are less directional but concentrate energy at a
        # narrow spatial frequency.  Compare radial-bin means, not sums, to
        # avoid favoring the larger outer rings in Fourier space.
        radial_bins = np.linspace(0.03, 0.45, 25)
        radial_means = []
        for lower, upper in zip(radial_bins[:-1], radial_bins[1:]):
            selected = power[(radius >= lower) & (radius < upper)]
            if selected.size:
                radial_means.append(float(selected.mean()))
        radial_values = np.asarray(radial_means, dtype=float)
        radial_peak = float(
            radial_values.max(initial=0.0) / (np.median(radial_values) + 1e-12)
        )

    return {
        "artifact_texture_contrast": contrast,
        "artifact_gradient_rms": gradient_rms,
        "artifact_edge_density": edge_density,
        "artifact_gradient_coherence": float(coherence),
        "artifact_spectral_anisotropy": anisotropy,
        "artifact_high_frequency_fraction": high_frequency_fraction,
        "artifact_radial_peak_ratio": radial_peak,
        "artifact_radial_explained_fraction": radial_explained,
        "artifact_radial_oscillation": radial_oscillation,
    }


def classify_artifacts(
    particles: pd.DataFrame,
    *,
    edge_margin_px: int = 20,
    frame_roi_count_threshold: int = 100,
    texture_min_diameter_um: float = 100.0,
    texture_edge_density_threshold: float = 0.60,
    texture_high_frequency_threshold: float = 0.50,
    texture_contrast_threshold: float = 0.19,
    progress: Progress = print,
) -> pd.DataFrame:
    """Add auditable artifact flags and retain/reject decisions to ROI rows.

    The classifier combines three independent signals:

    * bounding boxes truncated by the sensor edge;
    * frame-wide ROI bursts characteristic of failed reconstruction;
    * repeated directional or concentric texture in sufficiently large ROIs.

    No row is discarded here.  Callers select ``artifact_keep`` for filtered
    profiles while exporting this complete classified table for review.
    """
    required = {"frame", "mosaic_path", "equivalent_diameter_area", *BBOX_COLUMNS}
    missing = required - set(particles.columns)
    if missing:
        raise ValueError(f"Particle table lacks artifact-QC columns: {sorted(missing)}")
    result = particles.copy()
    counts_by_frame = result.groupby("frame").size()
    # 05.1 Adapt the frame-burst threshold to the cast's usual detection counts.
    median_count = float(counts_by_frame.median())
    mad_count = float((counts_by_frame - median_count).abs().median())
    adaptive_threshold = int(np.ceil(median_count + 10.0 * 1.4826 * mad_count))
    frame_threshold_used = max(int(frame_roi_count_threshold), adaptive_threshold)
    frame_counts = result.groupby("frame")["frame"].transform("size")
    result["artifact_frame_roi_count"] = frame_counts.astype(int)
    result["artifact_frame_threshold_used"] = frame_threshold_used
    result["artifact_frame_burst"] = frame_counts > frame_threshold_used
    # 05.2 Inspect image edges and measure texture in each available particle crop.
    result["artifact_edge"] = False
    result["artifact_texture_contrast"] = np.nan
    result["artifact_gradient_rms"] = np.nan
    result["artifact_edge_density"] = np.nan
    result["artifact_gradient_coherence"] = np.nan
    result["artifact_spectral_anisotropy"] = np.nan
    result["artifact_high_frequency_fraction"] = np.nan
    result["artifact_radial_peak_ratio"] = np.nan
    result["artifact_radial_explained_fraction"] = np.nan
    result["artifact_radial_oscillation"] = np.nan

    examined = 0
    open_path: Path | None = None
    image: Image.Image | None = None
    try:
        for index, row in result.iterrows():
            path = Path(str(row["mosaic_path"]))
            if path != open_path:
                if image is not None:
                    image.close()
                image = Image.open(path).convert("L") if path.exists() else None
                open_path = path
            if image is None:
                continue
            left, top, right, bottom = _bbox(row, image.width, image.height)
            edge_distance = min(left, top, image.width - right, image.height - bottom)
            result.at[index, "artifact_edge"] = edge_distance <= edge_margin_px
            if float(row["equivalent_diameter_area"]) < texture_min_diameter_um:
                continue
            if right <= left or bottom <= top:
                continue
            features = texture_features(np.asarray(image.crop((left, top, right, bottom))))
            for name, value in features.items():
                result.at[index, name] = value
            examined += 1
    finally:
        if image is not None:
            image.close()

    edge_density = pd.to_numeric(result["artifact_edge_density"], errors="coerce")
    high_frequency = pd.to_numeric(
        result["artifact_high_frequency_fraction"], errors="coerce"
    )
    contrast = pd.to_numeric(result["artifact_texture_contrast"], errors="coerce")
    # 05.3 Combine texture criteria and preserve an explicit reason for every flag.
    result["artifact_reconstruction_texture"] = (
        (edge_density >= texture_edge_density_threshold)
        & (
            (high_frequency >= texture_high_frequency_threshold)
            | (contrast >= texture_contrast_threshold)
        )
    ).fillna(False)
    result["artifact_flag"] = result[
        ["artifact_edge", "artifact_frame_burst", "artifact_reconstruction_texture"]
    ].any(axis=1)

    def reasons(row: pd.Series) -> str:
        labels = []
        if row["artifact_edge"]:
            labels.append("sensor_edge")
        if row["artifact_frame_burst"]:
            labels.append("frame_roi_burst")
        if row["artifact_reconstruction_texture"]:
            labels.append("reconstruction_texture")
        return ";".join(labels) if labels else "retained"

    result["artifact_reason"] = result.apply(reasons, axis=1)
    result["artifact_keep"] = ~result["artifact_flag"]
    progress(
        f"Artifact QC examined texture for {examined:,} large ROIs and flagged "
        f"{int(result['artifact_flag'].sum()):,}/{len(result):,} detections."
    )
    return result


def apply_manual_exclusions(
    particles: pd.DataFrame,
    exclusions_path: Path,
    progress: Progress = print,
) -> pd.DataFrame:
    """Apply reviewed exclusions by frame/ROI identity, preserving every detection."""
    result = particles.copy()
    result["artifact_manual_exclusion"] = False
    result["artifact_manual_reason"] = ""
    if not exclusions_path.exists():
        return result
    reviews = pd.read_csv(exclusions_path, dtype={"frame": str}, keep_default_na=False)
    required = {"frame", "roi_index", "reason"}
    if not required.issubset(reviews.columns):
        raise ValueError(f"Manual exclusions require columns: {sorted(required)}")
    indices = pd.to_numeric(reviews["roi_index"], errors="raise")
    if ((indices < 0) | (indices != indices.astype(int))).any():
        raise ValueError("Manual exclusion ROI indices must be non-negative integers")
    reviews["roi_index"] = indices.astype(int)
    if reviews.duplicated(["frame", "roi_index"]).any():
        raise ValueError("Manual exclusions contain duplicate frame/ROI identities")
    if reviews["reason"].str.strip().eq("").any():
        raise ValueError("Every manual exclusion needs a review reason")
    for column, default in (
        ("artifact_flag", False), ("artifact_keep", True),
        ("artifact_reason", "retained"), ("artifact_frame_burst", False),
    ):
        if column not in result:
            result[column] = default
    # Resolve identities, never rank numbers: ranks change when particles are excluded.
    for review in reviews.itertuples(index=False):
        match = result["frame"].astype(str).eq(review.frame) & result["roi_index"].eq(
            review.roi_index
        )
        if int(match.sum()) != 1:
            raise ValueError(
                f"Manual exclusion must match exactly one detection: "
                f"{review.frame} ROI {review.roi_index}"
            )
        label = "manual_review:" + str(review.reason).strip()
        previous = result.loc[match, "artifact_reason"].iloc[0]
        reason = label if previous == "retained" else f"{previous};{label}"
        result.loc[match, "artifact_manual_exclusion"] = True
        result.loc[match, "artifact_manual_reason"] = str(review.reason).strip()
        result.loc[match, "artifact_flag"] = True
        result.loc[match, "artifact_keep"] = False
        result.loc[match, "artifact_reason"] = reason
    progress(f"Applied {len(reviews):,} reviewed particle exclusions from {exclusions_path}")
    return result
