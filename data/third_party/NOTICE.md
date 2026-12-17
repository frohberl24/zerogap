# Notice: third-party name-validation data (CC BY-NC 4.0)

`lmu_name_validation.csv` (columns `in_study`, `n_ratings`, `misclassified`, `misclassified_pct`, `upper95_pct`,
`flag_over_10pct`, `perceived_gender_agreement`) is derived from the replication data of:

> Bauer, A., & Zamberlan, A. (2026). Beware of names. *Acta Sociologica*. https://doi.org/10.1177/00016993261442019
> Replication package: OSF project q5nrx (https://osf.io/q5nrx/).

That replication package is licensed **CC BY-NC 4.0** (non-commercial). This file is therefore shared under
**CC BY-NC 4.0** (https://creativecommons.org/licenses/by-nc/4.0/), not under the CC BY 4.0 licence of the rest of the
data. When you use it, cite the article and the replication package. `scripts/validate_names_gender.py` recomputes it
from the original download; `scripts/split_name_validation.py` separates it from the public-domain SSA columns.

The benchmark itself does not read this file: it only documents how the first names of pairs p1–p4 were checked.
