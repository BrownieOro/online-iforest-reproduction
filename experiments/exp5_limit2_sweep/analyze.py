"""Phân tích kết quả thí nghiệm Hạn chế 2 (tách ảnh hưởng ω, δ và η qua nhiều seed).

Đọc các run dưới `--raw` (mặc định `results/raw/limit2`), phân loại theo cấu hình:
- `omega_coupled`: η = 32, max_depth = None (δ = log4(n/η) phụ thuộc ω)
- `omega_decoupled`: η = 32, max_depth = 3.0 (giữ δ cố định khi đổi ω)
- `eta_decoupled`: ω = 2048, max_depth = 3.0 (đổi η khi giữ ω và δ cố định)

Ghi bảng từng run ra `<out>-runs.csv`, bảng tổng hợp ra `<out>.csv` và báo cáo `<out>.md`.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def load_runs(raw_dir: Path) -> list[dict]:
    """Đọc toàn bộ metrics.json hợp lệ dưới raw_dir."""
    runs = []
    for path in sorted(Path(raw_dir).glob("*/metrics.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        c_path = path.with_name("config.json")
        c = json.loads(c_path.read_text(encoding="utf-8")) if c_path.is_file() else {}
        runs.append({"path": path.parent, "config": c, "metrics": m})
    return runs


def classify_groups(runs: list[dict], fixed_delta: float = 3.0,
                    anchor_omega: int = 2048, default_eta: float = 32.0) -> list[dict]:
    """Gán nhãn nhóm phân tích cho từng run; một run neo có thể góp mặt ở hai nhóm."""
    rows = []
    for item in runs:
        m = item["metrics"]
        w = int(m["window_size"])
        eta = float(m["eta"])
        md = m.get("max_depth")
        depth_mode = m.get("depth_mode", "auto_log4_n_over_eta" if md is None else "fixed")
        seg_aucs = {s["segment"]: s["roc_auc"] for s in m.get("segments", [])}
        base = {
            "run_dir": item["path"].name,
            "window_size": w,
            "eta": eta,
            "max_depth": md,
            "depth_mode": depth_mode,
            "seed": int(m["seed"]),
            "n_evaluated": int(m["n_evaluated"]),
            "roc_auc": float(m["roc_auc"]),
            "average_precision": float(m["average_precision"]),
            "learn_seconds": float(m["learn_seconds"]),
            "score_seconds": float(m["score_seconds"]),
            "total_seconds": float(m["total_seconds"]),
            **{f"seg{k}_auc": seg_aucs.get(k) for k in range(1, 7)},
        }
        if md is None and abs(eta - default_eta) < 1e-9:
            rows.append({"group": "omega_coupled", **base})
        if md is not None and abs(float(md) - fixed_delta) < 1e-9 and abs(eta - default_eta) < 1e-9:
            rows.append({"group": "omega_decoupled", **base})
        if md is not None and abs(float(md) - fixed_delta) < 1e-9 and w == anchor_omega:
            rows.append({"group": "eta_decoupled", **base})
    return rows


def _stats(vals: list[float]) -> dict[str, float]:
    arr = np.asarray(vals, dtype=float)
    q1, med, q3 = np.percentile(arr, [25, 50, 75])
    return {
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        "median": float(med),
        "q1": float(q1),
        "q3": float(q3),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def summarize(rows: list[dict]) -> list[dict]:
    """Gộp chỉ số theo (group, window_size, eta, max_depth)."""
    grouped = defaultdict(list)
    for r in rows:
        grouped[(r["group"], r["window_size"], r["eta"], r["max_depth"], r["depth_mode"])].append(r)

    order = {"omega_coupled": 0, "omega_decoupled": 1, "eta_decoupled": 2}
    summary = []
    for key in sorted(
        grouped,
        key=lambda k: (order.get(k[0], 9), k[1], k[2], -1.0 if k[3] is None else float(k[3])),
    ):
        group, w, eta, md, dmode = key
        rs = sorted(grouped[key], key=lambda x: x["seed"])
        auc_s = _stats([r["roc_auc"] for r in rs])
        ap_s = _stats([r["average_precision"] for r in rs])
        eff_delta = float(np.log(w / eta) / np.log(4.0)) if md is None else float(md)
        entry = {
            "group": group,
            "window_size": w,
            "eta": eta,
            "max_depth": md,
            "effective_delta": eff_delta,
            "depth_mode": dmode,
            "n_seeds": len(rs),
            "seeds": ",".join(str(r["seed"]) for r in rs),
            **{f"roc_auc_{k}": v for k, v in auc_s.items()},
            **{f"ap_{k}": v for k, v in ap_s.items()},
        }
        for k in range(1, 7):
            vals = [r[f"seg{k}_auc"] for r in rs if r[f"seg{k}_auc"] is not None]
            entry[f"seg{k}_auc_median"] = float(np.median(vals)) if vals else None
        summary.append(entry)
    return summary


def _fmt(x: float | None, digits: int = 4) -> str:
    return "—" if x is None else f"{x:.{digits}f}"


def write_outputs(rows: list[dict], summary: list[dict], out_stem: Path, raw_dir: Path) -> None:
    """Ghi bảng từng run, bảng tổng hợp CSV và báo cáo Markdown."""
    out_stem = Path(out_stem)
    out_stem.parent.mkdir(parents=True, exist_ok=True)

    runs_csv = out_stem.with_name(out_stem.name + "-runs.csv")
    with runs_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    sum_csv = out_stem.with_suffix(".csv")
    with sum_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        writer.writeheader()
        writer.writerows(summary)

    try:
        rel_raw = raw_dir.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel_raw = raw_dir.as_posix()

    lines = [
        "# Hạn chế 2: tách ảnh hưởng của ω, δ và η qua nhiều seed (INSECTS d = 10)",
        "",
        f"Nguồn: `{rel_raw}` (sinh bởi `experiments/exp5_limit2_sweep/run.py`).",
        "Protocol: 212.514 mẫu theo thứ tự gốc, 10 đặc trưng đầu, 32 cây, lô 100, chấm-trước-học (212.414 mẫu đánh giá).",
        "",
        "| Nhóm | ω | η | δ | Seed | AUC mean ± std | AUC median [min; max] | AP mean ± std | AP median |",
        "|---|---:|---:|---:|---|---:|---:|---:|---:|",
    ]
    for s in summary:
        d_str = f"auto ({s['effective_delta']:.2f})" if s["max_depth"] is None else f"{s['max_depth']:g}"
        eta_str = f"{int(s['eta'])}" if float(s["eta"]).is_integer() else f"{s['eta']:g}"
        lines.append(
            f"| {s['group']} | {s['window_size']} | {eta_str} | {d_str} | {s['seeds']} | "
            f"{s['roc_auc_mean']:.4f} ± {s['roc_auc_std']:.4f} | "
            f"{s['roc_auc_median']:.4f} [{s['roc_auc_min']:.4f}; {s['roc_auc_max']:.4f}] | "
            f"{s['ap_mean']:.4f} ± {s['ap_std']:.4f} | {s['ap_median']:.4f} |"
        )

    lines.extend(["", "## Nhận xét định lượng tự động", ""])
    for grp in ("omega_coupled", "omega_decoupled", "eta_decoupled"):
        sub = [s for s in summary if s["group"] == grp]
        if len(sub) >= 2:
            first, last = sub[0], sub[-1]
            d_mean = last["roc_auc_mean"] - first["roc_auc_mean"]
            d_med = last["roc_auc_median"] - first["roc_auc_median"]
            best = max(sub, key=lambda x: x["roc_auc_mean"])
            param = "ω" if "omega" in grp else "η"
            pval_first = first["window_size"] if "omega" in grp else int(first["eta"])
            pval_last = last["window_size"] if "omega" in grp else int(last["eta"])
            pval_best = best["window_size"] if "omega" in grp else int(best["eta"])
            lines.append(
                f"- `{grp}` ({param}: {pval_first} → {pval_last}): "
                f"ΔAUC mean = {d_mean:+.4f}, ΔAUC median = {d_med:+.4f}; "
                f"cao nhất theo mean tại {param}={pval_best} "
                f"(mean={best['roc_auc_mean']:.4f} ± {best['roc_auc_std']:.4f}, "
                f"median={best['roc_auc_median']:.4f})."
            )

    out_stem.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "limit2")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "limit2-sweep")
    p.add_argument("--fixed-delta", type=float, default=3.0)
    p.add_argument("--anchor-omega", type=int, default=2048)
    p.add_argument("--default-eta", type=float, default=32.0)
    args = p.parse_args(argv)

    runs = load_runs(args.raw)
    if not runs:
        raise SystemExit(f"No complete runs found under {args.raw}")
    rows = classify_groups(runs, args.fixed_delta, args.anchor_omega, args.default_eta)
    summary = summarize(rows)
    write_outputs(rows, summary, args.out, args.raw)
    print(args.out.with_suffix(".md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
