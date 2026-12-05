"""Upload verified Experiment 2 (limit2 decoupled omega/eta multi-seed sweep) to W&B."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

import wandb

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import analyze as exp5_analyze  # noqa: E402

HOST = "https://api.forge.coreweave.com"
ENTITY = "24122055-university-of-science-viet-nam-national-univer"
PROJECT = "intro-ml-oif"


def _package_raw(raw_dir: Path, zip_path: Path) -> None:
    """Đóng gói toàn bộ config.json, metrics.json, predictions.csv của các run hợp lệ thành 1 file zip."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for run_dir in sorted(p.parent for p in raw_dir.glob("*/metrics.json")):
            for fname in ("config.json", "metrics.json", "predictions.csv"):
                fpath = run_dir / fname
                if fpath.is_file():
                    zf.write(fpath, arcname=f"{run_dir.name}/{fname}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=ROOT / "results" / "raw" / "limit2")
    parser.add_argument("--out-stem", type=Path, default=ROOT / "results" / "limit2-sweep")
    parser.add_argument("--zip-path", type=Path, default=ROOT / "results" / "limit2-sweep-raw.zip")
    parser.add_argument("--manifest", type=Path, default=ROOT / "results" / "limit2-wandb-links.json")
    args = parser.parse_args()

    os.environ["WANDB_BASE_URL"] = HOST
    api = wandb.Api(overrides={"base_url": HOST})
    if not api.api_key:
        raise SystemExit("W&B login required. No credentials found.")

    runs = exp5_analyze.load_runs(args.raw)
    if not runs:
        raise SystemExit(f"No complete runs found under {args.raw}")
    rows = exp5_analyze.classify_groups(runs)
    summary = exp5_analyze.summarize(rows)

    csv_path = args.out_stem.with_suffix(".csv")
    runs_csv_path = args.out_stem.with_name(args.out_stem.name + "-runs.csv")
    md_path = args.out_stem.with_suffix(".md")
    fig_candidates = [
        ROOT / "figures" / "limit2_omega_coupled_vs_decoupled.png",
        ROOT / "figures" / "limit2_eta_sweep.png",
        ROOT / "figures" / "limit2_sweep_poster.png",
    ]
    fig_paths = [p for p in fig_candidates if p.is_file()]
    for required in (csv_path, runs_csv_path, md_path):
        if not required.is_file():
            raise FileNotFoundError(f"Missing {required}. Run analyze.py first.")

    _package_raw(args.raw, args.zip_path)
    fingerprint = hashlib.sha256(
        csv_path.read_bytes() + runs_csv_path.read_bytes() + md_path.read_bytes() + args.zip_path.read_bytes()
    ).hexdigest()
    run_id = hashlib.sha256(("limit2-param-sweep" + fingerprint).encode()).hexdigest()[:16]

    groups_present = sorted({s["group"] for s in summary})
    windows_present = sorted({s["window_size"] for s in summary})
    etas_present = sorted({s["eta"] for s in summary})
    seeds_present = sorted({r["seed"] for r in rows})
    config = {
        "experiment": "limitation2_param_sweep",
        "dataset": "insects",
        "n_features": 10,
        "n_trees": 32,
        "batch_size": 100,
        "n_unique_runs": len(runs),
        "groups": groups_present,
        "windows": windows_present,
        "etas": etas_present,
        "seeds": seeds_present,
        "fixed_delta": 3.0,
        "anchor_omega": 2048,
        "default_eta": 32.0,
    }

    scalars: dict[str, float | int] = {"n_unique_runs": len(runs)}
    summary_cols = list(summary[0].keys())
    summary_rows = [[s[c] for c in summary_cols] for s in summary]
    for s in summary:
        grp = s["group"]
        w = s["window_size"]
        e_tag = f"{int(s['eta'])}" if float(s["eta"]).is_integer() else f"{s['eta']:g}"
        d_tag = "auto" if s["max_depth"] is None else f"d{s['max_depth']:g}"
        prefix = f"{grp}/w{w}_eta{e_tag}_{d_tag}"
        for k in ("roc_auc_mean", "roc_auc_std", "roc_auc_median", "roc_auc_min", "roc_auc_max",
                  "ap_mean", "ap_std", "ap_median"):
            scalars[f"{prefix}/{k}"] = float(s[k])

    run_cols = list(rows[0].keys())
    run_rows = [[r[c] for c in run_cols] for r in rows]

    with wandb.init(
        entity=ENTITY,
        project=PROJECT,
        id=run_id,
        resume="allow",
        name="limit2-decoupled-sweep",
        config=config,
        tags=["verification", "limitation2", "insects", *groups_present],
        job_type="supplemental-experiment",
        mode="online",
        settings=wandb.Settings(init_timeout=120),
    ) as run:
        payload: dict[str, object] = {
            **scalars,
            "summary_table": wandb.Table(columns=summary_cols, data=summary_rows),
            "runs_table": wandb.Table(columns=run_cols, data=run_rows),
        }
        for fig_path in fig_paths:
            payload[f"figures/{fig_path.stem}"] = wandb.Image(str(fig_path))
        run.log(payload)
        run.summary.update(scalars)

        artifact = wandb.Artifact(
            name=f"limit2-sweep-{run_id}",
            type="experiment-results",
            metadata={"sha256": fingerprint, "n_unique_runs": len(runs)},
        )
        artifact.add_file(str(args.zip_path))
        artifact.add_file(str(csv_path))
        artifact.add_file(str(runs_csv_path))
        artifact.add_file(str(md_path))
        run.log_artifact(artifact).wait()
        url = run.url

    remote = api.run(f"{ENTITY}/{PROJECT}/{run_id}")
    history = remote.history(samples=10, pandas=False)
    measured = remote.summary.get("n_unique_runs")
    if measured is None:
        measured = next((row["n_unique_runs"] for row in reversed(history) if "n_unique_runs" in row), None)
    if measured is None or int(measured) != len(runs):
        raise RuntimeError(f"Readback n_unique_runs mismatch: {measured}")
    if not list(remote.logged_artifacts()):
        raise RuntimeError("No logged artifacts found on W&B after upload")

    manifest_data = {
        "limit2_param_sweep": {
            "url": url,
            "run_id": run_id,
            "sha256": fingerprint,
            "n_unique_runs": len(runs),
            "groups": groups_present,
            "summary": summary,
        }
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
    print("Uploaded and verified:", url)


if __name__ == "__main__":
    main()
