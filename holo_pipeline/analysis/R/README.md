# Particle analysis in R

Python Steps 01–04 read the PGMs, select the downcast, reconstruct/focus images,
and write complete particle and processed-frame CSVs. R reads those CSVs for
statistics, ranked image crops, figures, and a parameterized HTML report.

Use R 4.2 or newer. Install the analysis/report dependencies once:

```r
install.packages(c("jsonlite", "dplyr", "tidyr", "ggplot2", "magick", "rmarkdown", "knitr"))
```

RStudio supplies Pandoc for reports. The rendering script also recognizes
Quarto's bundled Pandoc when Quarto is on PATH. On Linux, `magick` needs the
ImageMagick development libraries (for example `libmagick++-dev` on Ubuntu).

Run these commands from a repository checkout:

```sh
lisst-holo configs/my_deployment.json --stage process
lisst-holo configs/my_deployment.json --stage analyze --analysis-language r
```

If Rscript is not on PATH, add `--rscript "C:/Program Files/R/R-4.5.1/bin/Rscript.exe"`.
The R analysis switch keeps EcoTaxa packaging in Python, using the existing
stable object IDs. It refreshes the compiled tables before R runs so statistics
and EcoTaxa use the same configuration and frame selection.
Direct R scripts calculate analysis products only:

```sh
Rscript holo_pipeline/analysis/R/run_analysis.R configs/my_deployment.json
Rscript holo_pipeline/analysis/R/run_analysis.R configs/cast_a.json configs/cast_b.json
Rscript holo_pipeline/analysis/R/render_analysis.R configs/my_deployment.json
```

Add `--only DEPLOYMENT_KEY` to `run_analysis.R` to select one deployment, or
`--output reports/my_report.html` to `render_analysis.R` to choose a report path.
The rendering script's default configuration set covers the four LTP dates.
You can also open `analysis.Rmd` in RStudio and edit its `params$configs` list.
Configuration paths in the R Markdown YAML are relative to this R folder;
command-line configuration paths are relative to the working directory.

In the original project workspace these files live under
`holo_pipeline_app/holo_pipeline/analysis/R`; prepend `holo_pipeline_app/` to
the code/config paths shown above when working from the workspace root.

## Scientific rules and inputs

- Prefer `summaries/particles_compiled_downcast_raw.csv` and
  `frames_processed_downcast.csv`; complete historical `_all` tables are the
  fallback. Filtered-only tables are never silently substituted.
- Keep every compiled ROI. Artifact flags and manual exclusion CSVs do not
  remove particles or frames.
- Count every processed hologram, including empty frames, in the sampled-volume
  denominator. Unprocessed frames do not contribute volume.
- Use authoritative compiled frame depths, including previous depth corrections.
  R does not reread PGMs or change turnaround selection.
- Match Python's right-closed size classes, including the lowest boundary,
  sample SD, SE, nonmissing solidity counts, within-bin relative abundance, and
  strictly-greater-than aggregate threshold.
- Keep objects below the first size boundary in the particle tables and rankings;
  those objects are outside the configured size-class profiles.
- Rank by diameter descending, solidity descending, frame, and original ROI index.
  Crops use the existing focused mosaic, 20-pixel context, and zero-based,
  bottom/right-exclusive bounding boxes. Thumbnail aspect ratios are preserved.

## Files

| File | Purpose |
|---|---|
| `06_calculate_profiles.R` | Read configurations and complete tables; calculate/export profiles |
| `07_particle_images.R` | Rank and crop particles; assemble contact sheets |
| `08_plot_results.R` | Profile, distribution, depth/image, and size/solidity plots |
| `run_analysis.R` | Run R analysis for one or several workflow JSON files |
| `analysis.Rmd` | Parameterized report with counts, settings, figures, and provenance |
| `render_analysis.R` | Render the report with RStudio, Quarto, or system Pandoc |
| `tests/test_analysis.R` | Synthetic regression checks and optional report-render check |

Tables go to `processed_data/<system>/<site>/<date>/analysis_R/tables/`.
PNG/PDF figures and crops go to `figures/<system>/<site>/<date>/R/`.
Combined figures go to `figures/R/comparisons/`; the default self-contained report
is `figures/R/reports/holo_particle_analysis.html`. The R run manifest records
input checksums, counts, settings, source paths, and the R version.
Python analysis outputs and EcoTaxa objects are preserved separately.

```sh
Rscript holo_pipeline/analysis/R/tests/test_analysis.R --render
```
