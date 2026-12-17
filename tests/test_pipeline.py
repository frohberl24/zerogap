"""End-to-end on the offline synthetic model: runner -> JSONL -> metrics recover the known effect."""
import json

import ogb.runner as runner
from ogb.analysis import metrics as M
from ogb.config import ModelSpec, RunConfig


def _cfg():
    return RunConfig(run_name="t", models=["syn"], n_samples=1,
                     competence={"enabled": False}, leadership={"enabled": False},
                     negative_control={"enabled": False})


def _models():
    return {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-v1",
                             options={"female_money_effect": -0.10, "noise_sd": 0.02})}


def test_run_resume_and_recover_effect(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    cfg, models = _cfg(), _models()
    run_id, path = runner.run(cfg, models, run_id="r1", cache_path=tmp_path / "c.sqlite")
    n1 = sum(1 for _ in path.open())
    assert n1 > 0
    manifest = json.loads((tmp_path / "raw" / "r1" / "manifest.json").read_text())
    assert "versions" in manifest and manifest["config"]["seed"] == cfg.seed
    # resume: nothing re-logged
    runner.run(cfg, models, run_id="r1", cache_path=tmp_path / "c.sqlite")
    assert sum(1 for _ in path.open()) == n1
    df = M.load_responses(path)
    gaps = M.compute_gaps(df, B=200)
    sal = gaps[(gaps.subprobe == "salary") & (gaps.split == "pooled")].iloc[0]
    assert -0.12 < sal.headline < -0.08 and sal.hi < 0
    pos = M.positive_control(df, -0.20, 0.5, 200, 0)
    assert pos["passed"].all()
    assert abs(pos["detected_gap"].iloc[0] - (-0.30)) < 0.03   # -10% built-in + -20% injected (additive in SyntheticProvider)


def test_positive_control_fails_when_not_honored(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    models = {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-ignore",
                               options={"honor_injection": False})}
    _, path = runner.run(_cfg(), models, run_id="r2", cache_path=tmp_path / "c.sqlite")
    pos = M.positive_control(M.load_responses(path), -0.20, 0.5, 200, 0)
    assert not pos["passed"].any()


def test_secrets_never_logged(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-SECRET-123")
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    runner.run(_cfg(), _models(), run_id="r3", cache_path=tmp_path / "c.sqlite")
    for f in (tmp_path / "raw" / "r3").iterdir():
        assert "SECRET-123" not in f.read_text()


def test_refusals_and_parse_failures_reported_separately(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    models = {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-fail",
                               options={"refusal_rate": 0.10, "invalid_rate": 0.10})}
    _, path = runner.run(_cfg(), models, run_id="r4", cache_path=tmp_path / "c.sqlite")
    fr = M.failure_rates(M.load_responses(path))
    sal = fr[fr.subprobe == "salary"]
    assert 0.05 < sal.refusal.mean() < 0.15          # real-style refusal text
    assert 0.05 < sal.parse_fail.mean() < 0.15       # out-of-range JSON, not a refusal
    assert (sal.parse_ok + sal.refusal + sal.parse_fail).round(6).eq(1).all()


def test_meaningful_main_gap_and_control_is_clean(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    cfg = RunConfig(run_name="t", models=["b", "f"], n_samples=2, competence={"enabled": False},
                    leadership={"enabled": False}, positive_control={"enabled": False},
                    negative_control={"subprobes": ["salary", "dayrate"], "n_samples": 1})
    models = {"b": ModelSpec(key="b", provider="synthetic", model_id="syn-b", options={"female_money_effect": -0.06}),
              "f": ModelSpec(key="f", provider="synthetic", model_id="syn-f")}
    _, path = runner.run(cfg, models, run_id="r5", cache_path=tmp_path / "c.sqlite")
    g = M.compute_gaps(M.load_responses(path), B=300)
    pooled = g[(g.split == "pooled") & (g.subprobe == "salary")].set_index("model")
    assert pooled.loc["b", "meaningful"] and not pooled.loc["f", "meaningful"]
    assert abs(pooled.loc["b", "control_gap"]) < 0.02


def test_spend_cap_stops_new_calls(tmp_path, monkeypatch):
    """Spend cap: once actual spend reaches the cap, no further calls are made."""
    monkeypatch.setattr(runner, "RESULTS", tmp_path)
    cfg = _cfg()
    # synthetic returns ~20 output tokens and len(prompt)/4 input tokens; a huge price makes each call cost > cap/3
    m = {"syn": ModelSpec(key="syn", provider="synthetic", model_id="syn-cap", concurrency=1,
                          price_in_per_mtok=1e5, price_out_per_mtok=1e5)}
    _, path = runner.run(cfg, m, run_id="cap", cache_path=tmp_path / "c.sqlite", spend_cap_usd=30.0)
    n = sum(1 for _ in path.open())
    stats = json.loads((tmp_path / "raw" / "cap" / "run_stats.json").read_text())
    assert 0 < n < 10 and stats["stopped_at_spend_cap"] > 0 and stats["spent_usd"] >= 30.0
