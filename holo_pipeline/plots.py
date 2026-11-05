"""Compatibility import; implementation moved to analysis/python/08_plot_results.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".analysis.python.08_plot_results", __package__)
sys.modules[__name__] = _step
