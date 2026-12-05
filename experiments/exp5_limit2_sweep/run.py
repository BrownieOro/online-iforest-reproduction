"""Thực nghiệm kiểm chứng Hạn chế 2: tách ảnh hưởng của ω, δ và η qua nhiều seed trên INSECTS.

Chạy OIF (32 cây, 10 đặc trưng đầu, đánh giá prequential chấm-trước-học lô 100) trên ba lưới:
1. `omega_coupled`: ω ∈ {256, 512, 2048, 8192}, η = 32, δ = auto = log4(n/η).
2. `omega_decoupled`: ω ∈ {256, 512, 2048, 8192}, η = 32, δ cố định = 3.0 (= log4(2048/32)).
3. `eta_decoupled`: ω = 2048, η ∈ {8, 16, 32, 64, 128}, δ cố định = 3.0.

Mỗi cấu hình duy nhất (ω, η, δ, seed) ghi `config.json`, `predictions.csv`, `metrics.json` (C5)
vào `<output>/w<ω>_eta<η>_d<δ>_seed<seed>/`. Điểm neo (2048, 32, 3.0) được dùng chung giữa
`omega_decoupled` và `eta_decoupled`. Run đã hoàn tất với cùng cấu hình được bỏ qua để hỗ trợ
chạy tiếp nếu bị ngắt.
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

from oif.forest import OnlineIsolationForest
from oif.tracking import log_run

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "data" / "processed" / "insects.csv"
DEFAULT_WINDOWS = (256, 512, 2048, 8192)
DEFAULT_ETAS = (8.0, 16.0, 32.0, 64.0, 128.0)
DEFAULT_SEEDS = (0, 1, 2, 3, 4)
CONFIG_KEYS = (
    "experiment", "dataset_sha256", "n_samples", "n_features", "batch_size",
    "n_trees", "window_size", "eta", "max_depth", "seed", "eval_window", "eval_step",
)


def _load_exp2():
    """Nạp các hàm dùng chung (load_insects, evaluate, segment_ids, CHANGE_POINTS) từ exp2_drift/run.py."""
    path = ROOT / "experiments" / "exp2_drift" / "run.py"
    spec = importlib.util.spec_from_file_location("exp2_drift_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(*args):
    """Chạy lệnh git chỉ đọc tại gốc repo; trả stdout hoặc None nếu lỗi."""
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _delta_tag(max_depth: float | None) -> str:
    """Tên ngắn cho δ trong đường dẫn thư mục run."""
    return "auto" if max_depth is None else f"{max_depth:g}"


def _eta_tag(eta: float) -> str:
    """Tên ngắn cho η trong đường dẫn thư mục run."""
    return f"{int(eta)}" if float(eta).is_integer() else f"{eta:g}"


def run_dir_name(window_size: int, eta: float, max_depth: float | None, seed: int) -> str:
    """Tên thư mục chuẩn hóa cho một cấu hình duy nhất."""
    return f"w{window_size}_eta{_eta_tag(eta)}_d{_delta_tag(max_depth)}_seed{seed}"


def build_grid(windows, etas, seeds, fixed_delta: float, include_coupled: bool,
               include_decoupled_omega: bool, include_eta: bool,
               anchor_omega: int = 2048, default_eta: float = 32.0):
    """Tạo danh sách cấu hình duy nhất (window_size, eta, max_depth, sweeps, seed)."""
    by_key: dict[tuple[int, float, float | None, int], set[str]] = {}

    def add(w: int, eta: float, md: float | None, sweep: str):
        for seed in seeds:
            key = (int(w), float(eta), None if md is None else float(md), int(seed))
            by_key.setdefault(key, set()).add(sweep)

    if include_coupled:
        for w in windows:
            add(w, default_eta, None, "omega_coupled")
    if include_decoupled_omega:
        for w in windows:
            add(w, default_eta, fixed_delta, "omega_decoupled")
    if include_eta:
        for eta in etas:
            add(anchor_omega, eta, fixed_delta, "eta_decoupled")

    tasks = []
    for (w, eta, md, seed), sweeps in sorted(
        by_key.items(),
        key=lambda kv: (kv[0][0], kv[0][1], -1.0 if kv[0][2] is None else kv[0][2], kv[0][3]),
    ):
        tasks.append((w, eta, md, sorted(sweeps), seed))
    return tasks


def _existing_matches(output: Path, config: dict) -> bool:
    """True nếu run đã có đủ config/metrics/predictions cùng cấu hình; báo lỗi nếu lệch."""
    if not (output / "metrics.json").is_file():
        return False
    if not (output / "config.json").is_file() or not (output / "predictions.csv").is_file():
        return False
    saved = json.loads((output / "config.json").read_text(encoding="utf-8"))
    diff = [k for k in CONFIG_KEYS if saved.get(k) != config.get(k)]
    if diff:
        raise RuntimeError(f"{output} already holds a run with different {diff}; use another --output")
    return True


def run_once(window_size: int, eta: float, max_depth: float | None, sweeps: list[str],
             seed: int, X: np.ndarray, y: np.ndarray, data_sha256: str, args) -> tuple[Path, str]:
    """Chạy một (ω, η, δ, seed) theo protocol prequential INSECTS và lưu 3 tệp C5."""
    exp2 = _load_exp2()
    n, bs = len(X), args.batch_size
    output = args.output / run_dir_name(window_size, eta, max_depth, seed)

    status = _git("status", "--porcelain")
    depth_mode = "auto_log4_n_over_eta" if max_depth is None else "fixed"
    params = {
        "n_trees": args.n_trees,
        "window_size": window_size,
        "eta": eta,
        "max_depth": max_depth,
        "depth_mode": depth_mode,
        "forest_seed": seed,
        "tree_seeds": f"forest_seed * {args.n_trees} + i, i < {args.n_trees}",
    }
    config = {
        "experiment": "limitation2_param_sweep",
        "tags": ["verification", "limitation2", *sweeps],
        "sweeps": sweeps,
        "git_commit": _git("rev-parse", "HEAD"),
        "git_worktree_dirty": bool(status) if status is not None else None,
        "dataset": "insects",
        "dataset_path": "data/processed/insects.csv",
        "dataset_sha256": data_sha256,
        "n_samples": n,
        "n_features": int(X.shape[1]),
        "change_points": list(exp2.CHANGE_POINTS),
        "protocol": (
            "original row order, no shuffle/split; batches of batch_size; score each batch "
            "before learning it; first batch is warm-up only and not evaluated"
        ),
        "preprocessing": (
            f"none: prepared CSV used as is; first {int(X.shape[1])} of 33 features"
        ),
        "timing": "time.perf_counter wall-clock seconds; parallel runs are not directly comparable",
        "model": "oif",
        "seed": seed,
        "window_size": window_size,
        "eta": eta,
        "max_depth": max_depth,
        "depth_mode": depth_mode,
        "n_trees": args.n_trees,
        "params": params,
        "batch_size": bs,
        "eval_window": args.eval_window,
        "eval_step": args.eval_step,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "sklearn": sklearn.__version__,
    }
    if _existing_matches(output, config):
        return output, "skipped"

    model = OnlineIsolationForest(
        n_trees=args.n_trees, window_size=window_size, eta=eta, seed=seed, max_depth=max_depth
    )
    scores = np.full(n, np.nan)
    batch_starts = np.arange(0, n, bs)
    batch_seconds = np.zeros(len(batch_starts))
    learn_seconds = score_seconds = 0.0
    for b, start in enumerate(batch_starts):
        batch = X[start:start + bs]
        t0 = time.perf_counter()
        if start > 0:
            scores[start:start + bs] = model.score_samples(batch)
        t1 = time.perf_counter()
        model.learn_batch(batch)
        t2 = time.perf_counter()
        score_seconds += t1 - t0
        learn_seconds += t2 - t1
        batch_seconds[b] = t2 - t0

    warmup = min(bs, n)
    if not np.isfinite(scores[warmup:]).all():
        raise ValueError(f"{output.name}: non-finite scores")

    eval_metrics = exp2.evaluate(
        y, scores, warmup, batch_seconds, batch_starts, args.eval_window, args.eval_step
    )
    metrics = {
        "model": "oif",
        "seed": seed,
        "window_size": window_size,
        "eta": eta,
        "max_depth": max_depth,
        "depth_mode": depth_mode,
        "sweeps": sweeps,
        "n_samples": n,
        "n_features": int(X.shape[1]),
        "n_warmup": warmup,
        **eval_metrics,
        "learn_seconds": learn_seconds,
        "score_seconds": score_seconds,
        "total_seconds": learn_seconds + score_seconds,
    }

    output.mkdir(parents=True, exist_ok=True)
    seg = exp2.segment_ids(n)
    with (output / "predictions.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["row_index", "segment", "label", "anomaly_score"])
        for i in range(warmup, n):
            writer.writerow([i, int(seg[i]), int(y[i]), repr(float(scores[i]))])
    (output / "config.json").write_text(
        json.dumps(config, indent=2, allow_nan=False), encoding="utf-8"
    )
    # metrics.json ghi sau cùng để đánh dấu run hoàn tất.
    (output / "metrics.json").write_text(
        json.dumps(metrics, indent=2, allow_nan=False), encoding="utf-8"
    )
    log_run(config, metrics, output)
    return output, "done"


def _worker(task_tuple):
    """Worker cho ProcessPoolExecutor: tự nạp dữ liệu theo process để tránh copy qua IPC."""
    w, eta, md, sweeps, seed, args_dict = task_tuple
    args = argparse.Namespace(**args_dict)
    exp2 = _load_exp2()
    data_sha256 = hashlib.sha256(DATA_PATH.read_bytes()).hexdigest()
    X, y = exp2.load_insects(DATA_PATH, args.n_samples, args.n_features)
    t0 = time.perf_counter()
    output, status = run_once(w, eta, md, sweeps, seed, X, y, data_sha256, args)
    return output, status, time.perf_counter() - t0


def parse_args(argv=None):
    """Đọc tham số dòng lệnh."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--windows", nargs="+", type=int, default=list(DEFAULT_WINDOWS))
    p.add_argument("--etas", nargs="+", type=float, default=list(DEFAULT_ETAS))
    p.add_argument("--seeds", nargs="+", type=int, default=list(DEFAULT_SEEDS))
    p.add_argument("--fixed-delta", type=float, default=3.0)
    p.add_argument("--anchor-omega", type=int, default=2048)
    p.add_argument("--default-eta", type=float, default=32.0)
    p.add_argument("--no-coupled", action="store_true", help="Bỏ lưới omega_coupled")
    p.add_argument("--no-decoupled-omega", action="store_true", help="Bỏ lưới omega_decoupled")
    p.add_argument("--no-eta", action="store_true", help="Bỏ lưới eta_decoupled")
    p.add_argument("--n-samples", type=int, default=None, help="Chỉ lấy n dòng đầu (smoke test)")
    p.add_argument("--n-features", type=int, default=10)
    p.add_argument("--batch-size", type=int, default=100)
    p.add_argument("--n-trees", type=int, default=32)
    p.add_argument("--eval-window", type=int, default=5000)
    p.add_argument("--eval-step", type=int, default=1000)
    p.add_argument("--jobs", type=int, default=1, help="Số tiến trình chạy song song")
    p.add_argument("--output", type=Path, default=ROOT / "results" / "raw" / "limit2")
    return p.parse_args(argv)


def main(argv=None):
    """Chạy toàn bộ lưới thí nghiệm Hạn chế 2."""
    args = parse_args(argv)
    if not DATA_PATH.is_file():
        raise FileNotFoundError(f"Missing {DATA_PATH}. Run: python scripts/prepare_insects.py")
    tasks = build_grid(
        args.windows, args.etas, args.seeds, args.fixed_delta,
        include_coupled=not args.no_coupled,
        include_decoupled_omega=not args.no_decoupled_omega,
        include_eta=not args.no_eta,
        anchor_omega=args.anchor_omega,
        default_eta=args.default_eta,
    )
    print(f"{len(tasks)} unique runs -> {args.output}", flush=True)
    if args.jobs <= 1:
        exp2 = _load_exp2()
        data_sha256 = hashlib.sha256(DATA_PATH.read_bytes()).hexdigest()
        X, y = exp2.load_insects(DATA_PATH, args.n_samples, args.n_features)
        for w, eta, md, sweeps, seed in tasks:
            t0 = time.perf_counter()
            output, status = run_once(w, eta, md, sweeps, seed, X, y, data_sha256, args)
            print(f"[{status}] {output.name} {time.perf_counter() - t0:.1f}s", flush=True)
        return

    args_dict = {k: v for k, v in vars(args).items()}
    payloads = [(w, eta, md, sweeps, seed, args_dict) for w, eta, md, sweeps, seed in tasks]
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(_worker, item) for item in payloads]
        for fut in as_completed(futures):
            output, status, sec = fut.result()
            print(f"[{status}] {output.name} {sec:.1f}s", flush=True)


if __name__ == "__main__":
    main()
