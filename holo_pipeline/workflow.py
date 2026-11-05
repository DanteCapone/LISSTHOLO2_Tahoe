"""Command-line entry point for the LISST-Holo2 workflow."""

from __future__ import annotations

import argparse
from pathlib import Path

from .analysis import analyze_deployment, compare_results
from .config import DeploymentConfig, WorkflowConfig, load_config
from .ecotaxa import export_existing_analysis
from .pre_processing import index_deployment
from .processing import compile_deployment, process_deployment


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
        "--only",
        action="append",
        default=[],
        help="Deployment key, site, or display label (repeatable)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    deployments = _selected_deployments(config, args.only)
    run_stage(config, args.stage, deployments)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
