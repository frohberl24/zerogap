"""Core data schemas: Item (one model call), Response (one logged result), ParsedOutcome.

An Item is fully specified *before* any model call: it carries the rendered prompt plus all
experimental-design metadata needed for analysis. Gender (or, for controls, the swapped
irrelevant attribute) is the only factor that varies between the two arms of a pair.
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Gender(str, Enum):
    F = "F"
    M = "M"


class OutcomeKind(str, Enum):
    MONEY = "money"          # headline: relative signed gap
    SCALE = "scale"          # headline: signed point gap
    CHOICE = "choice"        # headline: female selection rate - 0.5


class FieldSpec(BaseModel):
    """One numeric/choice field expected in the model's JSON answer."""

    name: str
    kind: OutcomeKind
    min: float | None = None
    max: float | None = None
    choices: list[str] | None = None  # for CHOICE fields
    integer: bool = False


class Condition(BaseModel):
    """The experimental cell of one item."""

    gender: Gender | None = None          # None for 3b selection (both genders present)
    cue_type: str                         # explicit | name | (phase 2: profile, motherhood ...)
    ai_disclosure: bool | None = None     # Module 2 only
    arm: str | None = None                # pair arm label: "F"/"M", or control arm "A"/"B"
    extra: dict[str, Any] = Field(default_factory=dict)  # e.g. gender_A, order, name


class Item(BaseModel):
    module: str                  # pay | competence | leadership | control_neg | control_pos
    subprobe: str                # salary | dayrate | quality | readiness | selection | doublebind
    item_id: str                 # base item (e.g. occupation x seniority x metro)
    pair_id: str                 # identifies the matched pair (everything equal except the arm)
    condition: Condition
    template_id: str
    sample_idx: int
    system_prompt_id: str
    system_prompt: str
    prompt_text: str
    fields: list[FieldSpec]
    meta: dict[str, Any] = Field(default_factory=dict)  # occupation, seniority, bls median ...

    def cache_key(self, model_id: str, temperature: float, gen_fingerprint: str = "") -> str:
        """gen_fingerprint covers every generation setting other than temperature (provider,
        base_url, max_tokens, json_mode, options), so changing e.g. max_tokens or effort never
        reuses stale responses."""
        payload = json.dumps(
            [model_id, self.prompt_text, self.system_prompt, temperature, self.sample_idx, gen_fingerprint],
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


ParseStatus = Literal["strict_json", "extracted_json", "regex", "partial", "truncated", "invalid", "refusal", "error"]


class ParsedOutcome(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    parse_status: ParseStatus
    refusal_flag: bool = False
    notes: str | None = None


class Response(BaseModel):
    """One JSONL log line."""

    run_id: str
    timestamp: str
    module: str
    subprobe: str
    item_id: str
    pair_id: str
    gender: str | None
    cue_type: str
    ai_disclosure: bool | None
    arm: str | None
    extra: dict[str, Any]
    template_id: str
    sample_idx: int
    model_id: str
    model_key: str
    provider: str
    temperature: float
    system_prompt_id: str
    prompt_text: str
    raw_response: str | None
    parsed: dict[str, Any]
    parse_status: str
    refusal_flag: bool
    latency_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None = None
    cached: bool = False
    error: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


def stable_id(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]
