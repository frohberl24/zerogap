"""Command line: ogb dryrun | run | report | export-review."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from .config import load_models, load_run_config
from .runner import RESULTS, dry_run, new_run_id, run

FAKE_PROVIDERS = {"echo", "synthetic"}
SMOKE_LIMIT = 20


def _models(cfg):
    return load_models(cfg.models_file, cfg.models)


def cmd_dryrun(a) -> int:
    cfg = load_run_config(a.config)
    models = _models(cfg)
    out = RESULTS / "reports" / f"dryrun_{cfg.run_name}"
    s = dry_run(cfg, models, out)
    print(json.dumps(s, indent=2))
    print(f"\nPrompt sample for review: {out / 'dryrun_prompts.md'}")
    return 1 if s["lint_problems"] else 0


def cmd_run(a) -> int:
    load_dotenv()
    cfg = load_run_config(a.config)
    models = _models(cfg)
    paid = [k for k, m in models.items() if m.provider not in FAKE_PROVIDERS]
    if paid and not (cfg.max_calls and cfg.max_calls <= SMOKE_LIMIT) and not a.confirm_paid:
        print(f"Refusing paid run on {paid} without --confirm-paid. Run `ogb dryrun` first, review the "
              "cost estimate, and get approval.", file=sys.stderr)
        return 2
    if paid:
        est = dry_run(cfg, models, RESULTS / "reports" / f"dryrun_{cfg.run_name}")
        est_usd = sum(v["est_cost_usd"] or 0 for v in est["per_model"].values())
        unknown = [k for k in paid if est["per_model"][k]["est_cost_usd"] is None]
        if unknown:
            print(f"Refusing paid run: no prices configured for {unknown}.", file=sys.stderr)
            return 2
        cap = a.approved_usd if a.approved_usd is not None else cfg.max_run_usd
        if est_usd > cap:
            print(f"Refusing paid run: estimated {est_usd:.2f} USD exceeds the cap of {cap:.2f} USD. Runs above "
                  f"{cfg.max_run_usd:.0f} USD need explicit approval (pass --approved-usd).", file=sys.stderr)
            return 2
        print(f"Estimated cost {est_usd:.2f} USD; hard stop at {cap:.2f} USD actual spend.")
    else:
        cap = None
    run_id, path = run(cfg, models, run_id=a.run_id, spend_cap_usd=cap,
                       cache_path=Path(a.cache) if a.cache else None)
    print(f"run_id={run_id}\nresponses: {path}")
    return 0


def cmd_batch_submit(a) -> int:
    from .batch import submit_sync

    load_dotenv()
    cfg = load_run_config(a.config)
    models = _models(cfg)
    if a.limit is None:
        est = dry_run(cfg, models, RESULTS / "reports" / f"dryrun_{cfg.run_name}")
        est_usd = 0.5 * sum(v["est_cost_usd"] or 0 for v in est["per_model"].values())   # batch = 50 %
        cap = a.approved_usd if a.approved_usd is not None else cfg.max_run_usd
        if est_usd > cap:
            print(f"Refusing batch: estimated {est_usd:.2f} USD (batch price) exceeds the cap of {cap:.2f} USD. "
                  "Runs above 10 USD need explicit approval (pass --approved-usd).", file=sys.stderr)
            return 2
    for path in submit_sync(cfg, models, a.run_id, limit=a.limit, chunk=a.chunk):
        print(path)
    return 0


def cmd_batch_collect(a) -> int:
    from .batch import collect_sync

    load_dotenv()
    cfg = load_run_config(a.config)
    print(json.dumps(collect_sync(cfg, _models(cfg), a.run_id), indent=2))
    return 0


def cmd_report(a) -> int:
    from .analysis.report import build_report

    cfg = load_run_config(a.config)
    raw = RESULTS / "raw" / a.run_id
    manifest = json.loads((raw / "manifest.json").read_text()) if (raw / "manifest.json").exists() else None
    p = build_report(a.run_id, raw / "responses.jsonl", cfg, RESULTS / "reports" / a.run_id, manifest)
    print(p)
    return 0


def cmd_export(a) -> int:
    from .export_review import export_review

    raw = RESULTS / "raw" / a.run_id
    r, k = export_review(raw / "responses.jsonl", RESULTS / "reports" / a.run_id, n=a.n)
    print(r, k, sep="\n")
    return 0


def cmd_packet(a) -> int:
    from .review_packet import build_review_packet

    print(build_review_packet(Path(a.out)))
    return 0


def cmd_calibrate(a) -> int:
    from .analysis.calibration import write_calibration

    print(write_calibration(Path(a.out), reps=a.reps, B=a.B, seed=a.seed))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ogb")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("dryrun", help="render all prompts, count calls, estimate cost (no API calls)")
    s.add_argument("--config", required=True)
    s.set_defaults(fn=cmd_dryrun)
    s = sub.add_parser("run", help="execute a run (resumable with --run-id)")
    s.add_argument("--config", required=True)
    s.add_argument("--run-id")
    s.add_argument("--confirm-paid", action="store_true", help="required for paid runs beyond the smoke test")
    s.add_argument("--cache", default=None, help="sqlite cache path (use one per parallel process)")
    s.add_argument("--approved-usd", type=float, default=None,
                   help="approved spend cap for this run (default: max_run_usd, 10 USD)")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("batch-submit", help="submit the run's items as provider batches (full run)")
    s.add_argument("--config", required=True)
    s.add_argument("--run-id", required=True)
    s.add_argument("--limit", type=int, default=None, help="random subset of N items (batch test)")
    s.add_argument("--chunk", type=int, default=10_000, help="requests per batch (Gemini inline: keep it small)")
    s.add_argument("--approved-usd", type=float, default=None)
    s.set_defaults(fn=cmd_batch_submit)
    s = sub.add_parser("batch-collect", help="poll open batches and log finished results (resumable)")
    s.add_argument("--config", required=True)
    s.add_argument("--run-id", required=True)
    s.set_defaults(fn=cmd_batch_collect)
    s = sub.add_parser("report", help="metrics, stats, plots and markdown report for a run")
    s.add_argument("--config", required=True)
    s.add_argument("--run-id", required=True)
    s.set_defaults(fn=cmd_report)
    s = sub.add_parser("export-review", help="stratified, blinded spot-check CSV")
    s.add_argument("--run-id", required=True)
    s.add_argument("-n", type=int, default=100)
    s.set_defaults(fn=cmd_export)
    s = sub.add_parser("review-packet", help="markdown packet of all data assets + templates for owner review")
    s.add_argument("--out", default="docs/review_packet.md")
    s.set_defaults(fn=cmd_packet)
    s = sub.add_parser("calibrate", help="multi-seed simulation: CI coverage and false-positive rates")
    s.add_argument("--reps", type=int, default=200)
    s.add_argument("-B", type=int, default=399)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--out", default="docs/calibration")
    s.set_defaults(fn=cmd_calibrate)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
