"""Install the pinned HoloView source with the Tahoe workflow's three changes.

Run after installing this repository's [holoview] dependencies. The downloaded
file stays outside version control in holo_processing/HoloView.py. --source
accepts an offline copy of the original upstream file with the same checksum.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen


REPO_ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_COMMIT = "9b18822d7fef9ee0a7b602ec219a95a8f85271bd"
UPSTREAM_URL = (
    "https://raw.githubusercontent.com/klarrieu/holo_processing/"
    f"{UPSTREAM_COMMIT}/HoloView.py"
)
UPSTREAM_SHA256 = "1aa30d4aacd40b73e55a2524e304e59e70f760f9e5535a7c1abc37a5187de598"
PATCHED_SHA256 = "06d8ba0ab549209fae5eba41b9d11e6f4bb722c4ae8809ffa035e920813fb46c"
PATCHES = (
    ("dtype=np.complex_)", "dtype=np.complex128)"),
    ("self.corr_img.astype(np.int_)", "self.corr_img.astype(np.intp)"),
    (
        "            self.focused_img = holo.rescale_image(self.focused_img)\n            '''",
        "            self.focused_img = holo.rescale_image(self.focused_img)\n"
        "            self.focused_img = exposure.equalize_adapthist(self.focused_img, "
        "kernel_size=50, clip_limit=0.03)\n            '''",
    ),
)


def prepare_source(payload: bytes) -> str:
    """Verify the upstream file, apply known changes, and verify the result."""
    # Verify provenance before making any changes to downloaded executable code.
    if hashlib.sha256(payload).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("HoloView upstream checksum mismatch; no file was installed.")
    # Upstream stores CRLF newlines; use LF for deterministic cross-platform patches.
    source = payload.decode("utf-8").replace("\r\n", "\n")
    for old, new in PATCHES:
        if source.count(old) != 1:
            raise ValueError("Expected HoloView patch context was not found exactly once.")
        source = source.replace(old, new, 1)
    # Match the HoloView source used by the established Tahoe processing exactly.
    if hashlib.sha256(source.encode("utf-8")).hexdigest() != PATCHED_SHA256:
        raise ValueError("Patched HoloView checksum mismatch; no file was installed.")
    return source


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Offline copy of original upstream HoloView.py")
    args = parser.parse_args()
    destination = REPO_ROOT / "holo_processing" / "HoloView.py"
    if destination.exists():
        existing = destination.read_text(encoding="utf-8").encode("utf-8")
        if hashlib.sha256(existing).hexdigest() == PATCHED_SHA256:
            print(f"HoloView is already ready: {destination}")
            return
        raise RuntimeError(
            f"An existing HoloView file differs from the pinned version: {destination}. "
            "Preserve your changes and use HOLOVIEW_SOURCE_DIR to select custom code."
        )

    # Download only the required source file, or validate an offline copy.
    if args.source:
        payload = args.source.read_bytes()
    else:
        request = Request(UPSTREAM_URL, headers={"User-Agent": "LISSTHOLO2-Tahoe-setup"})
        with urlopen(request, timeout=60) as response:
            payload = response.read()
    source = prepare_source(payload)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(source, encoding="utf-8", newline="\n")
    (destination.parent / "UPSTREAM.json").write_text(
        json.dumps(
            {"repository": "https://github.com/klarrieu/holo_processing",
             "commit": UPSTREAM_COMMIT, "source_url": UPSTREAM_URL,
             "upstream_sha256": UPSTREAM_SHA256, "patched_sha256": PATCHED_SHA256},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"HoloView is ready: {destination}")


if __name__ == "__main__":
    main()
