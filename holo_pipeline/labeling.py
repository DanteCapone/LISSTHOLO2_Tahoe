"""Compatibility import; implementation moved to analysis/python/09_manual_classification.py."""

import sys
from importlib import import_module

# Keep existing notebooks, scripts, and in-flight jobs on the same implementation.
_step = import_module(".analysis.python.09_manual_classification", __package__)

if __name__ == "__main__":
    _step.main()
else:
    sys.modules[__name__] = _step
