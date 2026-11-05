"""Command-line entry point for the LISST-Holo2 workflow."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

from .analysis import analyze_deployment, compare_results
from .config import DeploymentConfig, WorkflowConfig, load_config
from .ecotaxa import export_existing_analysis, export_ecotaxa_rois
from .pre_processing import index_deployment
from .processing import compile_deployment, compile_particles, process_deployment


def _selected_deployments(
    config: WorkflowConfig, selectors: list[str]
) -> list[DeploymentConfig]:
    if not selectors:
        return config.deployments
    lowered = {value.lower() for value in selectors}
    selected = [
        item
        for item in config.deployments
        if item.key.lower() in lowered
        or item.site.lower() in lowered
        or item.display_label.lower() in lowered
    ]
    if not selected:
        raise SystemExit(
            "No deployments matched --only. Available keys: "
            + ", ".join(item.key for item in config.deployments)
        )
    return selected


def run_stage(
    config: WorkflowConfig,
    stage: str,
    deployments: list[DeploymentConfig] | None = None,
) -> list[dict[str, object]]:
    deployments = deployments or config.deployments
    # Step 01: establish the frame selection before expensive reconstruction.
    if stage in {"index", "all"}:
        for deployment in deployments:
            index_deployment(config, deployment)
    # Steps 02-03: reconstruct selected holograms and save per-frame measurements.
    if stage in {"process", "all"}:
        for deployment in deployments:
            process_deployment(config, deployment)
    # Step 04: the processing phase finishes with a compiled, unfiltered CSV.
    if stage in {"process", "compile", "all"}:
        for deployment in deployments:
            compile_deployment(config, deployment)
    # Step 10 can also export an existing analysis without rerunning statistics.
    if stage == "ecotaxa":
        for deployment in deployments:
            export_existing_analysis(config, deployment)
    results: list[dict[str, object]] = []
    # Steps 06-08: calculate profiles from all ROIs, then create images and plots.
    # Optional EcoTaxa exports still follow the saved analysis configuration.
    if stage in {"analyze", "all", "compare"}:
        for deployment in deployments:
            results.append(analyze_deployment(config, deployment))
        compare_results(config, results)
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Workflow JSON configuration")
    parser.add_argument(
        "--stage",
        choices=("index", "process", "compile", "analyze", "ecotaxa", "compare", "all"),
        default="index",
    )
    parser.add_argument(
        "--analysis-language", type=str.lower, choices=("python", "r"), default="python",
        help="Analysis engine; raw PGM processing and EcoTaxa packaging use Python",
    )
    parser.add_argument("--rscript", type=Path, help="Optional path to Rscript for the R analysis engine")
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        help="Deployment key, site, or display label (repeatable)",
    )
    return parser.parse_args()


def _run_r_analysis(config_path: Path, deployments: list[DeploymentConfig], rscript: Path | None) -> None:
    """Launch the packaged R analysis without invoking the Python plotting stage."""
    executable = str(rscript) if rscript else shutil.which("Rscript")
    if not executable and os.name == "nt":
        candidates = list((Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "R").glob("R-*/bin/Rscript.exe"))
        if candidates:
            executable = str(max(candidates, key=lambda path: tuple(int(value) for value in re.findall(r"\d+", path.parent.parent.name))))
    if not executable:
        raise RuntimeError("Rscript was not found. Install R or provide --rscript PATH.")
    script = Path(__file__).parent / "analysis" / "R" / "run_analysis.R"
    command = [executable, "--vanilla", str(script), str(config_path.resolve())]
    for deployment in deployments:
        command.extend(["--only", deployment.key])
    subprocess.run(command, check=True)


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    deployments = _selected_deployments(config, args.only)
    if args.analysis_language == "r" and args.stage in {"analyze", "compare", "all"}:
        if args.stage == "all":
            run_stage(config, "index", deployments)
            run_stage(config, "process", deployments)
        else:
            # Refresh selection/metadata just as Python analysis does, so R and
            # EcoTaxa read the same complete measurements for this configuration.
            for deployment in deployments:
                compile_deployment(config, deployment)
        _run_r_analysis(args.config, deployments, args.rscript)
        if config.analysis.ecotaxa_export_enabled:
            for deployment in deployments:
                particles, _ = compile_particles(config, deployment)
                export_ecotaxa_rois(config, deployment, particles)
        return 0
    run_stage(config, args.stage, deployments)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
