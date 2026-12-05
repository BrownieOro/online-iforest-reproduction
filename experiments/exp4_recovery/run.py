"""Thực nghiệm kiểm chứng Hạn chế 1: độ trễ phục hồi của OIF sau một drift có kiểm soát.

Luồng tổng hợp gồm 2,5ω mẫu của chế độ A = N(0, I_d), rồi 2,5ω mẫu của chế độ B = N(μ, I_d),
với ||μ|| = `shift`. Luồng học không chứa bất thường. Chất lượng được đo trên một tập đánh giá
cố định (không bao giờ được học) tại các điểm kiểm tra cách nhau ω/16 mẫu sau drift.

Kịch bản:
- `s2_swap` (đảo vai): sau drift, bất thường là mẫu của chế độ A (vùng bình thường cũ).
- `s1_shift` (dịch chuyển): bất thường lấy đều trong hộp bao, cách cả hai tâm ít nhất `radius`.

Mô hình:
- `oif`: OnlineIsolationForest của nhóm, học toàn bộ luồng.
- `oif_reset`: OIF mới khởi tạo đúng tại mốc drift, chỉ học dữ liệu sau drift (đối chứng biết trước mốc).
- `asdifor`: SlidingIForest dùng lại từ experiments/exp2_drift/run.py (huấn luyện lại mỗi ω mẫu).

Mỗi run (kịch bản, mô hình, ω, seed) ghi config.json, predictions.csv rồi metrics.json (Contract C5)
vào `<output>/<kịch bản>/<mô hình>_w<ω>_seed<seed>/`. Run đã có metrics.json được bỏ qua, nên chạy
lại sau khi bị ngắt sẽ tiếp tục từ chỗ dừng.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import platform
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import sklearn
from sklearn.metrics import roc_auc_score

from oif.forest import OnlineIsolationForest
from oif.tracking import log_run

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ("s2_swap", "s1_shift")
MODELS = ("oif", "oif_reset", "asdifor")
PRE_WINDOWS = 2.5   # số cửa sổ ω trước drift
POST_WINDOWS = 2.5  # số cửa sổ ω sau drift
# Các khóa config phải trùng khi bỏ qua một run đã có, để không trộn kết quả khác cấu hình.
CONFIG_KEYS = ("scenario", "model", "seed", "window_size", "eta", "n_trees", "n_features",
               "shift", "radius", "probe_size", "checkpoints_per_window", "asd_max_samples")


def regime_centers(n_features, shift):
    """Tâm hai chế độ: A tại gốc, B trên đường chéo, khoảng cách hai tâm bằng `shift`.

    Trả về (center_a, center_b), mỗi mảng có kích thước (n_features,).
    """
    center_a = np.zeros(n_features)
    center_b = np.full(n_features, shift / np.sqrt(n_features))
    return center_a, center_b


def make_stream(seed, window_size, n_features, shift):
    """Sinh luồng học sạch: 2,5ω mẫu chế độ A rồi 2,5ω mẫu chế độ B.

    Dùng bộ sinh `default_rng([seed, 1])`, tách biệt với tập đánh giá và với seed cây.
    Trả về (X, t0): X có kích thước (5ω, d), t0 = chỉ số mẫu đầu tiên sau drift.
    """
    rng = np.random.default_rng([seed, 1])
    center_a, center_b = regime_centers(n_features, shift)
    n_pre = int(round(PRE_WINDOWS * window_size))
    n_post = int(round(POST_WINDOWS * window_size))
    X = np.vstack([rng.normal(center_a, 1.0, size=(n_pre, n_features)),
                   rng.normal(center_b, 1.0, size=(n_post, n_features))])
    return X, n_pre


def _uniform_far(rng, n, n_features, shift, radius):
    """Lấy n điểm đều trong hộp bao hai chế độ (nới 6 mỗi phía), cách cả hai tâm ít nhất `radius`."""
    center_a, center_b = regime_centers(n_features, shift)
    low = np.minimum(center_a, center_b) - 6.0
    high = np.maximum(center_a, center_b) + 6.0
    kept = []
    while sum(len(k) for k in kept) < n:
        cand = rng.uniform(low, high, size=(4 * n, n_features))
        far = ((np.linalg.norm(cand - center_a, axis=1) >= radius)
               & (np.linalg.norm(cand - center_b, axis=1) >= radius))
        kept.append(cand[far])
    return np.vstack(kept)[:n]


def make_probes(seed, scenario, n_features, shift, radius, probe_size):
    """Sinh hai tập đánh giá cố định (trước và sau drift), mỗi tập `probe_size` mẫu mỗi lớp.

    Nhãn 0 = bình thường, 1 = bất thường. Dùng bộ sinh `default_rng([seed, 2])`; tập đánh giá
    không phụ thuộc ω, nên mọi mô hình và mọi ω trong cùng seed dùng chung tập đánh giá.
    Trả về dict {"pre": (X, y), "post": (X, y)}.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"scenario must be one of {SCENARIOS}")
    rng = np.random.default_rng([seed, 2])
    center_a, center_b = regime_centers(n_features, shift)
    normal_pre = rng.normal(center_a, 1.0, size=(probe_size, n_features))
    normal_post = rng.normal(center_b, 1.0, size=(probe_size, n_features))
    if scenario == "s2_swap":
        anomaly_pre = rng.normal(center_b, 1.0, size=(probe_size, n_features))
        anomaly_post = rng.normal(center_a, 1.0, size=(probe_size, n_features))
    else:
        far = _uniform_far(rng, 2 * probe_size, n_features, shift, radius)
        anomaly_pre, anomaly_post = far[:probe_size], far[probe_size:]
    y = np.r_[np.zeros(probe_size, dtype=int), np.ones(probe_size, dtype=int)]
    return {"pre": (np.vstack([normal_pre, anomaly_pre]), y),
            "post": (np.vstack([normal_post, anomaly_post]), y.copy())}


def _load_sliding_iforest():
    """Nạp lớp SlidingIForest từ experiments/exp2_drift/run.py để dùng lại, không chép code."""
    path = ROOT / "experiments" / "exp2_drift" / "run.py"
    spec = importlib.util.spec_from_file_location("exp2_drift_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SlidingIForest


def make_model(name, seed, args):
    """Khởi tạo mô hình theo tên; trả (model, params) để ghi vào config.

    OIF nhận seed thí nghiệm làm forest seed (cây i dùng seed * n_trees + i).
    """
    if name in ("oif", "oif_reset"):
        params = {"n_trees": args.n_trees, "window_size": args.window_size, "eta": args.eta,
                  "forest_seed": seed, "tree_seeds": f"seed * {args.n_trees} + i"}
        return OnlineIsolationForest(args.n_trees, args.window_size, args.eta, seed), params
    if name == "asdifor":
        params = {"implementation": "SlidingIForest from experiments/exp2_drift/run.py",
                  "n_estimators": args.n_trees, "window_size": args.window_size,
                  "max_samples": args.asd_max_samples, "seed": seed}
        sliding = _load_sliding_iforest()
        return sliding(args.window_size, args.n_trees, args.asd_max_samples, seed), params
    raise ValueError(f"model must be one of {MODELS}")


def _auc(y, scores):
    """ROC-AUC của điểm bất thường (cao = bất thường)."""
    return float(roc_auc_score(y, scores))


def _git(*cmd):
    """Chạy lệnh git chỉ đọc ở gốc repo; trả stdout hoặc None nếu lỗi."""
    try:
        return subprocess.run(["git", *cmd], cwd=ROOT, check=True, capture_output=True,
                              text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _sha256(*arrays):
    """Băm sha256 nội dung các mảng numpy để ghi dấu dữ liệu sinh ra."""
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(a, dtype=float).tobytes())
    return h.hexdigest()


def build_config(scenario, model_name, seed, args, params, t0, n_post, step, data_sha256):
    """Tạo config.json của một run (C5): tham số, dữ liệu, thứ tự học/chấm và cách đo thời gian."""
    status = _git("status", "--porcelain")
    return {
        "experiment": "limitation1_recovery",
        "tags": ["verification", "limitation1", scenario, model_name],
        "scenario": scenario, "model": model_name, "seed": seed,
        "window_size": args.window_size, "eta": args.eta, "n_trees": args.n_trees,
        "n_features": args.n_features, "shift": args.shift, "radius": args.radius,
        "probe_size": args.probe_size, "checkpoints_per_window": args.checkpoints_per_window,
        "asd_max_samples": args.asd_max_samples,
        "model_params": params,
        "stream": {"regime_a": "N(0, I_d)", "regime_b": "N(mu, I_d), mu = shift/sqrt(d) * 1",
                   "n_pre_drift": t0, "n_post_drift": n_post, "drift_index": t0,
                   "contamination": 0.0, "rng": "default_rng([seed, 1])"},
        "probes": {"rng": "default_rng([seed, 2])", "per_class": args.probe_size,
                   "s2_swap": "post anomalies ~ regime A; pre anomalies ~ regime B",
                   "s1_shift": "anomalies uniform in box, distance >= radius from both centers"},
        "protocol": ("learn in blocks of window_size/checkpoints_per_window samples; after each block "
                     "score the fixed post-drift probe set without learning it; oif_reset starts "
                     "empty at the drift index and has no score at j = 0"),
        "checkpoint_step": step,
        "data_sha256": data_sha256,
        "timing": "time.perf_counter wall-clock seconds; runs may execute in parallel, not comparable",
        "git_commit": _git("rev-parse", "HEAD"), "git_dirty": bool(status) if status is not None else None,
        "python": platform.python_version(), "numpy": np.__version__, "scikit_learn": sklearn.__version__,
    }


def _existing_matches(output, config):
    """True nếu run đã hoàn tất với cùng cấu hình; báo lỗi nếu đã có run khác cấu hình."""
    if not (output / "metrics.json").exists():
        return False
    saved = json.loads((output / "config.json").read_text(encoding="utf-8"))
    diff = [k for k in CONFIG_KEYS if saved.get(k) != config.get(k)]
    if diff:
        raise RuntimeError(f"{output} already holds a run with different {diff}; use another --output")
    return True


def run_once(scenario, model_name, seed, args):
    """Chạy một (kịch bản, mô hình, ω, seed), ghi 3 tệp C5 và trả đường dẫn thư mục kết quả.

    Thứ tự: (trừ oif_reset) học 2,5ω mẫu trước drift theo khối, chấm tập trước drift; sau drift,
    tại j = 0, step, ..., 2,5ω: học khối mới nhất (nếu j > 0) rồi chấm tập sau drift.
    """
    X, t0 = make_stream(seed, args.window_size, args.n_features, args.shift)
    probes = make_probes(seed, scenario, args.n_features, args.shift, args.radius, args.probe_size)
    if args.window_size % args.checkpoints_per_window:
        raise ValueError("window_size must be divisible by checkpoints_per_window")
    step = args.window_size // args.checkpoints_per_window
    post = X[t0:]
    checkpoints = list(range(0, len(post) + 1, step))
    model, params = make_model(model_name, seed, args)
    data_sha = _sha256(X, probes["pre"][0], probes["post"][0])
    config = build_config(scenario, model_name, seed, args, params, t0, len(post), step, data_sha)
    output = args.output / scenario / f"{model_name}_w{args.window_size}_seed{seed}"
    if _existing_matches(output, config):
        return output, "skipped"
    output.mkdir(parents=True, exist_ok=True)

    learn_s = score_s = 0.0
    pre_auc = None
    if model_name != "oif_reset":
        t = time.perf_counter()
        for start in range(0, t0, step):
            model.learn_batch(X[start:start + step])
        learn_s += time.perf_counter() - t
        Xp, yp = probes["pre"]
        t = time.perf_counter()
        pre_auc = _auc(yp, model.score_samples(Xp))
        score_s += time.perf_counter() - t

    Xq, yq = probes["post"]
    aucs, mean_normal, mean_anomaly, rows = [], [], [], []
    for j in checkpoints:
        if j > 0:
            t = time.perf_counter()
            model.learn_batch(post[j - step:j])
            learn_s += time.perf_counter() - t
        if model_name == "oif_reset" and j == 0:
            aucs.append(None); mean_normal.append(None); mean_anomaly.append(None)
            continue
        t = time.perf_counter()
        scores = np.asarray(model.score_samples(Xq), dtype=float)
        score_s += time.perf_counter() - t
        if not np.isfinite(scores).all():
            raise FloatingPointError(f"non-finite scores at j={j} in {output}")
        aucs.append(_auc(yq, scores))
        mean_normal.append(float(scores[yq == 0].mean()))
        mean_anomaly.append(float(scores[yq == 1].mean()))
        rows.extend((j, i, float(s), int(lbl)) for i, (s, lbl) in enumerate(zip(scores, yq)))

    with (output / "config.json").open("w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    with (output / "predictions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["checkpoint_j", "probe_index", "anomaly_score", "label"])
        writer.writerows(rows)
    defined = [a for a in aucs if a is not None]
    metrics = {
        "scenario": scenario, "model": model_name, "seed": seed, "window_size": args.window_size,
        "pre_drift_auc": pre_auc,
        "auc_first_checkpoint": defined[0], "auc_min": min(defined), "auc_last": defined[-1],
        "checkpoints": {"j": checkpoints, "roc_auc": aucs,
                        "mean_score_normal": mean_normal, "mean_score_anomaly": mean_anomaly},
        "learn_seconds": learn_s, "score_seconds": score_s,
        "n_refits": getattr(model, "n_fits", None),
    }
    # metrics.json ghi sau cùng: sự tồn tại của nó đánh dấu run đã hoàn tất.
    with (output / "metrics.json").open("w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    log_run(config, metrics, output)
    return output, "done"


def _task(scenario, model_name, seed, window_size, args):
    """Bọc run_once cho ProcessPoolExecutor: gán ω của task vào bản sao args."""
    task_args = argparse.Namespace(**{**vars(args), "window_size": window_size})
    t = time.perf_counter()
    output, status = run_once(scenario, model_name, seed, task_args)
    return output, status, time.perf_counter() - t


def parse_args(argv=None):
    """Đọc tham số dòng lệnh; mặc định đúng kế hoạch đã chốt."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=["s2_swap"])
    p.add_argument("--models", nargs="+", choices=MODELS, default=["oif", "oif_reset"])
    p.add_argument("--windows", nargs="+", type=int, default=[256, 512, 1024, 2048])
    p.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2, 3, 4])
    p.add_argument("--n-trees", type=int, default=32)
    p.add_argument("--eta", type=float, default=32.0)
    p.add_argument("--n-features", type=int, default=2)
    p.add_argument("--shift", type=float, default=6.0)
    p.add_argument("--radius", type=float, default=4.0)
    p.add_argument("--probe-size", type=int, default=250, help="số mẫu mỗi lớp trong tập đánh giá")
    p.add_argument("--checkpoints-per-window", type=int, default=16)
    p.add_argument("--asd-max-samples", type=int, default=256)
    p.add_argument("--jobs", type=int, default=1, help="số tiến trình chạy song song")
    p.add_argument("--output", type=Path, default=ROOT / "results" / "raw" / "limit1")
    args = p.parse_args(argv)
    args.window_size = None
    return args


def main(argv=None):
    """Chạy lưới (kịch bản × seed × ω × mô hình); in tiến độ từng run."""
    args = parse_args(argv)
    tasks = [(s, m, seed, w) for s in args.scenarios for seed in args.seeds
             for w in args.windows for m in args.models]
    print(f"{len(tasks)} runs -> {args.output}", flush=True)
    if args.jobs <= 1:
        for s, m, seed, w in tasks:
            output, status, sec = _task(s, m, seed, w, args)
            print(f"[{status}] {output.relative_to(args.output)} {sec:.1f}s", flush=True)
        return
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(_task, s, m, seed, w, args) for s, m, seed, w in tasks]
        for fut in as_completed(futures):
            output, status, sec = fut.result()
            print(f"[{status}] {output.relative_to(args.output)} {sec:.1f}s", flush=True)


if __name__ == "__main__":
    main()
