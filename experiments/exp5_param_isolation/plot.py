"""Vẽ hình cho thực nghiệm Hạn chế 2: tách ảnh hưởng của ω, δ và η qua nhiều seed."""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from analyze import load_runs, summarize  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BLUE = "#1d5c88"
TEAL = "#087f8c"
ORANGE = "#d96c2f"
TEXT, TEXT2, GRID = "#142b3b", "#526579", "#e5edf2"


def _style(ax):
    ax.grid(True, color=GRID, linewidth=0.9)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, labelsize=9.5)


def _plot_band(ax, rows, x_key, color, marker, label, x_positions):
    by_x = defaultdict(list)
    for r in rows:
        by_x[r[x_key]].append(r["roc_auc"])
    xs = sorted(by_x)
    pos = [x_positions[x] for x in xs]
    med = [np.median(by_x[x]) for x in xs]
    q1 = [np.percentile(by_x[x], 25) for x in xs]
    q3 = [np.percentile(by_x[x], 75) for x in xs]
    mn = [np.min(by_x[x]) for x in xs]
    mx = [np.max(by_x[x]) for x in xs]
    ax.fill_between(pos, mn, mx, color=color, alpha=0.10, linewidth=0)
    ax.fill_between(pos, q1, q3, color=color, alpha=0.22, linewidth=0)
    ax.plot(pos, med, color=color, marker=marker, markersize=7, linewidth=2.2, label=label, zorder=4)
    for p_i, x in zip(pos, xs):
        jitter = np.linspace(-0.08, 0.08, len(by_x[x])) if len(by_x[x]) > 1 else [0.0]
        ax.scatter(np.full(len(by_x[x]), p_i) + jitter, by_x[x], color=color, s=22, alpha=0.65, zorder=5)
    return xs, med


def plot_omega(rows, out: Path):
    fixed = [r for r in rows if r["sweep"] == "omega_fixed_delta"]
    coupled = [r for r in rows if r["sweep"] == "omega_coupled_delta"]
    ws = sorted({r["window_size"] for r in fixed + coupled})
    x_pos = {w: i for i, w in enumerate(ws)}

    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    if coupled:
        _plot_band(ax, coupled, "window_size", ORANGE, "s", "δ phụ thuộc ω (log₄(n/η))", x_pos)
    if fixed:
        _plot_band(ax, fixed, "window_size", TEAL, "o", "δ = 3,0 cố định (tách riêng ω)", x_pos)
    ax.set_xticks(range(len(ws)), [f"{w:,}".replace(",", ".") for w in ws])
    ax.set_xlabel("Kích thước cửa sổ ω (mẫu)", fontsize=10, color=TEXT)
    ax.set_ylabel("ROC-AUC toàn luồng (5 seed)", fontsize=10, color=TEXT)
    ax.set_title("INSECTS d=10: sweep ω qua 5 seed (trung vị, Q1–Q3, min–max)", fontsize=10.5, color=TEXT)
    ax.legend(frameon=False, fontsize=9, loc="lower right", labelcolor=TEXT)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out, dpi=220)
    plt.close(fig)


def plot_eta(rows, out: Path):
    etas_rows = [r for r in rows if r["sweep"] == "eta_fixed_delta"]
    etas = sorted({r["eta"] for r in etas_rows})
    x_pos = {e: i for i, e in enumerate(etas)}

    fig, ax = plt.subplots(figsize=(5.6, 3.8))
    _plot_band(ax, etas_rows, "eta", BLUE, "o", "ω = 2048, δ = 3,0 cố định", x_pos)
    ax.set_xticks(range(len(etas)), [f"{e:g}" for e in etas])
    ax.set_xlabel("Ngưỡng cơ sở η", fontsize=10, color=TEXT)
    ax.set_ylabel("ROC-AUC toàn luồng (5 seed)", fontsize=10, color=TEXT)
    ax.set_title("INSECTS d=10: sweep riêng η qua 5 seed (cố định ω=2048, δ=3,0)", fontsize=10.5, color=TEXT)
    ax.legend(frameon=False, fontsize=9, loc="best", labelcolor=TEXT)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out, dpi=220)
    plt.close(fig)


def plot_poster(rows, out: Path):
    fixed = [r for r in rows if r["sweep"] == "omega_fixed_delta"]
    coupled = [r for r in rows if r["sweep"] == "omega_coupled_delta"]
    etas_rows = [r for r in rows if r["sweep"] == "eta_fixed_delta"]

    ws = sorted({r["window_size"] for r in fixed + coupled})
    etas = sorted({r["eta"] for r in etas_rows})
    w_pos = {w: i for i, w in enumerate(ws)}
    e_pos = {e: i for i, e in enumerate(etas)}

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.4, 3.3), sharey=True)
    if coupled:
        _plot_band(ax1, coupled, "window_size", ORANGE, "s", "δ phụ thuộc ω", w_pos)
    if fixed:
        _plot_band(ax1, fixed, "window_size", TEAL, "o", "δ = 3 cố định", w_pos)
    ax1.set_xticks(range(len(ws)), [f"{w:,}".replace(",", ".") for w in ws])
    ax1.set_xlabel("Cửa sổ ω (η = 32)", fontsize=10, color=TEXT)
    ax1.set_ylabel("ROC-AUC (5 seed)", fontsize=10, color=TEXT)
    ax1.set_title("Tách ω khỏi δ", fontsize=10.5, color=TEXT, fontweight="bold")
    ax1.legend(frameon=False, fontsize=8.5, loc="lower right", labelcolor=TEXT)
    _style(ax1)

    _plot_band(ax2, etas_rows, "eta", BLUE, "o", "ω = 2048, δ = 3 cố định", e_pos)
    ax2.set_xticks(range(len(etas)), [f"{e:g}" for e in etas])
    ax2.set_xlabel("Ngưỡng η (ω = 2048, δ = 3)", fontsize=10, color=TEXT)
    ax2.set_title("Sweep riêng η", fontsize=10.5, color=TEXT, fontweight="bold")
    ax2.legend(frameon=False, fontsize=8.5, loc="lower left", labelcolor=TEXT)
    _style(ax2)

    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "param_isolation")
    p.add_argument("--out", type=Path, default=ROOT / "figures")
    args = p.parse_args()
    rows = load_runs(args.raw)
    if not rows:
        raise SystemExit(f"No runs under {args.raw}")
    args.out.mkdir(parents=True, exist_ok=True)
    plot_omega(rows, args.out / "param_isolation_omega.png")
    plot_eta(rows, args.out / "param_isolation_eta.png")
    plot_poster(rows, args.out / "param_isolation_poster.png")
    print("Saved plots to", args.out)


if __name__ == "__main__":
    main()
