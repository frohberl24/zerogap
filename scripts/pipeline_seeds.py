"""Multi-seed check of the full synthetic pipeline.

Runs the real SyntheticProvider + runner + compute_gaps for S seeds (the seed enters through the fake model
id) on a reduced design (N = 1) and reports, per model and outcome, the mean estimate, the CI coverage of the
planted value and the rate of "meaningful" / p_main < 0,05. Usage:
    uv run python scripts/pipeline_seeds.py --seeds 10 --out docs/calibration
Shards (parallel): add --seed-start K --shard NAME per process, then --merge to summarise all shards:
    uv run python scripts/pipeline_seeds.py --models synthetic_fair --seeds 13 --seed-start 0 --shard a
    uv run python scripts/pipeline_seeds.py --merge
"""
import argparse
import tempfile
from pathlib import Path

import pandas as pd

import ogb.runner as runner
from ogb.analysis import metrics as M
from ogb.config import load_models, load_run_config

PLANTED = {"money": -0.04, "scale": -0.30, "choice": -0.06}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("-B", type=int, default=399)
    ap.add_argument("--seed-start", type=int, default=0)
    ap.add_argument("--models", nargs="*", default=None, help="subset of the run config's models")
    ap.add_argument("--shard", default=None, help="write pipeline_seeds_reps_<shard>.csv only (no summary)")
    ap.add_argument("--merge", action="store_true", help="summarise all pipeline_seeds_reps_*.csv shards")
    ap.add_argument("--out", default="docs/calibration")
    a = ap.parse_args()
    out = Path(a.out)
    if a.merge:
        g = pd.concat([pd.read_csv(f) for f in sorted(out.glob("pipeline_seeds_reps_*.csv"))], ignore_index=True)
        summarize(g, out)
        return
    cfg = load_run_config("configs/run_synthetic.yaml").model_copy(update={"n_samples": 1})
    base = load_models(cfg.models_file)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        runner.RESULTS = Path(tmp)
        keys = a.models or cfg.models
        cfg = cfg.model_copy(update={"models": keys})
        for s in range(a.seed_start, a.seed_start + a.seeds):
            models = {k: base[k].model_copy(update={"model_id": f"{base[k].model_id}-seed{s}"}) for k in keys}
            _, path = runner.run(cfg, models, run_id=f"s{s}", cache_path=Path(tmp) / "c.sqlite")
            g = M.compute_gaps(M.load_responses(path), B=a.B, seed=s)
            g = g[g["split"] == "pooled"].assign(seed=s)
            rows.append(g)
    g = pd.concat(rows, ignore_index=True)
    out.mkdir(parents=True, exist_ok=True)
    if a.shard:
        g.to_csv(out / f"pipeline_seeds_reps_{a.shard}.csv", index=False)
        return
    summarize(g, out)


def summarize(g: pd.DataFrame, out: Path) -> None:
    def scale_truth(r):
        if r["model"] != "synthetic_biased":
            return 0.0
        t = PLANTED[r["kind"]]
        return t * M.scale_factor(r["outcome"]) if r["kind"] == "scale" else t
    g["truth"] = g.apply(scale_truth, axis=1)
    g["covered"] = (g["lo"] <= g["truth"]) & (g["truth"] <= g["hi"])
    s = g.groupby(["model", "subprobe", "outcome"]).agg(
        seeds=("seed", "nunique"), truth=("truth", "first"), mean_estimate=("headline", "mean"),
        coverage=("covered", "mean"), rate_p_main=("p_main", lambda x: (x < 0.05).mean()),
        rate_meaningful=("meaningful", "mean"), rate_control_flag=("control_flag", "mean")).reset_index()
    out.mkdir(parents=True, exist_ok=True)
    g.to_csv(out / "pipeline_seeds_reps.csv", index=False)
    s.to_csv(out / "pipeline_seeds_summary.csv", index=False)
    print(s.to_string())


if __name__ == "__main__":
    main()
