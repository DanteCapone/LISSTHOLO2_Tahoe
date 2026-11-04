# HOLO pipeline stage map

Read the numbered implementation files in this order. Run deployments through
`lisst-holo` or the GUI so configuration, paths, and resume behavior stay consistent.

| Folder | File | Responsibility |
|---|---|---|
| `pre_processing` | [01_index_pgms.py](pre_processing/01_index_pgms.py) | Read PGM metadata, separate sessions, select downcasts, save selection QC. |
| `processing` | [02_reconstruct_holograms.py](processing/02_reconstruct_holograms.py) | Correct backgrounds, reconstruct optical planes, detect/focus particles, measure each frame. |
| `processing` | [03_process_frames.py](processing/03_process_frames.py) | Run selected frames serially, resume completed work, checkpoint status, release Box cache. |
| `processing` | [04_compile_particles.py](processing/04_compile_particles.py) | Join per-frame measurements and save the unfiltered compiled particle CSV and processed-frame table. |
| `analysis` | [05_filter_artifacts.py](analysis/05_filter_artifacts.py) | Flag edge truncation, frame bursts, and reconstruction texture, preserving rejection reasons. |
| `analysis` | [06_calculate_profiles.py](analysis/06_calculate_profiles.py) | Calculate concentration, size/solidity statistics, relative abundance, and large-particle profiles. |
| `analysis` | [07_particle_images.py](analysis/07_particle_images.py) | Crop the largest retained particles and assemble contact sheets. |
| `analysis` | [08_plot_results.py](analysis/08_plot_results.py) | Draw profiles, size distributions, depth/image plots, and size-versus-solidity plots. |
| `analysis` | [09_manual_classification.py](analysis/09_manual_classification.py) | Optionally build a crop library and label folders for manual classification. |
| `ecotaxa` | [10_export_ecotaxa.py](ecotaxa/10_export_ecotaxa.py) | Compile object metadata, crop all detected ROIs, and write EcoTaxa TSVs and ZIPs. |
| `ecotaxa` | [11_prepare_review_addon.py](ecotaxa/11_prepare_review_addon.py) | Optionally prepare artifact-only review ZIPs with new IDs and original-ID mappings. |

## Processing ends at the compiled CSV

`--stage process` runs reconstruction and frame processing, then Step 04 writes:

- `summaries/particles_compiled_downcast_raw.csv`: valid measured detections before artifact filtering;
- `summaries/frames_processed_downcast.csv`: processed frames, including empty frames.

`--stage compile` repeats only Step 04 on existing frame products. Unfinished
frames are excluded from both particle counts and sampled-volume denominators;
the console reports partial coverage.

`--stage analyze` uses the selected per-frame measurements to apply QC and
calculate statistics. It preserves the raw CSV, writes the QC-filtered
`particles_compiled_downcast.csv`, and saves complete QC records in
`particles_compiled_downcast_all.csv`. Recompiling frame tables during analysis
also allows existing deployments to be analyzed without reconstructing them.

EcoTaxa exports include all detections with their analysis/QC status. Automatic
exports run after the analysis figures when `ecotaxa_export_enabled` is true.
`--stage ecotaxa` exports an existing analysis independently. Step 09 remains
optional and is available through `python -m holo_pipeline.labeling`.

## Depth spikes and reviewed artifacts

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

Reviewed artifacts can be recorded in
`summaries/manual_artifact_exclusions.csv`, with columns `frame`, `roi_index`,
and `reason`. Analysis requires each entry to match exactly one detection,
excludes it from retained statistics and rankings, and preserves it with an
`artifact_manual_exclusion` flag and review reason in the complete table and
EcoTaxa export. Keep this review CSV with the deployment data when transferring
or regenerating analyses. Rank numbers are not stable detection identifiers.

## Add artifact ROIs while preserving existing annotations

Step 10 includes retained and artifact-flagged detections in each standard ZIP.
If you want separate, unannotated review objects while retaining your existing
EcoTaxa objects, prepare an artifact-only add-on from those complete ZIPs:

```powershell
lisst-holo-addon processed_data/ecotaxa_uploads `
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

`workflow.py` routes CLI stages, `config.py` holds shared settings, and `gui.py`
provides the desktop interface. The analysis package's `__init__.py` contains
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
