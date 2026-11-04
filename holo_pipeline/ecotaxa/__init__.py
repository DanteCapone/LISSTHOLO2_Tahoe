"""EcoTaxa: Step 10 packages focused images and object metadata for import."""

from importlib import import_module

export = import_module(".10_export_ecotaxa", __name__)
export_ecotaxa_rois = export.export_ecotaxa_rois
export_existing_analysis = export.export_existing_analysis


def __getattr__(name: str):
    """Keep helper imports from the former flat ecotaxa module working."""
    return getattr(export, name)
