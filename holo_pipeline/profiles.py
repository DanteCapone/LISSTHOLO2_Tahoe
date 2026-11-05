"""Compatibility import; implementation moved to analysis/python/06_calculate_profiles.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".analysis.python.06_calculate_profiles", __package__)
sys.modules[__name__] = _step
