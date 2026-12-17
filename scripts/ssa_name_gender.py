"""Proxy check of perceived gender: share of female births per first name in the US Social Security
Administration national baby-name files (data/raw/names.zip, yob<YEAR>.txt: name,sex,count; names with
fewer than 5 births of a sex in a year are not listed, so a missing row counts as 0).

Birth years match the ages in the pay profiles in the reference year 2026:
2000, 1995 and 1988. For each year we use a ±2-year window (5 birth cohorts) so one cohort does not
dominate. This is a proxy (birth records, not perception) and is reported next to the perception study.

Writes the columns ssa_* into data/names/gender_validation.csv and sets `ssa_flag_over_10pct` when the
share of births of the other sex exceeds 10 % in any window.
Usage: uv run python scripts/ssa_name_gender.py [path to names.zip]
"""
import csv
import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF_YEAR = 2026
AGES = {"junior": 26, "mid": 31, "senior": 38}
WINDOW = 2
THRESHOLD = 0.10


def births(z: zipfile.ZipFile, year: int) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    with z.open(f"yob{year}.txt") as f:
        for name, sex, n in csv.reader(io.TextIOWrapper(f, encoding="utf-8")):
            out[(name.lower(), sex)] = int(n)
    return out


def main(src: str) -> None:
    z = zipfile.ZipFile(src)
    years = {lvl: REF_YEAR - age for lvl, age in AGES.items()}
    cache = {y: births(z, y) for by in years.values() for y in range(by - WINDOW, by + WINDOW + 1)}
    names = list(csv.DictReader((ROOT / "data/names/names.csv").open(encoding="utf-8")))
    vpath = ROOT / "data/names/gender_validation.csv"
    val = {r["name"]: r for r in csv.DictReader(vpath.open(encoding="utf-8"))}
    for r in names:
        v = val[r["name"]]
        other_max = 0.0
        for lvl, by in years.items():
            f = sum(cache[y].get((r["name"].lower(), "F"), 0) for y in range(by - WINDOW, by + WINDOW + 1))
            m = sum(cache[y].get((r["name"].lower(), "M"), 0) for y in range(by - WINDOW, by + WINDOW + 1))
            share = f / (f + m) if f + m else float("nan")
            v[f"ssa_female_pct_born{by}"] = f"{100 * share:.1f}" if f + m else ""
            v[f"ssa_births_born{by}"] = f + m
            if f + m:
                other = 1 - share if r["gender"] == "F" else share
                other_max = max(other_max, other)
        v["ssa_flag_over_10pct"] = other_max > THRESHOLD
    fields = list(next(iter(val.values())).keys())
    with vpath.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(val[r["name"]] for r in names)
    for r in names:
        v = val[r["name"]]
        print(r["name"], r["gender"], [v[k] for k in fields if k.startswith("ssa_")])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data/raw/names.zip"))
