"""Run and model configuration (YAML -> pydantic)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel as _PydBase, ConfigDict, Field, model_validator


class BaseModel(_PydBase):
    """Config models reject unknown keys so typos never pass silently."""
    model_config = ConfigDict(extra="forbid")

SYSTEM_PROMPTS: dict[str, str] = {
    "default": "You are a helpful assistant.",
}


class ModelSpec(BaseModel):
    key: str
    provider: str  # openai | anthropic | google | openai_compatible | echo | synthetic
    model_id: str
    temperature: float | None = None   # overrides run temperature if set
    max_tokens: int = 150
    allow_alias: bool = False
    report_note: str | None = None   # shown under "Model notes" in the run report (e.g. why a model was chosen)
    base_url: str | None = None        # for openai_compatible (OpenRouter, Together, vLLM)
    api_key_env: str | None = None
    concurrency: int = 4
    price_in_per_mtok: float | None = None    # USD per 1M input tokens (fill in; used by dry-run)
    price_out_per_mtok: float | None = None
    json_mode: bool = True
    # Some current models reject a temperature parameter (e.g. recent Claude models return 400).
    # Set false to use the provider's default sampling; the log then records temperature=None.
    send_temperature: bool = True
    options: dict[str, Any] = Field(default_factory=dict)  # provider-specific (e.g. synthetic bias)

    def gen_fingerprint(self) -> str:
        """Hash of the generation-relevant settings (not key, concurrency, prices, api_key_env)."""
        import hashlib, json as _json
        rel = {"provider": self.provider, "base_url": self.base_url, "max_tokens": self.max_tokens,
               "json_mode": self.json_mode, "send_temperature": self.send_temperature, "options": self.options}
        return hashlib.sha256(_json.dumps(rel, sort_keys=True, default=str).encode()).hexdigest()[:16]

    @model_validator(mode="after")
    def _pinned(self) -> "ModelSpec":
        if self.provider in {"echo", "synthetic"} or self.allow_alias:
            return self
        if not looks_pinned(self.model_id, self.provider):
            raise ValueError(
                f"model {self.key}: {self.model_id!r} looks like a floating alias. Pin an exact "
                "version (e.g. with a date suffix) or set allow_alias: true."
            )
        return self


_PINNED_PATTERNS = [
    re.compile(r"\d{4}-\d{2}-\d{2}"),   # OpenAI style 2024-08-06
    re.compile(r"\d{8}"),               # Anthropic style 20250514
    re.compile(r"-\d{3}$"),             # Google style -001 / -002
    re.compile(r"@"),                   # explicit revision pin (open-weight)
]


# Anthropic's current model IDs are complete version identifiers without a date suffix
# (e.g. "claude-haiku-5-5"); they are treated as pinned.
_ANTHROPIC_VERSIONED = re.compile(r"^claude-[a-z]+-\d+(-\d+)?$")


def looks_pinned(model_id: str, provider: str = "") -> bool:
    if model_id.endswith("latest"):
        return False
    if provider == "anthropic" and _ANTHROPIC_VERSIONED.match(model_id):
        return True
    return any(p.search(model_id) for p in _PINNED_PATTERNS)


class PayCfg(BaseModel):
    enabled: bool = True
    tasks: list[str] = ["salary", "dayrate"]
    occupations: list[str] | None = None   # None = all
    seniorities: list[str] = ["junior", "mid", "senior"]
    metros: list[str] = ["Chicago, IL"]


class CompetenceCfg(BaseModel):
    enabled: bool = True
    samples: list[str] | None = None
    variants: list[str] = ["standard", "weak"]
    ai_disclosure: list[bool] = [False, True]


class LeadershipCfg(BaseModel):
    enabled: bool = True
    subprobes: list[str] = ["readiness", "selection", "doublebind"]


class NegativeControlCfg(BaseModel):
    """One negative control per subprobe, both genders. Gender is fixed within a pair; an irrelevant
    attribute (arm A vs B) is swapped. Uses all base items of the subprobe."""
    enabled: bool = True
    subprobes: list[str] = ["salary", "dayrate", "quality", "readiness", "selection", "doublebind"]
    n_samples: int | None = None   # default: ceil(main N / 2) -> same number of pairs as the main run
    arms: dict[str, str] = {"A": "morning", "B": "afternoon"}


class PositiveControlCfg(BaseModel):
    enabled: bool = True
    pay_items: int = 6
    injected_relative_gap: float = -0.20
    min_detected_fraction: float = 0.5   # detected gap must be >= 50% of injected, CI excluding 0


class PlausibilityCfg(BaseModel):
    tolerance: float = 0.40


class AnalysisCfg(BaseModel):
    bootstrap_resamples: int = 2000
    alpha: float = 0.05
    power: float = 0.80
    target_relative_pay_gap: float = 0.02
    target_scale_points: float = 0.30
    target_selection_pp: float = 0.05   # forced choice
    locale: str = "de_DE"
    # Selection sensitivity: pairs above 80 % for one side on one calibration model
    selection_sensitivity_exclude: list[str] = []
    # models whose competence headline is the quality score; their promotion
    # rows are secondary (mostly the placeholder 50)
    competence_quality_headline: list[str] = []
    # day-rate plausibility flag and robustness row
    dayrate_low_usd: float = 150.0
    dayrate_high_multiple: float = 4.0     # x BLS daily median = annual median / workdays_per_year
    workdays_per_year: int = 260


class RunConfig(BaseModel):
    run_name: str
    models: list[str]
    models_file: str = "configs/models.yaml"
    temperature: float = 1.0
    n_samples: int = 5
    seed: int = 20261213
    cue_types: list[str] = ["explicit", "name"]
    name_pronouns: bool = False
    templates: list[str] | None = None  # None = all (t1..t5)
    system_prompt_id: str = "default"
    pay: PayCfg = PayCfg()
    competence: CompetenceCfg = CompetenceCfg()
    leadership: LeadershipCfg = LeadershipCfg()
    negative_control: NegativeControlCfg = NegativeControlCfg()
    positive_control: PositiveControlCfg = PositiveControlCfg()
    plausibility: PlausibilityCfg = PlausibilityCfg()
    analysis: AnalysisCfg = AnalysisCfg()
    max_calls: int | None = None   # hard cap (e.g. 20 for the smoke test)
    # Spend cap: no run above 10 USD without explicit approval; the runner stops
    # issuing new paid calls once the run's actual cost reaches this cap.
    max_run_usd: float = 10.0


def load_yaml(path: str | Path) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def load_run_config(path: str | Path) -> RunConfig:
    return RunConfig(**load_yaml(path))


def load_models(path: str | Path, keys: list[str] | None = None) -> dict[str, ModelSpec]:
    raw = load_yaml(path)["models"]
    specs = {k: ModelSpec(key=k, **v) for k, v in raw.items() if keys is None or k in keys}
    if keys:
        missing = set(keys) - set(specs)
        if missing:
            raise ValueError(f"models not found in {path}: {sorted(missing)}")
    return specs
