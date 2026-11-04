"""Compatibility import; implementation moved to pre_processing/01_index_pgms.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".pre_processing.01_index_pgms", __package__)
sys.modules[__name__] = _step
