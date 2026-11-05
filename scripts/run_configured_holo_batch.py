"""Run the maintained HOLO package serially, bounding Box's indexing cache.

Example (from the project root, using the holoview Python environment)::

    python scripts/run_configured_holo_batch.py \
        holo_pipeline_app/configs/mltp_596_597_598_0p5mm.json

When dehydrate_raw_after_processing is enabled, also return already-indexed
PGMs to online-only at each 500-frame metadata checkpoint. The raw files stay
in Box; reconstruction rehydrates its usual rolling background as needed.
All reconstruction, selection, compilation, QC, export, and plotting use
the numbered implementations exposed by the holo_pipeline stage packages.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "holo_pipeline_app"))

from holo_pipeline.analysis import analyze_deployment, compare_results
from holo_pipeline.config import load_config
from holo_pipeline.pre_processing import load_or_index, pgm_files
from holo_pipeline.processing import (
    _dehydrate_box_file,
    compile_deployment,
    process_deployment,
    resolve_holoview_class,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    # Fail before downloading raw data if HoloView cannot be imported.
    resolve_holoview_class()
    state = {
        "config": str(args.config.resolve()),
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "deployments": {},
    }

    def checkpoint() -> None:
        args.state.parent.mkdir(parents=True, exist_ok=True)
        args.state.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    def log(message: str) -> None:
        print(f"{datetime.now(timezone.utc).isoformat()} {message}", flush=True)

    results = []
    checkpoint()
    try:
        for deployment in config.deployments:
            state["current_deployment"] = deployment.key
            item = {"stage": "index", "status": "running"}
            state["deployments"][deployment.key] = item
            checkpoint()
            log(f"Starting {deployment.display_label}; free disk "
                f"{shutil.disk_usage(PROJECT_ROOT).free / 1024**3:.2f} GiB")
            files = pgm_files(deployment.raw_dir, deployment.include_frame_prefixes)
            released = 0

            def release_through(count: int) -> None:
                nonlocal released
                if config.processing.dehydrate_raw_after_processing:
                    for path in files[released:count]:
                        _dehydrate_box_file(path)
                    released = count
                    log(f"Requested Box cache release for {count:,} indexed PGMs")

            def index_progress(message: str) -> None:
                log(message)
                match = re.fullmatch(r"\s*indexed ([\d,]+)/([\d,]+)", message)
                if match:
                    count = int(match.group(1).replace(",", ""))
                    item["indexed_frames"] = count
                    release_through(count)
                    checkpoint()

            # Step 01: index metadata while periodically releasing the Box cache.
            try:
                indexed = load_or_index(config, deployment, index_progress)
            finally:
                # Release any final short block, including after a failed index.
                # This only changes local cache residency, never the Box originals.
                release_through(len(files))
            item["indexed_frames"] = len(indexed)
            item["metadata_errors"] = int(indexed["metadata_error"].ne("").sum())
            item["selected_frames"] = int(indexed["selected_for_processing"].sum())
            item["stage"] = "process"
            checkpoint()
            # Steps 02-03: reconstruct selected frames, resuming existing outputs.
            process_deployment(config, deployment, log)
            # Step 04: finish processing with the unfiltered compiled CSV.
            item["stage"] = "compile"
            checkpoint()
            compile_deployment(config, deployment, log)
            item["stage"] = "analyze"
            checkpoint()
            # Steps 06-08 retain every ROI; Step 10 exports the complete detection set.
            results.append(analyze_deployment(config, deployment, log))
            item.update(stage="complete", status="complete")
            checkpoint()
        state["current_deployment"] = None
        state["stage"] = "compare"
        checkpoint()
        compare_results(config, results, log)
        state.update(status="complete", stage="complete",
                     completed_at_utc=datetime.now(timezone.utc).isoformat())
        checkpoint()
        log("Batch complete")
    except Exception as exc:
        state.update(status="error", error=repr(exc))
        current = state.get("current_deployment")
        if current:
            state["deployments"][current]["status"] = "error"
        checkpoint()
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
