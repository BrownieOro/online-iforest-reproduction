"""Kiểm tra thực nghiệm Hạn chế 2 (experiments/exp5_limit2_sweep): lưới, phân loại, C5 và tái lập."""
import importlib.util
import json
import sys
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

EXP_DIR = Path(__file__).resolve().parents[1] / "experiments" / "exp5_limit2_sweep"


def _load(name):
    if str(EXP_DIR) not in sys.path:
        sys.path.insert(0, str(EXP_DIR))
    spec = importlib.util.spec_from_file_location(f"exp5_{name}", EXP_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = _load("run")
analyze = _load("analyze")


def test_build_grid_deduplicates_anchor_config():
    tasks = run.build_grid(
        windows=[256, 2048],
        etas=[16.0, 32.0],
        seeds=[0, 1],
        fixed_delta=3.0,
        include_coupled=True,
        include_decoupled_omega=True,
        include_eta=True,
        anchor_omega=2048,
        default_eta=32.0,
    )
    # 2 coupled + 2 decoupled_omega + 1 new eta (16.0) = 5 configs * 2 seeds = 10 tasks
    assert len(tasks) == 10
    anchor = [t for t in tasks if t[0] == 2048 and t[1] == 32.0 and t[2] == 3.0 and t[4] == 0]
    assert len(anchor) == 1
    assert anchor[0][3] == ["eta_decoupled", "omega_decoupled"]


def test_run_once_writes_c5_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setenv("WANDB_MODE", "disabled")
    rng = np.random.default_rng(123)
    X = rng.normal(size=(400, 4))
    y = np.zeros(400, dtype=int)
    y[50::10] = 1
    args = Namespace(
        n_trees=4, batch_size=50, eval_window=200, eval_step=100, output=tmp_path
    )
    out1, status1 = run.run_once(128, 16.0, 2.0, ["omega_decoupled"], 0, X, y, "dummy_sha", args)
    assert status1 == "done"
    for fname in ("config.json", "metrics.json", "predictions.csv"):
        assert (out1 / fname).is_file()
    cfg = json.loads((out1 / "config.json").read_text(encoding="utf-8"))
    assert cfg["max_depth"] == 2.0
    assert cfg["depth_mode"] == "fixed"

    out2, status2 = run.run_once(128, 16.0, 2.0, ["omega_decoupled"], 0, X, y, "dummy_sha", args)
    assert status2 == "skipped"
    assert out1 == out2

    # Different max_depth at existing directory would conflict unless different folder name
    out3, status3 = run.run_once(128, 16.0, None, ["omega_coupled"], 0, X, y, "dummy_sha", args)
    assert status3 == "done"
    assert out3 != out1


def test_classify_groups_shares_anchor_into_both_decoupled_groups(tmp_path):
    anchor_dir = tmp_path / "w2048_eta32_d3_seed0"
    anchor_dir.mkdir()
    metrics = {
        "window_size": 2048, "eta": 32.0, "max_depth": 3.0, "depth_mode": "fixed",
        "seed": 0, "n_evaluated": 100, "roc_auc": 0.75, "average_precision": 0.2,
        "learn_seconds": 1.0, "score_seconds": 0.5, "total_seconds": 1.5,
        "segments": [{"segment": 1, "roc_auc": 0.75}],
    }
    (anchor_dir / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    loaded = analyze.load_runs(tmp_path)
    rows = analyze.classify_groups(loaded, fixed_delta=3.0, anchor_omega=2048, default_eta=32.0)
    groups = sorted(r["group"] for r in rows)
    assert groups == ["eta_decoupled", "omega_decoupled"]
