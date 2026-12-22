"""Configuration models shared by the CLI, R analysis, and notebook."""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _default_project_root() -> Path:
    """Choose portable defaults for source checkouts and installed commands."""
    configured = os.environ.get("HOLO_PROJECT_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    source_workspace = PACKAGE_ROOT.parent
    if (PACKAGE_ROOT / "configs").is_dir() and (source_workspace / "data").is_dir():
        return source_workspace.resolve()
    if (PACKAGE_ROOT / "configs").is_dir():
        return PACKAGE_ROOT.resolve()
    return Path.cwd().resolve()


PROJECT_ROOT = _default_project_root()


def slug(value: str) -> str:
    """Return a stable, filesystem-safe identifier."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._-")
    if not cleaned:
        raise ValueError(f"Cannot make a path identifier from {value!r}")
    return cleaned.lower()


def _resolve_path(value: str | Path, base_dir: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base_dir / path).resolve()


@dataclass
class ExternalDepthConfig:
    source_csv: Path
    format: str = "csv"
    mode: str = "fill_missing"
    clock_offset_s: float = 0
    max_gap_s: float = 5
    surface_reference_m: float = 0

    def validate(self) -> None:
        if not self.source_csv.is_file():
            raise FileNotFoundError(f"External depth CSV not found: {self.source_csv}")
        if self.format not in {"csv", "lisst200x"}:
            raise ValueError("external_depth.format must be csv or lisst200x")
        if self.mode not in {"fill_missing", "replace"}:
            raise ValueError("external_depth.mode must be fill_missing or replace")
        for name in ("clock_offset_s", "max_gap_s", "surface_reference_m"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"external_depth.{name} must be a finite number")
        if self.max_gap_s <= 0:
            raise ValueError("external_depth.max_gap_s must be positive")


@dataclass
class DeploymentConfig:
    raw_dir: Path
    system: str
    site: str
    date: str
    deployment_id: str = "cast"
    label: str | None = None
    include_frame_prefixes: list[str] | None = None
    external_depth: ExternalDepthConfig | None = None

    def validate(self) -> None:
        if self.external_depth is not None:
            self.external_depth.validate()
        datetime.strptime(self.date, "%Y%m%d")
        if not self.raw_dir.is_dir():
            raise FileNotFoundError(f"Raw PGM directory does not exist: {self.raw_dir}")
        slug(self.system)
        slug(self.site)
        slug(self.deployment_id)
        if self.include_frame_prefixes is not None:
            if not self.include_frame_prefixes:
                raise ValueError("include_frame_prefixes must be null or non-empty")
            self.include_frame_prefixes = [
                str(prefix).strip() for prefix in self.include_frame_prefixes
            ]
            if any(not prefix for prefix in self.include_frame_prefixes):
                raise ValueError("include_frame_prefixes cannot contain blank values")

    @property
    def display_label(self) -> str:
        if self.label:
            return self.label
        pretty_date = datetime.strptime(self.date, "%Y%m%d").strftime("%Y-%m-%d")
        return f"{self.site.upper()} {pretty_date}"

    @property
    def key(self) -> str:
        return "__".join(
            [slug(self.system), slug(self.site), self.date, slug(self.deployment_id)]
        )


@dataclass
class FilterConfig:
    surface_exclusion_m: float = 1.0
    turnaround_smoothing_frames: int = 5
    # Optional depth despiking is applied before downcast selection and binning.
    depth_spike_threshold_m: float | None = None
    depth_spike_window_frames: int = 11

    def validate(self) -> None:
        if self.surface_exclusion_m < 0:
            raise ValueError("surface_exclusion_m must be >= 0")
        if self.turnaround_smoothing_frames < 1:
            raise ValueError("turnaround_smoothing_frames must be >= 1")
        if self.depth_spike_threshold_m is not None and (
            not math.isfinite(self.depth_spike_threshold_m)
            or self.depth_spike_threshold_m <= 0
        ):
            raise ValueError("depth_spike_threshold_m must be null or finite and > 0")
        if self.depth_spike_window_frames < 3 or self.depth_spike_window_frames % 2 != 1:
            raise ValueError("depth_spike_window_frames must be an odd integer >= 3")


@dataclass
class ProcessingConfig:
    min_z_mm: float = 0.0
    max_z_mm: float = 50.0
    step_z_mm: float = 0.5
    fft_workers: int = 2
    max_frames: int | None = None
    overwrite: bool = False
    allow_metadata_errors: bool = False
    dehydrate_raw_after_processing: bool = False

    def validate(self) -> None:
        if self.max_z_mm <= self.min_z_mm:
            raise ValueError("max_z_mm must be greater than min_z_mm")
        if self.step_z_mm <= 0:
            raise ValueError("step_z_mm must be > 0")
        if self.fft_workers < 1:
            raise ValueError("fft_workers must be >= 1")
        if self.max_frames is not None and self.max_frames < 1:
            raise ValueError("max_frames must be null or >= 1")


@dataclass
class AnalysisConfig:
    # These reproduce the latest repository plotting classes. Values are the
    # lower bound followed by internal class boundaries; the last class is open.
    size_edges_um: list[float] = field(
        default_factory=lambda: [20.0, 50.0, 100.0, 200.0]
    )
    depth_bin_m: float = 1.0
    aggregate_cutoff_um: float = 500.0
    show_aggregate_stars: bool = True
    top_mosaic_n: int = 50
    top_depth_images_n: int = 10
    comparison_layout: str = "facet"
    hologram_volume_l: float = 50.0 * 7.0 * 5.3 * 1e-6
    # Legacy keys remain readable for old JSON files; active analysis retains
    # every compiled ROI and does not run automatic or manual artifact rejection.
    artifact_filter_enabled: bool = False
    artifact_edge_margin_px: int = 20
    artifact_frame_roi_count_threshold: int = 100
    artifact_texture_min_diameter_um: float = 100.0
    artifact_texture_edge_density_threshold: float = 0.60
    artifact_texture_high_frequency_threshold: float = 0.50
    artifact_texture_contrast_threshold: float = 0.19
    ecotaxa_export_enabled: bool = True
    ecotaxa_crop_padding_px: int = 10
    ecotaxa_make_zip: bool = True

    def validate(self) -> None:
        self.artifact_filter_enabled = False
        edges = [float(value) for value in self.size_edges_um]
        if len(edges) < 2 or edges[0] < 0:
            raise ValueError("size_edges_um needs at least two non-negative values")
        if any(right <= left for left, right in zip(edges, edges[1:])):
            raise ValueError("size_edges_um must be strictly increasing")
        self.size_edges_um = edges
        if self.depth_bin_m <= 0:
            raise ValueError("depth_bin_m must be > 0")
        if self.aggregate_cutoff_um <= 0:
            raise ValueError("aggregate_cutoff_um must be > 0")
        if not 1 <= self.top_mosaic_n <= 50:
            raise ValueError("top_mosaic_n must be between 1 and 50")
        if not 1 <= self.top_depth_images_n <= 10:
            raise ValueError("top_depth_images_n must be between 1 and 10")
        if self.comparison_layout not in {"facet", "overlay"}:
            raise ValueError("comparison_layout must be 'facet' or 'overlay'")
        if self.hologram_volume_l <= 0:
            raise ValueError("hologram_volume_l must be > 0")
        if self.artifact_edge_margin_px < 0:
            raise ValueError("artifact_edge_margin_px must be >= 0")
        if self.artifact_frame_roi_count_threshold < 1:
            raise ValueError("artifact_frame_roi_count_threshold must be >= 1")
        if self.ecotaxa_crop_padding_px < 0:
            raise ValueError("ecotaxa_crop_padding_px must be >= 0")
        if self.artifact_texture_min_diameter_um <= 0:
            raise ValueError("artifact_texture_min_diameter_um must be > 0")
        for name in (
            "artifact_texture_edge_density_threshold",
            "artifact_texture_high_frequency_threshold",
            "artifact_texture_contrast_threshold",
        ):
            value = float(getattr(self, name))
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")


@dataclass
class WorkflowConfig:
    deployments: list[DeploymentConfig]
    filters: FilterConfig = field(default_factory=FilterConfig)
    processing: ProcessingConfig = field(default_factory=ProcessingConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    processed_root: Path = PROJECT_ROOT / "processed_data"
    figure_root: Path = PROJECT_ROOT / "figures"

    def validate(self) -> None:
        if not self.deployments:
            raise ValueError("At least one deployment is required")
        for deployment in self.deployments:
            deployment.validate()
        keys = [deployment.key for deployment in self.deployments]
        if len(keys) != len(set(keys)):
            raise ValueError("Each system/site/date/deployment_id combination must be unique")
        output_keys = [
            (slug(item.system), slug(item.site), item.date)
            for item in self.deployments
        ]
        if len(output_keys) != len(set(output_keys)):
            raise ValueError(
                "Deployments sharing system, site, and date would overwrite each other; "
                "use separate dates/sites or run them in separate output roots"
            )
        self.filters.validate()
        self.processing.validate()
        self.analysis.validate()

    def processed_dir(self, deployment: DeploymentConfig) -> Path:
        return (
            self.processed_root
            / slug(deployment.system)
            / slug(deployment.site)
            / deployment.date
        )

    def frames_dir(self, deployment: DeploymentConfig) -> Path:
        return self.processed_dir(deployment) / "frames"

    def summaries_dir(self, deployment: DeploymentConfig) -> Path:
        return self.processed_dir(deployment) / "summaries"

    def ecotaxa_dir(self, deployment: DeploymentConfig) -> Path:
        return self.processed_dir(deployment) / "ecotaxa"

    def figure_dir(self, deployment: DeploymentConfig) -> Path:
        return (
            self.figure_root
            / slug(deployment.system)
            / slug(deployment.site)
            / deployment.date
        )

    def comparison_dir(self) -> Path:
        return self.figure_root / "comparisons"


def config_from_dict(data: dict[str, Any], base_dir: Path = PROJECT_ROOT) -> WorkflowConfig:
    deployments = []
    for item in data.get("deployments", []):
        values = dict(item)
        values["raw_dir"] = _resolve_path(values["raw_dir"], base_dir)
        if values.get("external_depth") is not None:
            source = dict(values["external_depth"])
            if not source.get("source_csv"):
                raise ValueError("external_depth requires source_csv")
            source["source_csv"] = _resolve_path(source["source_csv"], base_dir)
            values["external_depth"] = ExternalDepthConfig(**source)
        deployments.append(DeploymentConfig(**values))
    config = WorkflowConfig(
        deployments=deployments,
        filters=FilterConfig(**data.get("filters", {})),
        processing=ProcessingConfig(**data.get("processing", {})),
        analysis=AnalysisConfig(**data.get("analysis", {})),
        processed_root=_resolve_path(
            data.get("processed_root", PROJECT_ROOT / "processed_data"), base_dir
        ),
        figure_root=_resolve_path(
            data.get("figure_root", PROJECT_ROOT / "figures"), base_dir
        ),
    )
    config.validate()
    return config


def load_config(path: str | Path) -> WorkflowConfig:
    config_path = Path(path).resolve()
    with config_path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return config_from_dict(data, config_path.parent)


def _jsonable(config: WorkflowConfig) -> dict[str, Any]:
    data = asdict(config)
    data["processed_root"] = str(config.processed_root)
    data["figure_root"] = str(config.figure_root)
    for index, deployment in enumerate(config.deployments):
        entry = data["deployments"][index]
        entry["raw_dir"] = str(deployment.raw_dir)
        if deployment.external_depth is None:
            entry.pop("external_depth")
        else:
            entry["external_depth"]["source_csv"] = str(deployment.external_depth.source_csv)
    return data


def save_config(config: WorkflowConfig, path: str | Path) -> Path:
    config.validate()
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(_jsonable(config), indent=2) + "\n", encoding="utf-8"
    )
    return output


def parse_size_edges(value: str) -> list[float]:
    edges = [float(item.strip()) for item in value.split(",") if item.strip()]
    probe = AnalysisConfig(size_edges_um=edges)
    probe.validate()
    return probe.size_edges_um
