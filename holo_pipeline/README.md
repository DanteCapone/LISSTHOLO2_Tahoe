# HOLO pipeline stage map

Read the numbered implementation files in this order. Run deployments through
`lisst-holo` so configuration, paths, and resume behavior stay consistent.
Particle analysis is available in [R](analysis/R/README.md) and [Python](analysis/python/).

| Folder | File | Responsibility |
|---|---|---|
| `pre_processing` | [01_index_pgms.py](pre_processing/01_index_pgms.py) | Read PGM metadata, separate sessions, select downcasts, save selection QC. |
| `processing` | [02_reconstruct_holograms.py](processing/02_reconstruct_holograms.py) | Correct backgrounds, reconstruct optical planes, detect/focus particles, measure each frame. |
| `processing` | [03_process_frames.py](processing/03_process_frames.py) | Run selected frames serially, resume completed work, checkpoint status, release Box cache. |
| `processing` | [04_compile_particles.py](processing/04_compile_particles.py) | Join per-frame measurements and save the unfiltered compiled particle CSV and processed-frame table. |
| `analysis/python` | [05_filter_artifacts.py](analysis/python/05_filter_artifacts.py) | Historical stand-alone diagnostics; excluded from routine pipeline execution. |
| `analysis/python` | [06_calculate_profiles.py](analysis/python/06_calculate_profiles.py) | Calculate concentration, size/solidity statistics, relative abundance, and large-particle profiles. |
| `analysis/python` | [07_particle_images.py](analysis/python/07_particle_images.py) | Rank all detected particles by size, crop the largest, and assemble contact sheets. |
| `analysis/python` | [08_plot_results.py](analysis/python/08_plot_results.py) | Draw profiles, size distributions, depth/image plots, and size-versus-solidity plots. |
| `analysis/python` | [09_manual_classification.py](analysis/python/09_manual_classification.py) | Optionally build a crop library and label folders for manual classification. |
| `analysis/R` | [06_calculate_profiles.R](analysis/R/06_calculate_profiles.R) | R equivalents of the complete-ROI profile statistics. |
| `analysis/R` | [07_particle_images.R](analysis/R/07_particle_images.R) | R rankings, focused-mosaic crops and contact sheets. |
| `analysis/R` | [08_plot_results.R](analysis/R/08_plot_results.R) | R profiles, distributions and particle-image figures. |
| `analysis/R` | [analysis.Rmd](analysis/R/analysis.Rmd) | Parameterized, self-contained report with tables, figures and provenance. |
| `ecotaxa` | [10_export_ecotaxa.py](ecotaxa/10_export_ecotaxa.py) | Compile object metadata, crop all detected ROIs, and write EcoTaxa TSVs and ZIPs. |
| `ecotaxa` | [11_prepare_review_addon.py](ecotaxa/11_prepare_review_addon.py) | Historical optional add-on utility; routine exports already include every ROI with its original ID. |

## Processing ends at the compiled CSV

`--stage process` runs reconstruction and frame processing, then Step 04 writes:

- `summaries/particles_compiled_downcast_raw.csv`: valid measured detections before artifact filtering;
- `summaries/frames_processed_downcast.csv`: processed frames, including empty frames.

`--stage compile` repeats only Step 04 on existing frame products. Unfinished
frames are excluded from both particle counts and sampled-volume denominators;
the console reports partial coverage.

`--stage analyze` calculates statistics from all selected per-frame detections.
It preserves the raw CSV and writes the same complete detection set to
`particles_compiled_downcast.csv` and `particles_compiled_downcast_all.csv`.
Automatic artifact classification, manual artifact exclusions, and artifact-review
crop generation are disabled, including when older configuration files request them.
All processed frames, including empty frames, contribute sampled volume.
Recompiling frame tables during analysis
also allows existing deployments to be analyzed without reconstructing them.

EcoTaxa exports include all detections with their analysis/QC status. Automatic
exports run after the analysis figures when `ecotaxa_export_enabled` is true.
`--stage ecotaxa` exports an existing analysis independently. Step 09 remains
optional and is available through `python -m holo_pipeline.labeling`.

## Depth spikes and historical artifact reviews

Depth correction is optional. The October 21 LTP configuration uses
`depth_spike_threshold_m: 2.0` and `depth_spike_window_frames: 11` under
`filters`. Within each acquisition session, a centered moving median replaces
readings whose absolute difference is strictly greater than 2 m. Turnaround,
surface exclusion, profile bins, and EcoTaxa depths then use the corrected
values. `raw_depth_m`, `depth_median_m`, `depth_spike_corrected`, and
`summaries/depth_corrections.csv` preserve the sensor readings and audit trail.
The separate five-frame turnaround smoother is applied after despiking.

For metadata-only re-selection, the Python API accepts an existing
`frame_metadata.csv` table as `index_deployment(..., cached_metadata=table)`.
It verifies that the cached frame inventory/source paths match the raw folder
and uses preserved raw depths, so repeating the correction is idempotent.
Existing reconstructions can then be compiled/analyzed with the new selection.
For QC/metadata-only updates, `analyze_deployment(..., compiled_tables=(particles,
frames))` accepts complete saved measurements and their processed-frame table.
Refresh their frame metadata against the corrected manifest first, and supply
the complete detections rather than a previously filtered subset.

Historical `manual_artifact_exclusions.csv` files and artifact flags no longer
exclude detections from statistics, rankings, frame volumes, or exports. Keep
historical review records separately for provenance. Rank numbers are not stable
detection identifiers. Existing focus-audit viewers remain snapshots of their
saved selection manifests, independent of newly regenerated particle rankings.

## Add artifact ROIs while preserving existing annotations

Step 10 includes every detection in each standard ZIP with stable original IDs.
Artifact-only add-ons are unnecessary for the current pipeline. The following
legacy utility can still read archived, flagged exports if you explicitly want
separate, unannotated review objects while retaining your existing
EcoTaxa objects, prepare an artifact-only add-on from those complete ZIPs:

```powershell
lisst-holo-addon archived_complete_exports `
  --output processed_data/ecotaxa_artifact_addons
```

The default scope is `artifacts`, and the stable suffix `__artifact_review_v1`
is added to each new object ID and image filename. Sample/acquisition IDs and
QC/depth metadata are retained. `object_original_id` links each review object to
the original; CSV ID mappings are also saved.

Upload ZIPs from the output's `upload/` subfolder. Every ZIP contains its own
edited TSV and matching images. The loose TSVs and ID mappings in `metadata/`
are for inspection and should be kept separate from the upload selection.

Annotations remain attached to the original IDs; the new objects start
unannotated. Reusing the same add-on/namespace keeps IDs stable for retries.
The optional `--scope all --namespace all_rois_review_v1` creates new copies of
all source ROIs, including retained detections.

## Entry points and existing imports

`workflow.py` routes CLI stages and `config.py` holds shared settings. The GUI
and its launchers have been removed. Choose R with `--analysis-language r`; use
`analysis/R/render_analysis.R` or RStudio to render the R Markdown report. The analysis package's `__init__.py` contains
the analysis/comparison orchestration.

Each stage package exposes readable imports, such as
`from holo_pipeline.pre_processing import index_deployment` and
`from holo_pipeline.processing import compile_deployment`. Package initializers
load the numbered implementation filenames using Python's import machinery.

Small files at the former flat module paths (`metadata.py`, `profiles.py`,
`holoview_processor.py`, `artifacts.py`, `images.py`, `plots.py`, and `labeling.py`)
preserve existing notebooks and scripts by forwarding to the numbered modules.
The `analysis`, `processing`, and `ecotaxa` packages preserve their former public
function imports. Scientific implementations live in the numbered files.
