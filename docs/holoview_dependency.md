# HoloView dependency

The reconstruction wrapper uses Kenneth Larrieu's
[holo_processing/HoloView.py](https://github.com/klarrieu/holo_processing/blob/9b18822d7fef9ee0a7b602ec219a95a8f85271bd/HoloView.py)
for metadata, ROI detection, and Sobel focusing. The numerical reconstruction
and serial batch logic live in this repository's numbered processing files.

`python scripts/setup_holoview.py` downloads the original file at commit
`9b18822d7fef9ee0a7b602ec219a95a8f85271bd`, verifies its SHA-256 checksum, and
applies exactly the local changes used by the Tahoe workflow:

1. Use `np.complex128` instead of the removed `np.complex_` alias.
2. Use `np.intp` in the optional local-Otsu branch.
3. Apply adaptive histogram equalization to the saved focused image, matching
   the established Tahoe mosaic and image-feature calculations.

The setup script verifies the patched file against the known working version
and records provenance in `holo_processing/UPSTREAM.json`. This folder is ignored
by Git. Repeating setup leaves an identical file in place; it stops if an
existing file has other changes.

For offline installation, provide the original upstream file:

```bash
python scripts/setup_holoview.py --source /path/to/original/HoloView.py
```

To use a separate checkout, set `HOLOVIEW_SOURCE_DIR` to the directory containing
`HoloView.py`. The loader supports both upstream's root-file layout and the
historical `scripts/hologram_processing/` layout. Custom source can change
measurements and image QC; the setup command reproduces the pinned Tahoe version.
