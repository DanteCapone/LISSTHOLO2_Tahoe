# Particle analysis: R and Python

Both implementations read the complete measurements and frame tables created
by Python processing Steps 01–04. They retain every compiled ROI and count all
processed frames, including empty frames, in sampled volume.

- [`R/`](R/README.md): R profile calculations, ranked image crops, figures,
  command-line runner, and [`analysis.Rmd`](R/analysis.Rmd).
- [`python/`](python/): the original Python implementations of Steps 06–09,
  plus the retired Step 05 diagnostic utility.
- `__init__.py`: the Python analysis/comparison controller and stable imports
  used by the rest of the pipeline.

```sh
lisst-holo configs/deployment.json --stage analyze --analysis-language r
lisst-holo configs/deployment.json --stage analyze --analysis-language python
Rscript holo_pipeline/analysis/R/render_analysis.R configs/deployment.json
```

The CLI defaults to Python for compatibility with existing jobs. R writes
tables under each deployment's `analysis_R/` folder and figures under `R/`,
allowing side-by-side comparisons. The desktop GUI and its launchers have been
removed; configurations, CLI commands, and the R Markdown report are the entry
points. EcoTaxa metadata/image packaging remains in `ecotaxa/`.
