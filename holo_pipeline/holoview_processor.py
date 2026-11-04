"""Compatibility import; implementation moved to processing/02_reconstruct_holograms.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".processing.02_reconstruct_holograms", __package__)
sys.modules[__name__] = _step
