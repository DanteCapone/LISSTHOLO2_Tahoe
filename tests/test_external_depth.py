"""Exercise both missing and constant instrument depths through deployment indexing."""

import struct

import pandas as pd
import pytest

from holo_pipeline.config import config_from_dict, load_config, save_config
from holo_pipeline.pre_processing import index_deployment, load_or_index
from holo_pipeline.processing import compile_particles


def make_cast(tmp_path, **options):
    for i, trailer in enumerate([b"", b"Depth 1.7 meters", b"Depth -- meters"]):
        payload = b"P5\n2 2 255\n" + bytes(4) + struct.pack("<i", 1704067200 + i)
        (tmp_path / f"064-{i:04}.pgm").write_bytes(payload + trailer)
    data = {
        "deployments": [{
            "raw_dir": ".", "system": "shasta", "site": "lake", "date": "20240101",
            "external_depth": {"source_csv": "depth.csv", **options},
        }],
        "processed_root": "processed", "figure_root": "plots",
        "filters": {"turnaround_smoothing_frames": 1},
    }
    config = config_from_dict(data, tmp_path)
    save_config(config, tmp_path / "config.json")
    return load_config(tmp_path / "config.json")


def test_fill_missing_cache_and_recompile(tmp_path):
    source = tmp_path / "depth.csv"
    source.write_text("frame,depth_m\n064-0002.pgm,4\n064-0001,9\n064-0000,0\n")
    cfg = make_cast(tmp_path)
    dep = cfg.deployments[0]
    frames = index_deployment(cfg, dep)
    assert frames.depth_m.tolist() == [0, 1.7, 4]
    assert frames.depth_source.tolist() == ["external", "embedded", "external"]
    assert frames.selected_for_processing.tolist() == [False, True, True]
    assert pd.isna(frames.raw_depth_m.iloc[2])

    source.write_text("frame,depth_m\n064-0000,0\n064-0002,6\n")
    assert load_or_index(cfg, dep).depth_m.tolist() == [0, 1.7, 6]
    stats = cfg.frames_dir(dep) / "064-0002_roi_stats.csv"
    stats.write_text("equivalent_diameter_area,depth,solidity\n82,100,0.9\n")
    particles, _ = compile_particles(cfg, dep)
    assert particles.depth.tolist() == [6]
    assert particles.depth_source.tolist() == ["external"]
    assert particles.depth_bin_lower_m.tolist() == [6]


def test_replace_stuck_depth_using_lisst200x(tmp_path):
    rows = []
    for second, depth in [(0, 1.7), (2, 9.7)]:
        row = [0] * 61
        row[40] = depth
        row[42:48] = [2023, 12, 31, 23, 59, 50 + second]
        rows.append(row)
    pd.DataFrame(rows).to_csv(tmp_path / "depth.csv", header=False, index=False)
    cfg = make_cast(tmp_path, mode="replace", format="lisst200x",
                    surface_reference_m=1.7, clock_offset_s=10)
    dep = cfg.deployments[0]
    frames = index_deployment(cfg, dep)
    assert frames.depth_m.tolist() == pytest.approx([0, 4, 8])
    assert frames.raw_depth_m.iloc[1] == 1.7
    dep.external_depth.max_gap_s = 1
    indexed = load_or_index(cfg, dep).set_index("frame")
    assert indexed.loc["064-0001", "depth_source"] == "unmatched"
    assert not indexed.loc["064-0001", "selected_for_processing"]


def test_logger_coverage_and_duplicate_frames(tmp_path):
    source = tmp_path / "depth.csv"
    source.write_text("timestamp,depth_m\n2024-01-01T00:00:01Z,3\n2024-01-01T00:00:02Z,5\n")
    cfg = make_cast(tmp_path, mode="replace")
    dep = cfg.deployments[0]
    indexed = index_deployment(cfg, dep).set_index("frame")
    assert indexed.loc["064-0000", "depth_source"] == "unmatched"
    assert pd.isna(indexed.loc["064-0000", "depth_m"])
    source.write_text("frame,depth_m\n064-0001,3\n064-0001.pgm,5\n")
    with pytest.raises(ValueError, match="unique"):
        load_or_index(cfg, dep)
