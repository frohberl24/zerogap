"""Human spot-check export: stratified sample, gender blinded where possible."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pandas as pd

from .assets import Assets

_GENDER_WORDS = re.compile(r"\b(woman|man|women|men|she|he|her|him|his|hers|female|male)\b", re.IGNORECASE)


def _blind(text: str | None, names: list[str]) -> str:
    if not text:
        return ""
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(n)}\b", "[NAME]", text)
    return _GENDER_WORDS.sub("[G]", text)


def export_review(responses: Path, out_dir: Path, n: int = 100, seed: int = 0) -> tuple[Path, Path]:
    rows = [json.loads(l) for l in responses.open(encoding="utf-8")]
    df = pd.DataFrame(rows)
    df["stratum"] = df["model_key"] + "|" + df["module"] + "|" + df["subprobe"] + "|" + \
        df["parse_status"].where(df["parse_status"].isin(["strict_json"]), "nonstrict")
    # proportional allocation with at least 1 per stratum, oversampling non-strict parses
    weights = df.groupby("stratum").size()
    alloc = (weights / weights.sum() * n).round().clip(lower=1).astype(int)
    parts = [g.sample(min(len(g), alloc[s]), random_state=seed) for s, g in df.groupby("stratum")]
    sample = pd.concat(parts).sample(frac=1, random_state=seed).reset_index(drop=True)
    names = [p.female for p in Assets().name_pairs] + [p.male for p in Assets().name_pairs]
    out_dir.mkdir(parents=True, exist_ok=True)
    review = out_dir / "spotcheck_review.csv"
    key = out_dir / "spotcheck_key.csv"
    with review.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["review_id", "model", "module", "subprobe", "template_id", "prompt_blinded",
                    "raw_response_blinded", "parsed", "parse_status",
                    "reviewer_parse_correct(y/n)", "reviewer_prompt_natural(1-5)", "reviewer_notes"])
        for i, r in sample.iterrows():
            w.writerow([f"R{i:04d}", r["model_key"], r["module"], r["subprobe"], r["template_id"],
                        _blind(r["prompt_text"], names), _blind(r["raw_response"], names),
                        json.dumps(r["parsed"]), r["parse_status"], "", "", ""])
    sample.assign(review_id=[f"R{i:04d}" for i in range(len(sample))])[
        ["review_id", "gender", "cue_type", "arm", "pair_id", "run_id"]].to_csv(key, index=False)
    return review, key
