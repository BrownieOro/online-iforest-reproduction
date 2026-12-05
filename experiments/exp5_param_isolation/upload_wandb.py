"""Upload verified Experiment 2 (limit2 parameter isolation) results to W&B."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

import numpy as np
import wandb

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import analyze as exp5_analyze  # noqa: E402

HOST = "https://api.forge.coreweave.com"
ENTITY = "24122055-university-of-science-viet-nam-national-univer"
PROJECT = "intro-ml-oif"


def _readback_metric(api: wandb.Api, run_id: str, key: str):
    remote = api.run(f"{ENTITY}/{PROJECT}/{run_id}")
    val = remote.summary.get(key)
    if val is None:
        hist = remote.history(samples=10, pandas=False)
        val = next((row[key] for row in reversed(hist) if key in row), None)
    if val is None:
        raise RuntimeError(f"Readback missing key {key} on {run_id}")
    if not list(remote.logged_artifacts()):
        raise RuntimeError(f"No logged artifacts on {run_id}")
    return val


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "param_isolation")
    p.add_argument("--results-dir", type=Path, default=ROOT / "results")
    p.add_argument("--figures-dir", type=Path, default=ROOT / "figures")
    p.add_argument("--manifest", type=Path, default=ROOT / "results" / "param-isolation-wandb-links.json")
    args = p.parse_args()

    os.environ["WANDB_BASE_URL"] = HOST
    api = wandb.Api(overrides={"base_url": HOST})
    if not api.api_key:
        raise SystemExit("W&B login required. No credentials found.")

    rows = exp5_analyze.load_runs(args.raw)
    summary = exp5_analyze.summarize(rows)

    runs_csv = args.results_dir / "param-isolation-runs.csv"
    summary_csv = args.results_dir / "param-isolation-summary.csv"
    report_md = args.results_dir / "param-isolation.md"
    fig_paths = [
        args.figures_dir / "param_isolation_omega.png",
        args.figures_dir / "param_isolation_eta.png",
        args.figures_dir / "param_isolation_poster.png",
    ]
    for fpath in [runs_csv, summary_csv, report_md, *fig_paths]:
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing {fpath}")

    # Package raw config/metrics/predictions into a clean zip artifact
    zip_path = args.results_dir / "param-isolation-runs.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(args.raw.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.relative_to(args.raw.parent).as_posix())

    fingerprint = hashlib.sha256(
        runs_csv.read_bytes() + summary_csv.read_bytes() + report_md.read_bytes()
    ).hexdigest()
    links = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest.exists() else {}

    # 1) Overall aggregate run
    main_key = "limit2_param_isolation"
    if main_key not in links or links[main_key].get("sha256") != fingerprint:
        run_id = hashlib.sha256((main_key + fingerprint).encode()).hexdigest()[:16]
        scalars: dict[str, float | int] = {"n_unique_runs": len(list(args.raw.glob("*/*/metrics.json")))}
        for s in summary:
            tag = (
                f"{s['sweep']}/w{s['window_size']}"
                if s["sweep"] != "eta_fixed_delta"
                else f"{s['sweep']}/eta{int(s['eta'])}"
            )
            scalars[f"{tag}/auc_median"] = s["auc_median"]
            scalars[f"{tag}/auc_q1"] = s["auc_q1"]
            scalars[f"{tag}/auc_q3"] = s["auc_q3"]
            scalars[f"{tag}/auc_std"] = s["auc_std"]
            scalars[f"{tag}/ap_median"] = s["ap_median"]

        sum_cols = list(summary[0].keys())
        sum_rows = [[s[c] for c in sum_cols] for s in summary]
        run_cols = list(rows[0].keys())
        run_rows = [[r[c] for c in run_cols] for r in rows]

        cfg = {
            "experiment": "limitation2_param_isolation",
            "sweeps": ["omega_fixed_delta", "omega_coupled_delta", "eta_fixed_delta"],
            "windows": [256, 512, 2048, 8192],
            "etas": [8, 16, 32, 64, 128],
            "seeds": [0, 1, 2, 3, 4],
            "fixed_max_depth": 3.0,
            "n_trees": 32,
            "n_features": 10,
            "dataset": "insects",
            "sha256": fingerprint,
        }
        with wandb.init(
            entity=ENTITY, project=PROJECT, id=run_id, resume="allow",
            name="limit2-param-isolation", config=cfg,
            tags=["limitation2", "param-isolation", "insects", "multi-seed"],
            job_type="supplemental-experiment", mode="online",
            settings=wandb.Settings(init_timeout=120),
        ) as run:
            payload: dict[str, object] = {
                **scalars,
                "summary_table": wandb.Table(columns=sum_cols, data=sum_rows),
                "runs_table": wandb.Table(columns=run_cols, data=run_rows),
            }
            for fig in fig_paths:
                payload[f"figures/{fig.stem}"] = wandb.Image(str(fig))
            run.log(payload)
            run.summary.update(scalars)
            art = wandb.Artifact(
                name=f"limit2-param-isolation-{run_id[:8]}",
                type="experiment-results",
                metadata={"sha256": fingerprint},
            )
            art.add_file(str(runs_csv))
            art.add_file(str(summary_csv))
            art.add_file(str(report_md))
            art.add_file(str(zip_path))
            run.log_artifact(art).wait()
            url = run.url

        _readback_metric(api, run_id, "n_unique_runs")
        links[main_key] = {"url": url, "run_id": run_id, "sha256": fingerprint}
        args.manifest.write_text(json.dumps(links, indent=2), encoding="utf-8")
        print("Uploaded:", main_key, url, flush=True)

    # 2) One clean verified W&B run per sweep
    for sweep_name in ("omega_fixed_delta", "omega_coupled_delta", "eta_fixed_delta"):
        if sweep_name in links and links[sweep_name].get("sha256") == fingerprint:
            continue
        sub_summary = [s for s in summary if s["sweep"] == sweep_name]
        sub_rows = [r for r in rows if r["sweep"] == sweep_name]
        run_id = hashlib.sha256((sweep_name + fingerprint).encode()).hexdigest()[:16]
        x_col = "eta" if sweep_name == "eta_fixed_delta" else "window_size"
        scalars = {
            "n_runs": len(sub_rows),
            "auc_median_min_across_grid": float(min(s["auc_median"] for s in sub_summary)),
            "auc_median_max_across_grid": float(max(s["auc_median"] for s in sub_summary)),
        }
        for s in sub_summary:
            label = f"eta{int(s['eta'])}" if x_col == "eta" else f"w{s['window_size']}"
            scalars[f"{label}/auc_median"] = s["auc_median"]
            scalars[f"{label}/auc_q1"] = s["auc_q1"]
            scalars[f"{label}/auc_q3"] = s["auc_q3"]
            scalars[f"{label}/ap_median"] = s["ap_median"]

        table_data = [[float(s[x_col]), s["auc_median"], s["auc_q1"], s["auc_q3"], s["ap_median"]] for s in sub_summary]
        tbl = wandb.Table(columns=[x_col, "auc_median", "auc_q1", "auc_q3", "ap_median"], data=table_data)
        with wandb.init(
            entity=ENTITY, project=PROJECT, id=run_id, resume="allow",
            name=f"limit2-{sweep_name.replace('_', '-')}",
            config={"experiment": "limitation2_param_isolation", "sweep": sweep_name, "n_runs": len(sub_rows)},
            tags=["limitation2", sweep_name, "insects", "multi-seed"],
            job_type="supplemental-experiment", mode="online",
            settings=wandb.Settings(init_timeout=120),
        ) as run:
            run.log({
                **scalars,
                "sweep_summary": tbl,
                "auc_curve": wandb.plot.line(tbl, x_col, "auc_median", title=f"{sweep_name} ROC-AUC (5-seed median)"),
            })
            run.summary.update(scalars)
            art = wandb.Artifact(f"limit2-{sweep_name}-{run_id[:8]}", type="evaluation")
            art.add_file(str(summary_csv))
            run.log_artifact(art).wait()
            url = run.url

        _readback_metric(api, run_id, "n_runs")
        links[sweep_name] = {"url": url, "run_id": run_id, "sha256": fingerprint}
        args.manifest.write_text(json.dumps(links, indent=2), encoding="utf-8")
        print("Uploaded:", sweep_name, url, flush=True)


if __name__ == "__main__":
    main()
