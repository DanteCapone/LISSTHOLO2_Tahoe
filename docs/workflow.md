# LISST-Holo2 sequential processing pipeline

This repository turns a folder of LISST-Holo2 `.pgm` files into an auditable,
resumable set of HoloView products:

```text
1. Index PGMs -> 2. Run HoloView -> 3. Analyze and plot
```

The final stage creates depth profiles, compiled particle tables, focused
particle crops, a mosaic of the largest particles, and plots that position the
top particle images at their observed depths. Multiple deployments can be run
together and compared with the same settings.

## What each stage does

1. **Index PGMs** reads only the metadata trailer of every PGM, separates
   acquisition sessions, removes the surface interval, and keeps the downcast
   through the maximum-depth turnaround. It writes a frame manifest and a QC
   plot before expensive image processing begins.
2. **Run HoloView** applies the established rolling-background correction,
   float32 reconstruction, ROI detection, and Sobel focusing. It writes one ROI
   table and one focused mosaic per frame, then compiles the unfiltered
   detections into `particles_compiled_downcast_raw.csv`. Completed frames are
   skipped, so a stopped run can be resumed.
3. **Analyze and plot** compiles every detected ROI from the selected frames,
   calculates profiles using all processed frames as the sampled-volume
   denominator, exports every
   detected ROI as a cast-level EcoTaxa package, and creates ranked particle
   crops and plots.

## Numbered pipeline files

The maintained implementations are grouped by responsibility inside
`holo_pipeline/`. Each numbered file starts with its inputs and outputs and has
comments explaining the main operations. See the [stage map](../holo_pipeline/README.md)
for the processing/analysis boundary and the compatibility imports.

```text
holo_pipeline/
  pre_processing/
    01_index_pgms.py
  processing/
    02_reconstruct_holograms.py
    03_process_frames.py
    04_compile_particles.py
  analysis/
    python/
      05_filter_artifacts.py         # historical, inactive
      06_calculate_profiles.py
      07_particle_images.py
      08_plot_results.py
      09_manual_classification.py    # optional
    R/
      06_calculate_profiles.R
      07_particle_images.R
      08_plot_results.R
      run_analysis.R
      analysis.Rmd
      render_analysis.R
  ecotaxa/
    10_export_ecotaxa.py
```

`workflow.py` and `config.py` provide CLI routing and shared configuration.
The analysis package's `__init__.py` coordinates Python Steps 06-08 and the
optional automatic Step 10 export. Step 09 is requested separately.

## Installation

Use 64-bit Python 3.10 or newer. The tested Windows environment uses Python
3.12 and PyOPIA 2.16.

```powershell
git clone <THIS-REPOSITORY-URL> lisst-holo-pipeline
cd lisst-holo-pipeline

conda create -n holoview python=3.12 -y
conda activate holoview
python -m pip install -e ".[holoview,dev]"
```

HoloView itself is maintained in the `holo_processing` repository. Clone it as
a sibling of this repository:

```powershell
git clone https://github.com/klarrieu/holo_processing.git
```

```text
projects/
  holo_processing/
    scripts/hologram_processing/HoloView.py
  lisst-holo-pipeline/
```

For any other location, set `HOLOVIEW_SOURCE_DIR` to the directory containing
`HoloView.py`:

```powershell
$env:HOLOVIEW_SOURCE_DIR = 'C:\path\to\holo_processing\scripts\hologram_processing'
```

The pipeline also recognizes the historical project layout at
`../CascadeProjects/windsurf-project/scripts/hologram_processing`.

## R analysis and R Markdown

Particle analysis is organized into `holo_pipeline/analysis/R/` and
`holo_pipeline/analysis/python/`. Both implementations retain every ROI and use
all processed frames in sampled volume. The desktop GUI and launchers are removed.

After Python processing finishes, choose the analysis engine:

```sh
lisst-holo configs/my_cast.json --stage analyze --analysis-language r
lisst-holo configs/my_cast.json --stage analyze --analysis-language python
Rscript holo_pipeline/analysis/R/render_analysis.R configs/my_cast.json
```

R provides concentration, size/solidity statistics, relative abundance,
large-particle profiles, ranked crops/contact sheets, PNG/PDF figures and an
HTML R Markdown report. R outputs are separate from Python outputs. EcoTaxa
packaging uses the existing Python export stage and stable original object IDs.
See the [R instructions](../holo_pipeline/analysis/R/README.md) for dependencies,
multiple deployments, report parameters and output locations.

## Reproducible route: configuration + CLI

Copy `configs/example_single_cast.json` and edit the deployment and output
paths. Paths may be absolute or relative to the JSON file.

```powershell
lisst-holo configs/my_cast.json --stage index
lisst-holo configs/my_cast.json --stage process
lisst-holo configs/my_cast.json --stage analyze
```

The `process` stage finishes by writing the unfiltered compiled particle CSV
and its processed-frame table. To compile existing per-frame outputs without
reconstructing any images, use:

```powershell
lisst-holo configs/my_cast.json --stage compile
```

Analysis retains every compiled ROI and writes the same complete detections to
`particles_compiled_downcast.csv` and `particles_compiled_downcast_all.csv`.
The raw processing CSV is preserved separately. Automatic and manual artifact
exclusions no longer run, including when older JSON settings request them.

To backfill EcoTaxa packages from an existing retained-particle analysis without
rerunning plots or statistics:

```powershell
lisst-holo configs/my_cast.json --stage ecotaxa
```

To run all stages sequentially:

```powershell
lisst-holo configs/my_cast.json --stage all
```

A configuration may list multiple deployments. Use `--only MLTP` or repeat
`--only` with deployment keys to run a subset. The analyze stage also creates
comparison plots when two or more deployments are selected.

When a raw folder contains multiple filename prefixes but only some are valid
casts, set `include_frame_prefixes` on that deployment (for example,
`["058"]`). Indexing then avoids opening or downloading unrelated PGMs.

The default reconstruction step is **0.5 mm**. Existing JSON configurations
that specify `step_z_mm` continue to use their explicit value.

## Build a manual-classification image library

After the analyze stage, combine every focused detection larger than 100 um
across the deployments in a configuration:

```powershell
python -m holo_pipeline.labeling configs/my_casts.json `
  ..\data\holo_gt100um_manual_classification_0p5mm
```

The new folder contains `to_classify/`, a provenance-rich `manifest.csv`, and
empty folders below `labels/` for aggregate size classes, phytoplankton,
copepods, rotifers, Daphnia, Bosmina, artifacts, other, and uncertain images.
Manually move each crop from `to_classify/` into one label folder. The source
deployment, cast, frame, ROI index, and measured size remain encoded in its
filename, so combining casts does not lose provenance.

## Main settings

The JSON configuration keeps scientific choices with each run:

- `surface_exclusion_m`: discard frames at or above this shallow depth;
- `turnaround_smoothing_frames`: rolling-median window used to find maximum
  downcast depth;
- `min_z_mm`, `max_z_mm`, `step_z_mm`: HoloView reconstruction volume; the
  default step is 0.5 mm;
- `max_frames`: optional small-run limit; use `null` for the full cast;
- `dehydrate_raw_after_processing`: on Windows/Box, return PGMs to online-only
  after their rolling-background window is no longer needed;
- `size_edges_um`: plotted particle-size boundaries;
- `depth_bin_m`: profile bin width;
- `aggregate_cutoff_um`: threshold for aggregate/star highlighting;
- `top_mosaic_n`: number of largest crops in the contact sheet, up to 50;
- `top_depth_images_n`: number of top crops placed on the depth plot, up to 10.
- `ecotaxa_export_enabled`: crop every detected ROI into an EcoTaxa package,
  using stable original object IDs;
- `ecotaxa_crop_padding_px`: context pixels retained around each ROI; and
- `ecotaxa_make_zip`: create an upload-ready ZIP beside each cast export folder.

## ROI retention and historical artifact diagnostics

Every detected ROI from the selected, processed downcast frames is retained in
analysis and the standard EcoTaxa export, including putative artifacts and
objects smaller than the plotted size classes. No automatic artifact classifier,
manual exclusion CSV, or artifact-review crop stage runs in routine analysis.
All processed frames, including empty frames, contribute sampled water volume.
The depth, downcast, valid-measurement, and configured size-class rules still apply.

The historical classifier and add-on utility remain available for reproducing
archived work, but they are outside the active pipeline. Standard EcoTaxa ZIPs
already contain the formerly rejected crops under their original object IDs;
new-ID review ZIPs are unnecessary for making those ROIs available. Existing
EcoTaxa annotations remain attached to those original IDs.

See the [stage map](../holo_pipeline/README.md#depth-spikes-and-historical-artifact-reviews)
for moving-median depth correction and historical review provenance.

## Outputs

Each deployment is written below the configured processed and figure roots:

```text
processed_data/<system>/<site>/<YYYYMMDD>/
  deployment.json
  frames/
    <frame>_roi_stats.csv
    <frame>_mosaic.png
  summaries/
    frame_metadata.csv
    downcast_manifest.csv
    turnaround_summary.csv
    processing_status.csv
    particles_compiled_downcast_raw.csv
    frames_processed_downcast.csv
    particles_compiled_downcast.csv
    particles_compiled_downcast_all.csv
    frames_in_analysis_downcast_all.csv
    *_profiles_*.csv
    analysis_run.json
  ecotaxa/<cast>/
    <unique_object_id>.png
    ecotaxa_<deployment>__<cast>.tsv
    ecotaxa_<deployment>__<cast>.zip
    export_status.csv

figures/<system>/<site>/<YYYYMMDD>/
  quality_control/
    turnaround_selection_<cast>.png
  plots/
    number_concentration_profiles_by_size_facet.png
    mean_size_profiles_by_size_facet.png
    mean_solidity_profiles_by_size_facet.png
    particle_size_distribution.png
    largest_particle_images_by_depth_<cast>.png
    particle_size_vs_solidity_<cast>.png
  particle_images/<cast>/
    rois/
    mosaics/largest_top_<N>.png
```

Plots are exported as both PNG and PDF. CSV and JSON files preserve the inputs,
selection, denominators, and settings behind each result.

Each EcoTaxa import folder contains its PNG ROI images beside one
`ecotaxa*.tsv` metadata file. The TSV uses tab separators, column names on line 1,
`[t]`/`[f]` type codes on line 2, and one image record on every later line. The
mandatory `img_file_name` and globally unique `object_id` fields are included;
`img_rank` is numeric and starts at 0. All metadata columns use EcoTaxa level
prefixes (`img_`, `object_`, `sample_`, `acq_`, or `process_`). Object dates and
times use the accepted compact UTC forms `YYYYMMDD` and `HHMMSS`. Images are
8-bit grayscale PNGs, which is one of EcoTaxa's supported image formats. Object,
sample, acquisition, depth, temperature, artifact-QC, and HoloView feature
metadata are repeated on each image row.

The ZIP mirrors that upload folder: its `ecotaxa*.tsv` and every PNG are at the
same archive level, and every `img_file_name` resolves directly to a ZIP member.
Several cast folders or ZIPs can therefore be placed beneath one main import
folder for recursive EcoTaxa import. Unique TSV names allow EcoTaxa's
"Skip tsv that have already been imported" option to support incremental uploads.

## Important operating notes

- HoloView processing is memory intensive and intentionally serial. A smaller
  `step_z_mm` creates more planes and uses more memory.
- Make Box/OneDrive PGM folders available offline before indexing or processing.
- Empty processed frames remain in the concentration denominator. Frames that
  have not yet been processed are excluded and reported as a partial-analysis
  warning.
- Raw PGMs and generated outputs should remain outside Git. The supplied
  `.gitignore` excludes the local workspace and common large HOLO products.

## Tests

The tests use synthetic metadata and particle tables; they do not process a
real hologram.

```powershell
python -m pytest
```

Before publishing a public repository, choose and add the license appropriate
for the HoloView and project authors.
