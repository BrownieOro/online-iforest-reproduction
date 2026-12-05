"""Kiểm tra thực nghiệm Hạn chế 1 (experiments/exp4_recovery): dữ liệu, giao thức chấm và định nghĩa D_rec."""
import importlib.util
import json
import pickle
import sys
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from oif.forest import OnlineIsolationForest

EXP_DIR = Path(__file__).resolve().parents[1] / "experiments" / "exp4_recovery"


def _load(name):
    """Nạp một script trong experiments/exp4_recovery dưới tên module riêng."""
    if str(EXP_DIR) not in sys.path:
        sys.path.insert(0, str(EXP_DIR))
    spec = importlib.util.spec_from_file_location(f"exp4_{name}", EXP_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = _load("run")
analyze = _load("analyze")


def _args(tmp_path, **overrides):
    """Tham số nhỏ để chạy nhanh trong test."""
    base = dict(window_size=64, n_trees=4, eta=32.0, n_features=2, shift=6.0, radius=4.0,
                probe_size=20, checkpoints_per_window=16, asd_max_samples=64, output=tmp_path)
    base.update(overrides)
    return Namespace(**base)


def test_stream_is_deterministic_and_switches_regime_at_t0():
    X1, t0 = run.make_stream(3, 256, 2, 6.0)
    X2, _ = run.make_stream(3, 256, 2, 6.0)
    assert t0 == 640 and X1.shape == (1280, 2)
    np.testing.assert_array_equal(X1, X2)
    _, center_b = run.regime_centers(2, 6.0)
    assert np.linalg.norm(center_b) == pytest.approx(6.0)
    assert np.allclose(X1[:t0].mean(0), 0.0, atol=0.15)
    assert np.allclose(X1[t0:].mean(0), center_b, atol=0.15)


def test_probes_do_not_depend_on_window_and_follow_scenario():
    p = run.make_probes(0, "s2_swap", 2, 6.0, 4.0, 100)
    q = run.make_probes(0, "s2_swap", 2, 6.0, 4.0, 100)
    np.testing.assert_array_equal(p["post"][0], q["post"][0])
    Xq, yq = p["post"]
    center_a, center_b = run.regime_centers(2, 6.0)
    assert yq.sum() == 100 and len(yq) == 200
    assert np.allclose(Xq[yq == 1].mean(0), center_a, atol=0.3)   # bất thường sau drift = chế độ A
    assert np.allclose(Xq[yq == 0].mean(0), center_b, atol=0.3)
    Xs, ys = run.make_probes(0, "s1_shift", 2, 6.0, 4.0, 100)["post"]
    far = Xs[ys == 1]
    assert (np.linalg.norm(far - center_a, axis=1) >= 4.0).all()
    assert (np.linalg.norm(far - center_b, axis=1) >= 4.0).all()


def test_score_samples_does_not_change_forest_state():
    X, _ = run.make_stream(1, 64, 2, 6.0)
    forest = OnlineIsolationForest(4, 64, 32.0, 1)
    forest.learn_batch(X[:100])
    before = pickle.dumps(forest)
    forest.score_samples(run.make_probes(1, "s2_swap", 2, 6.0, 4.0, 20)["post"][0])
    assert pickle.dumps(forest) == before


@pytest.mark.parametrize("aucs, threshold, expected", [
    ([0.1, 0.9, 0.95, 0.96, 0.97], 0.8, 1),          # phục hồi tại điểm thứ 2
    ([0.1, 0.9, 0.5, 0.9, 0.9, 0.9], 0.8, 3),        # điểm 1 không giữ được 2 điểm kế tiếp
    ([None, 0.9, 0.9, 0.9], 0.8, 1),                 # None (chưa chấm) tính là chưa đạt
    ([0.1, 0.2, 0.3, 0.9, 0.9], 0.8, None),          # chỉ còn 1 điểm phía sau → kiểm duyệt
    ([0.1, 0.2, 0.9, 0.9, 0.9], 0.8, 2),             # đủ đúng 2 điểm phía sau ở cuối luồng
])
def test_recovery_delay(aucs, threshold, expected):
    js = [16 * i for i in range(len(aucs))]
    got = analyze.recovery_delay(js, aucs, threshold)
    assert got == (None if expected is None else js[expected])


def test_tail_median_uses_reference_range_only():
    js = list(range(0, 41))  # ω = 16
    aucs = [0.0] * 24 + [1.0] * 17  # j = 24..40 là 1,5ω..2,5ω
    assert analyze.tail_median(js, aucs, 16) == 1.0
    with pytest.raises(ValueError):
        analyze.tail_median(js, [None] * 41, 16)


def test_run_once_writes_c5_files_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setenv("WANDB_MODE", "disabled")
    args = _args(tmp_path)
    for model in ("oif", "oif_reset"):
        out, status = run.run_once("s2_swap", model, 0, args)
        assert status == "done"
        assert {p.name for p in out.iterdir()} == {"config.json", "metrics.json", "predictions.csv"}
    m = json.loads((tmp_path / "s2_swap" / "oif_w64_seed0" / "metrics.json").read_text(encoding="utf-8"))
    aucs = m["checkpoints"]["roc_auc"]
    assert m["checkpoints"]["j"] == list(range(0, 161, 4)) and len(aucs) == 41
    assert all(0.0 <= a <= 1.0 for a in aucs)
    # ω = 64 nên δ = log4(2) = 0,5: cây chỉ tách 1 tầng, AUC trước drift chỉ cần > 0,5.
    assert m["pre_drift_auc"] > 0.5 and aucs[0] < 0.5   # đảo vai: ngay sau drift AUC thấp
    r = json.loads((tmp_path / "s2_swap" / "oif_reset_w64_seed0" / "metrics.json").read_text(encoding="utf-8"))
    assert r["checkpoints"]["roc_auc"][0] is None and r["pre_drift_auc"] is None
    lines = (tmp_path / "s2_swap" / "oif_w64_seed0" / "predictions.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "checkpoint_j,probe_index,anomaly_score,label" and len(lines) == 1 + 41 * 40
    assert run.run_once("s2_swap", "oif", 0, args)[1] == "skipped"
    with pytest.raises(RuntimeError):
        run.run_once("s2_swap", "oif", 0, _args(tmp_path, eta=16.0))
    rows = analyze.analyze(analyze.load_runs(tmp_path))
    assert {r["model"] for r in rows} == {"oif", "oif_reset"}


def test_run_once_is_reproducible(tmp_path, monkeypatch):
    monkeypatch.setenv("WANDB_MODE", "disabled")
    a = run.run_once("s2_swap", "oif", 2, _args(tmp_path / "a"))[0]
    b = run.run_once("s2_swap", "oif", 2, _args(tmp_path / "b"))[0]
    assert (a / "predictions.csv").read_bytes() == (b / "predictions.csv").read_bytes()
