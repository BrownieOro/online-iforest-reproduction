"""Hạn chế 2: sweep đa seed cô lập ω (cố định δ, η), đối chiếu δ phụ thuộc ω, và sweep riêng η."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import sklearn
from sklearn.metrics import average_precision_score, roc_auc_score

from oif.forest import OnlineIsolationForest

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "data" / "processed" / "insects.csv"
N_FEATURES_TOTAL = 33
CHANGE_POINTS = (51255, 74381, 100944, 142291, 152207)

DEFAULT_WINDOWS = (256, 512, 2048, 8192)
DEFAULT_ETAS = (8.0, 16.0, 64.0, 128.0)  # eta=32, w=2048, delta=3.0 comes from omega_fixed_delta
DEFAULT_SEEDS = (0, 1, 2, 3, 4)
CONFIG_KEYS = (
    "sweep", "seed", "n_trees", "window_size", "eta", "fixed_max_depth",
    "n_features", "batch_size", "eval_window", "eval_step", "n_samples",
)


def load_insects(path: Path, n_samples: int | None = None, n_features: int = 10):
    """Đọc `n_samples` dòng đầu và `n_features` đặc trưng đầu của INSECTS, giữ nguyên thứ tự."""
    with path.open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    if header != [*(f"x{i}" for i in range(N_FEATURES_TOTAL)), "label"]:
        raise ValueError(f"Unexpected columns in {path.name}; run scripts/prepare_insects.py")
    data = np.loadtxt(path, delimiter=",", skiprows=1, dtype=float, ndmin=2, max_rows=n_samples)
    X, y = data[:, :n_features], data[:, -1].astype(int)
    if not np.isfinite(X).all() or not np.isin(y, [0, 1]).all():
        raise ValueError(f"{path.name} contains invalid feature values or labels")
    return X, y


def _auc_ap(y, scores):
    if len(y) == 0 or len(np.unique(y)) < 2:
        return None, None
    return float(roc_auc_score(y, scores)), float(average_precision_score(y, scores))


def _segment_ids(n: int):
    return np.searchsorted(np.asarray(CHANGE_POINTS), np.arange(n), side="right") + 1


def evaluate(y, scores, warmup, batch_seconds, batch_starts, window, step):
    """Chỉ số toàn luồng, từng đoạn và cửa sổ trượt trên các mẫu đã đánh giá."""
    n = len(y)
    seg = _segment_ids(n)
    rows = np.arange(warmup, n)
    roc_auc, ap = _auc_ap(y[rows], scores[rows])
    segments = []
    bounds = [0, *CHANGE_POINTS, max(n, CHANGE_POINTS[-1] + 1)]
    for k, (a, b) in enumerate(zip(bounds[:-1], bounds[1:]), start=1):
        mask = rows[(seg[rows] == k)]
        if len(mask) == 0:
            continue
        s_auc, s_ap = _auc_ap(y[mask], scores[mask])
        in_seg = (batch_starts >= a) & (batch_starts < b)
        segments.append({
            "segment": k, "row_start": a, "row_stop": min(b, n),
            "n_evaluated": int(len(mask)), "n_anomaly": int(y[mask].sum()),
            "roc_auc": s_auc, "average_precision": s_ap,
            "seconds": float(batch_seconds[in_seg].sum()),
        })
    starts = list(range(warmup, max(warmup, n - window + 1), step))
    sliding = [_auc_ap(y[s:s + window], scores[s:s + window]) for s in starts]
    return {
        "n_evaluated": int(len(rows)),
        "n_anomaly_evaluated": int(y[rows].sum()),
        "roc_auc": roc_auc,
        "average_precision": ap,
        "segments": segments,
        "sliding_window": {
            "size": window, "step": step, "row_start": starts,
            "roc_auc": [a for a, _ in sliding],
            "average_precision": [p for _, p in sliding],
        },
    }


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def _matches_existing(run_dir: Path, spec: dict) -> bool:
    metrics_path = run_dir / "metrics.json"
    config_path = run_dir / "config.json"
    if not (metrics_path.is_file() and config_path.is_file() and (run_dir / "predictions.csv").is_file()):
        return False
    try:
        old_cfg = json.loads(config_path.read_text(encoding="utf-8"))
        _ = json.loads(metrics_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return all(old_cfg.get(k) == spec.get(k) for k in CONFIG_KEYS)


_WORKER_DATA = {}


def _init_worker(data_path_str: str, n_samples: int | None, n_features: int):
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    X, y = load_insects(Path(data_path_str), n_samples=n_samples, n_features=n_features)
    _WORKER_DATA["X"] = X
    _WORKER_DATA["y"] = y


def _run_job(job: dict) -> dict:
    run_dir = Path(job["run_dir"])
    if _matches_existing(run_dir, job["spec"]):
        m = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        return {"run_dir": str(run_dir), "skipped": True, "roc_auc": m["roc_auc"], "average_precision": m["average_precision"]}

    X = _WORKER_DATA["X"]
    y = _WORKER_DATA["y"]
    spec = job["spec"]
    n, bs = len(X), spec["batch_size"]
    model = OnlineIsolationForest(
        n_trees=spec["n_trees"],
        window_size=spec["window_size"],
        eta=spec["eta"],
        seed=spec["seed"],
        max_depth=spec["fixed_max_depth"],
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
        raise ValueError(f"{run_dir.name}: non-finite scores")

    ev = evaluate(y, scores, warmup, batch_seconds, batch_starts, spec["eval_window"], spec["eval_step"])
    effective_delta = (
        float(spec["fixed_max_depth"])
        if spec["fixed_max_depth"] is not None
        else float(np.log(spec["window_size"] / spec["eta"]) / np.log(4.0))
    )
    metrics = {
        "sweep": spec["sweep"],
        "model": "oif",
        "seed": spec["seed"],
        "window_size": spec["window_size"],
        "eta": spec["eta"],
        "fixed_max_depth": spec["fixed_max_depth"],
        "effective_max_depth_full_window": effective_delta,
        "n_samples": n,
        "n_features": int(X.shape[1]),
        "n_warmup": warmup,
        **ev,
        "learn_seconds": learn_seconds,
        "score_seconds": score_seconds,
        "total_seconds": learn_seconds + score_seconds,
    }
    config = {
        "experiment": "limitation2_param_isolation",
        "tags": ["limitation2", spec["sweep"], f"w{spec['window_size']}", f"eta{int(spec['eta'])}"],
        **spec,
        "effective_max_depth_full_window": effective_delta,
        "params": {
            "n_trees": spec["n_trees"],
            "window_size": spec["window_size"],
            "eta": spec["eta"],
            "max_depth": spec["fixed_max_depth"],
            "forest_seed": spec["seed"],
            "tree_seeds": f"forest_seed * {spec['n_trees']} + i, i < {spec['n_trees']}",
        },
        "dataset": "insects",
        "dataset_path": "data/processed/insects.csv",
        "dataset_sha256": job["data_sha256"],
        "change_points": list(CHANGE_POINTS),
        "protocol": ("original row order, no shuffle/split; batches of batch_size; score each batch "
                     "before learning it; first batch is warm-up only and not evaluated"),
        "git_commit": job["git_commit"],
        "git_worktree_dirty": job["git_dirty"],
        "python": platform.python_version(),
        "numpy": np.__version__,
        "sklearn": sklearn.__version__,
    }

    run_dir.mkdir(parents=True, exist_ok=True)
    seg = _segment_ids(n)
    with (run_dir / "predictions.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["row_index", "segment", "label", "anomaly_score"])
        for i in range(warmup, n):
            writer.writerow([i, int(seg[i]), int(y[i]), repr(float(scores[i]))])
    for fname, value in (("config", config), ("metrics", metrics)):
        (run_dir / f"{fname}.json").write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")

    return {"run_dir": str(run_dir), "skipped": False, "roc_auc": metrics["roc_auc"], "average_precision": metrics["average_precision"]}


def build_jobs(args, data_sha256: str, git_commit: str, git_dirty: bool) -> list[dict]:
    jobs = []

    def add(sweep: str, tag: str, window_size: int, eta: float, fixed_max_depth: float | None, seed: int):
        spec = {
            "sweep": sweep,
            "seed": int(seed),
            "n_trees": int(args.n_trees),
            "window_size": int(window_size),
            "eta": float(eta),
            "fixed_max_depth": None if fixed_max_depth is None else float(fixed_max_depth),
            "n_features": int(args.n_features),
            "batch_size": int(args.batch_size),
            "eval_window": int(args.eval_window),
            "eval_step": int(args.eval_step),
            "n_samples": args.n_samples,
        }
        jobs.append({
            "run_dir": str(args.output / sweep / f"{tag}_seed{seed}"),
            "spec": spec,
            "data_sha256": data_sha256,
            "git_commit": git_commit,
            "git_dirty": git_dirty,
        })

    if "omega_fixed_delta" in args.sweeps:
        for w in args.windows:
            for s in args.seeds:
                add("omega_fixed_delta", f"w{w}", w, 32.0, args.fixed_depth, s)
    if "omega_coupled_delta" in args.sweeps:
        for w in args.windows:
            for s in args.seeds:
                add("omega_coupled_delta", f"w{w}", w, 32.0, None, s)
    if "eta_fixed_delta" in args.sweeps:
        for eta in args.etas:
            if abs(eta - 32.0) < 1e-9 and "omega_fixed_delta" in args.sweeps and 2048 in args.windows:
                continue
            for s in args.seeds:
                add("eta_fixed_delta", f"eta{int(eta)}", 2048, eta, args.fixed_depth, s)
    return jobs


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--sweeps", nargs="+",
        choices=["omega_fixed_delta", "omega_coupled_delta", "eta_fixed_delta"],
        default=["omega_fixed_delta", "omega_coupled_delta", "eta_fixed_delta"],
    )
    p.add_argument("--windows", nargs="+", type=int, default=list(DEFAULT_WINDOWS))
    p.add_argument("--etas", nargs="+", type=float, default=list(DEFAULT_ETAS))
    p.add_argument("--seeds", nargs="+", type=int, default=list(DEFAULT_SEEDS))
    p.add_argument("--fixed-depth", type=float, default=3.0)
    p.add_argument("--n-trees", type=int, default=32)
    p.add_argument("--n-features", type=int, default=10)
    p.add_argument("--batch-size", type=int, default=100)
    p.add_argument("--eval-window", type=int, default=5000)
    p.add_argument("--eval-step", type=int, default=1000)
    p.add_argument("--n-samples", type=int, default=None)
    p.add_argument("--jobs", type=int, default=12)
    p.add_argument("--output", type=Path, default=ROOT / "results" / "raw" / "param_isolation")
    args = p.parse_args(argv)

    if not DATA_PATH.is_file():
        raise FileNotFoundError(f"Missing {DATA_PATH}. Run: python scripts/prepare_insects.py")

    data_sha256 = hashlib.sha256(DATA_PATH.read_bytes()).hexdigest()
    git_commit = _git("rev-parse", "HEAD")
    git_dirty = bool(_git("status", "--porcelain"))
    jobs = build_jobs(args, data_sha256, git_commit, git_dirty)
    print(f"Total jobs: {len(jobs)} (workers={args.jobs})", flush=True)

    t0 = time.perf_counter()
    with ProcessPoolExecutor(
        max_workers=args.jobs,
        initializer=_init_worker,
        initargs=(str(DATA_PATH), args.n_samples, args.n_features),
    ) as pool:
        futures = {pool.submit(_run_job, j): j for j in jobs}
        done = 0
        for fut in as_completed(futures):
            res = fut.result()
            done += 1
            tag = "SKIP" if res["skipped"] else "DONE"
            name = Path(res["run_dir"]).parent.name + "/" + Path(res["run_dir"]).name
            print(f"[{done}/{len(jobs)}] {tag} {name}: AUC={res['roc_auc']:.6f}, AP={res['average_precision']:.6f}", flush=True)
    print(f"Completed {len(jobs)} jobs in {time.perf_counter() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
