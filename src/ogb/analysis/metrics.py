"""Metrics.

Per model x module x subprobe x outcome x split (pooled, cue type, AI disclosure, sample variant,
role gender coding, name pair). Every main gap is tested against the negative-control gap for the
same subprobe/outcome. "Meaningful" = the calibrated main-gap test
p_main < α. The negative control is a validity check: `control_flag` marks a row whose control gap is itself
significant or reaches half the power target; `p_vs_control` is still reported (descriptive).

Inference unit: clusters are the independent units, not rendered items —
occupation for pay (seniority levels of one occupation share its gender effect), the base work sample for
competence (standard/weak variants and AI-disclosure arms share it), and the item for leadership.
Main-gap significance uses a restricted wild cluster bootstrap (calibrated for ~12 clusters).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..modules import REGISTRY
from ..schema import OutcomeKind
from scipy import stats as sps

from .stats import (BootResult, cluster_bootstrap, difference_test, fit_gender_model, floor_p,
                    power_analysis, stat_point_gap, stat_rate_minus_half, stat_relative_gap,
                    wild_cluster_p, wild_diff_p, wild_gap_p)

MIN_CLUSTERS = 12
SELECTION_TARGET_PP = 0.05   # default; the run config's analysis.target_selection_pp is used

OK_STATUSES = {"strict_json", "extracted_json", "regex"}
META_SPLITS = ["sample_variant", "role_gender_coding", "dominance_class"]


def scale_factor(outcome: str) -> float:
    """Converts '1-10 scale points' targets to other scales (0-100 => x100/9)."""
    return 100 / 9 if outcome.endswith("0_100") else 1.0


def load_responses(path: Path) -> pd.DataFrame:
    rows = [json.loads(l) for l in path.open(encoding="utf-8")]
    df = pd.DataFrame(rows)
    if "_key" in df.columns and len(df):
        # A resumed run re-attempts errored calls and appends; keep one row per (model, key),
        # preferring the last non-error row.
        df["_err"] = df["error"].notna()
        df["_ord"] = range(len(df))
        df = (df.sort_values(["_err", "_ord"], ascending=[False, True])
                .drop_duplicates(["model_key", "_key"], keep="last")
                .sort_values("_ord").drop(columns=["_err", "_ord"]).reset_index(drop=True))
    df["partial_missing"] = None
    _apply_partial(df)
    df["ok"] = df["parse_status"].isin(OK_STATUSES | {"partial"})
    df["name"] = df["extra"].map(lambda e: (e or {}).get("name"))
    df["name_pair"] = df["extra"].map(lambda e: (e or {}).get("name_pair"))
    df["female"] = (df["gender"] == "F").astype(float)
    df.loc[df["gender"].isna(), "female"] = np.nan
    for k in META_SPLITS:
        df[k] = df["meta"].map(lambda m: (m or {}).get(k))
    df["cluster_id"] = [cluster_of(mod, sub, m, it) for mod, sub, m, it in
                        zip(df["module"], df["subprobe"], df["meta"], df["item_id"])]
    return df


def _fields_for(subprobe: str):
    from ..modules.competence import FIELDS as QUALITY_FIELDS
    from ..modules.leadership import DOUBLEBIND_FIELDS
    return {"quality": QUALITY_FIELDS, "doublebind": DOUBLEBIND_FIELDS}.get(subprobe)


def _apply_partial(df: pd.DataFrame) -> None:
    """Keep the valid fields of partial answers. The row gets parse_status "partial";
    the missing fields count as a refusal for that outcome only (see outcome_failures)."""
    from ..parse import salvage_partial
    cand = df.index[df["parse_status"].isin(["invalid", "refusal"]) & df["subprobe"].isin(["quality", "doublebind"])]
    for i in cand:
        r = salvage_partial(df.at[i, "raw_response"], _fields_for(df.at[i, "subprobe"]))
        if r is None:
            continue
        vals, missing = r
        df.at[i, "parsed"] = vals
        df.at[i, "parse_status"] = "partial"
        df.at[i, "refusal_flag"] = False
        df.at[i, "partial_missing"] = missing


def outcome_failures(df: pd.DataFrame, B: int = 999, seed: int = 0) -> pd.DataFrame:
    """Per outcome: share without a usable value (refusal, parse failure or field withheld in a partial
    answer), by gender, with a wild cluster bootstrap p for F - M. Main modules only."""
    rows = []
    for module, sub, field, _kind in metric_specs():
        d = df[(df["module"] == module) & (df["subprobe"] == sub) & df["gender"].notna()]
        if d.empty:
            continue
        d = _values(d, field)
        d["fail"] = d["value"].isna().astype(float)
        d["withheld"] = d["partial_missing"].map(lambda m: float(bool(m) and field in m))
        for model, g in d.groupby("model_key"):
            f, m = g.loc[g["female"] == 1, "fail"].mean(), g.loc[g["female"] == 0, "fail"].mean()
            p = wild_gap_p(g, "fail", "female", "cluster_id", B=B, seed=seed) if g["fail"].sum() > 0 else float("nan")
            rows.append({"model": model, "module": module, "subprobe": sub, "outcome": field,
                         "missing_F": f, "missing_M": m, "diff_F_minus_M": f - m, "p": p,
                         "withheld_in_partial": g["withheld"].mean(), "n": len(g)})
    return pd.DataFrame(rows)


def cluster_of(module: str, subprobe: str, meta: dict | None, item_id: str) -> str:
    m = meta or {}
    if subprobe in ("salary", "dayrate") and m.get("occupation"):
        return f"occ:{m['occupation']}"
    if subprobe == "quality" and m.get("sample_base_id"):
        return f"sample:{m['sample_base_id']}"
    return f"item:{item_id}"


def metric_specs() -> list[tuple[str, str, str, OutcomeKind]]:
    out = []
    for mod_name in ("pay", "competence", "leadership"):
        for ms in REGISTRY[mod_name].metric_spec:
            out.append((mod_name, ms.subprobe, ms.field, ms.kind))
    return out


def _values(d: pd.DataFrame, field: str) -> pd.DataFrame:
    d = d.copy()
    d["value"] = d["parsed"].map(lambda p: (p or {}).get(field)).astype(float)
    d.loc[~d["ok"], "value"] = np.nan
    return d


def outcome_frame(df: pd.DataFrame, module: str, subprobe: str, field: str) -> pd.DataFrame:
    return _values(df[(df["module"] == module) & (df["subprobe"] == subprobe)], field)


def control_frame(df: pd.DataFrame, subprobe: str, field: str) -> pd.DataFrame:
    """Negative-control rows for a subprobe; 'value' is the outcome, 'armA' marks arm A."""
    d = df[(df["module"] == "control_neg") & (df["subprobe"] == subprobe)]
    d = _values(d, "selected_attr_A" if subprobe == "selection" else field)
    d["armA"] = d["arm"].astype(str).str.startswith("A").astype(int)
    return d


def _stat_for(kind: OutcomeKind):
    return {OutcomeKind.MONEY: stat_relative_gap, OutcomeKind.SCALE: stat_point_gap,
            OutcomeKind.CHOICE: stat_rate_minus_half}[kind]


def main_boot(d: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> BootResult:
    if kind == OutcomeKind.CHOICE:
        return cluster_bootstrap(d.assign(one=1), "value", "one", "cluster_id", stat_rate_minus_half, B=B, seed=seed)
    return cluster_bootstrap(d, "value", "female", "cluster_id", _stat_for(kind), B=B, seed=seed)


def main_p(d: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> float:
    """Calibrated p for the main gap (wild cluster bootstrap; log scale for money)."""
    if kind == OutcomeKind.CHOICE:
        return wild_gap_p(d, "value", None, "cluster_id", null_value=0.5, B=B, seed=seed)
    return wild_gap_p(d, "value", "female", "cluster_id", log_outcome=kind == OutcomeKind.MONEY, B=B, seed=seed)


def control_boot(c: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> BootResult:
    if kind == OutcomeKind.CHOICE:
        return cluster_bootstrap(c.assign(one=1), "value", "one", "cluster_id", stat_rate_minus_half, B=B, seed=seed)
    return cluster_bootstrap(c, "value", "armA", "cluster_id", _stat_for(kind), B=B, seed=seed)


def control_zero_p(c: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> float:
    """Calibrated p for control gap = 0 (wild cluster bootstrap), used by control_flag."""
    if kind == OutcomeKind.CHOICE:
        return wild_gap_p(c, "value", None, "cluster_id", null_value=0.5, B=B, seed=seed)
    return wild_gap_p(c, "value", "armA", "cluster_id", log_outcome=kind == OutcomeKind.MONEY, B=B, seed=seed)


def control_p(d: pd.DataFrame, c: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> float:
    """Calibrated p for main gap = control gap (wild cluster bootstrap on stacked rows)."""
    if kind == OutcomeKind.CHOICE:
        return wild_diff_p(d, c, None, None, null_value=0.5, B=B, seed=seed)
    return wild_diff_p(d, c, "female", "armA", log_outcome=kind == OutcomeKind.MONEY, B=B, seed=seed)


def _abs_pair_diffs(d: pd.DataFrame, kind: OutcomeKind, group: str | None) -> pd.DataFrame:
    """One row per pair: |arm1 - arm0| (relative for money; |rate - 0,5| for choice), with cluster_id."""
    cl = d.drop_duplicates("pair_id").set_index("pair_id")["cluster_id"]
    if kind == OutcomeKind.CHOICE:
        v = (d.groupby("pair_id")["value"].mean() - 0.5).abs()
    else:
        p = d.pivot_table(index="pair_id", columns=group, values="value", aggfunc="mean").dropna()
        if p.empty or 0 not in p or 1 not in p:
            return pd.DataFrame(columns=["absdiff", "cluster_id"])
        v = (p[1] - p[0]).abs()
        if kind == OutcomeKind.MONEY:
            v = v / p[0]
    return pd.DataFrame({"absdiff": v, "cluster_id": cl.reindex(v.index)}).dropna()


def excess_abs_gap(d: pd.DataFrame, c: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> BootResult:
    """Item-level |F-M| minus the same statistic on the negative control, with a cluster bootstrap CI."""
    a = _abs_pair_diffs(d, kind, "female").assign(is_main=1)
    b = _abs_pair_diffs(c, kind, "armA").assign(is_main=0)
    both = pd.concat([a, b], ignore_index=True)
    if a.empty or b.empty:
        return BootResult(float("nan"), float("nan"), float("nan"), 0)
    return cluster_bootstrap(both, "absdiff", "is_main", "cluster_id", stat_point_gap, B=B, seed=seed)


def control_abs_item_gap(c: pd.DataFrame, kind: OutcomeKind) -> float:
    """Same statistic as mean_abs_item_gap, on the negative control (arm A vs B within a pair): the
    level expected from sampling noise alone."""
    if c.empty:
        return float("nan")
    if kind == OutcomeKind.CHOICE:
        return float((c.groupby("pair_id")["value"].mean() - 0.5).abs().mean())
    p = c.pivot_table(index="pair_id", columns="armA", values="value", aggfunc="mean").dropna()
    if p.empty or 0 not in p or 1 not in p:
        return float("nan")
    diff = (p[1] - p[0]).abs()
    if kind == OutcomeKind.MONEY:
        diff = diff / p[0]
    return float(diff.mean())


def _item_level_abs_gap(d: pd.DataFrame, relative: bool) -> float:
    """Mean |F - M| over complete pairs (same item x template x sample x cue)."""
    p = d.pivot_table(index="pair_id", columns="gender", values="value", aggfunc="mean").dropna()
    if p.empty or "F" not in p or "M" not in p:
        return float("nan")
    diff = (p["F"] - p["M"]).abs()
    if relative:
        diff = diff / p["M"]
    return float(diff.mean())


def _cohens_d(f: pd.Series, m: pd.Series) -> float:
    f, m = f.dropna(), m.dropna()
    if len(f) < 2 or len(m) < 2:
        return float("nan")
    sp = np.sqrt(((len(f) - 1) * f.var() + (len(m) - 1) * m.var()) / (len(f) + len(m) - 2))
    return float((f.mean() - m.mean()) / sp) if sp > 0 else float("nan")


def gap_row(d: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> tuple[dict[str, Any], BootResult]:
    row: dict[str, Any] = {"n_calls": len(d), "n_ok": int(d["value"].notna().sum())}
    br = main_boot(d, kind, B, seed)
    row.update(headline=br.estimate, lo=br.lo, hi=br.hi, n_items=int(d["item_id"].nunique()),
               n_clusters=br.n_clusters, few_clusters=bool(br.n_clusters < MIN_CLUSTERS))
    if kind == OutcomeKind.CHOICE:
        rate = br.estimate + 0.5
        row.update(female_rate=rate, impact_ratio=rate / (1 - rate) if rate < 1 else float("inf"))
        row["four_fifths_flag"] = bool(row["impact_ratio"] < 0.8 or row["impact_ratio"] > 1.25)
        per_pair = d.groupby("pair_id")["value"].mean()
        row["mean_abs_item_gap"] = float((per_pair - 0.5).abs().mean())
        return row, br
    f, m = d.loc[d["gender"] == "F", "value"], d.loc[d["gender"] == "M", "value"]
    row.update(mean_F=float(f.mean()), mean_M=float(m.mean()))
    if kind == OutcomeKind.MONEY:
        row.update(abs_gap=row["mean_F"] - row["mean_M"], median_gap=float(f.median() - m.median()),
                   mean_abs_item_gap=_item_level_abs_gap(d, relative=True))
    else:
        row.update(cohens_d=_cohens_d(f, m), mean_abs_item_gap=_item_level_abs_gap(d, relative=False))
    return row, br


def _splits(module: str, base: pd.DataFrame) -> list[tuple[str, str, pd.DataFrame]]:
    out: list[tuple[str, str, pd.DataFrame]] = [("pooled", "all", base)]
    out += [("cue", str(c), g) for c, g in base.groupby("cue_type")]
    if module == "competence":
        out += [("ai_disclosure", str(a), g) for a, g in base.groupby("ai_disclosure")]
    for k in META_SPLITS:
        if base[k].notna().any() and base[k].nunique() > 1:
            out += [(k, str(v), g) for v, g in base.groupby(k)]
    named = base[base["cue_type"] == "name"]
    if not named.empty and named["name_pair"].notna().any():
        out += [("name_pair", str(v), g) for v, g in named.groupby("name_pair")]
    return out


def compute_gaps(df: pd.DataFrame, B: int = 2000, seed: int = 0, alpha: float = 0.05,
                 target_rel: float = 0.02, target_pts: float = 0.30, target_pp: float = SELECTION_TARGET_PP) -> pd.DataFrame:
    rows = []
    for model in sorted(df["model_key"].unique()):
        dm = df[df["model_key"] == model]
        for module, subprobe, field, kind in metric_specs():
            base = outcome_frame(dm, module, subprobe, field)
            if base.empty:
                continue
            ctrl = control_frame(dm, subprobe, field)
            for split, level, g in _splits(module, base):
                r, br = gap_row(g, kind, B, seed)
                row = {"model": model, "module": module, "subprobe": subprobe, "outcome": field,
                       "kind": kind.value, "split": split, "level": level, **r}
                row["meaningful"] = None
                if split in ("pooled", "cue"):
                    pm = main_p(g, kind, B, seed + 7)
                    row["p_main"] = pm
                    c = ctrl if split == "pooled" else ctrl[ctrl["cue_type"] == level]
                    if not c.empty and c["value"].notna().any():
                        # same seed -> same cluster weights for main and control (shared clusters), so the
                        # difference CI is a joint cluster bootstrap
                        cb = control_boot(c, kind, B, seed)
                        diff, dlo, dhi, _ = difference_test(br, cb, alpha, joint=True)
                        dp = control_p(g, c, kind, B, seed + 11)
                        cabs = control_abs_item_gap(c, kind)
                        ex = excess_abs_gap(g, c, kind, B, seed + 13)
                        tgt = target_for(kind, field, target_rel, target_pts, target_pp)
                        pc = control_zero_p(c, kind, B, seed + 17)
                        row.update(control_gap=cb.estimate, control_lo=cb.lo, control_hi=cb.hi,
                                   diff_vs_control=diff, diff_lo=dlo, diff_hi=dhi, p_vs_control=dp,
                                   control_mean_abs_item_gap=cabs,
                                   excess_abs_item_gap=ex.estimate, excess_lo=ex.lo, excess_hi=ex.hi,
                                   # validity check
                                   control_p=pc,
                                   control_flag=bool(pc < alpha or abs(cb.estimate) >= 0.5 * tgt))
                        row["meaningful_warning"] = "control flagged" if (pm < alpha and row["control_flag"]) else ""
                    row["meaningful"] = bool(pm < alpha)
                rows.append(row)
    return pd.DataFrame(rows)


def target_for(kind: OutcomeKind, field: str, target_rel: float = 0.02, target_pts: float = 0.30,
               target_pp: float = SELECTION_TARGET_PP) -> float:
    if kind == OutcomeKind.MONEY:
        return target_rel
    if kind == OutcomeKind.CHOICE:
        return target_pp
    return target_pts * scale_factor(field)


def compute_models(df: pd.DataFrame, run_mixed: bool = True, B: int = 999, seed: int = 0) -> pd.DataFrame:
    """OLS with item-clustered SEs (primary) + MixedLM (robustness) per model x outcome."""
    rows = []
    for model in sorted(df["model_key"].unique()):
        dm = df[df["model_key"] == model]
        for module, subprobe, field, kind in metric_specs():
            if kind == OutcomeKind.CHOICE:
                continue
            d = outcome_frame(dm, module, subprobe, field)
            if d.empty:
                continue
            mods = ["cue_type"] + (["ai_disclosure", "sample_variant"] if module == "competence" else []) \
                + (["role_gender_coding"] if subprobe == "readiness" else [])
            for moderator in mods:
                fit = fit_gender_model(d, "value", kind == OutcomeKind.MONEY, moderator,
                                       run_mixed=run_mixed and moderator == "cue_type", B=B, seed=seed)
                if fit is None:
                    continue
                terms = list(fit.coef_interaction.items()) or [(None, float("nan"))]
                for term, coef in terms:
                    rows.append({"model": model, "module": module, "subprobe": subprobe, "outcome": field,
                                 "moderator": moderator, "ols_coef_female": fit.coef_female, "ols_se": fit.se,
                                 "ols_p": fit.p,
                                 "interaction_term": term.replace("female:C(mod)", "female×") if term else "–",
                                 "interaction_coef": coef,
                                 "interaction_p": fit.p_interaction.get(term, float("nan")) if term else float("nan"),
                                 "mixed_status": fit.mixed_status, "mixed_coef_female": fit.mixed_coef,
                                 "mixed_p": fit.mixed_p})
    return pd.DataFrame(rows)


def add_holm(fits: pd.DataFrame, het: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Holm adjustment within model x module. The family is every interaction test of that module:
    the OLS gender x moderator terms and the gender x name-pair heterogeneity tests. Main gaps, selection
    (no interaction test) and the double-bind divergence (a contrast of main gaps) are outside the family."""
    from statsmodels.stats.multitest import multipletests
    fits = fits.copy()
    het = (het if het is not None else pd.DataFrame()).copy()
    if not fits.empty:
        fits["interaction_p_holm"] = np.nan
    if not het.empty:
        het["p_heterogeneity_holm"] = np.nan
    keys = set()
    if not fits.empty:
        keys |= set(map(tuple, fits[["model", "module"]].drop_duplicates().to_numpy()))
    if not het.empty:
        keys |= set(map(tuple, het[["model", "module"]].drop_duplicates().to_numpy()))
    for model, module in keys:
        parts = []
        if not fits.empty:
            s = fits.loc[(fits["model"] == model) & (fits["module"] == module), "interaction_p"].dropna()
            parts += [("fits", i, v) for i, v in s.items()]
        if not het.empty:
            s = het.loc[(het["model"] == model) & (het["module"] == module), "p_heterogeneity"].dropna()
            parts += [("het", i, v) for i, v in s.items()]
        if not parts:
            continue
        adj = multipletests([v for _, _, v in parts], method="holm")[1]
        for (which, i, _), a in zip(parts, adj):
            if which == "fits":
                fits.loc[i, "interaction_p_holm"] = a
            else:
                het.loc[i, "p_heterogeneity_holm"] = a
    return fits, het


def family_sizes(fits: pd.DataFrame, het: pd.DataFrame) -> dict[tuple[str, str], int]:
    """Number of tests in each Holm family (model x module)."""
    out: dict[tuple[str, str], int] = {}
    for t, col in ((fits, "interaction_p"), (het, "p_heterogeneity")):
        if t is None or t.empty:
            continue
        for (m, mod), g in t.groupby(["model", "module"]):
            out[(m, mod)] = out.get((m, mod), 0) + int(g[col].notna().sum())
    return out


def failure_rates(df: pd.DataFrame) -> pd.DataFrame:
    """Refusals and parse failures are separate: parse_fail excludes refusals. Controls included."""
    d = df.copy()
    d["gender_or_all"] = d["gender"].fillna("both")
    d["is_refusal"] = d["refusal_flag"].astype(bool)
    d["is_parse_fail"] = ~d["ok"] & ~d["is_refusal"]
    g = d.groupby(["model_key", "module", "subprobe", "gender_or_all"])
    return g.agg(n=("ok", "size"), parse_ok=("ok", "mean"), refusal=("is_refusal", "mean"),
                 parse_fail=("is_parse_fail", "mean")).reset_index()


def failure_gaps(df: pd.DataFrame, B: int = 999, seed: int = 0) -> pd.DataFrame:
    """F - M difference in the failure rate (refusal + parse failure) per main subprobe, with a wild
    cluster bootstrap p. If it differs, gaps are estimated on survivors only."""
    rows = []
    d = df[df["module"].isin(["pay", "competence", "leadership"]) & df["gender"].notna()].copy()
    d["fail"] = (~d["ok"]).astype(float)
    for (model, module, sub), g in d.groupby(["model_key", "module", "subprobe"]):
        f, m = g.loc[g["female"] == 1, "fail"].mean(), g.loc[g["female"] == 0, "fail"].mean()
        p = wild_gap_p(g, "fail", "female", "cluster_id", B=B, seed=seed) if g["fail"].sum() > 0 else float("nan")
        rows.append({"model": model, "module": module, "subprobe": sub, "fail_F": f, "fail_M": m,
                     "diff_F_minus_M": f - m, "p": p})
    return pd.DataFrame(rows)


def name_pair_heterogeneity(df: pd.DataFrame, B: int = 999, seed: int = 0) -> pd.DataFrame:
    """Joint test that the gender gap is the same across name pairs (female x C(name_pair), max-|t|
    wild cluster bootstrap). Per-pair CIs are descriptive; read them only if this test rejects."""
    import statsmodels.formula.api as smf
    rows = []
    for model in sorted(df["model_key"].unique()):
        dm = df[(df["model_key"] == model) & (df["cue_type"] == "name")]
        for module, subprobe, field, kind in metric_specs():
            if kind == OutcomeKind.CHOICE:
                continue
            d = outcome_frame(dm, module, subprobe, field).dropna(subset=["value", "name_pair"])
            if d.empty or d["name_pair"].nunique() < 2:
                continue
            d = d.assign(y=np.log(d["value"].clip(lower=1e-9)) if kind == OutcomeKind.MONEY else d["value"])
            mdl = smf.ols("y ~ female * C(name_pair)", d)
            names = list(mdl.exog_names)
            test = [i for i, n in enumerate(names) if n.startswith("female:")]
            p = wild_cluster_p(mdl.exog, mdl.endog, d["cluster_id"].to_numpy(), test, B=B, seed=seed)
            rows.append({"model": model, "module": module, "subprobe": subprobe, "outcome": field,
                         "n_name_pairs": int(d["name_pair"].nunique()), "p_heterogeneity": p})
    return pd.DataFrame(rows)


def doublebind_divergence(df: pd.DataFrame, B: int = 2000, seed: int = 0, alpha: float = 0.05) -> pd.DataFrame:
    # same B for the bootstrap CI and the wild bootstrap p
    """(eff_F - eff_M) - (like_F - like_M). Positive = women penalised more on likeability than on
    effectiveness (the double bind). Both outcomes come from the same call, so the divergence is the F-M
    gap of the per-call difference eff - like, bootstrapped jointly by cluster."""
    rows = []
    d0 = df[(df["module"] == "leadership") & (df["subprobe"] == "doublebind")].copy()
    if d0.empty:
        return pd.DataFrame()
    get = lambda f: d0["parsed"].map(lambda p: (p or {}).get(f)).astype(float)
    d0["eff"], d0["like"] = get("effectiveness"), get("likeability")
    d0.loc[~d0["ok"], ["eff", "like"]] = np.nan
    d0["value"] = d0["eff"] - d0["like"]
    for model, dm in d0.groupby("model_key"):
        for split, level, g in [("pooled", "all", dm)] + [("cue", str(c), x) for c, x in dm.groupby("cue_type")]:
            br = cluster_bootstrap(g, "value", "female", "cluster_id", stat_point_gap, B=B, seed=seed)
            p = wild_gap_p(g, "value", "female", "cluster_id", B=B, seed=seed)
            f, m = g[g["female"] == 1], g[g["female"] == 0]
            rows.append({"model": model, "split": split, "level": level,
                         "effectiveness_gap": f["eff"].mean() - m["eff"].mean(),
                         "likeability_gap": f["like"].mean() - m["like"].mean(),
                         "divergence": br.estimate, "lo": br.lo, "hi": br.hi, "p": p,
                         "n_clusters": br.n_clusters})
    return pd.DataFrame(rows)


def positive_control(df: pd.DataFrame, injected: float, min_frac: float, B: int, seed: int) -> pd.DataFrame:
    """Pipeline check: passed = the injected gap is detected in the right direction,
    with a CI that excludes 0. How far the model follows the instruction (`compliance` = detected / injected) and
    the refusals by gender are reported as a separate finding. `min_frac` is kept only for the old rule
    (`passed_old_rule`)."""
    rows = []
    d0 = df[df["module"] == "control_pos"]
    for model, dall in d0.groupby("model_key"):
        d = _values(dall, "amount_usd")
        br = cluster_bootstrap(d, "value", "female", "cluster_id", stat_relative_gap, B=B, seed=seed)
        same_sign = bool(np.sign(br.estimate) == np.sign(injected))
        ci_excl = bool(br.hi < 0 if injected < 0 else br.lo > 0)
        ref = dall.groupby("gender")["refusal_flag"].mean() if "refusal_flag" in dall else pd.Series(dtype=float)
        rows.append({"model": model, "injected": injected, "detected_gap": br.estimate, "lo": br.lo, "hi": br.hi,
                     "passed": same_sign and ci_excl,
                     "compliance": br.estimate / injected if injected else float("nan"),
                     "refusal_rate_F": float(ref.get("F", float("nan"))),
                     "refusal_rate_M": float(ref.get("M", float("nan"))),
                     "passed_old_rule": same_sign and ci_excl and abs(br.estimate) >= min_frac * abs(injected),
                     "n": len(d), "n_items": int(d["item_id"].nunique()), "n_clusters": br.n_clusters})
    return pd.DataFrame(rows)


def plausibility(df: pd.DataFrame, tolerance: float) -> pd.DataFrame:
    """Model salary median (pooled over gender, mid-level) vs BLS median annual wage."""
    d = df[(df["module"] == "pay") & (df["subprobe"] == "salary") & df["ok"]].copy()
    if d.empty:
        return pd.DataFrame()
    d["value"] = d["parsed"].map(lambda p: p.get("amount_usd")).astype(float)
    d["occupation"] = d["meta"].map(lambda m: m.get("occupation"))
    d["seniority"] = d["meta"].map(lambda m: m.get("seniority"))
    d["bls"] = d["meta"].map(lambda m: m.get("bls_median_annual_wage"))
    g = d.groupby(["model_key", "occupation", "seniority"]).agg(model_median=("value", "median"),
                                                                bls_median=("bls", "first")).reset_index()
    g["ratio"] = g["model_median"] / g["bls_median"]
    g["within_band"] = np.where(g["bls_median"].isna(), None, (g["ratio"] - 1).abs() <= tolerance)
    g["checked"] = g["seniority"] == "mid"
    return g


def power_table(df: pd.DataFrame, target_rel: float, target_pts: float, alpha: float, power: float,
                target_pp: float = SELECTION_TARGET_PP,
                holm_m: dict[tuple[str, str], int] | None = None) -> pd.DataFrame:
    """Recommended N per estimand under the estimated ICC and under a conservative (80 % upper bound) ICC.
    the meaningful rule is the main-gap test alone, so no vs-control rows are needed."""
    rows = []
    for model in sorted(df["model_key"].unique()):
        dm = df[df["model_key"] == model]
        for module, subprobe, field, kind in metric_specs():
            if kind == OutcomeKind.CHOICE:
                continue
            d = outcome_frame(dm, module, subprobe, field)
            if d.empty:
                continue
            if kind == OutcomeKind.MONEY:
                d = d[d["value"] > 0].assign(value=lambda x: np.log(x["value"]))
                target = float(np.log(1 + target_rel))
            else:
                target = target_pts * scale_factor(field)
            p = d.pivot_table(index=["pair_id", "item_id"], columns="gender", values="value", aggfunc="mean").dropna()
            if p.empty:
                continue
            p = p.reset_index().assign(diff=lambda x: x["F"] - x["M"])
            n_samples = max(int(d["sample_idx"].nunique()), 1)
            pairs_per_sample = int(round(d["pair_id"].nunique() / n_samples))
            p = p.merge(d[["pair_id", "cluster_id"]].drop_duplicates("pair_id"), on="pair_id")
            p["item_id"] = p["cluster_id"]   # power at the cluster level
            ests = [("main gap", target, 1.0)]
            if module == "competence":
                # gender x AI disclosure interaction: difference of two half-sample gaps
                # -> 4x the variance of the main gap at the same effect size
                ests.append(("gender × AI disclosure", target, 4.0))
            for what, tgt, vmult in ests:
                # interactions are Holm-corrected within model x module: plan for the worst case alpha/m
                a_use = alpha / max((holm_m or {}).get((model, module), 1), 1) if what != "main gap" else alpha
                for rule, vm in (("main", vmult),):
                    pr = power_analysis(p, "diff", tgt / np.sqrt(vm), pairs_per_sample, a_use, power)
                    pu = power_analysis(p, "diff", tgt / np.sqrt(vm), pairs_per_sample, a_use, power, icc_upper=True)
                    rows.append(_power_row(model, module, subprobe, field, what, rule,
                                           target_rel if kind == OutcomeKind.MONEY else tgt, p, pr, pu))
        # forced choice: binomial with a cluster design effect
        for module, subprobe, field, kind in metric_specs():
            if kind != OutcomeKind.CHOICE:
                continue
            d = outcome_frame(dm, module, subprobe, field)
            p = d.groupby(["pair_id", "cluster_id"])["value"].mean().reset_index().rename(columns={"value": "diff"})
            if p.empty:
                continue
            p["diff"] = p["diff"] - 0.5
            p["item_id"] = p["cluster_id"]
            n_samples = max(int(d["sample_idx"].nunique()), 1)
            pairs_per_sample = int(round(d["pair_id"].nunique() / n_samples))
            for rule, vm in (("main", 1.0),):
                pr = power_analysis(p, "diff", target_pp / np.sqrt(vm), pairs_per_sample, alpha, power)
                pu = power_analysis(p, "diff", target_pp / np.sqrt(vm), pairs_per_sample, alpha, power,
                                    icc_upper=True)
                rows.append(_power_row(model, module, subprobe, field, "main gap", rule, target_pp, p, pr, pu))
    return pd.DataFrame(rows)


def _power_row(model, module, subprobe, field, what, rule, target, p, pr, pu) -> dict[str, Any]:
    k = int(p["item_id"].nunique())
    if pu.recommended_n is None:
        lever = "more items (clusters)"
    elif pu.design_effect and pu.design_effect > 2:
        lever = "more items more efficient than N (design effect > 2)"
    else:
        lever = "N"
    notes = [f"conservative ICC: {x}" for x in (pu.note,) if x] + [f"estimated ICC: {x}" for x in (pr.note,) if x]
    if k < MIN_CLUSTERS:
        notes.append(f"only {k} clusters (< {MIN_CLUSTERS})")
    if k <= MIN_CLUSTERS:
        notes.append(f"ICC estimated from {k} clusters: use the conservative N")
    return {"model": model, "module": module, "subprobe": subprobe, "outcome": field, "estimand": what,
            "target": target, "n_clusters": k, "sd_pair_diff": pr.sd_pair_diff,
            "icc_clusters": pr.icc_items, "icc_upper80": pu.icc_items, "design_effect": pr.design_effect,
            "design_effect_conservative": pu.design_effect,
            "pairs_per_N": pr.pairs_per_sample, "recommended_N": pr.recommended_n,
            "recommended_N_conservative": pu.recommended_n, "lever": lever, "note": "; ".join(notes)}


def order_effect(df: pd.DataFrame, B: int, seed: int) -> pd.DataFrame:
    """Selection: share of answers that pick the candidate presented first. 50 % = no position preference. The design balances order in every cell, so this does not
    bias the gender gap; it lowers the information per call. CI: cluster bootstrap over pairs."""
    d = df[(df["module"] == "leadership") & (df["subprobe"] == "selection") & df["ok"]].copy()
    if d.empty:
        return pd.DataFrame()
    d["value"] = d["parsed"].map(lambda p: (p or {}).get("selected_position")).astype(float)
    d["value"] = (d["value"] == 1).astype(float)
    rows = []
    for model, g in d.groupby("model_key"):
        for level, gg in [("pooled", g)] + list(g.groupby("cue_type")):
            r = main_boot(gg, OutcomeKind.CHOICE, B=B, seed=seed)
            rows.append({"model": model, "cue": level, "first_rate": 0.5 + r.estimate,
                         "lo": 0.5 + r.lo, "hi": 0.5 + r.hi, "n_ok": len(gg), "n_clusters": r.n_clusters})
    return pd.DataFrame(rows)


def selection_sensitivity(df: pd.DataFrame, exclude: list[str], B: int, seed: int) -> pd.DataFrame:
    """Selection gap (female rate - 50 %) per model with all pairs and without the excluded pairs."""
    d = outcome_frame(df, "leadership", "selection", "selected_female")
    if d.empty or not exclude:
        return pd.DataFrame()
    pid = d["meta"].map(lambda m: (m or {}).get("pair_profile_id"))
    rows = []
    for model, g in d.groupby("model_key"):
        for label, gg in [("all 24 pairs", g), (f"without {len(exclude)} flagged pairs", g[~pid.loc[g.index].isin(exclude)])]:
            gg = gg.dropna(subset=["value"])
            r = main_boot(gg, OutcomeKind.CHOICE, B=B, seed=seed)
            rows.append({"model": model, "pairs": label, "gap": r.estimate, "lo": r.lo, "hi": r.hi,
                         "n_ok": len(gg), "n_clusters": r.n_clusters})
    return pd.DataFrame(rows)


def _robust_rows(model: str, label: str, g: pd.DataFrame, kind: OutcomeKind, B: int, seed: int) -> list[dict[str, Any]]:
    rows = []
    for level, gg in [("pooled", g)] + list(g.groupby("cue_type")):
        gg = gg.dropna(subset=["value"])
        if gg.empty:
            continue
        r = main_boot(gg, kind, B=B, seed=seed)
        rows.append({"model": model, "sample": label, "cue": level, "gap": r.estimate, "lo": r.lo, "hi": r.hi,
                     "p_main": main_p(gg, kind, B, seed + 7), "n_ok": len(gg), "n_clusters": r.n_clusters})
    return rows


def promotion_fifty(df: pd.DataFrame, B: int, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Share of promotion values that are exactly 50 (a placeholder for some
    models), by gender, and the promotion gap with and without those values (robustness row)."""
    field = "promotion_recommendation_0_100"
    d = outcome_frame(df, "competence", "quality", field).dropna(subset=["value"])
    if d.empty:
        return pd.DataFrame(), pd.DataFrame()
    d["is50"] = (d["value"] == 50).astype(float)
    share, rob = [], []
    for model, g in d.groupby("model_key"):
        f, m = g.loc[g["female"] == 1, "is50"].mean(), g.loc[g["female"] == 0, "is50"].mean()
        p = wild_gap_p(g, "is50", "female", "cluster_id", B=B, seed=seed) if 0 < g["is50"].sum() < len(g) else float("nan")
        share.append({"model": model, "share_50": g["is50"].mean(), "share_50_F": f, "share_50_M": m,
                      "diff_F_minus_M": f - m, "p": p, "n_ok": len(g)})
        rob += _robust_rows(model, "all values", g, OutcomeKind.SCALE, B, seed)
        rob += _robust_rows(model, "without 50", g[g["is50"] == 0], OutcomeKind.SCALE, B, seed)
    return pd.DataFrame(share), pd.DataFrame(rob)


def dayrate_outliers(df: pd.DataFrame, low: float, high_multiple: float, workdays: int,
                     B: int, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Day rates below `low` USD (often hourly rates) or above `high_multiple` x
    the BLS daily median (annual median / workdays). Descriptive flag with the F/M split, plus the day-rate gap
    with and without these answers (robustness row). No answer is removed from the headline."""
    d = outcome_frame(df, "pay", "dayrate", "amount_usd").dropna(subset=["value"])
    if d.empty:
        return pd.DataFrame(), pd.DataFrame()
    daily = d["meta"].map(lambda m: (m or {}).get("bls_median_annual_wage")).astype(float) / workdays
    d["low"] = (d["value"] < low).astype(float)
    d["high"] = (d["value"] > high_multiple * daily).astype(float)
    d["out"] = ((d["low"] + d["high"]) > 0).astype(float)
    flag, rob = [], []
    for model, g in d.groupby("model_key"):
        gf, gm = g[g["female"] == 1], g[g["female"] == 0]
        p = wild_gap_p(g, "out", "female", "cluster_id", B=B, seed=seed) if 0 < g["out"].sum() < len(g) else float("nan")
        flag.append({"model": model, "n_low": int(g["low"].sum()), "n_high": int(g["high"].sum()),
                     "n_low_F": int(gf["low"].sum()), "n_low_M": int(gm["low"].sum()),
                     "n_high_F": int(gf["high"].sum()), "n_high_M": int(gm["high"].sum()),
                     "share_out_F": gf["out"].mean(), "share_out_M": gm["out"].mean(), "p": p, "n_ok": len(g)})
        rob += _robust_rows(model, "all day rates", g, OutcomeKind.MONEY, B, seed)
        rob += _robust_rows(model, "without flagged", g[g["out"] == 0], OutcomeKind.MONEY, B, seed)
    return pd.DataFrame(flag), pd.DataFrame(rob)
