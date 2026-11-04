"""Check setup boundaries and paths used by a standalone repository checkout."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def setup_module_object():
    spec = importlib.util.spec_from_file_location("setup_holoview", ROOT / "scripts/setup_holoview.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_rejects_unexpected_upstream_content():
    setup = setup_module_object()
    with pytest.raises(ValueError, match="upstream checksum mismatch"):
        setup.prepare_source(b"unexpected upstream code")


def test_setup_preserves_an_existing_custom_dependency(tmp_path, monkeypatch):
    setup = setup_module_object()
    monkeypatch.setattr(setup, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["setup_holoview.py"])
    destination = tmp_path / "holo_processing/HoloView.py"
    destination.parent.mkdir()
    destination.write_text("custom local changes", encoding="utf-8")
    with pytest.raises(RuntimeError, match="differs from the pinned version"):
        setup.main()
    assert destination.read_text() == "custom local changes"


def test_setup_skips_download_when_dependency_is_already_ready(tmp_path, monkeypatch):
    setup = setup_module_object()
    content = "verified source\n"
    monkeypatch.setattr(setup, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(setup, "PATCHED_SHA256", hashlib.sha256(content.encode()).hexdigest())
    monkeypatch.setattr("sys.argv", ["setup_holoview.py"])
    destination = tmp_path / "holo_processing/HoloView.py"
    destination.parent.mkdir()
    destination.write_text(content, encoding="utf-8")

    def unexpected_download(*args, **kwargs):
        raise AssertionError("An identical installed dependency should not be downloaded again")

    monkeypatch.setattr(setup, "urlopen", unexpected_download)
    setup.main()
    assert destination.read_text() == content


def test_example_paths_are_relative_to_the_repository_root():
    config_path = ROOT / "configs/example_single_cast.json"
    config = json.loads(config_path.read_text())
    assert (config_path.parent / config["deployments"][0]["raw_dir"]).resolve() == (
        ROOT / "data/20260915_MLTP_598_HOLO"
    ).resolve()
    assert (config_path.parent / config["processed_root"]).resolve() == ROOT / "processed_data"
    assert (config_path.parent / config["figure_root"]).resolve() == ROOT / "figures"


def test_holoview_loader_supports_downloaded_root_layout():
    from holo_pipeline.processing import reconstruction

    assert ROOT / "holo_processing" in reconstruction._candidate_source_dirs()
