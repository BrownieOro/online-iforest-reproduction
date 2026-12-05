"""Upload verified Experiment 1 (limit1 controlled drift recovery) results to W&B."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import wandb

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import analyze as exp4_analyze  # noqa: E402

HOST = "https://api.forge.coreweave.com"
ENTITY = "24122055-university-of-science-viet-nam-national-univer"
PROJECT = "intro-ml-oif"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        type=Path,
        default=ROOT.parent / "limit1-recovery-01e1406" / "limit1",
    )
    parser.add_argument(
        "--zip-path",
        type=Path,
        default=ROOT.parent / "limit1-recovery-01e1406.zip",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "results" / "limit1-wandb-links.json",
    )
    args = parser.parse_args()

    os.environ["WANDB_BASE_URL"] = HOST
    api = wandb.Api(overrides={"base_url": HOST})
    if not api.api_key:
        raise SystemExit("W&B login required. No credentials found.")

    runs = exp4_analyze.load_runs(args.raw)
    if len(runs) != 120:
        raise ValueError(f"Expected 120 runs under {args.raw}; found {len(runs)}")
    rows = exp4_analyze.analyze(runs)
    summary = exp4_analyze.summarize(rows)

    csv_path = ROOT / "results" / "recovery-controlled.csv"
    md_path = ROOT / "results" / "recovery-controlled.md"
    fig_paths = [
        ROOT / "figures" / "recovery_auc_s2_swap.png",
        ROOT / "figures" / "recovery_auc_s1_shift.png",
        ROOT / "figures" / "recovery_delay_s2_swap.png",
        ROOT / "figures" / "recovery_delay_s1_shift.png",
        ROOT / "figures" / "recovery_delay_s2_swap_poster.png",
    ]
    for p in [csv_path, md_path, args.zip_path, *fig_paths]:
        if not p.is_file():
            raise FileNotFoundError(f"Missing required file: {p}")

    fingerprint = hashlib.sha256(
        csv_path.read_bytes() + md_path.read_bytes() + args.zip_path.read_bytes()
    ).hexdigest()
    run_id = hashlib.sha256(("limit1-recovery-01e1406" + fingerprint).encode()).hexdigest()[:16]

    config = {
        "experiment": "limitation1_recovery",
        "source_commit": "01e1406b35724e095fb60459cf0179b210f21d52",
        "scenarios": ["s2_swap", "s1_shift"],
        "models": ["oif", "oif_reset", "asdifor"],
        "windows": [256, 512, 1024, 2048],
        "seeds": [0, 1, 2, 3, 4],
        "n_runs": len(runs),
        "eta": 32.0,
        "n_trees": 32,
        "n_features": 2,
        "shift": 6.0,
        "radius": 4.0,
        "probe_size": 250,
        "checkpoints_per_window": 16,
        "d_rec_criterion": "j_min with AUC >= AUC_ref - 0.02 for 3 consecutive checkpoints",
    }

    scalars: dict[str, float | int] = {"n_runs": len(runs)}
    summary_cols = [
        "scenario", "model", "window_size", "n_seeds", "pre_drift_auc", "auc_j0",
        "auc_min", "auc_ref", "tail_auc", "d_rec", "d_rec_over_w", "d_rec_censored",
        "d_rec_eps05", "d_rec_90pct", "residual_gap",
    ]
    summary_table_rows = []
    for (sc, model, w), s in summary.items():
        prefix = f"{sc}/{model}/w{w}"
        for k in ("pre_drift_auc", "auc_j0", "auc_min", "auc_ref", "tail_auc", "d_rec", "d_rec_over_w", "residual_gap"):
            if s[k] is not None:
                scalars[f"{prefix}/{k}"] = float(s[k])
        scalars[f"{prefix}/censored_count"] = int(s["d_rec_censored"])
        summary_table_rows.append([
            sc, model, int(w), int(s["n_seeds"]),
            s["pre_drift_auc"], s["auc_j0"], s["auc_min"], s["auc_ref"], s["tail_auc"],
            s["d_rec"], s["d_rec_over_w"], int(s["d_rec_censored"]),
            s["d_rec_eps05"], s["d_rec_90pct"], s["residual_gap"],
        ])

    # Compute log-log slope and D_rec/w ratio for s2_swap OIF
    s2_ws = [256, 512, 1024, 2048]
    s2_d = [summary[("s2_swap", "oif", w)]["d_rec"] for w in s2_ws]
    slope = float(np.polyfit(np.log2(s2_ws), np.log2(s2_d), 1)[0])
    scalars["s2_swap/oif/loglog_slope"] = slope
    scalars["s2_swap/oif/drec_over_w_ratio_2048_256"] = float((s2_d[-1] / 2048) / (s2_d[0] / 256))

    run_cols = list(rows[0].keys())
    run_table_rows = [[r[c] for c in run_cols] for r in rows]

    with wandb.init(
        entity=ENTITY,
        project=PROJECT,
        id=run_id,
        resume="allow",
        name="limit1-recovery-01e1406",
        config=config,
        tags=["limitation1", "recovery", "s2_swap", "s1_shift", "01e1406"],
        job_type="supplemental-experiment",
        mode="online",
        settings=wandb.Settings(init_timeout=120),
    ) as run:
        log_payload: dict[str, object] = {**scalars}
        log_payload["summary_table"] = wandb.Table(columns=summary_cols, data=summary_table_rows)
        log_payload["runs_table"] = wandb.Table(columns=run_cols, data=run_table_rows)

        # Log median OIF AUC trajectories for s2_swap and s1_shift across windows
        for sc in ("s2_swap", "s1_shift"):
            curve_rows = []
            for w in s2_ws:
                curves = [m for k, m in runs.items() if k[:3] == (sc, "oif", w)]
                js = np.asarray(curves[0]["checkpoints"]["j"], dtype=float)
                A = np.array([[np.nan if a is None else a for a in c["checkpoints"]["roc_auc"]] for c in curves])
                med = np.nanmedian(A, axis=0)
                for j_val, auc_val in zip(js, med):
                    if np.isfinite(auc_val):
                        curve_rows.append([f"w={w}", float(j_val / w), float(auc_val)])
            curve_tbl = wandb.Table(columns=["window", "j_over_omega", "median_roc_auc"], data=curve_rows)
            log_payload[f"{sc}_oif_recovery_table"] = curve_tbl

        for fig_path in fig_paths:
            log_payload[f"figures/{fig_path.stem}"] = wandb.Image(str(fig_path))

        run.log(log_payload)
        run.summary.update(scalars)

        artifact = wandb.Artifact(
            name="limit1-recovery-01e1406",
            type="experiment-results",
            metadata={"source_commit": "01e1406", "sha256": fingerprint, "n_runs": 120},
        )
        artifact.add_file(str(args.zip_path))
        artifact.add_file(str(csv_path))
        artifact.add_file(str(md_path))
        run.log_artifact(artifact).wait()
        url = run.url

    # Readback verification (CoreWeave Forge exposes logged metrics in history immediately)
    remote = api.run(f"{ENTITY}/{PROJECT}/{run_id}")
    history = remote.history(samples=10, pandas=False)
    measured = remote.summary.get("n_runs")
    if measured is None:
        measured = next((row["n_runs"] for row in reversed(history) if "n_runs" in row), None)
    if measured is None or int(measured) != 120:
        raise RuntimeError(f"Readback n_runs mismatch: {measured}")
    if not list(remote.logged_artifacts()):
        raise RuntimeError("No logged artifacts found on W&B after upload")

    manifest_data = {
        "limit1_recovery": {
            "url": url,
            "run_id": run_id,
            "sha256": fingerprint,
            "n_runs": len(runs),
            "s2_swap_oif_d_rec": {str(w): summary[("s2_swap", "oif", w)]["d_rec"] for w in s2_ws},
            "s2_swap_oif_loglog_slope": slope,
        }
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
    print("Uploaded and verified:", url)


if __name__ == "__main__":
    main()
