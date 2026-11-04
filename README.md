# LISSTHOLO2_Tahoe

Process Lake Tahoe LISST-Holo2 PGM deployments into particle measurements,
compiled CSVs, depth profiles, plots, and EcoTaxa import packages.

```text
PGMs -> select downcast -> reconstruct/focus particles -> compiled CSV
     -> artifact QC and statistics -> plots and particle images -> EcoTaxa
```

## Setup

Use Python 3.12 (64-bit recommended). From a terminal:

```bash
git clone https://github.com/DanteCapone/LISSTHOLO2_Tahoe.git
cd LISSTHOLO2_Tahoe
conda create -n holoview python=3.12 -y
conda activate holoview
python -m pip install -e ".[holoview,dev]"
python scripts/setup_holoview.py
```

The last command downloads a checksum-verified version of
[Kenneth Larrieu's HoloView](https://github.com/klarrieu/holo_processing), applies
the three Tahoe compatibility/image-processing changes used in this workflow,
and saves it in the ignored `holo_processing/` folder. See
[dependency details](docs/holoview_dependency.md). Python needs Tkinter for
HoloView and the desktop GUI; Conda includes it on Windows.

## Process a deployment

1. Put the raw PGMs in `data/YYYYMMDD_SITE_DEPLOYMENT_HOLO/`, or use an external
   folder. For Box data, make the folder available offline before a standard run.
2. Copy `configs/example_single_cast.json`, then edit its `raw_dir`, site, date,
   and deployment ID. Paths in a config are relative to that JSON file; absolute
   paths also work.
3. Run the stages below, inspecting the turnaround QC plot after indexing.

```bash
lisst-holo configs/my_deployment.json --stage index
lisst-holo configs/my_deployment.json --stage process
lisst-holo configs/my_deployment.json --stage analyze
```

`process` finishes with `particles_compiled_downcast_raw.csv`. `analyze` applies
artifact QC, calculates profiles, creates plots/crops, and exports EcoTaxa files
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

## Files and outputs

| Folder | Purpose |
|---|---|
| `holo_pipeline/pre_processing/` | Step 01: metadata, session/downcast selection, QC |
| `holo_pipeline/processing/` | Steps 02-04: reconstruction, frame processing, compiled CSV |
| `holo_pipeline/analysis/` | Steps 05-09: artifact QC, statistics, plots, optional manual classification |
| `holo_pipeline/ecotaxa/` | Step 10: object metadata, image crops, typed TSVs, ZIPs |
| `configs/` | Example and LTP/MLTP deployment configurations |
| `tests/` | Synthetic metadata, concentration, plotting, and export tests |

Outputs go to `processed_data/<system>/<site>/<date>/` and
`figures/<system>/<site>/<date>/`. Raw PGMs, generated products, downloaded
HoloView code, and local workspace files are excluded from Git.

See the [numbered stage map](holo_pipeline/README.md) and
[full workflow documentation](docs/workflow.md) for more detail.

## Other ways to run

- Desktop GUI: `lisst-holo-gui` (or `launch_gui.bat` on Windows).
- Notebook: `notebooks/HOLO_pipeline_workflow.ipynb` after installing `.[notebook]`.
- Serial MLTP batch with periodic Box cache-release requests during indexing:

  ```bash
  python scripts/run_configured_holo_batch.py configs/mltp_596_597_598_0p5mm.json --state workspace/mltp_state.json
  ```

- Optional across-date LTP plots, after the standard analyses finish:
  `python scripts/analysis/11_ltp_compiled_distributions.py`.

Run the tests with `python -m pytest`. They use synthetic data; they do not
reconstruct a real deployment.
