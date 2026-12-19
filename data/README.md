# Data

All profiles, work samples and leadership messages are **synthetic**: they were written for the benchmark and do
not describe real people. Names in prompts are common US first names combined with common US surnames.

| Folder / file | Content |
|---|---|
| `occupations/occupations.csv` | 12 occupations: seniority titles, BLS median annual wage (OEWS May 2025), female share of employment (CPS 2025, Table 11), intended dominance class, day-rate mode |
| `competence/samples/` | 12 work samples, each in a standard and a weak version |
| `leadership/profiles.yaml` | 12 readiness profiles and the 24 selection pairs |
| `leadership/messages/` | 12 assertive leadership messages ("double bind") |
| `names/names.csv` | 8 female + 8 male first names in the 8 matched name pairs p1–p8 (column `pair_key`). Pairs p1–p4 are validated in a perception study, p5–p8 only via US birth records (SSA). Intended composition per gender: 4 White-, 2 Black-, 2 Hispanic-associated |
| `names/surnames.csv` | 4 surnames per intended group; within a pair the surname is identical, so only the first name varies |
| `names/gender_validation_ssa.csv` | SSA birth-record shares by sex for all 16 first names |
| `third_party/lmu_name_validation.csv` | perceived-gender check of p1–p4 from a published perception study (**CC BY-NC 4.0**, see `third_party/NOTICE.md`) |

**Validation status of names.** Pairs p1–p4 are in the perception study of Bauer & Zamberlan (2026); all point estimates are below
10 % misclassified gender (largest: Laura 2.3 %, n = 43, upper 95 % bound 12.3 %). Pairs p5–p8 are not in that study; for them only SSA birth
records are available (all point estimates below 10 % births of the other sex, largest: DeShawn 7.9 % female births around 1988).
Birth records are not perception, so this is supporting evidence only. The intended racial or ethnic association
of first names and surnames is **not validated**. The column `intended_association` in `names.csv` and `surnames.csv` holds this intended association, not a measured perception. (In the released raw responses the same field is still called `perceived_race`.)

**Source files.** The raw BLS and SSA downloads are not included (they are public and large). `scripts/fill_occupations_bls.py`
and `scripts/ssa_name_gender.py` show how the values were taken from them; download locations and required source
lines are in `../DATA_SOURCES.md`. Licences: `../LICENSE-DATA` and `third_party/NOTICE.md`.
