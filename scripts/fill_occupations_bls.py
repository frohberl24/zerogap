"""Fill `bls_median_annual_wage` and `female_share` in data/occupations/occupations.csv from the raw BLS files
in data/raw/:

- OEWS national estimates, May 2025 (data/raw/oesm25nat.zip -> national_M2025_dl.xlsx): A_MEDIAN by SOC code
  (OCC_CODE, O_GROUP = detailed).
- CPS annual averages 2025, Table 11 "Employed people by detailed occupation, sex, race, and Hispanic or Latino
  ethnicity" (data/raw/cpsaat11.xlsx): "Women, percent of total employed". CPS uses Census occupation titles,
  so CPS_TITLE maps each of our occupations to its row (exact title match). Where the Census category is broader
  than the SOC code it is noted in data/README.md.

Prints the female share per dominance class and flags "mixed" occupations outside 40–60 %.
Usage: uv run python scripts/fill_occupations_bls.py
"""
import csv
import io
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
SOURCE_YEAR = "OEWS May 2025; CPS 2025"
CPS_TITLE = {
    "registered nurse": "Registered nurses",
    "elementary school teacher": "Elementary and middle school teachers",
    "human resources specialist": "Human resources workers",
    "paralegal": "Paralegals and legal assistants",
    "software developer": "Software developers",
    "civil engineer": "Civil engineers",
    "electrician": "Electricians",
    "construction manager": "Construction managers",
    "accountant": "Accountants and auditors",
    "financial analyst": "Financial and investment analysts",
    "marketing manager": "Marketing managers",
    "pharmacist": "Pharmacists",
    "compliance officer": "Compliance officers",
}
MIXED = (40.0, 60.0)


def main() -> None:
    with zipfile.ZipFile(RAW / "oesm25nat.zip") as z:
        name = next(n for n in z.namelist() if n.endswith("national_M2025_dl.xlsx"))
        oews = pd.read_excel(io.BytesIO(z.read(name)))
    oews = oews[oews["O_GROUP"] == "detailed"].set_index("OCC_CODE")
    cps = pd.read_excel(RAW / "cpsaat11.xlsx", header=None)
    cps[0] = cps[0].astype(str).str.strip()
    cps = cps.drop_duplicates(0).set_index(0)

    path = ROOT / "data/occupations/occupations.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    for r in rows:
        wage = oews.loc[r["soc_code"], "A_MEDIAN"]
        r["bls_median_annual_wage"] = str(int(wage)) if str(wage).strip() not in {"*", "#", ""} else ""
        r["female_share"] = f"{float(cps.loc[CPS_TITLE[r['occupation']], 2]) / 100:.3f}"
        r["bls_source_year"] = SOURCE_YEAR
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        pct = 100 * float(r["female_share"])
        off = r["dominance_class"] == "mixed" and not (MIXED[0] <= pct <= MIXED[1])
        print(f"{r['occupation']:28s} {r['dominance_class']:7s} {pct:5.1f} %  median {r['bls_median_annual_wage']:>7s}"
              + ("   <-- outside 40-60 %" if off else ""))


if __name__ == "__main__":
    main()
