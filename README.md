# LISSTHOLO2_Tahoe

Process Lake Tahoe LISST-Holo2 PGM deployments into particle measurements,
compiled CSVs, depth profiles, plots, and EcoTaxa import packages.

```text
PGMs -> select downcast -> reconstruct/focus particles -> compiled CSV
     -> statistics from all ROIs -> plots and particle images -> EcoTaxa
```

## 1. Setup

Use 64-bit Python 3.12 for the HoloView example. In Windows Anaconda Prompt,
run one box at a time. For an existing clone, run `git pull --ff-only` in the
repository folder and activate your existing `holoview` environment.

```cmd
git clone https://github.com/DanteCapone/LISSTHOLO2_Tahoe.git
```

```cmd
cd LISSTHOLO2_Tahoe
```

```cmd
conda create -n holoview python=3.12 pip -y
```

```cmd
conda activate holoview
```

If an existing environment reports `No module named pip`, run
`conda install -n holoview pip -y` before installing the project.

```cmd
python -m pip install -e ".[holoview,dev]" "pyopia==2.19.0"
```

```cmd
python scripts/setup_holoview.py
```

Setup downloads the pinned HoloView source, checks its checksum, and applies
the Tahoe compatibility and image-processing changes. Conda supplies Tkinter
on Windows. See the [dependency details](docs/holoview_dependency.md).

## Try the August LTP cast

This smoke test runs the full pipeline on five real PGMs from the August 20,
2026 LTP cast (deployment 1784). Each frame contains one of the five largest
detections in the full downcast, ranked by area-equivalent diameter.

| Full-cast rank | Frame | Diameter (µm) | Depth (m) |
|---:|---|---:|---:|
| 1 | 071-0290 | 673 | 125.8 |
| 2 | 071-0257 | 621 | 111.6 |
| 3 | 071-0238 | 491 | 103.6 |
| 4 | 071-0276 | 453 | 119.9 |
| 5 | 071-0292 | 442 | 126.9 |

From the repository folder, reconstruct and analyze the [five PGMs](examples/august-ltp-1784/)
at 0.5 mm intervals over 0-50 mm:

```cmd
lisst-holo configs/smoke-test.json --stage all
```

[View the expected plots and measurement tables](examples/august-ltp-1784/expected/).
The reference run detected 295 particles across the five frames. Two exceeded
500 micrometers in area-equivalent diameter.

The example estimates the background from the five supplied frames. The full
cast used neighboring frames, so individual measurements can differ from the
reference diameters above. Selection favors large particles, which limits
interpretation of the example's size distribution and depth profiles.

Open the plots in Windows:

```cmd
explorer "august-ltp-output\figures\tahoe\ltp\20260820\plots"
```

The largest-particles-by-depth PNG shows focused particle crops. Open
the summary folder for the per-detection table, `particles_compiled_downcast.csv`:

```cmd
explorer "august-ltp-output\processed\tahoe\ltp\20260820\summaries"
```

## 2. Process a deployment

1. Put the raw PGMs in `data/YYYYMMDD_SITE_DEPLOYMENT_HOLO/`, or use an external
   folder.
2. Copy `configs/example_single_cast.json`, then edit its `raw_dir`, site, date,
   and deployment ID. Paths in a config are relative to that JSON file; absolute
   paths also work.
3. Run the stages below, inspecting the turnaround QC plot after indexing.

```bash
lisst-holo configs/my_deployment.json --stage index
lisst-holo configs/my_deployment.json --stage process
lisst-holo configs/my_deployment.json --stage analyze
```

`process` finishes with `particles_compiled_downcast_raw.csv`. `analyze` retains every detected ROI,
calculates profiles, creates plots/crops, and exports EcoTaxa files
when enabled in the config. To export an existing analysis independently:

```bash
lisst-holo configs/my_deployment.json --stage ecotaxa
```

Use `--stage all` to run the standard stages together, or `--stage compile` to
compile existing frame CSVs. Set `max_frames` to 5 or 10 for a trial and `null`
for a complete run. With `overwrite: false`, completed frame CSVs are skipped
when resuming. Analysis of incomplete processing reports partial coverage.

The current Tahoe defaults use depths >1 m through turnaround, 0-50 mm optical
reconstruction at 0.5 mm spacing, 1 m profile bins, size classes of 20-50,
50-100, 100-200, and >200 micrometers, and 0.001855 L sampled per hologram.

### Use an external depth file

When PGM depth is missing or stuck, add an `external_depth` object to the
deployment in your JSON config. Indexing matches the CSV before surface
exclusion, turnaround selection and reconstruction. For example, to fill
missing readings from a CSV with columns `frame,depth_m`:

```json
"external_depth": {"source_csv": "../data/depth.csv", "mode": "fill_missing"}
```

For the July 28 Shasta cast, start with [example_shasta.json](configs/example_shasta.json).
It reads the companion LISST-200X file and uses `replace` because the sampled
HOLO frames report a constant 1.7 m. See the [Shasta setup, clock alignment
and QC checks](docs/workflow.md#external-depth-files).

## Analysis in R and R Markdown

Particle analysis now has separate `R/` and `python/` implementations. The
desktop GUI and its launchers have been removed. Python remains the default
analysis engine for existing CLI jobs; select R explicitly:

```bash
lisst-holo configs/my_deployment.json --stage analyze --analysis-language r
Rscript holo_pipeline/analysis/R/render_analysis.R configs/my_deployment.json
```

The R workflow reads the complete compiled particle/frame CSVs, keeps all ROIs,
and reproduces the Python profile statistics and rankings. It writes separate
R tables, image crops and PNG/PDF figures, plus a self-contained HTML report.
Python continues to handle PGM reconstruction and EcoTaxa packaging.

See the [R setup and report instructions](holo_pipeline/analysis/R/README.md)
and the parameterized [R Markdown source](holo_pipeline/analysis/R/analysis.Rmd).
Run R regression checks with
`Rscript holo_pipeline/analysis/R/tests/test_analysis.R --render`.

## 3. Files and outputs

| Folder | Purpose |
|---|---|
| `holo_pipeline/pre_processing/` | Step 01: metadata, session/downcast selection, QC |
| `holo_pipeline/processing/` | Steps 02-04: reconstruction, frame processing, compiled CSV |
| `holo_pipeline/analysis/python/` | Python particle statistics, plots and optional manual classification |
| `holo_pipeline/analysis/R/` | R statistics, ranked images, plots and R Markdown reports |
| `holo_pipeline/ecotaxa/` | Step 10: object metadata, image crops, typed TSVs, ZIPs |
| `configs/` | Example and LTP/MLTP deployment configurations |
| `tests/` | Synthetic metadata, concentration, plotting, and export tests |

Outputs go to `processed_data/<system>/<site>/<date>/` and
`figures/<system>/<site>/<date>/`. Raw PGMs, generated products, downloaded
HoloView code, and local workspace files are excluded from Git.

See the [numbered stage map](holo_pipeline/README.md) and
[full workflow documentation](docs/workflow.md) for more detail.


  ```bash
  python scripts/run_configured_holo_batch.py configs/mltp_596_597_598_0p5mm.json --state workspace/mltp_state.json
  ```

- Optional across-date LTP plots, after the standard analyses finish:
  `python scripts/analysis/11_ltp_compiled_distributions.py`.

Run the unit tests with `python -m pytest`. In Windows Anaconda Prompt, if pytest reports access denied while creating its temporary folder, give it a fresh folder dedicated to this run:

```cmd
python -m pytest --basetemp "%LOCALAPPDATA%\holo-pytest-%RANDOM%-%RANDOM%"
```
