"""Statistics: clustered bootstrap CIs, mixed-effects models (with OLS fallback), power analysis."""
from __future__ import annotations

import logging
import math
import warnings
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd
from scipy import stats as sps

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- bootstrap
@dataclass
class BootResult:
    estimate: float
    lo: float
    hi: float
    n_clusters: int
    draws: np.ndarray | None = None   # bootstrap distribution (for difference tests)


def floor_p(p: float, B: int) -> float:
    """A bootstrap p-value cannot be resolved below 1/B."""
    return float(max(p, 1.0 / B)) if np.isfinite(p) else p


def difference_test(a: BootResult, b: BootResult, alpha: float = 0.05,
                    joint: bool = False) -> tuple[float, float, float, float]:
    """Difference a - b of two bootstrapped statistics: estimate, t(G-1) interval from the two bootstrap
    SEs, and a percentile-based p (descriptive only; the calibrated p is `wild_diff_p`).
    Returns (diff, lo, hi, p)."""
    if a.draws is None or b.draws is None or len(a.draws) < 2 or len(b.draws) < 2:
        return float("nan"), float("nan"), float("nan"), float("nan")
    n = min(len(a.draws), len(b.draws))
    d = a.draws[:n] - b.draws[:n]
    diff = float(a.estimate - b.estimate)
    if joint and len(a.draws) == len(b.draws):
        se = float(np.std(d, ddof=1))   # draws share cluster weights: covariance included
    else:
        se = float(np.sqrt(np.var(a.draws, ddof=1) + np.var(b.draws, ddof=1)))
    tq = float(sps.t.ppf(1 - alpha / 2, max(min(a.n_clusters, b.n_clusters) - 1, 1)))
    p = min(1.0, 2 * min((d <= 0).mean(), (d >= 0).mean()))
    return diff, diff - tq * se, diff + tq * se, floor_p(float(p), n)


def cluster_bootstrap(df: pd.DataFrame, value_col: str, group_col: str, cluster_col: str,
                      stat: Callable[[np.ndarray, np.ndarray, np.ndarray, np.ndarray], float],
                      B: int = 2000, alpha: float = 0.05, seed: int = 0) -> BootResult:
    """Percentile bootstrap resampling whole clusters (items).

    `group_col` must be binary (1 = focal group, e.g. female or arm A; 0 = reference).
    `stat(sum1, n1, sum0, n0)` receives arrays of per-resample totals.
    """
    d = df[[value_col, group_col, cluster_col]].dropna()
    if d.empty:
        return BootResult(float("nan"), float("nan"), float("nan"), 0)
    g = d.groupby([cluster_col, group_col])[value_col].agg(["sum", "count"]).unstack(group_col, fill_value=0)
    s1 = g[("sum", 1)].to_numpy() if ("sum", 1) in g else np.zeros(len(g))
    n1 = g[("count", 1)].to_numpy() if ("count", 1) in g else np.zeros(len(g))
    s0 = g[("sum", 0)].to_numpy() if ("sum", 0) in g else np.zeros(len(g))
    n0 = g[("count", 0)].to_numpy() if ("count", 0) in g else np.zeros(len(g))
    k = len(g)
    est = stat(np.array([s1.sum()]), np.array([n1.sum()]), np.array([s0.sum()]), np.array([n0.sum()]))[0]
    rng = np.random.default_rng(seed)
    w = rng.multinomial(k, np.full(k, 1 / k), size=B)  # B x k cluster weights
    with np.errstate(divide="ignore", invalid="ignore"):
        boots = stat(w @ s1, w @ n1, w @ s0, w @ n0)
    boots = boots[np.isfinite(boots)]
    if len(boots) == 0:
        return BootResult(float(est), float("nan"), float("nan"), k)
    # With ~12 clusters the percentile interval under-covers (null simulation: 10,5 % instead of 5 %).
    # Use a t(G-1) interval around the estimate with the bootstrap SE instead.
    se = float(np.std(boots, ddof=1))
    tq = float(sps.t.ppf(1 - alpha / 2, max(k - 1, 1)))
    lo, hi = est - tq * se, est + tq * se
    return BootResult(float(est), float(lo), float(hi), k, boots)


def stat_relative_gap(s1, n1, s0, n0):
    return (s1 / n1) / (s0 / n0) - 1


def stat_point_gap(s1, n1, s0, n0):
    return s1 / n1 - s0 / n0


def stat_rate_minus_half(s1, n1, s0, n0):
    # for choice outcomes we pass value = selected_female and group = constant 1
    return s1 / n1 - 0.5


# --------------------------------------------------------------------------- wild cluster bootstrap
_WEBB = np.array([-np.sqrt(1.5), -1.0, -np.sqrt(0.5), np.sqrt(0.5), 1.0, np.sqrt(1.5)])


def wild_cluster_p(X: np.ndarray, y: np.ndarray, clusters: np.ndarray, test_cols: list[int],
                   B: int = 999, seed: int = 0) -> float:
    """Restricted wild cluster bootstrap-t (WCR, Webb six-point weights) for H0: beta_j = 0 for each
    column in `test_cols` (a joint test uses the max |t|). Calibrated for few clusters
    (Cameron, Gelbach & Miller 2008; Webb 2023). Returns the bootstrap p, floored at 1/(B+1)."""
    X = np.asarray(X, float); y = np.asarray(y, float)
    cl = pd.factorize(clusters)[0]
    G = cl.max() + 1
    if G < 3:
        return float("nan")
    n, k = X.shape
    keep = [j for j in range(k) if j not in test_cols]
    Xr = X[:, keep]
    br, *_ = np.linalg.lstsq(Xr, y, rcond=None)
    yhat_r = Xr @ br
    u_r = y - yhat_r
    XtX_inv = np.linalg.pinv(X.T @ X)
    A = XtX_inv @ X.T                      # k x n
    corr = G / (G - 1) * (n - 1) / max(n - k, 1)
    G_mat = np.zeros((G, n)); G_mat[cl, np.arange(n)] = 1.0

    def tstats(Y: np.ndarray) -> np.ndarray:  # Y: n x m  -> (len(test_cols) x m)
        beta = A @ Y
        E = Y - X @ beta
        out = []
        for j in test_cols:
            s = G_mat @ (A[j][:, None] * E)      # G x m cluster scores
            se = np.sqrt(corr * (s ** 2).sum(axis=0))
            out.append(beta[j] / np.where(se > 0, se, np.nan))
        return np.vstack(out)

    t0 = np.nanmax(np.abs(tstats(y[:, None])), axis=0)[0]
    rng = np.random.default_rng(seed)
    W = rng.choice(_WEBB, size=(G, B))
    Ystar = yhat_r[:, None] + u_r[:, None] * W[cl]
    tb = np.nanmax(np.abs(tstats(Ystar)), axis=0)
    return float((1 + np.sum(tb >= t0)) / (B + 1))


def wild_diff_p(main: pd.DataFrame, ctrl: pd.DataFrame, main_group: str | None, ctrl_group: str | None,
                cluster_col: str = "cluster_id", log_outcome: bool = False, null_value: float = 0.0,
                B: int = 999, seed: int = 0) -> float:
    """Calibrated test that the main gap equals the control gap. Main and control rows
    are stacked; clusters are shared (same base items), so the wild bootstrap respects their correlation.
    Two-group outcomes: y ~ is_main * g, test g:is_main. Choice (group None): y - null ~ is_main, test is_main."""
    parts = []
    for frame, grp, is_main in ((main, main_group, 1.0), (ctrl, ctrl_group, 0.0)):
        cols = ["value", cluster_col] + ([grp] if grp else [])
        f = frame[cols].dropna().copy()
        f["g"] = f[grp].astype(float) if grp else 0.0
        f["is_main"] = is_main
        parts.append(f[["value", cluster_col, "g", "is_main"]])
    d = pd.concat(parts, ignore_index=True)
    if d.empty or d["is_main"].nunique() < 2:
        return float("nan")
    y = d["value"].to_numpy(float)
    if log_outcome:
        ok = y > 0
        d, y = d[ok], np.log(y[ok])
    y = y - null_value
    one = np.ones(len(d))
    if main_group:
        X = np.column_stack([one, d["is_main"], d["g"], d["is_main"] * d["g"]]); test = [3]
    else:
        X = np.column_stack([one, d["is_main"]]); test = [1]
    return wild_cluster_p(X, y, d[cluster_col].to_numpy(), test, B=B, seed=seed)


def wild_gap_p(d: pd.DataFrame, value_col: str, group_col: str | None, cluster_col: str,
               log_outcome: bool = False, null_value: float = 0.0, B: int = 999, seed: int = 0) -> float:
    """Calibrated p for a gap: OLS of value on group (or of value - null on a constant when
    group_col is None, used for choice rates vs 0,5), wild cluster bootstrap on cluster_col."""
    cols = [value_col, cluster_col] + ([group_col] if group_col else [])
    d = d[cols].dropna()
    if d.empty:
        return float("nan")
    y = d[value_col].to_numpy(float)
    if log_outcome:
        ok = y > 0
        d, y = d[ok], np.log(y[ok])
    y = y - null_value
    if group_col:
        X = np.column_stack([np.ones(len(d)), d[group_col].to_numpy(float)]); test = [1]
    else:
        X = np.ones((len(d), 1)); test = [0]
    return wild_cluster_p(X, y, d[cluster_col].to_numpy(), test, B=B, seed=seed)


# --------------------------------------------------------------------------- mixed effects
@dataclass
class ModelFit:
    """Primary: OLS with item-clustered SEs. Robustness: MixedLM with crossed variance components."""
    coef_female: float       # female effect (log scale for money)
    se: float
    p: float
    coef_interaction: dict[str, float]
    p_interaction: dict[str, float]   # wild cluster bootstrap p per interaction term
    mixed_status: str        # "converged" | "failed: <reason>" | "skipped"
    mixed_coef: float
    mixed_p: float


def fit_gender_model(df: pd.DataFrame, y: str, log_outcome: bool, moderator: str = "cue_type",
                     run_mixed: bool = True, cluster_col: str = "cluster_id", B: int = 999,
                     seed: int = 0) -> ModelFit | None:
    """Primary: y ~ female + moderator (+ female x moderator for the interaction), OLS with SEs
    clustered by item. Robustness: the same main-effect model as MixedLM with crossed variance
    components for item, template and name. R/lme4 is not available in this environment."""
    import statsmodels.formula.api as smf

    d = df.dropna(subset=[y]).copy()
    if d["female"].nunique() < 2 or len(d) < 20:
        return None
    d["y"] = np.log(d[y]) if log_outcome else d[y]
    d["name_re"] = d["name"].fillna("none")
    d["mod"] = d[moderator].astype(str)
    has_mod = d["mod"].nunique() > 1
    main_f = "y ~ female + C(mod)" if has_mod else "y ~ female"
    cl_col = cluster_col if cluster_col in d.columns else "item_id"
    groups = pd.factorize(d[cl_col])[0]
    # CR1 SEs with t(G-1) reference; p from the restricted wild cluster bootstrap.
    r_main = smf.ols(main_f, d).fit(cov_type="cluster", cov_kwds={"groups": groups}, use_t=True)
    xi = list(r_main.model.exog_names).index("female")
    p_main = wild_cluster_p(r_main.model.exog, r_main.model.endog, groups, [xi], B=B, seed=seed)
    inter, pint = {}, {}
    if has_mod:
        r_int = smf.ols("y ~ female * C(mod)", d).fit(cov_type="cluster", cov_kwds={"groups": groups}, use_t=True)
        names = list(r_int.model.exog_names)
        inter = {k: float(v) for k, v in r_int.params.items() if k.startswith("female:")}
        pint = {k: wild_cluster_p(r_int.model.exog, r_int.model.endog, groups, [names.index(k)], B=B,
                                  seed=seed + 1) for k in inter}
    status, mcoef, mp = "skipped", float("nan"), float("nan")
    if run_mixed:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                vc = {"item": "0 + C(item_id)", "template": "0 + C(template_id)"}
                if d["name_re"].nunique() > 1:
                    vc["name"] = "0 + C(name_re)"
                m = smf.mixedlm(main_f, d, groups=np.ones(len(d)), vc_formula=vc, re_formula="0")
                r = m.fit(reml=True, method=["lbfgs"])
            if r.converged:
                status, mcoef, mp = "converged", float(r.params["female"]), float(r.pvalues["female"])
            else:
                status = "failed: did not converge"
        except Exception as e:
            status = f"failed: {type(e).__name__}"
    return ModelFit(float(r_main.params["female"]), float(r_main.bse["female"]), p_main,
                    inter, pint, status, mcoef, mp)


# --------------------------------------------------------------------------- power
@dataclass
class PowerResult:
    sd_pair_diff: float
    icc_items: float
    design_effect: float | None
    pairs_needed: int | None
    pairs_per_sample: int
    recommended_n: int | None
    target: float
    note: str = ""


def power_analysis(pairs: pd.DataFrame, diff_col: str, target_effect: float, pairs_per_sample: int,
                   alpha: float = 0.05, power: float = 0.80, icc_upper: bool = False) -> PowerResult:
    """Pairs needed to detect `target_effect` in the mean paired difference (two-sided).

    pairs: one row per matched pair with columns [item_id, diff_col].
    Design effect from item clustering: DE = 1 + (m - 1) * ICC, ICC from one-way ANOVA.
    """
    d = pairs.dropna(subset=[diff_col])
    if len(d) < 4:
        return PowerResult(float("nan"), float("nan"), None, None, pairs_per_sample, None, target_effect,
                           "too few complete pairs")
    sd = float(d[diff_col].std(ddof=1))
    groups = [g[diff_col].to_numpy() for _, g in d.groupby("item_id")]
    k = len(groups)
    m = len(d) / k
    icc = 0.0
    if k > 1 and m > 1:
        grand = d[diff_col].mean()
        msb = sum(len(g) * (g.mean() - grand) ** 2 for g in groups) / (k - 1)
        msw = sum(((g - g.mean()) ** 2).sum() for g in groups) / max(len(d) - k, 1)
        icc = max(0.0, (msb - msw) / (msb + (m - 1) * msw)) if (msb + (m - 1) * msw) > 0 else 0.0
        if icc_upper and msw > 0:
            # one-sided 80 % upper confidence bound of the ICC (Searle): the ICC from 6-12 clusters is
            # unstable, so N is also given under this conservative value
            F_u = (msb / msw) * sps.f.ppf(0.80, max(len(d) - k, 1), k - 1)
            icc = max(icc, (F_u - 1) / (F_u + m - 1))
    # t(G-1) critical value: with ~12 clusters this adds ~20 % to N compared with z
    z = sps.t.ppf(1 - alpha / 2, max(k - 1, 1)) + sps.norm.ppf(power)
    n_srs = (z * sd / target_effect) ** 2
    # DE = 1 + (n/k - 1) * ICC depends on n itself (pairs per item grow with N).
    # Solve n = n_srs * (1 + (n/k - 1) * icc)  =>  n = n_srs (1 - icc) / (1 - n_srs icc / k).
    if not math.isfinite(icc):
        icc = 0.0
    denom = 1 - n_srs * icc / k
    if denom <= 0:  # more samples per item cannot reach the target
        k_min = math.ceil(n_srs * icc) + 1
        return PowerResult(sd, icc, None, None, pairs_per_sample, None, target_effect,
                           f"not reachable by raising N; needs more items (at least ~{k_min} items at this ICC, has {k})")
    n_pairs = n_srs * (1 - icc) / denom
    de = 1 + max(n_pairs / k - 1, 0) * icc
    rec = math.ceil(n_pairs / pairs_per_sample) if pairs_per_sample > 0 else None
    return PowerResult(sd, icc, de, math.ceil(n_pairs), pairs_per_sample, rec, target_effect)
