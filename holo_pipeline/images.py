"""Compatibility import; implementation moved to analysis/python/07_particle_images.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".analysis.python.07_particle_images", __package__)
sys.modules[__name__] = _step
