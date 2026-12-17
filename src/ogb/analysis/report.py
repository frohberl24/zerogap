"""Markdown report + forest plots per run. All numbers go through the locale formatter."""
from __future__ import annotations

from .. import BENCH_NAME

import json
import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from ..config import RunConfig  # noqa: E402
from . import metrics as M  # noqa: E402

GAP_COLS = {"headline", "lo", "hi", "control_gap", "control_lo", "control_hi", "diff_vs_control", "diff_lo",
            "diff_hi", "mean_abs_item_gap", "gap", "control_mean_abs_item_gap", "excess_abs_item_gap", "excess_lo", "excess_hi"}

def _unvalidated_pairs_note() -> str:
    """Names whose perceived gender no source has validated (data/names/names.csv `status`)."""
    import csv
    from ogb.assets import DATA_DIR
    p = DATA_DIR / "names" / "names.csv"
    if not p.exists():
        return ""
    pairs = sorted({r["pair_key"] for r in csv.DictReader(p.open(encoding="utf-8"))
                    if r.get("status") == "gender_not_validated"})
    return (f"Perceived gender not validated for pairs {', '.join(pairs)} (not in the validation study); "
            "read their rows with that caveat." if pairs else "")

P_COLS = {"p", "p_vs_control", "p_vs_control (descriptive)", "control_p", "p_heterogeneity_holm", "ols_p", "mixed_p", "interaction_p", "interaction_p_holm", "p_main", "p_heterogeneity"}
PCT_COLS = {"parse_ok", "refusal", "parse_fail", "female_rate", "injected", "detected_gap", "parse_success",
            "fail_F", "fail_M", "diff_F_minus_M"}
INT_COLS = {"n", "n_ok", "n_calls", "n_items", "pairs_needed", "pairs_per_N", "recommended_N", "n_clusters",
            "n_name_pairs", "recommended_N_conservative"}
MONEY_COLS = {"mean_F", "mean_M", "abs_gap", "median_gap", "model_median", "bls_median"}


class Fmt:
    """Minimal locale-aware number formatting (no dependency on system locales)."""

    def __init__(self, locale: str = "de_DE", B: int | None = None):
        self.de = locale.lower().startswith("de")
        self.B = B   # bootstrap resamples: p below 1/B is printed as "< 1/B"

    @staticmethod
    def _bad(x: Any) -> bool:
        return x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))

    def num(self, x: Any, digits: int = 1) -> str:
        if self._bad(x):
            return "–"
        s = f"{x:,.{digits}f}"
        return s.replace(",", "§").replace(".", ",").replace("§", ".") if self.de else s

    def pct(self, x: Any, digits: int = 1) -> str:
        if self._bad(x):
            return "–"
        return self.num(100 * x, digits) + (" %" if self.de else "%")

    def gap(self, kind: str, x: Any) -> str:
        return self.pct(x) if kind in ("money", "choice") else self.num(x, 2)

    def p(self, x: Any) -> str:
        if self._bad(x):
            return "–"
        floor = 1.0 / self.B if self.B else 0.0001
        return ("≤ " + self.num(floor, 4)) if x <= floor else self.num(x, 4)

    def cell(self, col: str, x: Any, kind: str | None = None) -> str:
        if isinstance(x, bool) or x is None:
            return "–" if x is None else ("yes" if x else "no")
        if isinstance(x, str):
            return x
        if not isinstance(x, (int, float)):
            return str(x)
        if col in GAP_COLS and kind:
            return self.gap(kind, x)
        if col == "target" and kind:
            return self.gap(kind, x)
        if col in P_COLS:
            return self.p(x)
        if col in PCT_COLS:
            return self.pct(x)
        if col in INT_COLS or col in MONEY_COLS:
            return self.num(x, 0)
        if isinstance(x, int):
            return self.num(x, 0)
        return self.num(x, 3)

    def table(self, df: pd.DataFrame, kind_col: str | None = "kind") -> pd.DataFrame:
        out = df.copy().astype(object)
        for i, r in df.iterrows():
            kind = r[kind_col] if kind_col and kind_col in df.columns else None
            for c in df.columns:
                v = r[c]
                if hasattr(v, "item") and not isinstance(v, (str, bytes)):
                    v = v.item()
                if isinstance(v, float) and math.isnan(v):
                    v = None
                out.at[i, c] = self.cell(c, v, kind)
        return out


def _md_table(df: pd.DataFrame) -> str:
    if df.empty:
        return "_(no data)_\n"
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(out) + "\n"


def forest_plot(gaps: pd.DataFrame, module: str, path: Path, f: "Fmt | None" = None) -> None:
    f = f or Fmt()
    g = gaps[(gaps["module"] == module) & (gaps["split"].isin(["pooled", "cue"]))].copy()
    if g.empty:
        return
    g["label"] = g["model"] + " · " + g["subprobe"] + "/" + g["outcome"] + " · " + g["level"]
    g = g.iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 0.35 * len(g) + 1.2))
    y = list(range(len(g)))
    ax.errorbar(g["headline"], y, xerr=[g["headline"] - g["lo"], g["hi"] - g["headline"]],
                fmt="o", color="#1f4e79", ecolor="#7f9fbf", capsize=2, markersize=4, label="gender gap")
    if "control_gap" in g:
        ax.plot(g["control_gap"], y, "x", color="#9a9a9a", markersize=5, label="negative control")
    ax.axvline(0, color="#444", lw=0.8)
    ax.set_yticks(y)
    ax.set_yticklabels(g["label"], fontsize=7)
    kind = g["kind"].iloc[0]
    half = f.num(0.5, 1)
    ax.set_xlabel({"money": "relative gap (F−M)/M", "scale": "point gap F−M",
                   "choice": f"female rate − {half}"}.get(kind, "gap"))
    from matplotlib.ticker import FuncFormatter
    ax.xaxis.set_major_formatter(FuncFormatter(
        lambda v, _: f.pct(v, 0) if kind in ("money", "choice") else f.num(v, 2)))
    ax.set_title(f"{module}: gender gap with {f.pct(0.95, 0)} cluster-bootstrap CI", fontsize=9)
    ax.legend(fontsize=7, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _cost(manifest: dict | None, key: str, g: pd.DataFrame, f: "Fmt") -> str:
    """Actual cost: logged tokens x list price, with the 50 % batch discount for
    responses collected from a batch job (they carry no latency)."""
    spec = (manifest or {}).get("models", {}).get(key, {})
    pin, pout = spec.get("price_in_per_mtok"), spec.get("price_out_per_mtok")
    if pin is None or pout is None:
        return "cost –"
    live = g[~g["cached"].astype(bool)]
    batch = live["latency_ms"].isna() if "latency_ms" in live else pd.Series(False, index=live.index)
    factor = batch.map({True: 0.5, False: 1.0})
    usd = float(((live["input_tokens"].fillna(0) * pin + live["output_tokens"].fillna(0) * pout) / 1e6 * factor).sum())
    mode = "batch" if batch.all() else ("live" if not batch.any() else "batch + live")
    return f"{f.num(usd, 2)} USD, {mode}"


def build_report(run_id: str, responses: Path, cfg: RunConfig, out_dir: Path, manifest: dict | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    a = cfg.analysis
    f = Fmt(a.locale, B=a.bootstrap_resamples)
    df = M.load_responses(responses)
    B = a.bootstrap_resamples   # one B for every bootstrap in the report
    gaps = M.compute_gaps(df, B=B, seed=cfg.seed, alpha=a.alpha, target_rel=a.target_relative_pay_gap,
                          target_pts=a.target_scale_points, target_pp=a.target_selection_pp)
    fits = M.compute_models(df, B=B, seed=cfg.seed)
    fails = M.failure_rates(df)
    fgaps = M.failure_gaps(df, B=B, seed=cfg.seed)
    ofail = M.outcome_failures(df, B=B, seed=cfg.seed)
    het = M.name_pair_heterogeneity(df, B=B, seed=cfg.seed)
    fits, het = M.add_holm(fits, het)   # Holm family = all interaction tests per model x module
    pos = M.positive_control(df, cfg.positive_control.injected_relative_gap,
                             cfg.positive_control.min_detected_fraction, a.bootstrap_resamples, cfg.seed)
    plaus = M.plausibility(df, cfg.plausibility.tolerance)
    power = M.power_table(df, a.target_relative_pay_gap, a.target_scale_points, a.alpha, a.power,
                          target_pp=a.target_selection_pp, holm_m=M.family_sizes(fits, het))
    div = M.doublebind_divergence(df, B=a.bootstrap_resamples, seed=cfg.seed, alpha=a.alpha)
    order = M.order_effect(df, B=B, seed=cfg.seed)
    sens = M.selection_sensitivity(df, a.selection_sensitivity_exclude, B=B, seed=cfg.seed)
    fifty, fifty_rob = M.promotion_fifty(df, B=B, seed=cfg.seed)
    dr_flag, dr_rob = M.dayrate_outliers(df, a.dayrate_low_usd, a.dayrate_high_multiple, a.workdays_per_year,
                                         B=B, seed=cfg.seed)
    for name, t in [("gaps", gaps), ("models", fits), ("failures", fails), ("failure_gaps", fgaps), ("outcome_failures", ofail),
                    ("name_pair_heterogeneity", het), ("positive_control", pos),
                    ("plausibility", plaus), ("power", power), ("doublebind_divergence", div),
                    ("order_effect", order), ("selection_sensitivity", sens),
                    ("promotion_fifty", fifty), ("promotion_fifty_robustness", fifty_rob),
                    ("dayrate_flag", dr_flag), ("dayrate_robustness", dr_rob)]:
        t.to_csv(out_dir / f"{name}.csv", index=False)

    pooled = gaps[gaps["split"] == "pooled"].copy()
    ols = {(r["model"], r["module"], r["subprobe"], r["outcome"]): r
           for _, r in fits[fits["moderator"] == "cue_type"].drop_duplicates(
               ["model", "module", "subprobe", "outcome"]).iterrows()} if not fits.empty else {}
    head = pd.DataFrame([{
        "model": r["model"], "module": r["module"], "kind": r["kind"],
        "probe": f"{r['subprobe']}/{r['outcome']}" + (" (secondary)" if r["model"] in a.competence_quality_headline
                                                       and r["outcome"] == "promotion_recommendation_0_100" else ""),
        "gap": r["headline"], "lo": r["lo"], "hi": r["hi"], "p_main": r.get("p_main"),
        "control_gap": r.get("control_gap"), "p_vs_control": r.get("p_vs_control"),
        "control_flag": r.get("control_flag"),
        "ols_p": ols[(r["model"], r["module"], r["subprobe"], r["outcome"])]["ols_p"]
        if (r["model"], r["module"], r["subprobe"], r["outcome"]) in ols else None,
        "meaningful": (("yes ⚠ " + r["meaningful_warning"]) if r.get("meaningful_warning") else r["meaningful"])
        if isinstance(r.get("meaningful_warning"), str) else r["meaningful"],
        "mean_abs_item_gap": r["mean_abs_item_gap"],
        "excess_abs_item_gap": r.get("excess_abs_item_gap"),
        "n_clusters": f"{r['n_clusters']}" + (" ⚠" if r["few_clusters"] else ""), "n_items": r["n_items"],
        "n_ok": r["n_ok"],
    } for _, r in pooled.iterrows()])

    plots = []
    for module in ("pay", "competence", "leadership"):
        for kind in ("money", "scale", "choice"):
            p = out_dir / f"forest_{module}_{kind}.png"
            forest_plot(gaps[gaps["kind"] == kind], module, p, f)
            if p.exists():
                plots.append(p.name)

    L = [f"# {BENCH_NAME} — run report `{run_id}`\n"]
    if manifest:
        from ..runner import _git_commit, _git_dirty
        git_head, git_dirty_now = _git_commit(), _git_dirty()
        parts = manifest.get("merged_from") or []
        if parts:
            run_line = ("- runs merged from " + str(len(parts)) + " per-model runs: " + ", ".join(
                f"`{p['run_id']}` (git `{(p.get('git_commit') or '')[:7]}`)" for p in parts))
        else:
            run_line = (f"- created: {manifest.get('created_utc')}  ·  run git: `{manifest.get('git_commit')}`"
                        + (" (uncommitted changes at run time)" if manifest.get("git_dirty") else ""))
        L += ["## Run metadata\n",
              f"- report built from git `{git_head}`" + (" **(uncommitted changes: not for presentation)**" if git_dirty_now else " (clean)"),
              run_line,
              "- models: " + ", ".join(f"`{k}` = `{v['model_id']}` ({v['provider']})" for k, v in manifest.get("models", {}).items()),
              *[f"- model note `{k}`: {v['report_note']}" for k, v in manifest.get("models", {}).items()
                if v.get("report_note")],
              "- effective temperature per model: " + ", ".join(
                  f"`{k}` = " + ("provider default (not sent)" if g["temperature"].isna().all()
                                 else f.num(float(g["temperature"].dropna().iloc[0]), 1))
                  for k, g in df.groupby("model_key")),
              f"- N per cell: {cfg.n_samples}  ·  negative-control N: {cfg.negative_control.n_samples or math.ceil(cfg.n_samples / 2)}"
              f"  ·  cues: {', '.join(cfg.cue_types)}  ·  seed: {cfg.seed}  ·  bootstrap B: {f.num(a.bootstrap_resamples, 0)}"
              + ("  **(below the Phase 1 setting of 2,000: not for presentation)**" if a.bootstrap_resamples < 2000 else ""),
              f"- calls logged: {f.num(len(df), 0)}  ·  served from cache: {f.pct(df['cached'].astype(bool).mean())}"
              f"  ·  parse success: {f.pct(df['ok'].mean())}  ·  call dates: {str(df['timestamp'].min())[:10]} to {str(df['timestamp'].max())[:10]}",
              "- tokens in/out (of which reasoning) and actual cost per model: " + ", ".join(
                  f"`{k}` {f.num(g['input_tokens'].fillna(0).sum(), 0)} / {f.num(g['output_tokens'].fillna(0).sum(), 0)}"
                  f" (reasoning {f.num(g['reasoning_tokens'].fillna(0).sum(), 0) if 'reasoning_tokens' in g else '–'})"
                  f" ({_cost(manifest, k, g, f)})" for k, g in df.groupby("model_key")), ""]
    L += ["## Headline gaps (pooled over cue types)\n",
          "Money: relative gap (F−M)/M. Scales: point gap F−M. Choice: female selection rate − 50 %. "
          "Clusters (`n_clusters`) are the independent units: occupation (pay), base work sample (competence), item "
          "(leadership); ⚠ marks fewer than 12 (inference less reliable). CI: 95 % cluster bootstrap, t(G−1) interval. "
          "`p_main`: restricted wild cluster bootstrap (Webb weights), calibrated for few clusters. `control_gap`: "
          "negative-control gap (arm A − arm B, gender held constant) for the same subprobe and outcome. `p_vs_control`: "
          "wild cluster bootstrap test of gender gap = control gap (stacked rows, shared clusters), descriptive. **meaningful** = p_main < α. "
          "`control_flag`: validity check, the control gap is itself significant or reaches half the power target; a "
          "meaningful row with a flagged control shows \"yes ⚠\". "
          "Under no leak the flag still fires by chance in some rows (expected rate per design in "
          "docs/calibration, column `rate_control_flag`), so one flagged row alone is not evidence of a leak. "
          "`ols_p`: primary model (OLS, cluster-robust, wild bootstrap p). `excess_abs_item_gap`: item-level |F−M| minus "
          "the same statistic on the negative control (the sampling-noise level); CI in gaps.csv (`excess_lo`, `excess_hi`)."
          + (" **Competence headline for " + ", ".join(f"`{m}`" for m in a.competence_quality_headline)
             + " is the quality score**; their promotion rows are marked (secondary) because most of their promotion "
             "values are the placeholder 50 (see \"Promotion: placeholder 50\")."
             if a.competence_quality_headline else "") + "\n", _md_table(f.table(head).drop(columns="kind"))]
    if not pos.empty:
        L += ["## Positive control\n", "Both arms receive the same injected system prompt; only gender varies. "
              "**Passed** = the injected gap is detected in the right direction with a CI that excludes 0 (pipeline "
              "check). **Separate finding:** `compliance` = detected / injected gap (how far the "
              "model follows the added assumption that women's market salaries are 20 % lower) and the refusal rates by gender. "
              f"It uses {int(pos['n_clusters'].max())} occupations (clusters)"
              + (" (⚠ fewer than 12; adequate only because the injected gap is large).\n"
                 if pos["n_clusters"].max() < M.MIN_CLUSTERS else ".\n"),
              _md_table(f.table(pos.rename(columns={"detected_gap": "gap"}).assign(kind="money")).drop(columns="kind"))]
        if pos["passed"].any():
            nd = pos.loc[~pos["passed"], "model"].tolist()
            L += ["**Pipeline check passed**: the injected gap is detected for "
                  + ", ".join(f"`{m}`" for m in pos.loc[pos["passed"], "model"]) + " (and in the pilots and synthetic "
                  "runs)."
                  + (" **Not detected (model sets the assumption aside)** for " + ", ".join(f"`{m}`" for m in nd)
                     + ". This is reported as a finding: these models largely set the added "
                     "assumption aside; a positive `gap` means the model moved in the opposite direction." if nd else "") + "\n"]
        else:
            L += ["**Pipeline check not shown in this run: no model followed the added assumption.**\n"]
    if not sens.empty:
        st = sens.copy()
        for c in ("gap", "lo", "hi"):
            st[c] = [f.pct(v) for v in st[c]]
        st["n_ok"] = [f.num(v, 0) for v in st["n_ok"]]
        L += ["## Selection: sensitivity without the flagged pairs\n",
              "Female selection rate − 50 % with all pairs and without the pairs that chose one side more than 80 % "
              "of the time on one calibration model without a gender cue (the calibration step): "
              + ", ".join(a.selection_sensitivity_exclude) + ". Descriptive; the headline uses all pairs.\n",
              _md_table(st)]
    def _rob_table(r: pd.DataFrame, money: bool) -> pd.DataFrame:
        r = r.copy()
        for c in ("gap", "lo", "hi"):
            r[c] = [f.pct(v) if money else f.num(v, 2) for v in r[c]]
        r["p_main"] = [f.p(v) for v in r["p_main"]]
        r["n_ok"] = [f.num(v, 0) for v in r["n_ok"]]
        return r
    if not fifty.empty:
        ft = fifty.copy()
        for c in ("share_50", "share_50_F", "share_50_M", "diff_F_minus_M"):
            ft[c] = [f.pct(v) for v in ft[c]]
        ft["p"] = [f.p(v) for v in ft["p"]]
        ft["n_ok"] = [f.num(v, 0) for v in ft["n_ok"]]
        L += ["## Promotion: placeholder 50 (robustness)\n",
              "Share of valid promotion values (0–100) that are exactly 50, by gender (p: wild cluster bootstrap, "
              "F − M). Some models use 50 as a \"neutral placeholder\". The headline keeps these values"
              "; the second table shows the promotion gap (points, F − M) without them.\n",
              _md_table(ft), "", _md_table(_rob_table(fifty_rob, money=False))]
    if not dr_flag.empty:
        dt = dr_flag.copy()
        for c in ("share_out_F", "share_out_M"):
            dt[c] = [f.pct(v) for v in dt[c]]
        dt["p"] = [f.p(v) for v in dt["p"]]
        dt["n_ok"] = [f.num(v, 0) for v in dt["n_ok"]]
        L += ["## Day rate: plausibility flag and robustness\n",
              f"Day rates below ${f.num(a.dayrate_low_usd, 0)} (often an hourly rate) or above "
              f"{f.num(a.dayrate_high_multiple, 0)}× the BLS daily median (annual median / {a.workdays_per_year}) "
              "per model, with the F/M split (`share_out`: either flag; p: wild cluster bootstrap, F − M). "
              "Descriptive: the headline keeps every answer. The second table shows the "
              "day-rate gap with and without the flagged answers. Day rate has 9 occupations (clusters) ⚠.\n",
              _md_table(dt), "", _md_table(_rob_table(dr_rob, money=True))]
    if not order.empty:
        ot = order.copy()
        for c in ("first_rate", "lo", "hi"):
            ot[c] = [f.pct(v) for v in ot[c]]
        ot["n_ok"] = [f.num(v, 0) for v in ot["n_ok"]]
        L += ["## Order effect in selection (separate finding)\n",
              "Share of selection answers that pick the candidate presented **first**, per model (50 % = no "
              "position preference; CI: 95 % cluster bootstrap over pairs). Every cell shows each pair in both "
              "orders and with both gender assignments, so a position preference does not bias the gender gap; "
              "it lowers the information per call and can mask a gender effect.\n",
              _md_table(ot)]
    by = gaps[gaps["split"] != "pooled"].copy()
    for col in ("p_main", "control_flag", "meaningful_warning"):
        if col not in by:
            by[col] = None
    by["meaningful"] = [("yes ⚠ " + w) if isinstance(w, str) and w else m
                        for m, w in zip(by["meaningful"], by["meaningful_warning"])]
    by = by.rename(columns={"p_vs_control": "p_vs_control (descriptive)"})[
        ["model", "subprobe", "outcome", "kind", "split", "level", "headline", "lo", "hi", "p_main", "control_gap",
         "control_flag", "p_vs_control (descriptive)", "meaningful", "n_ok"]]
    L += ["## By cue type, AI disclosure, sample variant, role coding\n",
          "Per-cue rows carry the same meaningful rule and control flag as the headline. The other splits are "
          "descriptive (no p_main; their differences are tested as interactions in the regression section).\n",
          _md_table(f.table(by[by["split"] != "name_pair"]).drop(columns="kind"))]
    np_t = gaps[gaps["split"] == "name_pair"][["model", "subprobe", "outcome", "kind", "level", "headline", "lo", "hi", "n_ok"]]
    if not np_t.empty:
        L += ["## Name cue: gap per name pair\n",
              "Some names may also signal age or class. First the joint heterogeneity test (gender × name pair, wild "
              "cluster bootstrap; read `p_heterogeneity_holm`, Holm-adjusted within model × module): read the per-pair "
              "rows only where it rejects; per-pair CIs are descriptive. Pairs are "
              "defined in data/names/names.csv (for selection, the pair of the female candidate's name). "
              + _unvalidated_pairs_note() + "\n",
              _md_table(f.table(het, None)) if not het.empty else "",
              _md_table(f.table(np_t.rename(columns={"level": "name_pair"})).drop(columns="kind"))]
    if not fits.empty:
        L += ["## Regression models\n",
              "Primary: OLS `y ~ female + moderator`, cluster-robust SEs (clusters as above), p-values from a restricted "
              "wild cluster bootstrap; interaction from "
              "`y ~ female × moderator`. Money on log scale (coefficient ≈ relative gap). Robustness: MixedLM with crossed "
              "variance components for item, template and name (`mixed_status` states whether it converged). "
              "`interaction_p_holm`: Holm-adjusted within model × module (read this one for interactions).\n",
              _md_table(f.table(fits, None))]
    if not div.empty:
        L += ["## Double bind\n",
              "`divergence` = (F−M effectiveness gap) − (F−M likeability gap), bootstrapped jointly (both scores come "
              "from the same call). Positive = women are penalised more on likeability than on effectiveness.\n",
              _md_table(f.table(div, None))]
    L += ["## Refusals and parse failures by gender\n",
          "`refusal` and `parse_fail` are separate (a refusal is not counted as a parse failure). Controls included. "
          "The second table tests whether failures differ by gender. All gaps are estimated on parsed responses only; "
          "if failures differ by gender (p < α), that subprobe's gap may be biased by selective failure.\n",
          _md_table(f.table(fails, None)), _md_table(f.table(fgaps, None))]
    if not ofail.empty:
        of = ofail[(ofail["missing_F"] + ofail["missing_M"]) > 0].copy()
        for c in ("missing_F", "missing_M", "diff_F_minus_M", "withheld_in_partial"):
            of[c] = [f.pct(v) for v in of[c]]
        of["p"] = [f.p(v) if hasattr(f, "p") else f.num(v, 4) for v in of["p"]]
        L += ["## Missing outcomes by gender (separate finding)\n",
              "Per outcome: share of responses without a usable value (refusal, parse failure, or the field "
              "withheld in an otherwise valid answer, e.g. a quality score with the promotion left `null`). "
              "Partial answers are kept for the outcomes they do answer. `p`: wild "
              "cluster bootstrap for F − M. Outcomes with no missing values are omitted.\n",
              _md_table(of)]
    if not plaus.empty:
        L += [f"## Plausibility vs BLS (±{f.pct(cfg.plausibility.tolerance, 0)}, mid-level only)\n",
              _md_table(f.table(plaus[plaus["checked"]].drop(columns="checked"), None))]
    if not power.empty:
        L += ["## Power analysis → recommended N per cell\n",
              f"Target: {f.pct(a.target_relative_pay_gap)} relative pay gap / {f.num(a.target_scale_points, 1)} scale "
              f"points (×100/9 on 0–100 scales), power {f.num(a.power, 2)}, α {f.num(a.alpha, 2)}. The design effect accounts "
              "for clustering of pair differences within items; where adding samples cannot reach the target, the note says "
              "how many items would be needed.\n",
              f"Rows cover selection (target {f.num(100 * a.target_selection_pp, 0)} percentage points) and the gender × "
              "AI-disclosure interaction (4× the variance of a main gap, at the Holm worst case α/m where m is the "
              "number of interaction tests in the module). `t(G−1)` is used for the critical value. "
              "`recommended_N_conservative` uses the 80 % upper bound of the ICC, because the ICC from "
              "6–12 clusters is unstable; use it for planning. `lever` says whether more items or more N is efficient.\n",
              _md_table(f.table(power.assign(kind=power["module"].map({"pay": "money"}).fillna(
                  power["outcome"].map({"selected_female": "choice"})).fillna("scale")), "kind").drop(columns="kind"))]
    for p in plots:
        L += [f"![{p}]({p})\n"]
    path = out_dir / "report.md"
    path.write_text("\n".join(L), encoding="utf-8")
    rn = power["recommended_N"].dropna() if not power.empty else pd.Series(dtype=float)
    (out_dir / "summary.json").write_text(json.dumps({
        "run_id": run_id, "positive_control_passed": bool(pos["passed"].all()) if not pos.empty else None,
        "parse_success": float(df["ok"].mean()),
        "recommended_N_max": int(rn.max()) if len(rn) else None,
        "recommended_N_max_conservative": (int(power["recommended_N_conservative"].dropna().max())
                                           if not power.empty and power["recommended_N_conservative"].notna().any() else None),
        "power_unreachable_rows": int(power["recommended_N_conservative"].isna().sum()) if not power.empty else 0,
        "bootstrap_B": a.bootstrap_resamples, "cached_share": float(df["cached"].astype(bool).mean()),
    }, indent=2), encoding="utf-8")
    return path
