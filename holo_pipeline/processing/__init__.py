"""Processing: Steps 02-04 turn selected PGMs into a compiled particle CSV."""

from importlib import import_module

# Load numbered implementation files once and expose stable, readable imports.
reconstruction = import_module(".02_reconstruct_holograms", __name__)
process_one = reconstruction.process_one
rolling_background = reconstruction.rolling_background
resolve_holoview_class = reconstruction.resolve_holoview_class

frames = import_module(".03_process_frames", __name__)
process_deployment = frames.process_deployment
_dehydrate_box_file = frames._dehydrate_box_file
_processor = frames._processor

compilation = import_module(".04_compile_particles", __name__)
compile_deployment = compilation.compile_deployment
compile_particles = compilation.compile_particles
retained_frames = compilation.retained_frames
size_labels = compilation.size_labels
add_size_classes = compilation.add_size_classes
GROUP_COLUMNS = compilation.GROUP_COLUMNS
PARTICLE_COLUMNS = compilation.PARTICLE_COLUMNS
