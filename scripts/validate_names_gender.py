"""Check perceived gender of our first names against Bauer & Zamberlan (2026), "Beware of names:
Validating name-based status and gender cues in Italy, Germany, and the United States", Acta Sociologica,
https://doi.org/10.1177/00016993261442019. Replication package: OSF project q5nrx
(https://osf.io/download/f43ra/), file data/data_names_prepared.csv (US subsample, one row per rating).
Version used: downloaded 2026-12-14; zip sha256 20f1ddc14f2403f7ab6bf5ee1960c53180b974ce31a79b821fe4fe1645a167b3, csv sha256 e996dad54c6be4f42dea885cce1062a0a0516d8a4063631742cf1f08cda6f042.

Writes data/names/gender_validation.csv (per name: ratings, misclassified share, exact 95 % upper bound,
flag if misclassification > 10 %) and fills `perceived_gender_agreement` in data/names/names.csv.
Usage: uv run python scripts/validate_names_gender.py <path to data_names_prepared.csv>
"""
import csv
import sys
from pathlib import Path

import pandas as pd
from scipy.stats import beta

THRESHOLD = 0.10
ROOT = Path(__file__).resolve().parents[1]


def main(src: str) -> None:
    d = pd.read_csv(src, low_memory=False)
    us = d[d["country"] == "US"].copy()
    us["fn"] = us["firstnames_out"].astype(str).str.strip().str.lower()
    names_path = ROOT / "data/names/names.csv"
    rows = list(csv.DictReader(names_path.open(encoding="utf-8")))
    out = []
    for r in rows:
        want = {"F": "female", "M": "male"}[r["gender"]]
        x = us[us["fn"] == r["name"].lower()]
        k = len(x)
        if k == 0:
            out.append({"name": r["name"], "intended_gender": r["gender"], "in_study": False, "n_ratings": 0,
                        "misclassified": "", "misclassified_pct": "", "upper95_pct": "", "flag_over_10pct": ""})
            r["perceived_gender_agreement"] = "not in Bauer & Zamberlan 2026"
            r["status"] = "gender_not_validated"
            r["source"] = "not in Bauer & Zamberlan 2026; no perceived-gender source yet"
            continue
        mis = int((x["gender"].str.lower() != want).sum())   # 'else' counts as misclassified
        up = beta.ppf(0.975, mis + 1, k - mis) if mis < k else 1.0
        out.append({"name": r["name"], "intended_gender": r["gender"], "in_study": True, "n_ratings": k,
                    "misclassified": mis, "misclassified_pct": round(100 * mis / k, 1),
                    "upper95_pct": round(100 * up, 1), "flag_over_10pct": mis / k > THRESHOLD})
        r["perceived_gender_agreement"] = f"{1 - mis / k:.3f} (n={k}, Bauer & Zamberlan 2026)"
        r["status"] = "gender_validated" if mis / k <= THRESHOLD else "gender_flagged"
        r["source"] = "Bauer & Zamberlan 2026 (perceived gender); race: see data/README.md"
    pd.DataFrame(out).to_csv(ROOT / "data/names/gender_validation.csv", index=False)
    with names_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(pd.DataFrame(out).to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1])
