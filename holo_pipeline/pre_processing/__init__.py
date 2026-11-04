"""Pre-processing: Step 01 reads metadata and selects the downcast."""

from importlib import import_module

# Numbered filenames show execution order; these exports keep normal Python imports.
metadata = import_module(".01_index_pgms", __name__)
index_deployment = metadata.index_deployment
load_or_index = metadata.load_or_index
pgm_files = metadata.pgm_files
read_pgm_metadata = metadata.read_pgm_metadata
