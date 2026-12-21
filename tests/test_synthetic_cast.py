from pathlib import Path

from holo_pipeline.config import load_config
from holo_pipeline.pre_processing import index_deployment, load_or_index


def test_bundled_smoke_cast_keeps_whole_and_fractional_timestamps(tmp_path):
    root = Path(__file__).resolve().parents[1]
    config = load_config(root / "configs" / "synthetic-test.json")
    config.processed_root = tmp_path / "processed"
    config.figure_root = tmp_path / "figures"
    deployment, = config.deployments

    fresh = index_deployment(config, deployment)
    cached = load_or_index(config, deployment)
    for frames in (fresh, cached):
        assert len(frames) == 13
        assert frames["timestamp"].notna().all()
        assert frames["timestamp"].is_monotonic_increasing
        selected = frames.loc[frames["selected_for_processing"], "frame_number"]
        assert selected.tolist() == list(range(2, 11))
