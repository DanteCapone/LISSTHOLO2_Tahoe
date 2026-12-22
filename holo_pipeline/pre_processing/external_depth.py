"""Match external depths to frame IDs or instrument time before downcast selection."""

import hashlib
from dataclasses import asdict

import numpy as np
import pandas as pd

from ..config import ExternalDepthConfig


def depth_signature(settings: ExternalDepthConfig | None) -> dict | None:
    if settings is None:
        return None
    return {
        **asdict(settings),
        "source_csv": str(settings.source_csv.resolve()),
        "sha256": hashlib.sha256(settings.source_csv.read_bytes()).hexdigest(),
    }


def _read_source(settings: ExternalDepthConfig) -> pd.DataFrame:
    if settings.format == "lisst200x":
        raw = pd.read_csv(settings.source_csv, header=None)
        if raw.shape[1] != 61:
            raise ValueError("Expected a headerless 61-column LISST-200X CSV")
        fields = ["year", "month", "day", "hour", "minute", "second"]
        parts = dict(zip(fields, [raw[i] for i in range(42, 48)]))
        data = pd.DataFrame({"timestamp": pd.to_datetime(parts, utc=True), "depth_m": raw[40]})
    else:
        data = pd.read_csv(settings.source_csv, dtype={"frame": str})
        if "depth_m" not in data and "external_depth_m" in data:
            data = data.rename(columns={"external_depth_m": "depth_m"})
        if "depth_m" not in data or not {"frame", "timestamp"}.intersection(data):
            raise ValueError("External CSV needs frame,depth_m or timestamp,depth_m")
    depths = pd.to_numeric(data["depth_m"], errors="coerce")
    if data.empty or not np.isfinite(depths).all():
        raise ValueError("External depth CSV requires finite depths in meters")
    data["depth_m"] = depths - settings.surface_reference_m
    return data


def _at_times(times: pd.Series, data: pd.DataFrame, settings: ExternalDepthConfig) -> pd.Series:
    # The PGM reader adds the frame number in microseconds solely for ordering.
    data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True, format="ISO8601")
    if data["timestamp"].isna().any():
        raise ValueError("Missing external depth timestamp")
    logger = data.groupby("timestamp")["depth_m"].median().sort_index()
    origin = logger.index[0]
    seconds = (logger.index - origin).total_seconds().to_numpy()
    query = (times.dt.floor("s") - origin).dt.total_seconds().to_numpy() - settings.clock_offset_s
    right = np.searchsorted(seconds, query).clip(0, len(seconds) - 1)
    left = (right - 1).clip(0)
    safe = (query == seconds[right]) | (seconds[right] - seconds[left] <= settings.max_gap_s)
    values = np.interp(query, seconds, logger.to_numpy(), left=np.nan, right=np.nan)
    return pd.Series(values, index=times.index).where(safe)


def attach_depth(table: pd.DataFrame, settings: ExternalDepthConfig) -> None:
    data = _read_source(settings)
    if "frame" in data:
        keys = data["frame"].str.strip().str.replace(r"(?i)\.pgm$", "", regex=True)
        if keys.isna().any() or keys.eq("").any() or keys.duplicated().any():
            raise ValueError("Expected one external depth per unique, nonempty frame ID")
        if table["frame"].duplicated().any():
            raise ValueError("Ambiguous PGM frame IDs for external depth matching")
        if settings.clock_offset_s:
            raise ValueError("clock_offset_s applies only to timestamp matching")
        external = table["frame"].map(data.set_index(keys)["depth_m"])
    else:
        external = _at_times(table["timestamp"], data, settings)

    table["embedded_depth_m"] = table["depth_m"]
    table["external_depth_m"] = external
    use_embedded = table["depth_m"].notna() & (settings.mode == "fill_missing")
    table["depth_m"] = table["depth_m"].where(use_embedded, external)
    table["depth_source"] = np.select(
        [use_embedded, external.notna()], ["embedded", "external"], default="unmatched"
    )
