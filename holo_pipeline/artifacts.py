"""Compatibility import; implementation moved to analysis/python/05_filter_artifacts.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".analysis.python.05_filter_artifacts", __package__)
sys.modules[__name__] = _step
