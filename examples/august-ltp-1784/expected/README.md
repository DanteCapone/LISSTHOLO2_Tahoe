# Expected output for the August LTP five-frame example

These results came from the five bundled PGMs using Python 3.12 on Windows,
PyOPIA 2.19.0 and the pinned HoloView source. From the repository root, run:

```cmd
lisst-holo configs/smoke-test.json --stage all
```

## Check the measurements

Open `august-ltp-output/processed/tahoe/ltp/20260820/summaries/particles_compiled_downcast.csv`
and count the rows for each `frame`. Each row represents one detected particle.

| Frame | Expected detections |
|---|---:|
| 071-0238 | 78 |
| 071-0257 | 62 |
| 071-0276 | 51 |
| 071-0290 | 62 |
| 071-0292 | 42 |
| **Total** | **295** |

Two detections have `equivalent_diameter_area` greater than 500 micrometers.
For a closer comparison, match rows by `frame` and `roi_index` in the
[reference particle table](summaries/particles_compiled_downcast.csv).
The reference CSVs express file paths relative to the repository root. A local
run writes absolute paths. Allow for floating-point rounding when comparing
measurements across environments.

The [summary tables](summaries/) also include the five processed frames and the
1 m profiles for concentration, size, solidity, relative abundance and aggregates.
These profiles describe the five frames selected for large particles.

## Check the images

Compare your PNGs in `august-ltp-output/figures/tahoe/ltp/20260820/` with the
[reference gallery](plots/). It includes six analysis plots, the turnaround QC
plot and the contact sheet of the 50 largest detections.

![Largest 50 detections from the five example frames](plots/largest_top_50.png)
