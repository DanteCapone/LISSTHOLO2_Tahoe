"""Step 11 (optional): prepare an EcoTaxa review add-on with new object IDs.

Input: complete EcoTaxa ZIP exports, including their artifact-QC fields.
Output: flat upload ZIPs, edited TSVs, and original-to-new ID mapping CSVs.
Existing EcoTaxa objects keep their annotations; new objects start unannotated.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path


PROVENANCE_FIELDS = (
    "object_original_id", "object_original_img_file_name",
    "object_review_export_scope", "object_review_export_namespace",
)


def _is_artifact(row: dict[str, str]) -> bool:
    if row.get("object_analysis_status", "").strip().lower() == "artifact_filtered":
        return True
    for field, rejected_value in (("object_artifact_flag", 1.0), ("object_artifact_keep", 0.0)):
        value = row.get(field, "").strip()
        if value:
            try:
                if float(value) == rejected_value:
                    return True
            except ValueError:
                pass
    return False


def build_review_addon(
    source_zip: Path,
    output_dir: Path,
    *,
    scope: str = "artifacts",
    namespace: str = "artifact_review_v1",
) -> dict[str, object]:
    """Create new review objects without changing any original IDs or archives."""
    if scope not in {"artifacts", "all"}:
        raise ValueError("scope must be 'artifacts' or 'all'")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", namespace):
        raise ValueError("namespace must contain 1-64 letters, numbers, underscores, or hyphens")
    source_zip = Path(source_zip)
    output_dir = Path(output_dir)
    upload_dir = output_dir / "upload"
    metadata_dir = output_dir / "metadata"
    upload_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir.mkdir(parents=True, exist_ok=True)

    # 11.1 Read the complete export, including EcoTaxa's second-row type codes.
    with zipfile.ZipFile(source_zip) as source:
        members = source.namelist()
        if len(members) != len(set(members)):
            raise ValueError("Source archive contains duplicate filenames")
        tsv_names = [name for name in members if Path(name).name.startswith("ecotaxa") and name.endswith(".tsv")]
        if len(tsv_names) != 1:
            raise ValueError("Source ZIP must contain exactly one ecotaxa*.tsv file")
        tsv_name = tsv_names[0]
        reader = csv.DictReader(io.StringIO(source.read(tsv_name).decode("utf-8-sig")), delimiter="\t")
        columns = reader.fieldnames
        if not columns or not {"object_id", "img_file_name"}.issubset(columns):
            raise ValueError("Source TSV must contain object_id and img_file_name")
        type_codes = next(reader, None)
        if not type_codes or type_codes.get("object_id") != "[t]":
            raise ValueError("Source TSV is missing its EcoTaxa type-code row")
        if set(PROVENANCE_FIELDS).intersection(columns):
            raise ValueError("Use an original export, rather than nesting a previous review add-on")
        if scope == "artifacts" and not {
            "object_analysis_status", "object_artifact_flag", "object_artifact_keep"
        }.intersection(columns):
            raise ValueError("Artifact-only exports require artifact-QC fields")

        # 11.2 Keep every requested detection, including reviewed bubble/frame artifacts.
        selected = [row for row in reader if scope == "all" or _is_artifact(row)]
        original_ids = [row["object_id"] for row in selected]
        if len(original_ids) != len(set(original_ids)):
            raise ValueError("Source export has duplicate object IDs")
        if not selected:
            raise ValueError(f"No ROIs match scope {scope!r} in {source_zip.name}")
        prefix = Path(tsv_name).parent
        image_members = [str(prefix / row["img_file_name"]).replace("\\", "/") for row in selected]
        missing = [name for name in image_members if name not in members]
        if missing:
            raise ValueError(f"Source ZIP is missing {len(missing)} referenced images")

        stem = source_zip.stem + "__" + namespace
        output_zip = upload_dir / f"{stem}.zip"
        if output_zip.resolve() == source_zip.resolve():
            raise ValueError("The add-on must not replace its source archive")
        output_tsv_name = stem + ".tsv"
        columns = [*columns, *PROVENANCE_FIELDS]
        type_codes = {**type_codes, **{field: "[t]" for field in PROVENANCE_FIELDS}}
        metadata_rows = []
        mappings = []
        for row in selected:
            # 11.3 Stable new IDs allow retries; the original identity remains traceable.
            original_id = row["object_id"]
            original_image = row["img_file_name"]
            new_id = original_id + "__" + namespace
            new_image = new_id + Path(original_image).suffix.lower()
            if len(new_id) > 255 or len(new_image) > 255:
                raise ValueError("The review namespace makes an EcoTaxa ID/filename too long")
            metadata_rows.append({
                **row, "object_id": new_id, "img_file_name": new_image,
                "object_original_id": original_id,
                "object_original_img_file_name": original_image,
                "object_review_export_scope": scope,
                "object_review_export_namespace": namespace,
            })
            mappings.append({"original_object_id": original_id, "new_object_id": new_id,
                             "original_image": original_image, "new_image": new_image})
        contents = io.StringIO(newline="")
        writer = csv.DictWriter(contents, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerow(type_codes)
        writer.writerows(metadata_rows)
        payload = contents.getvalue().encode("utf-8")

        # 11.4 Package only the edited TSV and the matching images at one ZIP level.
        temporary = output_zip.with_suffix(".zip.tmp")
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED) as target:
            target.writestr(output_tsv_name, payload)
            for member, row in zip(image_members, metadata_rows):
                target.writestr(row["img_file_name"], source.read(member))
        temporary.replace(output_zip)
    # Keep the edited TSV and mapping available for inspection outside the upload ZIP.
    (metadata_dir / output_tsv_name).write_bytes(payload)
    mapping_path = metadata_dir / f"{stem}_id_mapping.csv"
    with mapping_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(mappings[0]))
        writer.writeheader()
        writer.writerows(mappings)
    return {"source_zip": str(source_zip.resolve()), "archive_path": str(output_zip.resolve()),
            "tsv_path": str((metadata_dir / output_tsv_name).resolve()),
            "id_mapping_path": str(mapping_path.resolve()), "scope": scope,
            "namespace": namespace, "n_objects": len(metadata_rows),
            "n_artifact_objects": sum(_is_artifact(row) for row in selected),
            "sha256": hashlib.sha256(output_zip.read_bytes()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="One original ZIP, or a folder of original ZIPs")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scope", choices=("artifacts", "all"), default="artifacts")
    parser.add_argument("--namespace", help="Stable suffix for the new object IDs")
    args = parser.parse_args()
    archives = sorted(args.source.glob("*.zip")) if args.source.is_dir() else [args.source]
    if not archives:
        raise ValueError("No source ZIP archives found")
    namespace = args.namespace or ("artifact_review_v1" if args.scope == "artifacts" else "all_rois_review_v1")
    results = [build_review_addon(path, args.output, scope=args.scope, namespace=namespace) for path in archives]
    (args.output / "addon_inventory.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    (args.output / "README.txt").write_text(
        "EcoTaxa review upload\n\n"
        f"Scope: {args.scope}; namespace: {namespace}.\n"
        "Upload the ZIPs in upload/. Each ZIP already contains its TSV and matching images.\n"
        "The loose TSVs and original-to-new ID mappings in metadata/ are for inspection.\n"
        "Existing annotations remain attached to the original object IDs. New IDs create unannotated objects.\n"
        "The object_original_id field links each new object to its original.\n"
        "Retrying these same ZIPs reuses the same IDs; use Skip objects already imported when resuming.\n",
        encoding="utf-8",
    )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
