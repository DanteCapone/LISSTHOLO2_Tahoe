"""Verify new-ID exports preserve originals and keep TSV/image references aligned."""

import csv
import hashlib
import io
import zipfile

import pytest
from PIL import Image

from holo_pipeline.ecotaxa import build_review_addon


def _source_archive(tmp_path):
    rows = [
        {"object_id": "cast__roi_0", "img_file_name": "roi_0.png", "img_rank": "0",
         "object_analysis_status": "retained", "object_artifact_flag": "0",
         "object_artifact_keep": "1", "object_artifact_reason": "retained",
         "sample_id": "sample", "acq_id": "acquisition", "process_id": "process"},
        {"object_id": "cast__roi_1", "img_file_name": "roi_1.png", "img_rank": "0",
         "object_analysis_status": "artifact_filtered", "object_artifact_flag": "1",
         "object_artifact_keep": "0", "object_artifact_reason": "manual_review:bubble",
         "sample_id": "sample", "acq_id": "acquisition", "process_id": "process"},
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerow({key: "[f]" if key in {"img_rank", "object_artifact_flag", "object_artifact_keep"}
                     else "[t]" for key in rows[0]})
    writer.writerows(rows)
    png = io.BytesIO()
    Image.new("L", (4, 4), 128).save(png, format="PNG")
    source = tmp_path / "ecotaxa_original.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("ecotaxa_original.tsv", buffer.getvalue())
        for row in rows:
            archive.writestr(row["img_file_name"], png.getvalue())
    return source, rows, png.getvalue()


def _read_addon(path):
    with zipfile.ZipFile(path) as archive:
        tsv = next(name for name in archive.namelist() if name.endswith(".tsv"))
        reader = csv.DictReader(io.StringIO(archive.read(tsv).decode()), delimiter="\t")
        types = next(reader)
        return list(reader), types, archive.namelist()


def test_artifact_addon_has_new_ids_matching_images_and_preserves_source(tmp_path):
    source, originals, png = _source_archive(tmp_path)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    result = build_review_addon(source, tmp_path / "review")
    rows, types, names = _read_addon(result["archive_path"])
    assert len(rows) == result["n_artifact_objects"] == result["n_objects"] == 1
    row = rows[0]
    assert row["object_original_id"] == originals[1]["object_id"]
    assert row["object_id"] not in {item["object_id"] for item in originals}
    assert row["object_id"].endswith("__artifact_review_v1")
    assert row["img_file_name"] in names
    assert row["object_artifact_reason"] == "manual_review:bubble"
    assert row["sample_id"] == "sample" and row["acq_id"] == "acquisition"
    assert types["object_original_id"] == "[t]"
    with zipfile.ZipFile(result["archive_path"]) as archive:
        assert archive.read(row["img_file_name"]) == png
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    assert result["tsv_path"].endswith(".tsv")
    assert (tmp_path / "review/upload").is_dir()
    assert not list((tmp_path / "review/upload").glob("*.tsv"))
    with open(result["id_mapping_path"], newline="") as handle:
        mapping = list(csv.DictReader(handle))
    assert mapping[0]["new_object_id"] == row["object_id"]


def test_all_roi_export_includes_artifacts_and_reuses_ids_on_retry(tmp_path):
    source, originals, _ = _source_archive(tmp_path)
    first = build_review_addon(source, tmp_path / "review", scope="all", namespace="all_rois_review_v1")
    rows, _, names = _read_addon(first["archive_path"])
    assert len(rows) == first["n_objects"] == 2
    assert first["n_artifact_objects"] == 1
    assert {row["object_original_id"] for row in rows} == {row["object_id"] for row in originals}
    assert len(names) == 3
    second = build_review_addon(source, tmp_path / "review", scope="all", namespace="all_rois_review_v1")
    retried, _, _ = _read_addon(second["archive_path"])
    assert [row["object_id"] for row in retried] == [row["object_id"] for row in rows]


def test_addon_rejects_missing_source_images(tmp_path):
    source, _, _ = _source_archive(tmp_path)
    with zipfile.ZipFile(source) as original:
        tsv = original.read("ecotaxa_original.tsv")
    missing = tmp_path / "ecotaxa_missing.zip"
    with zipfile.ZipFile(missing, "w") as archive:
        archive.writestr("ecotaxa_missing.tsv", tsv)
    with pytest.raises(ValueError, match="missing 1 referenced images"):
        build_review_addon(missing, tmp_path / "review")


def test_addon_rejects_path_characters_in_namespace(tmp_path):
    source, _, _ = _source_archive(tmp_path)
    with pytest.raises(ValueError, match="namespace"):
        build_review_addon(source, tmp_path / "review", namespace="../other")
