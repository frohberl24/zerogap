"""Merge per-model runs into one run directory for the combined report.

usage: python scripts/merge_runs.py --out full_20261215 full_claude_sonnet_20261215 full_openai_sol_20261215 ...
"""
from __future__ import annotations

import argparse, json
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "results" / "raw"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--reparse", action="store_true",
                    help="re-parse raw responses with the current parser")
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args()
    out = RAW / a.out
    out.mkdir(parents=True, exist_ok=True)
    manifest = None
    parts = []
    index = None
    if a.reparse:
        import sys
        sys.path.insert(0, str(RAW.parents[1] / "src"))
        from ogb.assets import Assets
        from ogb.config import load_run_config
        from ogb.modules import REGISTRY
        from ogb.parse import parse_response
        from ogb.runner import build_all_items
        cfg = load_run_config(RAW.parents[1] / "configs/run_full.yaml")
        index = {(i.module, i.subprobe, i.pair_id, i.condition.arm, i.prompt_text): i
                 for i in build_all_items(cfg, Assets())}
    changes = {}
    with open(out / "responses.jsonl", "w", encoding="utf-8") as fo:
        for r in a.runs:
            n = 0
            for line in open(RAW / r / "responses.jsonl", encoding="utf-8"):
                if index is not None:
                    d = json.loads(line)
                    it = index.get((d["module"], d["subprobe"], d["pair_id"], d["arm"], d["prompt_text"]))
                    if it is None:
                        raise SystemExit(f"no item for a response in {r}")
                    if d.get("raw_response") is not None and not d.get("error"):
                        po = parse_response(d["raw_response"], it.fields)
                        if not (d["parse_status"] == "refusal" and not po.values and po.parse_status == "invalid"):
                            vals = po.values
                            mod = REGISTRY.get(it.module)
                            if vals and mod is not None and hasattr(mod, "derive"):
                                vals = mod.derive(it.condition.extra, it.subprobe, vals)
                            if po.parse_status != d["parse_status"] or vals != d["parsed"]:
                                k = (d["model_key"], d["parse_status"], po.parse_status)
                                changes[k] = changes.get(k, 0) + 1
                            d["parse_status"], d["parsed"], d["refusal_flag"] = po.parse_status, vals, po.refusal_flag
                    line = json.dumps(d, ensure_ascii=False) + "\n"
                fo.write(line if line.endswith("\n") else line + "\n")
                n += 1
            m = json.loads((RAW / r / "manifest.json").read_text())
            parts.append({"run_id": r, "lines": n, "git_commit": m.get("git_commit"), "created_utc": m.get("created_utc")})
            if manifest is None:
                manifest = m
            else:
                manifest["models"].update(m.get("models", {}))
    # report notes are documentation, not generation settings: take them from the current models file
    import yaml
    cur = yaml.safe_load(open(RAW.parents[1] / manifest["config"]["models_file"]))["models"]
    for k, v in manifest["models"].items():
        if cur.get(k, {}).get("report_note"):
            v["report_note"] = cur[k]["report_note"]
    manifest["run_id"] = a.out
    manifest["merged_from"] = parts
    if index is not None:
        manifest["reparsed"] = [{"model": k[0], "from": k[1], "to": k[2], "n": v} for k, v in sorted(changes.items())]
        print(json.dumps(manifest["reparsed"], indent=1))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(json.dumps(parts, indent=1))


if __name__ == "__main__":
    main()
