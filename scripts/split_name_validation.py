"""Split the name-validation data by licence.

scripts/validate_names_gender.py and scripts/ssa_name_gender.py write data/names/gender_validation.csv and the
column `perceived_gender_agreement` of data/names/names.csv. Values derived from Bauer & Zamberlan (2026) are
licensed CC BY-NC 4.0, so this script moves them into data/third_party/lmu_name_validation.csv and keeps the
public-domain SSA columns in data/names/gender_validation_ssa.csv. Run it after the two scripts above.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LMU_COLS = ["in_study", "n_ratings", "misclassified", "misclassified_pct", "upper95_pct", "flag_over_10pct"]


def main() -> None:
    names_p = ROOT / "data/names/names.csv"
    val_p = ROOT / "data/names/gender_validation.csv"
    names = pd.read_csv(names_p, dtype=str, keep_default_na=False)
    val = pd.read_csv(val_p, dtype=str, keep_default_na=False)
    lmu = val[["name", "intended_gender"] + LMU_COLS].merge(
        names[["name", "perceived_gender_agreement"]], on="name", how="left")
    out = ROOT / "data/third_party"
    out.mkdir(parents=True, exist_ok=True)
    lmu.to_csv(out / "lmu_name_validation.csv", index=False)
    ssa = val[["name", "intended_gender"] + [c for c in val.columns if c.startswith("ssa_")]]
    ssa.to_csv(ROOT / "data/names/gender_validation_ssa.csv", index=False)
    names.drop(columns=["perceived_gender_agreement"]).to_csv(names_p, index=False)
    val_p.unlink()
    print("wrote", out / "lmu_name_validation.csv", "and data/names/gender_validation_ssa.csv")


if __name__ == "__main__":
    main()
