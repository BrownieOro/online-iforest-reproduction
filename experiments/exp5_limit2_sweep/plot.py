"""Vẽ biểu đồ cho thí nghiệm Hạn chế 2 từ results/raw/limit2 và results/limit2-sweep*.csv."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from analyze import classify_groups, load_runs, summarize  # noqa: E402

TEXT, TEXT2, GRID = "#142B3B", "#526579", "#E6ECF0"
C_COUPLED = "#D96C2F"    # cam: δ phụ thuộc ω
C_DECOUPLED = "#087F8C"  # xanh ngọc: δ cố định = 3.0
C_ETA = "#1D5C88"        # xanh dương: sweep η


def _style(ax):
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#B0BEC5")
    ax.tick_params(colors=TEXT2, labelsize=9.5)


def plot_omega_comparison(rows: list[dict], summary: list[dict], out: Path) -> None:
    """So sánh sweep ω nhiều seed khi δ phụ thuộc ω vs khi cố định δ = 3.0."""
    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.0), sharey=False)

    for metric_col, ylabel, title, ax in (
        ("roc_auc", "ROC-AUC toàn luồng", "ROC-AUC theo ω (5 seed)", axes[0]),
        ("average_precision", "Average Precision (AP)", "AP theo ω (5 seed)", axes[1]),
    ):
        for grp, label, color, marker, offset in (
            ("omega_coupled", "δ = log₄(ω/η) phụ thuộc ω", C_COUPLED, "s", -0.04),
            ("omega_decoupled", "δ = 3.0 cố định (tách riêng ω)", C_DECOUPLED, "o", 0.04),
        ):
            sub = [s for s in summary if s["group"] == grp]
            if not sub:
                continue
            ws = np.array([s["window_size"] for s in sub], dtype=float)
            x = np.log2(ws) + offset
            prefix = "roc_auc" if metric_col == "roc_auc" else "ap"
            means = np.array([s[f"{prefix}_mean"] for s in sub])
            mins = np.array([s[f"{prefix}_min"] for s in sub])
            maxs = np.array([s[f"{prefix}_max"] for s in sub])
            ax.fill_between(x, mins, maxs, color=color, alpha=0.14, linewidth=0)
            ax.plot(x, means, color=color, marker=marker, markersize=7, linewidth=2.2, label=label)
            # Vẽ từng seed mờ để thấy độ phân tán
            for s_item in sub:
                w_val = s_item["window_size"]
                pts = [r[metric_col] for r in rows if r["group"] == grp and r["window_size"] == w_val]
                ax.scatter([np.log2(w_val) + offset] * len(pts), pts, color=color, alpha=0.45, s=18, zorder=3)

        all_w = sorted({s["window_size"] for s in summary if "omega" in s["group"]})
        ax.set_xticks(np.log2(all_w), [str(w) for w in all_w])
        ax.set_xlabel("Kích thước cửa sổ ω (mẫu)", fontsize=10, color=TEXT)
        ax.set_ylabel(ylabel, fontsize=10, color=TEXT)
        ax.set_title(title, fontsize=10.5, color=TEXT, fontweight="bold")
        _style(ax)

    axes[0].legend(frameon=False, fontsize=8.8, loc="upper left", labelcolor=TEXT)
    fig.suptitle("INSECTS (d=10, η=32): tách ảnh hưởng ω và δ qua nhiều seed (đường = mean, dải = min–max)",
                 fontsize=11, color=TEXT, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=220)
    plt.close(fig)


def plot_eta_sweep(rows: list[dict], summary: list[dict], out: Path) -> None:
    """Biểu đồ sweep η khi giữ cố định ω = 2048 và δ = 3.0 qua nhiều seed."""
    sub = [s for s in summary if s["group"] == "eta_decoupled"]
    if not sub:
        return
    fig, axes = plt.subplots(1, 2, figsize=(10.0, 3.8))
    etas = np.array([s["eta"] for s in sub], dtype=float)
    x = np.log2(etas)

    for metric_col, prefix, ylabel, title, ax in (
        ("roc_auc", "roc_auc", "ROC-AUC toàn luồng", "ROC-AUC theo η (ω=2048, δ=3.0)", axes[0]),
        ("average_precision", "ap", "Average Precision (AP)", "AP theo η (ω=2048, δ=3.0)", axes[1]),
    ):
        means = np.array([s[f"{prefix}_mean"] for s in sub])
        mins = np.array([s[f"{prefix}_min"] for s in sub])
        maxs = np.array([s[f"{prefix}_max"] for s in sub])
        ax.fill_between(x, mins, maxs, color=C_ETA, alpha=0.15, linewidth=0)
        ax.plot(x, means, color=C_ETA, marker="o", markersize=7, linewidth=2.2, label="Mean (5 seed)")
        for s_item in sub:
            e_val = s_item["eta"]
            pts = [r[metric_col] for r in rows if r["group"] == "eta_decoupled" and abs(r["eta"] - e_val) < 1e-9]
            ax.scatter([np.log2(e_val)] * len(pts), pts, color=C_ETA, alpha=0.5, s=20, zorder=3)
        ax.set_xticks(x, [f"{int(e)}" if float(e).is_integer() else f"{e:g}" for e in etas])
        ax.set_xlabel("Ngưỡng tách/gộp η", fontsize=10, color=TEXT)
        ax.set_ylabel(ylabel, fontsize=10, color=TEXT)
        ax.set_title(title, fontsize=10.5, color=TEXT, fontweight="bold")
        _style(ax)

    fig.suptitle("INSECTS (d=10, ω=2048, δ=3.0): sweep riêng tham số η qua nhiều seed",
                 fontsize=11, color=TEXT, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=220)
    plt.close(fig)


def plot_poster(summary: list[dict], out: Path) -> None:
    """Hình Cách A cho poster: 1 trục so sánh Sweep cũ 1 seed (δ đổi theo ω) vs Sweep mới 5 seed (δ=3.0, η=32 cố định)."""
    fig, ax = plt.subplots(figsize=(6.4, 3.3))

    # Đường nét đứt: Sweep cũ 1 seed (results/window-sweep-f4-10.csv, δ = log4(ω/η))
    old_ws = np.array([256, 512, 2048, 8192], dtype=float)
    old_x = np.log2(old_ws)
    old_auc = np.array([0.664851, 0.678980, 0.691433, 0.716189])
    ax.plot(
        old_x, old_auc,
        color=C_COUPLED, linestyle="--", marker="s", markersize=6.5, linewidth=2.0,
        label="Sweep cũ 1 seed (δ = log₄(ω/η))", zorder=3,
    )
    for xi, yi in zip(old_x, old_auc):
        ax.annotate(f"{yi:.3f}", (xi, yi), xytext=(0, -13), textcoords="offset points",
                    ha="center", fontsize=8.5, color=C_COUPLED, fontweight="bold")

    # Đường liền + vùng Q1–Q3: Sweep mới 5 seed (δ = 3.0, η = 32 cố định)
    sub = [s for s in summary if s["group"] == "omega_decoupled"]
    if sub:
        ws = np.array([s["window_size"] for s in sub], dtype=float)
        x = np.log2(ws)
        meds = np.array([s["roc_auc_median"] for s in sub])
        q1s = np.array([s["roc_auc_q1"] for s in sub])
        q3s = np.array([s["roc_auc_q3"] for s in sub])
        ax.fill_between(x, q1s, q3s, color=C_DECOUPLED, alpha=0.18, linewidth=0,
                        label="Vùng phân vị Q1–Q3 (5 seed)")
        ax.plot(
            x, meds,
            color=C_DECOUPLED, linestyle="-", marker="o", markersize=7.0, linewidth=2.5,
            label="Sweep mới 5 seed (δ = 3.0, η = 32 cố định)", zorder=4,
        )
        for xi, yi in zip(x, meds):
            ax.annotate(f"{yi:.3f}", (xi, yi), xytext=(0, 8), textcoords="offset points",
                        ha="center", fontsize=8.8, color=C_DECOUPLED, fontweight="bold")

    ax.set_xticks(old_x, ["256", "512", "2.048", "8.192"])
    ax.set_xlabel("Kích thước cửa sổ ω (mẫu)", fontsize=10, color=TEXT)
    ax.set_ylabel("ROC-AUC toàn luồng", fontsize=10, color=TEXT)
    ax.set_ylim(0.63, 0.82)
    ax.legend(frameon=False, fontsize=8.5, loc="upper left", labelcolor=TEXT)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "limit2")
    p.add_argument("--out", type=Path, default=ROOT / "figures")
    p.add_argument("--fixed-delta", type=float, default=3.0)
    p.add_argument("--anchor-omega", type=int, default=2048)
    p.add_argument("--default-eta", type=float, default=32.0)
    args = p.parse_args(argv)

    runs = load_runs(args.raw)
    if not runs:
        raise SystemExit(f"No complete runs found under {args.raw}")
    rows = classify_groups(runs, args.fixed_delta, args.anchor_omega, args.default_eta)
    summary = summarize(rows)
    args.out.mkdir(parents=True, exist_ok=True)

    p1 = args.out / "limit2_omega_coupled_vs_decoupled.png"
    plot_omega_comparison(rows, summary, p1)
    print(p1)

    if any(s["group"] == "eta_decoupled" for s in summary):
        p2 = args.out / "limit2_eta_sweep.png"
        plot_eta_sweep(rows, summary, p2)
        print(p2)

    p3 = args.out / "limit2_sweep_poster.png"
    plot_poster(summary, p3)
    print(p3)


if __name__ == "__main__":
    main()
