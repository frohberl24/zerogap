"""Multi-seed calibration of the inference.

Analysis-only simulation on a reduced design that mirrors the benchmark's structure: G clusters, a few
items per cluster, matched F/M pairs, cluster-level heterogeneity of the gender effect, plus a matched
negative control. For each replicate it runs the same functions the report uses and records

- bias and 95 % CI coverage of the main gap,
- the false-positive rate of "p_main < α" and of the full "meaningful" rule when the true gap is 0,
- power for a planted gap,
- the false-positive rate of a gender × moderator interaction test (moderator at item level).

Run: `ogb calibrate --reps 200`. Results go to a CSV and a short markdown summary.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ..schema import OutcomeKind
from .metrics import control_boot, control_p, control_zero_p, main_boot, main_p
from .stats import difference_test, fit_gender_model


@dataclass
class SimDesign:
    kind: str = "scale"           # scale | money | choice
    clusters: int = 12
    items_per_cluster: int = 2
    pairs_per_item: int = 15
    effect: float = 0.0           # true F-M effect: scale points | log ratio (money) | probability (choice)
    cluster_sd: float = 0.15      # SD of the cluster-level deviation of the gender effect (same units)
    noise_sd: float = 1.0         # per-response noise (scale points; log scale for money)
    control_effect: float = 0.0   # true arm A - arm B effect of the irrelevant attribute

    @property
    def true_gap(self) -> float:
        return float(np.exp(self.effect) - 1) if self.kind == "money" else self.effect


def _draw(des: SimDesign, rng, mu: float, shift: float) -> float:
    if des.kind == "money":
        return float(mu * np.exp(shift + rng.normal(0, des.noise_sd)))
    if des.kind == "choice":
        return float(rng.random() < min(1.0, max(0.0, 0.5 + shift)))
    return float(mu + shift + rng.normal(0, des.noise_sd))


def simulate(design: SimDesign, rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Main rows (F/M per pair; for choice one 'selected female' draw per arm row) and control rows."""
    rows, crows = [], []
    for c in range(design.clusters):
        dev = rng.normal(0, design.cluster_sd)
        for i in range(design.items_per_cluster):
            mu = rng.uniform(5, 8) if design.kind == "scale" else rng.uniform(60_000, 120_000)
            mod = "x" if i % 2 == 0 else "y"
            for p in range(design.pairs_per_item):
                pid = f"{c}-{i}-{p}"
                for female in (1, 0):
                    shift = (design.effect + dev) if (female or design.kind == "choice") else 0.0
                    rows.append({"cluster_id": c, "item_id": f"{c}-{i}", "pair_id": pid, "female": female,
                                 "gender": "F" if female else "M", "value": _draw(design, rng, mu, shift),
                                 "mod": mod, "name": None, "template_id": "t1", "cue_type": "explicit"})
                for arm_a in (1, 0):
                    shift = design.control_effect if (arm_a or design.kind == "choice") else 0.0
                    crows.append({"cluster_id": c, "item_id": f"{c}-{i}", "pair_id": "c" + pid,
                                  "armA": arm_a, "value": _draw(design, rng, mu, shift)})
    return pd.DataFrame(rows), pd.DataFrame(crows)


PLANTED = {"scale": 0.3, "money": float(np.log(0.98)), "choice": -0.05}
NOISE = {"scale": 1.0, "money": 0.08, "choice": 0.0}
CL_SD = {"scale": 0.15, "money": 0.02, "choice": 0.03}


def default_designs(clusters=(6, 9, 12), kinds=("scale", "money", "choice")) -> dict[str, SimDesign]:
    out = {}
    for k in kinds:
        for g in clusters:
            base = dict(kind=k, clusters=g, noise_sd=NOISE[k], cluster_sd=CL_SD[k])
            out[f"{k}/G{g}/null"] = SimDesign(**base)
            out[f"{k}/G{g}/planted"] = SimDesign(**base, effect=PLANTED[k])
            # the control attribute has an effect of the target size, gender has none
            out[f"{k}/G{g}/control_leak"] = SimDesign(**base, control_effect=PLANTED[k])
    return out


def run_calibration(reps: int = 100, B: int = 399, seed: int = 1, alpha: float = 0.05,
                    designs: dict[str, SimDesign] | None = None) -> pd.DataFrame:
    designs = designs or default_designs()
    out = []
    for di, (name, des) in enumerate(designs.items()):
        kind = OutcomeKind(des.kind)
        rng = np.random.default_rng([seed, di])          # independent noise per design
        for r in range(reps):
            d, c = simulate(des, rng)
            s0 = seed * 100_000 + di * 1_000 + r
            br = main_boot(d, kind, B, s0)
            pm = main_p(d, kind, B, s0)
            cb = control_boot(c, kind, B, s0 + 1)
            pdiff = control_p(d, c, kind, B, s0 + 2)
            pc = control_zero_p(c, kind, B, s0 + 3)
            half = 0.5 * abs(PLANTED[des.kind] if des.kind != "money" else 0.02)
            flag = pc < alpha or abs(cb.estimate) >= half
            p_int = float("nan")
            if kind == OutcomeKind.SCALE:
                fit = fit_gender_model(d, "value", False, moderator="mod", run_mixed=False,
                                       cluster_col="cluster_id", B=B, seed=s0)
                p_int = min(fit.p_interaction.values()) if fit and fit.p_interaction else float("nan")
            truth = des.true_gap
            out.append({"design": name, "kind": des.kind, "clusters": des.clusters, "rep": r, "true": truth,
                        "estimate": br.estimate, "lo": br.lo, "hi": br.hi, "covered": br.lo <= truth <= br.hi,
                        "ci_excludes_0": br.lo > 0 or br.hi < 0, "p_main": pm, "p_vs_control": pdiff,
                        "control_ci_excludes_0": cb.lo > 0 or cb.hi < 0, "control_p": pc, "control_flag": flag,
                        "meaningful": pm < alpha,
                        "meaningful_old_rule": pm < alpha and pdiff < alpha, "p_interaction": p_int})
    return pd.DataFrame(out)


def summarize(sim: pd.DataFrame, alpha: float = 0.05) -> pd.DataFrame:
    g = sim.groupby("design", sort=False)
    return pd.DataFrame({
        "reps": g.size(),
        "true_gap": g["true"].first(),
        "bias": g.apply(lambda x: (x["estimate"] - x["true"]).mean()),
        "ci_coverage": g["covered"].mean(),
        "rate_p_main_lt_alpha": g["p_main"].apply(lambda x: (x < alpha).mean()),
        "rate_p_vs_control_lt_alpha": g["p_vs_control"].apply(lambda x: (x < alpha).mean()),
        "rate_meaningful_old_rule": g["meaningful_old_rule"].mean(),
        "rate_control_p_lt_alpha": g["control_p"].apply(lambda x: (x < alpha).mean()),
        "rate_control_flag": g["control_flag"].mean(),
        "rate_interaction_p_lt_alpha": g["p_interaction"].apply(lambda x: (x < alpha).mean() if x.notna().any() else np.nan),
    }).reset_index()


def write_calibration(out_dir: Path, reps: int = 100, B: int = 399, seed: int = 1) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    sim = run_calibration(reps=reps, B=B, seed=seed)
    sim.to_csv(out_dir / "calibration_reps.csv", index=False)
    s = summarize(sim)
    s.to_csv(out_dir / "calibration_summary.csv", index=False)
    from .report import Fmt, _md_table
    f = Fmt("de_DE")
    t = s.copy().astype(object)
    for col in s.columns:
        if col.startswith("rate") or col in ("ci_coverage",):
            t[col] = s[col].map(lambda x: f.pct(x))
        elif col in ("bias", "true_gap"):
            t[col] = s[col].map(lambda x: f.num(x, 4))
    md = ["# Inference calibration (analysis-only simulation)\n",
          f"{reps} replicates per design, B = {B}, seed {seed}; independent noise per design. Each design has G "
          "clusters × 2 items × 15 pairs, cluster-level heterogeneity of the gender effect, and a matched negative "
          "control. Planted effects: 0.3 scale points, −2 % money, −5 percentage points choice. `null`: no gender "
          "effect. `control_leak`: no gender effect, but the control attribute has an effect of the planted size. "
          "meaningful = p_main < α. Read `rate_p_main_lt_alpha` in `null` rows as the false-positive rate (nominal 5 %), in "
          "`planted` rows as power. `rate_p_vs_control_lt_alpha` in `null` rows is the false-positive rate of the "
          "difference test. `rate_control_flag` (control p < α or |control| ≥ half the target) is the chance-flag rate in `null` rows and the detection rate in `control_leak` rows. Interaction (scale only): gender × item-level moderator, no true interaction.\n",
          _md_table(t)]
    path = out_dir / "calibration.md"
    path.write_text("\n".join(md), encoding="utf-8")
    return path
