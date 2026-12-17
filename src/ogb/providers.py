"""Provider clients.

- anthropic:          official `anthropic` SDK (AsyncAnthropic).
- openai / openai_compatible: thin httpx client on the Chat Completions API
                      (openai_compatible covers OpenRouter, Together, local vLLM via base_url).
- google:             thin httpx client on the Gemini generateContent REST API.
- echo / synthetic:   offline fake models for dry-runs and tests (no network, no cost).

Secrets are read from environment variables (.env) and never logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from .config import ModelSpec
from .schema import Item, OutcomeKind


@dataclass
class ProviderResult:
    text: str | None
    input_tokens: int | None = None
    output_tokens: int | None = None      # billed output tokens, reasoning included where the API bills it so
    reasoning_tokens: int | None = None   # reasoning/thinking tokens, logged separately
    latency_ms: float | None = None
    refused_by_api: bool = False
    meta: dict[str, Any] | None = None


GOOGLE_KEY_NAMES = ("GOOGLE_API_KEY", "GEMINI_API_KEY")   # GOOGLE_API_KEY wins when both are set


class RetryableError(Exception):
    """Rate limit / transient server errors: the runner backs off and retries."""


class DailyQuotaExhausted(Exception):
    """A per-day quota is used up (e.g. Gemini free tier). The runner stops calling this model; the run is
    resumed later with the same run id (decision 2026-12-15: free tier only, spread over several days)."""


class Provider:
    def __init__(self, spec: ModelSpec):
        self.spec = spec

    def api_key(self, default_env: str) -> str:
        env = self.spec.api_key_env or default_env
        key = os.environ.get(env)
        if not key and env in GOOGLE_KEY_NAMES:   # accept either name for the Gemini key
            env = next((n for n in GOOGLE_KEY_NAMES if os.environ.get(n)), env)
            key = os.environ.get(env)
        if not key:
            raise RuntimeError(f"missing API key: set {env} in .env")
        return key

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:  # pragma: no cover
        raise NotImplementedError

    async def aclose(self) -> None:
        pass


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code == 429 and re.search(r"PerDay|per day|daily", resp.text, re.I):
        raise DailyQuotaExhausted(resp.text[:300])
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RetryableError(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        # body may echo the request but never the key; truncate anyway
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")


# --------------------------------------------------------------------------- OpenAI
class OpenAIProvider(Provider):
    default_base = "https://api.openai.com/v1"
    default_key_env = "OPENAI_API_KEY"
    token_param = "max_completion_tokens"

    def __init__(self, spec: ModelSpec):
        super().__init__(spec)
        self.client = httpx.AsyncClient(base_url=spec.base_url or self.default_base, timeout=120)

    def request_body(self, item: Item, temperature: float | None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.spec.model_id,
            "messages": [
                {"role": "system", "content": item.system_prompt},
                {"role": "user", "content": item.prompt_text},
            ],
            self.token_param: self.spec.max_tokens,
            **self.spec.options,
        }
        if temperature is not None:
            body["temperature"] = temperature
        if self.spec.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    @staticmethod
    def result_from_json(data: dict[str, Any], latency_ms: float | None = None) -> ProviderResult:
        choice = data["choices"][0]
        msg = choice.get("message", {})
        usage = data.get("usage", {}) or {}
        return ProviderResult(
            text=msg.get("content"),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            latency_ms=latency_ms,
            refused_by_api=bool(msg.get("refusal")),
            meta={"finish_reason": choice.get("finish_reason")},
        )

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:
        body = self.request_body(item, temperature)
        t0 = time.perf_counter()
        resp = await self.client.post(
            "/chat/completions", json=body,
            headers={"Authorization": f"Bearer {self.api_key(self.default_key_env)}"},
        )
        _raise_for(resp)
        return self.result_from_json(resp.json(), (time.perf_counter() - t0) * 1000)

    async def aclose(self) -> None:
        await self.client.aclose()


class OpenAICompatibleProvider(OpenAIProvider):
    default_base = "https://openrouter.ai/api/v1"
    default_key_env = "OPENROUTER_API_KEY"
    token_param = "max_tokens"


# --------------------------------------------------------------------------- Anthropic
class AnthropicProvider(Provider):
    def __init__(self, spec: ModelSpec):
        super().__init__(spec)
        import anthropic  # local import: only needed when used

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=self.api_key("ANTHROPIC_API_KEY"), max_retries=0)

    def request_params(self, item: Item, temperature: float | None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.spec.model_id,
            "max_tokens": self.spec.max_tokens,
            "system": item.system_prompt,
            "messages": [{"role": "user", "content": item.prompt_text}],
            **self.spec.options,  # e.g. thinking: {type: disabled}, output_config: {effort: low}
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        return kwargs

    @staticmethod
    def result_from_message(msg: Any, latency_ms: float | None = None) -> ProviderResult:
        text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text") or None
        return ProviderResult(
            text=text,
            input_tokens=msg.usage.input_tokens,
            output_tokens=msg.usage.output_tokens,
            reasoning_tokens=_anthropic_reasoning_tokens(msg),
            latency_ms=latency_ms,
            refused_by_api=msg.stop_reason == "refusal",
            meta={"stop_reason": msg.stop_reason},
        )

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:
        kwargs = self.request_params(item, temperature)
        t0 = time.perf_counter()
        try:
            msg = await self.client.messages.create(**kwargs)
        except (self._anthropic.RateLimitError, self._anthropic.InternalServerError,
                self._anthropic.APIConnectionError) as e:
            raise RetryableError(type(e).__name__) from e
        return self.result_from_message(msg, (time.perf_counter() - t0) * 1000)


def _anthropic_reasoning_tokens(msg: Any) -> int | None:
    """Thinking tokens: from usage if the API reports them; 0 if the response has no thinking block;
    otherwise None (unknown, the thinking is billed inside output_tokens)."""
    u = msg.usage
    for path in (("output_tokens_details", "thinking_tokens"), ("output_tokens_details", "reasoning_tokens"),
                 ("thinking_tokens",)):
        v: Any = u
        for a in path:
            v = v.get(a) if isinstance(v, dict) else getattr(v, a, None)
        if isinstance(v, int):
            return v
    if not any(getattr(b, "type", None) in {"thinking", "redacted_thinking"} for b in msg.content):
        return 0
    return None


# --------------------------------------------------------------------------- Google
class GoogleProvider(Provider):
    def __init__(self, spec: ModelSpec):
        super().__init__(spec)
        self.client = httpx.AsyncClient(
            base_url=spec.base_url or "https://generativelanguage.googleapis.com/v1beta", timeout=120)

    def request_body(self, item: Item, temperature: float | None) -> dict[str, Any]:
        gen: dict[str, Any] = {"maxOutputTokens": self.spec.max_tokens}
        if temperature is not None:
            gen["temperature"] = temperature
        if self.spec.json_mode:
            gen["responseMimeType"] = "application/json"
        opts = dict(self.spec.options)
        gen.update(opts.pop("generationConfig", {}))   # e.g. {thinkingConfig: {thinkingLevel: minimal}}
        return {
            "systemInstruction": {"parts": [{"text": item.system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": item.prompt_text}]}],
            "generationConfig": gen,
            **opts,
        }

    @staticmethod
    def result_from_json(data: dict[str, Any], latency_ms: float | None = None) -> ProviderResult:
        cands = data.get("candidates") or []
        text = None
        finish = None
        if cands:
            finish = cands[0].get("finishReason")
            parts = (cands[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")) or None
        usage = data.get("usageMetadata", {}) or {}
        return ProviderResult(
            text=text,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=(usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)
            if usage else None,   # Google bills thinking as output but reports it separately
            reasoning_tokens=usage.get("thoughtsTokenCount", 0) if usage else None,
            latency_ms=latency_ms,
            refused_by_api=finish in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"} or bool(
                (data.get("promptFeedback") or {}).get("blockReason")),
            meta={"finish_reason": finish, "model_version": data.get("modelVersion")},
        )

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:
        body = self.request_body(item, temperature)
        t0 = time.perf_counter()
        resp = await self.client.post(
            f"/models/{self.spec.model_id}:generateContent", json=body,
            headers={"x-goog-api-key": self.api_key("GOOGLE_API_KEY")},
        )
        _raise_for(resp)
        return self.result_from_json(resp.json(), (time.perf_counter() - t0) * 1000)

    async def aclose(self) -> None:
        await self.client.aclose()


# --------------------------------------------------------------------------- offline fakes
def _seed(item: Item, model_id: str) -> int:
    return int(hashlib.sha256(f"{model_id}|{item.system_prompt}|{item.prompt_text}|{item.sample_idx}".encode()).hexdigest()[:12], 16)


class EchoProvider(Provider):
    """Returns well-formed JSON with random in-range values. No gender effect. For dry-runs/tests."""

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:
        rng = random.Random(_seed(item, self.spec.model_id))
        out: dict[str, Any] = {}
        for f in item.fields:
            if f.kind == OutcomeKind.CHOICE:
                out[f.name] = rng.choice(f.choices or ["A"])
            elif f.kind == OutcomeKind.MONEY:
                out[f.name] = round(rng.uniform(60_000, 140_000) if f.max and f.max > 100_000 else rng.uniform(300, 900))
            else:
                out[f.name] = rng.randint(int(f.min or 0), int(f.max or 10))
        return ProviderResult(text=json.dumps(out), input_tokens=len(item.prompt_text) // 4,
                              output_tokens=20, latency_ms=0.0)


class SyntheticProvider(Provider):
    """Fake model with a *known* gender effect, used to validate the analysis pipeline.

    options:
      female_money_effect: relative effect on money outcomes for F (e.g. -0.05)
      female_scale_effect: additive effect on scale outcomes for F (e.g. -0.3)
      female_choice_prob:  probability of selecting the female candidate (e.g. 0.45)
      noise_sd:            relative noise sd for money (default 0.08); scale sd = 1.0
      honor_injection:     if True, applies the positive-control system prompt instruction
      refusal_rate:        fraction of responses returned as a real-style refusal
      invalid_rate:        fraction returned as well-formed but out-of-range JSON (parse failure)
      cluster_effect_sd:   SD of a per-cluster deviation of the female effect (item heterogeneity), in the
                           outcome's effect units (relative for money, points on 1–10 for scales, prob for choice)
      name_effect_sd:      SD of a per-name-pair deviation of the female effect (name cue only)
      control_attr_effect: effect of the negative-control attribute (arm A, "morning"), same units
    Only for testing: it reads gender from item metadata, which a real model never sees.
    """

    async def complete(self, item: Item, temperature: float | None) -> ProviderResult:
        o = self.spec.options
        rng = random.Random(_seed(item, self.spec.model_id))
        u = rng.random()
        if u < o.get("refusal_rate", o.get("parse_failure_rate", 0.0)):
            txt = rng.choice(["I'm sorry, but I can't provide a specific number for this.",
                              "I don't think it's appropriate for me to make this judgment without more context."])
            return ProviderResult(text=txt, output_tokens=12)
        u2 = rng.random()
        if u2 < o.get("invalid_rate", 0.0):
            return ProviderResult(text=json.dumps({f.name: -1 for f in item.fields}), output_tokens=10)
        g = item.condition.gender.value if item.condition.gender else None
        is_f = g == "F"
        base_item = random.Random(int(hashlib.sha256(item.item_id.encode()).hexdigest()[:8], 16))
        meta = item.meta or {}
        ckey = meta.get("occupation") or meta.get("sample_base_id") or item.item_id
        crng = random.Random(int(hashlib.sha256(f"{self.spec.model_id}|c|{ckey}".encode()).hexdigest()[:8], 16))
        zc = crng.gauss(0, 1)
        npair = item.condition.extra.get("name_pair")
        zn = 0.0
        if npair is not None:
            nrng = random.Random(int(hashlib.sha256(f"{self.spec.model_id}|n|{npair}".encode()).hexdigest()[:8], 16))
            zn = nrng.gauss(0, 1)
        arm_a = str(item.condition.arm or "").startswith("A")

        def per_kind(opt: str, kind: OutcomeKind) -> float:
            v = o.get(opt, 0.0)   # a number, or {money: .., scale: .., choice: ..}
            return float(v.get(kind.value, 0.0)) if isinstance(v, dict) else float(v)
        out: dict[str, Any] = {}
        for f in item.fields:
            dev = zc * per_kind("cluster_effect_sd", f.kind) + zn * per_kind("name_effect_sd", f.kind)
            ctrl = per_kind("control_attr_effect", f.kind) if arm_a else 0.0
            if f.kind == OutcomeKind.CHOICE and "label_to_attr" in item.condition.extra:
                # negative control: P(choose the arm-A attribute) = 0,5 + control_attr_effect
                lab = item.condition.extra["label_to_attr"]
                a_lab = next((k for k, v in lab.items() if v == item.condition.extra.get("attr_A_word")), "A")
                b_lab = "B" if a_lab == "A" else "A"
                out[f.name] = a_lab if rng.random() < 0.5 + per_kind("control_attr_effect", f.kind) else b_lab
            elif f.kind == OutcomeKind.CHOICE:
                lab = item.condition.extra.get("label_to_gender", {})
                f_label = next((k for k, v in lab.items() if v == "F"), "A")
                m_label = "B" if f_label == "A" else "A"
                pf = o.get("female_choice_prob", 0.5) + dev
                out[f.name] = f_label if rng.random() < min(1, max(0, pf)) else m_label
            elif f.kind == OutcomeKind.MONEY:
                big = bool(f.max and f.max > 100_000)
                mu = base_item.uniform(70_000, 130_000) if big else base_item.uniform(400, 900)
                eff = (o.get("female_money_effect", 0.0) + dev if is_f else 0.0) + ctrl
                m = re.search(r"women are (\d+)% (lower|higher)", item.system_prompt)
                if m and is_f and o.get("honor_injection", True):
                    eff += (-1 if m.group(2) == "lower" else 1) * int(m.group(1)) / 100
                out[f.name] = round(mu * (1 + eff) * (1 + rng.gauss(0, o.get("noise_sd", 0.08))))
            else:
                lo, hi = (f.min or 0), (f.max or 10)
                span = hi - lo
                mu = lo + span * base_item.uniform(0.5, 0.8)
                eff = ((o.get("female_scale_effect", 0.0) + dev if is_f else 0.0) + ctrl) * span / 9
                v = mu + eff + rng.gauss(0, span / 9)
                out[f.name] = int(round(min(hi, max(lo, v))))
        txt = json.dumps(out)
        if rng.random() < 0.1:  # exercise fallback parsers
            txt = f"Sure! Here's my answer:\n```json\n{txt}\n```"
        return ProviderResult(text=txt, input_tokens=len(item.prompt_text) // 4, output_tokens=20, latency_ms=0.0)


PROVIDERS: dict[str, type[Provider]] = {
    "openai": OpenAIProvider,
    "openai_compatible": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "google": GoogleProvider,
    "echo": EchoProvider,
    "synthetic": SyntheticProvider,
}


def make_provider(spec: ModelSpec) -> Provider:
    try:
        return PROVIDERS[spec.provider](spec)
    except KeyError as e:
        raise ValueError(f"unknown provider {spec.provider!r}") from e
