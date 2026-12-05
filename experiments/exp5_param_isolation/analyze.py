"""Phân tích kết quả thực nghiệm Hạn chế 2: cô lập ảnh hưởng của ω, δ và η qua nhiều seed."""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CHANGES = (51255, 74381, 100944, 142291, 152207)


def _recovery_stats(metrics: dict) -> tuple[int, float | None]:
    windows = metrics["sliding_window"]
    starts = np.asarray(windows["row_start"])
    auc = np.asarray([np.nan if x is None else x for x in windows["roc_auc"]])
    size = windows["size"]
    recovered = 0
    delays = []
    for i, change in enumerate(CHANGES):
        end = CHANGES[i + 1] if i + 1 < len(CHANGES) else metrics["n_samples"]
        before = np.flatnonzero((starts + size <= change) & np.isfinite(auc))
        after = np.flatnonzero((starts >= change) & (starts + size <= end) & np.isfinite(auc))
        baseline = float(auc[before[-1]]) if len(before) else None
        hit = [j for j in after if baseline is not None and auc[j] >= baseline]
        if hit:
            recovered += 1
            delays.append(float(starts[hit[0]] + size - change))
    return recovered, (float(np.median(delays)) if delays else None)


def load_runs(raw_dir: Path) -> list[dict]:
    rows = []
    for metrics_path in sorted(raw_dir.glob("*/*/metrics.json")):
        run_dir = metrics_path.parent
        cfg = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
        m = json.loads(metrics_path.read_text(encoding="utf-8"))
        rec_count, rec_delay = _recovery_stats(m)
        row = {
            "sweep": cfg["sweep"],
            "run_name": f"{cfg['sweep']}/{run_dir.name}",
            "seed": int(cfg["seed"]),
            "window_size": int(cfg["window_size"]),
            "eta": float(cfg["eta"]),
            "fixed_max_depth": cfg["fixed_max_depth"],
            "effective_delta": float(cfg["effective_max_depth_full_window"]),
            "n_evaluated": int(m["n_evaluated"]),
            "roc_auc": float(m["roc_auc"]),
            "average_precision": float(m["average_precision"]),
            "recovered_changes": rec_count,
            "median_recovery_delay": rec_delay,
            "total_seconds": float(m["total_seconds"]),
        }
        for seg in m.get("segments", []):
            row[f"seg{seg['segment']}_auc"] = seg["roc_auc"]
        rows.append(row)
        # Share the baseline (w=2048, eta=32, fixed_max_depth=3.0) with eta_fixed_delta view
        if cfg["sweep"] == "omega_fixed_delta" and int(cfg["window_size"]) == 2048:
            eta_row = dict(row)
            eta_row["sweep"] = "eta_fixed_delta"
            rows.append(eta_row)
    return rows


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, int, float, str], list[dict]] = defaultdict(list)
    for r in rows:
        depth_tag = "coupled" if r["fixed_max_depth"] is None else f"{r['fixed_max_depth']:g}"
        groups[(r["sweep"], r["window_size"], r["eta"], depth_tag)].append(r)

    summary = []
    order = {"omega_fixed_delta": 0, "omega_coupled_delta": 1, "eta_fixed_delta": 2}
    for key in sorted(groups, key=lambda k: (order.get(k[0], 9), k[1], k[2], k[3])):
        sweep, w, eta, depth_tag = key
        items = sorted(groups[key], key=lambda x: x["seed"])
        aucs = np.array([x["roc_auc"] for x in items], dtype=float)
        aps = np.array([x["average_precision"] for x in items], dtype=float)
        recs = np.array([x["recovered_changes"] for x in items], dtype=float)
        summary.append({
            "sweep": sweep,
            "window_size": w,
            "eta": eta,
            "delta_mode": depth_tag,
            "effective_delta": items[0]["effective_delta"],
            "n_seeds": len(items),
            "seeds": ",".join(str(x["seed"]) for x in items),
            "auc_median": float(np.median(aucs)),
            "auc_q1": float(np.percentile(aucs, 25)),
            "auc_q3": float(np.percentile(aucs, 75)),
            "auc_min": float(np.min(aucs)),
            "auc_max": float(np.max(aucs)),
            "auc_mean": float(np.mean(aucs)),
            "auc_std": float(np.std(aucs, ddof=1)) if len(aucs) > 1 else 0.0,
            "ap_median": float(np.median(aps)),
            "ap_q1": float(np.percentile(aps, 25)),
            "ap_q3": float(np.percentile(aps, 75)),
            "ap_min": float(np.min(aps)),
            "ap_max": float(np.max(aps)),
            "recovered_changes_median": float(np.median(recs)),
        })
    return summary


def write_outputs(rows: list[dict], summary: list[dict], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_csv = out_dir / "param-isolation-runs.csv"
    summary_csv = out_dir / "param-isolation-summary.csv"
    report_md = out_dir / "param-isolation.md"

    run_fields = list(rows[0].keys())
    with runs_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=run_fields)
        w.writeheader()
        w.writerows(rows)

    sum_fields = list(summary[0].keys())
    with summary_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=sum_fields)
        w.writeheader()
        w.writerows(summary)

    # Build paired comparisons
    by_key = {(r["sweep"], r["window_size"], r["eta"], r["seed"]): r for r in rows}

    lines = [
        "# Hạn chế 2: tách riêng ảnh hưởng của ω, δ và η qua nhiều seed",
        "",
        "Giao thức: INSECTS (212.514 mẫu, 10 đặc trưng đầu, thứ tự gốc), 32 cây, lô 100, chấm trước học (212.414 mẫu đánh giá), 5 seed (0–4).",
        "",
        "| Sweep | ω | η | δ | Số seed | ROC-AUC trung vị | Q1–Q3 | Min–Max | Mean ± Std | AP trung vị | Số mốc hồi (/5, TV) |",
        "|---|---:|---:|---:|---:|---:|---|---|---|---:|---:|",
    ]
    for s in summary:
        delta_str = f"coupled ({s['effective_delta']:.2f})" if s["delta_mode"] == "coupled" else f"fixed ({s['delta_mode']})"
        lines.append(
            f"| {s['sweep']} | {s['window_size']} | {s['eta']:g} | {delta_str} | {s['n_seeds']} | "
            f"{s['auc_median']:.6f} | [{s['auc_q1']:.6f}; {s['auc_q3']:.6f}] | "
            f"[{s['auc_min']:.6f}; {s['auc_max']:.6f}] | {s['auc_mean']:.6f} ± {s['auc_std']:.6f} | "
            f"{s['ap_median']:.6f} | {s['recovered_changes_median']:g} |"
        )

    lines += ["", "## So sánh theo cặp qua 5 seed", ""]
    # Compare fixed_delta vs coupled_delta at each omega
    for w in sorted({r["window_size"] for r in rows if r["sweep"] == "omega_fixed_delta"}):
        seeds = sorted({r["seed"] for r in rows if r["sweep"] == "omega_fixed_delta" and r["window_size"] == w})
        diffs = []
        for sd in seeds:
            rf = by_key.get(("omega_fixed_delta", w, 32.0, sd))
            rc = by_key.get(("omega_coupled_delta", w, 32.0, sd))
            if rf and rc:
                diffs.append(rf["roc_auc"] - rc["roc_auc"])
        if diffs:
            lines.append(
                f"- ω={w}: ΔAUC (δ=3 cố định − δ=log₄(n/η)) qua {len(diffs)} seed: "
                f"trung vị {np.median(diffs):+.6f}, khoảng [{np.min(diffs):+.6f}; {np.max(diffs):+.6f}]"
            )

    # Trend across omega in fixed vs coupled
    for sweep_name in ("omega_fixed_delta", "omega_coupled_delta"):
        seeds = sorted({r["seed"] for r in rows if r["sweep"] == sweep_name})
        deltas = []
        for sd in seeds:
            r_small = by_key.get((sweep_name, 256, 32.0, sd))
            r_large = by_key.get((sweep_name, 8192, 32.0, sd))
            if r_small and r_large:
                deltas.append(r_large["roc_auc"] - r_small["roc_auc"])
        if deltas:
            lines.append(
                f"- {sweep_name}: AUC(ω=8192) − AUC(ω=256) qua {len(deltas)} seed: "
                f"trung vị {np.median(deltas):+.6f}, khoảng [{np.min(deltas):+.6f}; {np.max(deltas):+.6f}]"
            )

    # Trend across eta
    eta_vals = sorted({s["eta"] for s in summary if s["sweep"] == "eta_fixed_delta"})
    if eta_vals:
        lines.append(
            f"- eta_fixed_delta (ω=2048, δ=3.0 cố định): η ∈ {{{', '.join(f'{e:g}' for e in eta_vals)}}}, "
            + ", ".join(
                f"η={s['eta']:g}: {s['auc_median']:.4f}"
                for s in summary if s["sweep"] == "eta_fixed_delta"
            )
        )

    report_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(report_md.read_text(encoding="utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "param_isolation")
    p.add_argument("--out", type=Path, default=ROOT / "results")
    args = p.parse_args()
    rows = load_runs(args.raw)
    if not rows:
        raise SystemExit(f"No runs found under {args.raw}")
    summary = summarize(rows)
    write_outputs(rows, summary, args.out)


if __name__ == "__main__":
    main()
