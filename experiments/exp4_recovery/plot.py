"""Vẽ hình cho thực nghiệm Hạn chế 1 từ kết quả thô của experiments/exp4_recovery/run.py.

Hình chính (`recovery_auc_<kịch bản>.png`): AUC theo j/ω sau drift, mỗi panel một mô hình, mỗi đường
một mức ω (trung vị qua seed, dải mờ = min–max qua seed). Nếu độ trễ tỉ lệ với ω, các đường trùng nhau.
Hình phụ (`recovery_delay_<kịch bản>.png`): trung vị D_rec theo ω cho từng mô hình (trục log–log).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
import numpy as np  # noqa: E402

from analyze import analyze, load_runs, summarize  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# Thang xanh một màu, nhạt → đậm theo ω tăng (đã kiểm tra bằng validator dạng ordinal).
WINDOW_COLORS = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
# Màu phân loại cố định theo mô hình (không đổi theo số mô hình có mặt) + marker riêng.
MODEL_STYLE = {"oif": ("#257de0", "o", "OIF"), "oif_reset": ("#f47230", "s", "OIF reset tại drift (oracle)"),
               "asdifor": ("#00b894", "^", "asdIFOR (sliding iForest)")}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"


def _style(ax):
    """Trục và lưới nhạt, chữ màu chữ (không dùng màu dữ liệu cho chữ)."""
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, labelsize=9)


def plot_auc(runs, scenario, out):
    """Hình AUC theo j/ω: một panel cho mỗi mô hình có trong kết quả."""
    models = [m for m in MODEL_STYLE if any(k[0] == scenario and k[1] == m for k in runs)]
    windows = sorted({k[2] for k in runs if k[0] == scenario})
    fig, axes = plt.subplots(1, len(models), figsize=(4.2 * len(models), 3.6), sharey=True, squeeze=False)
    for ax, model in zip(axes[0], models):
        for color, w in zip(WINDOW_COLORS[-len(windows):] if len(windows) <= 4 else WINDOW_COLORS, windows):
            curves = [m for k, m in runs.items() if k[:3] == (scenario, model, w)]
            if not curves:
                continue
            js = np.asarray(curves[0]["checkpoints"]["j"], dtype=float)
            A = np.array([[np.nan if a is None else a for a in c["checkpoints"]["roc_auc"]] for c in curves])
            x = js / w
            ok = ~np.all(np.isnan(A), axis=0)
            ax.fill_between(x[ok], np.nanmin(A[:, ok], 0), np.nanmax(A[:, ok], 0), color=color,
                            alpha=0.15, linewidth=0)
            ax.plot(x[ok], np.nanmedian(A[:, ok], 0), color=color, linewidth=2, label=f"ω = {w}")
        ax.axhline(0.5, color=TEXT2, linewidth=1, linestyle=(0, (4, 3)))
        ax.set_title(MODEL_STYLE[model][2], fontsize=10, color=TEXT)
        ax.set_xlabel("Số mẫu sau drift / ω  (j/ω)", fontsize=9, color=TEXT)
        ax.set_xlim(0, 2.5)
        ax.set_ylim(-0.02, 1.02)
        _style(ax)
    axes[0][0].set_ylabel("ROC-AUC trên tập đánh giá sau drift", fontsize=9, color=TEXT)
    n_seeds = len({k[3] for k in runs if k[0] == scenario})
    axes[0][-1].legend(frameon=False, fontsize=8, loc="lower right", labelcolor=TEXT)
    fig.suptitle(f"{scenario}: AUC sau drift (đường = trung vị, dải = min–max qua {n_seeds} seed)",
                 fontsize=10, color=TEXT)
    fig.tight_layout()
    fig.savefig(out, dpi=200)
    plt.close(fig)


def plot_delay(summary, scenario, out):
    """Hình D_rec theo ω (log–log) cho từng mô hình; điểm kiểm duyệt vẽ rỗng tại 2,5ω."""
    by_model = defaultdict(dict)
    for (sc, model, w), s in summary.items():
        if sc == scenario:
            by_model[model][w] = s
    fig, ax = plt.subplots(figsize=(4.6, 3.6))
    all_w = sorted({w for d in by_model.values() for w in d})
    ax.plot(all_w, all_w, color=TEXT2, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(all_w[-1], all_w[-1], " D = ω", fontsize=8, color=TEXT2, va="center")
    for model in MODEL_STYLE:
        if model not in by_model:
            continue
        color, marker, label = MODEL_STYLE[model]
        ws = sorted(by_model[model])
        d = [by_model[model][w]["d_rec"] for w in ws]
        y = [2.5 * w if v is None else v for v in d]
        ax.plot(ws, y, color=color, linewidth=2)
        for w, v, yy in zip(ws, d, y):
            ax.plot(w, yy, marker=marker, markersize=8, color=color,
                    markerfacecolor="white" if v is None else color, markeredgewidth=2,
                    markeredgecolor="white" if v is not None else color)
        ax.annotate(label.split(" (")[0], (ws[-1], y[-1]), xytext=(6, 0), textcoords="offset points",
                    fontsize=8, color=TEXT, va="center")
    ax.set_xscale("log", base=2)
    ax.set_yscale("log", base=2)
    ax.set_xticks(all_w, [str(w) for w in all_w])
    ax.set_xlabel("Kích thước cửa sổ ω", fontsize=9, color=TEXT)
    ax.set_ylabel("Trung vị D_rec (số mẫu sau drift)", fontsize=9, color=TEXT)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    ax.set_title(f"{scenario}: D_rec theo ω (điểm rỗng = kiểm duyệt)", fontsize=9, color=TEXT)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out, dpi=200)
    plt.close(fig)


def plot_delay_poster(summary, scenario, out):
    """Bản cho poster: cột nhóm theo ω, mỗi cột là trung vị D_rec của một mô hình; ghi số trên cột OIF.

    Khổ dẹt ngang, chữ lớn, không tiêu đề (poster đã có dòng tiêu đề riêng).
    """
    models = [m for m in ("oif_reset", "oif", "asdifor")
              if any(k[0] == scenario and k[1] == m for k in summary)]
    ws = sorted({k[2] for k in summary if k[0] == scenario})
    labels = {"oif_reset": "OIF khởi tạo lại lúc drift (mốc so sánh)", "oif": "OIF", "asdifor": "asdIFOR"}
    fig, ax = plt.subplots(figsize=(6.8, 3.2))
    x = np.arange(len(ws))
    width = 0.8 / len(models)
    for i, model in enumerate(models):
        color = MODEL_STYLE[model][0]
        vals = [summary[(scenario, model, w)]["d_rec"] for w in ws]
        if any(v is None for v in vals):
            raise ValueError(f"censored median for {model}; poster bar chart needs observed delays")
        bars = ax.bar(x + (i - (len(models) - 1) / 2) * width, vals, width * 0.92, color=color,
                      label=labels[model], zorder=3)
        if model == "oif":
            ax.bar_label(bars, labels=[f"{v:g}" for v in vals], padding=2, fontsize=10, color=TEXT,
                         fontweight="bold")
    ax.set_xticks(x, [f"ω = {w}" for w in ws])
    ax.set_ylabel("Số mẫu để phục hồi", fontsize=11, color=TEXT)
    ax.legend(frameon=False, fontsize=9.5, loc="upper left", labelcolor=TEXT)
    _style(ax)
    ax.grid(False, axis="x")
    ax.tick_params(labelsize=10.5)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)


def main(argv=None):
    """Đọc kết quả thô và ghi các hình vào thư mục --out."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "limit1")
    p.add_argument("--out", type=Path, default=ROOT / "figures")
    args = p.parse_args(argv)
    runs = load_runs(args.raw)
    summary = summarize(analyze(runs))
    args.out.mkdir(parents=True, exist_ok=True)
    for scenario in sorted({k[0] for k in runs}):
        plot_auc(runs, scenario, args.out / f"recovery_auc_{scenario}.png")
        plot_delay(summary, scenario, args.out / f"recovery_delay_{scenario}.png")
        print(args.out / f"recovery_auc_{scenario}.png")
    if any(k[0] == "s2_swap" for k in summary):
        plot_delay_poster(summary, "s2_swap", args.out / "recovery_delay_s2_swap_poster.png")
        print(args.out / "recovery_delay_s2_swap_poster.png")


if __name__ == "__main__":
    main()
