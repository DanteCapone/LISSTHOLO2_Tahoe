"""EcoTaxa: Steps 10-11 package complete detections and optional new-ID add-ons."""

from importlib import import_module

export = import_module(".10_export_ecotaxa", __name__)
export_ecotaxa_rois = export.export_ecotaxa_rois
export_existing_analysis = export.export_existing_analysis

review_addon = import_module(".11_prepare_review_addon", __name__)
build_review_addon = review_addon.build_review_addon
review_addon_main = review_addon.main


def __getattr__(name: str):
    """Keep helper imports from the former flat ecotaxa module working."""
    return getattr(export, name)
