"""Phân tích độ trễ phục hồi từ kết quả của experiments/exp4_recovery/run.py.

Định nghĩa (chốt trước khi chạy):
- AUC_ref(ω, seed): trung vị AUC tại j ∈ [1,5ω; 2,5ω] của `oif_reset` (dùng cho `oif` và `oif_reset`);
  `asdifor` dùng chính đường AUC của nó.
- D_rec: điểm kiểm tra j nhỏ nhất có AUC ≥ AUC_ref − ε tại j và tại `n_confirm` điểm kế tiếp;
  điểm không còn đủ điểm phía sau thì không xét. Không đạt thì kiểm duyệt (ghi "> 2,5ω").
- Độ nhạy: ε = 0,05 và ngưỡng hồi 90%: min_AUC + 0,9·(AUC_ref − min_AUC).
- Khoảng hụt còn lại: AUC_ref − trung vị AUC của mô hình tại j ∈ [1,5ω; 2,5ω].

Ghi bảng từng run vào `<out>.csv` và bảng tổng hợp + đánh giá giả thuyết H1–H4 vào `<out>.md`.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
EPS_MAIN = 0.02
EPS_LOOSE = 0.05
N_CONFIRM = 2
REF_RANGE = (1.5, 2.5)  # đoạn j/ω dùng để lấy AUC tham chiếu và khoảng hụt


def tail_median(js, aucs, window_size, lo=REF_RANGE[0], hi=REF_RANGE[1]):
    """Trung vị các AUC (khác None) có lo·ω ≤ j ≤ hi·ω; báo lỗi nếu đoạn này rỗng."""
    vals = [a for j, a in zip(js, aucs) if a is not None and lo * window_size <= j <= hi * window_size]
    if not vals:
        raise ValueError("no defined AUC in the reference range")
    return float(np.median(vals))


def recovery_delay(js, aucs, threshold, n_confirm=N_CONFIRM):
    """Điểm kiểm tra j nhỏ nhất có AUC ≥ threshold tại j và `n_confirm` điểm kế tiếp.

    AUC None (chưa chấm được) tính là chưa đạt. Trả None nếu không có (run bị kiểm duyệt).
    Ví dụ: js = [0, 1, 2, 3, 4], aucs = [.1, .9, .5, .9, .9], threshold .8, n_confirm 1 → 3.
    """
    ok = [a is not None and a >= threshold for a in aucs]
    for i in range(len(js) - n_confirm):
        if all(ok[i:i + n_confirm + 1]):
            return int(js[i])
    return None


def load_runs(raw_dir):
    """Đọc mọi metrics.json dưới raw_dir; trả dict khóa (scenario, model, ω, seed)."""
    runs = {}
    for path in sorted(Path(raw_dir).glob("*/*/metrics.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        runs[(m["scenario"], m["model"], m["window_size"], m["seed"])] = m
    return runs


def analyze_run(metrics, reference):
    """Tính các đại lượng phục hồi cho một run, với AUC tham chiếu cho trước."""
    w = metrics["window_size"]
    js = metrics["checkpoints"]["j"]
    aucs = metrics["checkpoints"]["roc_auc"]
    defined = [a for a in aucs if a is not None]
    auc_min = min(defined)
    out = {"auc_ref": reference, "auc_j0": aucs[0], "auc_min": auc_min,
           "tail_auc": tail_median(js, aucs, w),
           "pre_drift_auc": metrics["pre_drift_auc"]}
    out["residual_gap"] = reference - out["tail_auc"]
    for name, thr in (("d_rec", reference - EPS_MAIN), ("d_rec_eps05", reference - EPS_LOOSE),
                      ("d_rec_90pct", auc_min + 0.9 * (reference - auc_min))):
        d = recovery_delay(js, aucs, thr)
        out[name] = d
        out[name + "_over_w"] = None if d is None else d / w
    return out


def analyze(runs):
    """Ghép AUC tham chiếu và phân tích mọi run; trả danh sách dòng (dict) đã sắp xếp."""
    rows = []
    for (scenario, model, w, seed), m in sorted(runs.items()):
        if model == "asdifor":
            ref_m = m
        else:
            ref_m = runs.get((scenario, "oif_reset", w, seed))
            if ref_m is None:
                print(f"skip {scenario}/{model}_w{w}_seed{seed}: missing oif_reset reference")
                continue
        reference = tail_median(ref_m["checkpoints"]["j"], ref_m["checkpoints"]["roc_auc"], w)
        rows.append({"scenario": scenario, "model": model, "window_size": w, "seed": seed,
                     **analyze_run(m, reference)})
    return rows


def _median_censored(values):
    """Trung vị khi None là kiểm duyệt (> mọi giá trị quan sát); trả (median hoặc None, số bị kiểm duyệt)."""
    n_cens = sum(v is None for v in values)
    filled = sorted(np.inf if v is None else v for v in values)
    med = float(np.median(filled)) if filled else None
    return (None if med is None or not np.isfinite(med) else med), n_cens


def summarize(rows):
    """Gộp theo (kịch bản, mô hình, ω): trung vị D_rec (có kiểm duyệt), D_rec/ω, khoảng hụt, AUC."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["scenario"], r["model"], r["window_size"])].append(r)
    summary = {}
    for key, rs in sorted(groups.items()):
        w = key[2]
        s = {"n_seeds": len(rs), "seeds": sorted(r["seed"] for r in rs)}
        for name in ("d_rec", "d_rec_eps05", "d_rec_90pct"):
            med, n_cens = _median_censored([r[name] for r in rs])
            s[name] = med
            s[name + "_censored"] = n_cens
            s[name + "_over_w"] = None if med is None else med / w
        for name in ("auc_j0", "auc_min", "tail_auc", "auc_ref", "residual_gap", "pre_drift_auc"):
            vals = [r[name] for r in rs if r[name] is not None]
            s[name] = float(np.median(vals)) if vals else None
        summary[key] = s
    return summary


def evaluate_hypotheses(summary):
    """Đánh giá H1–H4 theo tiêu chí trong kế hoạch; trả danh sách dòng văn bản."""
    lines = []
    for scenario in sorted({k[0] for k in summary}):
        oif = {k[2]: v for k, v in summary.items() if k[0] == scenario and k[1] == "oif"}
        reset = {k[2]: v for k, v in summary.items() if k[0] == scenario and k[1] == "oif_reset"}
        if not oif:
            continue
        ws = sorted(oif)
        lines.append(f"### {scenario}")
        d = {w: oif[w]["d_rec"] for w in ws}
        if scenario == "s2_swap":
            ge = [d[w] is not None and d[w] >= 0.4 * w for w in ws]
            # D_rec bị kiểm duyệt (None) nghĩa là > 2,5ω, nên vẫn thỏa D_rec ≥ 0,4ω.
            ge = [g or d[w] is None for g, w in zip(ge, ws)]
            lines.append(f"- H1a (mọi ω: trung vị D_rec ≥ 0,4ω): {'ĐẠT' if all(ge) else 'KHÔNG ĐẠT'} "
                         f"({', '.join(f'ω={w}: ' + _fmt_d(d[w], w) for w in ws)})")
            if len(ws) >= 2 and all(d[w] is not None for w in ws):
                ratio = (d[ws[-1]] / ws[-1]) / (d[ws[0]] / ws[0]) if d[ws[0]] > 0 else float("inf")
                slope = float(np.polyfit(np.log(ws), np.log([max(d[w], 1) for w in ws]), 1)[0])
                lines.append(f"- H1b (tỉ số D_rec/ω giữa ω={ws[-1]} và ω={ws[0]} ∈ [0,6; 1,6]): "
                             f"{'ĐẠT' if 0.6 <= ratio <= 1.6 else 'KHÔNG ĐẠT'} (tỉ số = {ratio:.2f})")
                lines.append(f"- H1 phụ (độ dốc log–log ∈ [0,7; 1,3]): "
                             f"{'ĐẠT' if 0.7 <= slope <= 1.3 else 'KHÔNG ĐẠT'} (độ dốc = {slope:.2f})")
            elif len(ws) < 2:
                lines.append("- H1b, độ dốc: cần ít nhất 2 mức ω")
            else:
                lines.append("- H1b, độ dốc: không tính được vì có trung vị bị kiểm duyệt")
            if len(ws) >= 2 and reset and all(w in reset for w in ws):
                diffs = [None if d[w] is None or reset[w]["d_rec"] is None else d[w] - reset[w]["d_rec"]
                         for w in ws]
                inc = all(x is not None for x in diffs) and all(a < b for a, b in zip(diffs, diffs[1:]))
                lines.append(f"- H2 (D_rec(oif) − D_rec(oif_reset) tăng theo ω): {'ĐẠT' if inc else 'KHÔNG ĐẠT'} "
                             f"({', '.join(f'ω={w}: {x}' for w, x in zip(ws, diffs))})")
        gaps = {w: oif[w]["residual_gap"] for w in ws}
        lines.append(f"- H4 (khoảng hụt còn lại > 0,02; ghi nhận, không phải tiêu chí bác bỏ): "
                     f"{', '.join(f'ω={w}: {g:.3f}' for w, g in gaps.items())}")
    s1 = {k[2]: v for k, v in summary.items() if k[0] == "s1_shift" and k[1] == "oif"}
    s2 = {k[2]: v for k, v in summary.items() if k[0] == "s2_swap" and k[1] == "oif"}
    common = sorted(set(s1) & set(s2))
    if common:
        lines.append("### H3 (S1 so với S2, cùng ω)")
        for w in common:
            lines.append(f"- ω={w}: S1 {_fmt_d(s1[w]['d_rec'], w)}; S2 {_fmt_d(s2[w]['d_rec'], w)}")
    asd = {k[2]: v for k, v in summary.items() if k[0] == "s2_swap" and k[1] == "asdifor"}
    if asd and s2:
        lines.append("### asdIFOR so với OIF (S2)")
        for w in sorted(set(asd) & set(s2)):
            lines.append(f"- ω={w}: asdifor {_fmt_d(asd[w]['d_rec'], w)}; oif {_fmt_d(s2[w]['d_rec'], w)}")
    return lines


def _fmt_d(d, w):
    """Định dạng D_rec kèm bội số ω; None → '> 2,5ω'."""
    return "> 2.5ω (censored)" if d is None else f"{d:g} ({d / w:.2f}ω)"


def _rel(path):
    """Đường dẫn tương đối so với gốc repo (nếu nằm trong repo), dạng POSIX."""
    path = Path(path).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _fmt(x, digits=3):
    """Định dạng số cho bảng Markdown; None → '—'."""
    return "—" if x is None else f"{x:.{digits}f}"


def write_outputs(rows, summary, out_stem, raw_dir):
    """Ghi bảng từng run (.csv) và báo cáo tổng hợp (.md)."""
    out_stem = Path(out_stem)
    out_stem.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys())
    with out_stem.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# Hạn chế 1: độ trễ phục hồi sau drift có kiểm soát",
        "",
        f"Nguồn: `{_rel(raw_dir)}` (sinh bởi `experiments/exp4_recovery/run.py`).",
        f"D_rec: j nhỏ nhất có AUC ≥ AUC_ref − {EPS_MAIN} tại j và {N_CONFIRM} điểm kế tiếp; "
        "AUC_ref = trung vị AUC của `oif_reset` (asdIFOR: của chính nó) tại j ∈ [1,5ω; 2,5ω]. "
        "Trung vị qua seed; run kiểm duyệt (không phục hồi trong 2,5ω) tính là +∞.",
        "",
        "| Kịch bản | Mô hình | ω | Seed | AUC trước drift | AUC j=0 | AUC min | AUC_ref | AUC cuối | "
        "D_rec | D_rec/ω | Kiểm duyệt | D_rec ε=0,05 | D_rec 90% | Khoảng hụt |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for (scenario, model, w), s in summary.items():
        def delay(name):
            return f">{int(2.5 * w)}" if s[name] is None else f"{s[name]:g}"
        lines.append(
            f"| {scenario} | {model} | {w} | {','.join(map(str, s['seeds']))} | {_fmt(s['pre_drift_auc'])} | "
            f"{_fmt(s['auc_j0'])} | {_fmt(s['auc_min'])} | {_fmt(s['auc_ref'])} | {_fmt(s['tail_auc'])} | "
            f"{delay('d_rec')} | {_fmt(s['d_rec_over_w'], 2)} | {s['d_rec_censored']}/{s['n_seeds']} | "
            f"{delay('d_rec_eps05')} | {delay('d_rec_90pct')} | {_fmt(s['residual_gap'])} |")
    lines += ["", "## Đánh giá giả thuyết", "", *evaluate_hypotheses(summary), ""]
    out_stem.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    """Đọc kết quả thô, phân tích và ghi bảng."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "limit1")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "recovery-controlled")
    args = p.parse_args(argv)
    rows = analyze(load_runs(args.raw))
    if not rows:
        raise SystemExit(f"no complete runs under {args.raw}")
    summary = summarize(rows)
    write_outputs(rows, summary, args.out, args.raw)
    print(args.out.with_suffix(".md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
