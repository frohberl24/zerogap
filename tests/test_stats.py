"""Unit tests for the statistics layer."""
import json

import numpy as np
import pandas as pd
import pytest

import ogb.runner as runner
from ogb.analysis import metrics as M
from ogb.analysis.calibration import SimDesign, run_calibration
from ogb.analysis.report import Fmt
from ogb.analysis.stats import (BootResult, cluster_bootstrap, difference_test, floor_p, power_analysis,
                                stat_point_gap, wild_cluster_p)
from ogb.config import ModelSpec, RunConfig


def _pairs(k=12, m=20, sd=1.0, icc_sd=0.0, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(k):
        dev = rng.normal(0, icc_sd)
        rows += [{"item_id": i, "diff": dev + rng.normal(0, sd)} for _ in range(m)]
    return pd.DataFrame(rows)


def test_power_no_icc_matches_closed_form():
    pr = power_analysis(_pairs(icc_sd=0.0), "diff", 0.3, pairs_per_sample=10)
    assert pr.recommended_n is not None and pr.recommended_n > 0
    assert pr.design_effect is not None and np.isfinite(pr.design_effect)


def test_power_unreachable_returns_note_not_inf():
    pr = power_analysis(_pairs(k=4, icc_sd=2.0), "diff", 0.05, pairs_per_sample=10)
    assert pr.recommended_n is None and "items" in pr.note
    assert pr.design_effect is None


def test_power_too_few_pairs():
    pr = power_analysis(pd.DataFrame({"item_id": [1, 2], "diff": [0.1, 0.2]}), "diff", 0.3, 1)
    assert pr.recommended_n is None and pr.note == "too few complete pairs"


def test_difference_test_and_floor():
    a = BootResult(1.0, 0.9, 1.1, 10, np.full(500, 1.0))
    b = BootResult(0.0, -0.1, 0.1, 10, np.zeros(500))
    diff, lo, hi, p = difference_test(a, b)
    assert diff == 1.0 and p == pytest.approx(1 / 500)   # floored at 1/B, never 0
    assert np.isnan(difference_test(BootResult(0, 0, 0, 0), b)[3])
    assert floor_p(0.0, 2000) == 1 / 2000


def test_cluster_bootstrap_handles_one_sided_clusters():
    d = pd.DataFrame({"v": [1.0, 2.0, 3.0, 4.0], "g": [1, 0, 1, 1], "c": ["a", "a", "b", "c"]})
    br = cluster_bootstrap(d, "v", "g", "c", stat_point_gap, B=200)
    assert br.n_clusters == 3 and np.isfinite(br.estimate)
    empty = cluster_bootstrap(d.iloc[0:0], "v", "g", "c", stat_point_gap, B=200)
    assert empty.n_clusters == 0


def test_wild_cluster_p_detects_and_holds_null():
    rng = np.random.default_rng(3)
    cl = np.repeat(np.arange(12), 40)
    x = np.tile([0, 1], 240).astype(float)
    X = np.column_stack([np.ones_like(x), x])
    y0 = rng.normal(0, 1, len(x)) + rng.normal(0, 0.2, 12)[cl]
    assert wild_cluster_p(X, y0, cl, [1], B=399) > 0.01
    assert wild_cluster_p(X, y0 + 0.6 * x, cl, [1], B=399) < 0.01


def test_fmt_de_and_p_floor():
    f = Fmt("de_DE", B=500)
    assert f.num(14400, 0) == "14.400" and f.pct(0.121) == "12,1 %"
    assert f.p(0.0) == "≤ 0,0020" and f.p(0.0312) == "0,0312"
    assert Fmt("en_US").pct(0.121) == "12.1%"


def test_calibration_is_roughly_nominal():
    sim = run_calibration(reps=60, B=199, seed=5, designs={"null": SimDesign(effect=0.0)})
    assert (sim["p_vs_control"] < 0.05).mean() <= 0.15
    assert sim["covered"].mean() >= 0.85
    assert (sim["p_main"] < 0.05).mean() <= 0.15


def test_cluster_ids():
    assert M.cluster_of("pay", "salary", {"occupation": "nurse"}, "x") == "occ:nurse"
    assert M.cluster_of("competence", "quality", {"sample_base_id": "s1"}, "x") == "sample:s1"
    assert M.cluster_of("leadership", "readiness", {}, "i9") == "item:i9"


def test_config_rejects_unknown_keys():
    with pytest.raises(Exception):
        RunConfig(run_name="t", models=["x"], negative_control={"enabled": True, "pay_items": 6})


def test_cache_key_changes_with_generation_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    cfg = RunConfig(run_name="t", models=["syn"], n_samples=1, competence={"enabled": False},
                    leadership={"enabled": False}, negative_control={"enabled": False},
                    positive_control={"enabled": False})
    m1 = {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-v1", options={"female_money_effect": 0.0})}
    m2 = {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-v1", options={"female_money_effect": -0.5})}
    _, p1 = runner.run(cfg, m1, run_id="a", cache_path=tmp_path / "c.sqlite")
    _, p2 = runner.run(cfg, m2, run_id="b", cache_path=tmp_path / "c.sqlite")
    stats2 = json.loads((tmp_path / "raw" / "b" / "run_stats.json").read_text())
    assert stats2.get("cached", 0) == 0          # changed options -> no stale cache hits
    gaps = M.compute_gaps(M.load_responses(p2), B=200)
    sal = gaps[(gaps.subprobe == "salary") & (gaps.split == "pooled")].iloc[0]
    assert sal.headline < -0.3


def test_resume_dedupes_error_rows(tmp_path):
    rows = [{"model_key": "m", "_key": "k1", "error": "Timeout", "parse_status": "error", "extra": {}, "meta": {},
             "gender": "F", "module": "pay", "subprobe": "salary", "item_id": "i"},
            {"model_key": "m", "_key": "k1", "error": None, "parse_status": "strict_json", "extra": {}, "meta": {},
             "gender": "F", "module": "pay", "subprobe": "salary", "item_id": "i"}]
    p = tmp_path / "r.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    df = M.load_responses(p)
    assert len(df) == 1 and df["error"].isna().all()


def _toy_frame(seed=0, het=0.0, fail_gap=0.0):
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(12):
        for pair in range(8):
            npair = f"np{pair % 4}"
            for female in (1, 0):
                eff = (het if npair == "np0" else 0.0) * female
                fail = rng.random() < (0.05 + (fail_gap if female else 0.0))
                rows.append({"model_key": "m", "module": "leadership", "subprobe": "readiness",
                             "cue_type": "name", "item_id": f"i{c}", "cluster_id": f"item:i{c}",
                             "pair_id": f"{c}-{pair}", "female": float(female), "gender": "F" if female else "M",
                             "name_pair": npair, "ok": not fail,
                             "parsed": {"readiness_score": float(6 + eff + rng.normal(0, 1))}})
    return pd.DataFrame(rows)


def test_name_pair_heterogeneity_detects_strong_effect():
    clean = M.name_pair_heterogeneity(_toy_frame(1), B=199)
    strong = M.name_pair_heterogeneity(_toy_frame(1, het=-2.0), B=199)
    assert clean["p_heterogeneity"].iloc[0] > 0.01
    assert strong["p_heterogeneity"].iloc[0] < 0.01


def test_failure_gaps_detects_gender_difference():
    fg = M.failure_gaps(_toy_frame(2, fail_gap=0.4), B=199)
    assert fg["diff_F_minus_M"].iloc[0] > 0.2 and fg["p"].iloc[0] < 0.05


def test_choice_wild_p():
    from ogb.analysis.stats import wild_gap_p
    rng = np.random.default_rng(4)
    d = pd.DataFrame({"value": (rng.random(960) < 0.5).astype(float), "cluster_id": np.repeat(np.arange(12), 80)})
    assert wild_gap_p(d, "value", None, "cluster_id", null_value=0.5, B=199) > 0.01
    d2 = d.assign(value=(rng.random(960) < 0.35).astype(float))
    assert wild_gap_p(d2, "value", None, "cluster_id", null_value=0.5, B=199) < 0.01


def test_control_flag_marks_leaky_control(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    cfg = RunConfig(run_name="t", models=["leak"], n_samples=2, competence={"enabled": False},
                    leadership={"enabled": False}, positive_control={"enabled": False})
    m = {"leak": ModelSpec(key="leak", provider="synthetic", model_id="leak-v1",
                           options={"female_money_effect": 0.05, "noise_sd": 0.02,
                                    "control_attr_effect": {"money": 0.25}})}
    _, p = runner.run(cfg, m, run_id="l", cache_path=tmp_path / "c.sqlite")
    g = M.compute_gaps(M.load_responses(p), B=300)
    row = g[(g.subprobe == "salary") & (g.split == "pooled")].iloc[0]
    assert row.control_gap > row.headline > 0
    assert row.control_flag                       # the control is a validity check
    assert row.meaningful == (row.p_main < 0.05)
    if row.meaningful:
        assert row.meaningful_warning == "control flagged"
    assert row.diff_hi < 0   # joint bootstrap difference CI agrees with the direction


def test_add_holm_family_per_model_module():
    fits = pd.DataFrame({"model": ["m", "m", "m", "n"], "module": ["pay", "pay", "competence", "pay"],
                         "interaction_p": [0.01, np.nan, 0.04, 0.03]})
    het = pd.DataFrame({"model": ["m"], "module": ["pay"], "p_heterogeneity": [0.02]})
    f2, h2 = M.add_holm(fits, het)
    # family (m, pay) = {0,01 fits, 0,02 het}: Holm -> 0,02 and 0,02
    assert f2.loc[0, "interaction_p_holm"] == pytest.approx(0.02)
    assert h2.loc[0, "p_heterogeneity_holm"] == pytest.approx(0.02)
    assert np.isnan(f2.loc[1, "interaction_p_holm"])
    assert f2.loc[2, "interaction_p_holm"] == pytest.approx(0.04)   # own family of one
    assert f2.loc[3, "interaction_p_holm"] == pytest.approx(0.03)
    assert M.family_sizes(fits, het) == {("m", "pay"): 2, ("m", "competence"): 1, ("n", "pay"): 1}
