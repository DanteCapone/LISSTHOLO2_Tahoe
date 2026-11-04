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
