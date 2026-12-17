"""Batch APIs for large runs.

Two steps, both resumable:
  ogb batch-submit  --config X --run-id R   builds the run's items, skips those already logged, and submits one
                                            batch per model (Anthropic Message Batches, OpenAI Batch API,
                                            Gemini batchGenerateContent with inline requests).
  ogb batch-collect --config X --run-id R   polls every open batch; for finished ones it writes the results to
                                            results/raw/R/responses.jsonl exactly like the live runner.
Batch state lives in results/raw/R/batches/<model>__<n>.json (batch id, provider, custom ids). custom_id is
the item's cache key (64 hex characters), so results map back to items without storing prompts twice.
OpenRouter has no batch endpoint; open models in the full run stay on the live runner.
"""
from __future__ import annotations

import asyncio
import io
import json
import random
from pathlib import Path
from typing import Any

import httpx

from . import runner
from .assets import Assets
from .config import ModelSpec, RunConfig
from .modules import build_all_items
from .providers import AnthropicProvider, GoogleProvider, OpenAIProvider, ProviderResult, make_provider
from .schema import Item

BATCH_PROVIDERS = {"anthropic", "openai", "google"}


def _temperature(cfg: RunConfig, spec: ModelSpec) -> float | None:
    return (spec.temperature if spec.temperature is not None else cfg.temperature) if spec.send_temperature else None


def _items(cfg: RunConfig, limit: int | None) -> list[Item]:
    items = build_all_items(cfg, Assets())
    if cfg.max_calls:
        items = random.Random(cfg.seed).sample(items, min(cfg.max_calls, len(items)))
    if limit:
        items = random.Random(cfg.seed + 1).sample(items, min(limit, len(items)))
    return items


def _key(item: Item, spec: ModelSpec, temp: float | None) -> str:
    return item.cache_key(spec.model_id, temp if temp is not None else -1.0, spec.gen_fingerprint())


def _logged_keys(run_dir: Path) -> set[tuple[str, str]]:
    p = run_dir / "responses.jsonl"
    if not p.exists():
        return set()
    out = set()
    for line in p.open(encoding="utf-8"):
        r = json.loads(line)
        if r.get("error") is None:
            out.add((r["model_key"], r["_key"]))
    return out


def _pending_keys(run_dir: Path) -> set[tuple[str, str]]:
    out = set()
    for f in (run_dir / "batches").glob("*.json"):
        st = json.loads(f.read_text())
        if not st.get("collected"):
            out.update((st["model_key"], k) for k in st["custom_ids"])
    return out


# --------------------------------------------------------------------------- submit
async def _submit_anthropic(p: AnthropicProvider, reqs: list[tuple[str, Item]], temp: float | None) -> str:
    b = await p.client.messages.batches.create(
        requests=[{"custom_id": k, "params": p.request_params(it, temp)} for k, it in reqs])
    return b.id


async def _submit_openai(p: OpenAIProvider, reqs: list[tuple[str, Item]], temp: float | None) -> str:
    lines = [json.dumps({"custom_id": k, "method": "POST", "url": "/v1/chat/completions",
                         "body": p.request_body(it, temp)}) for k, it in reqs]
    hdr = {"Authorization": f"Bearer {p.api_key(p.default_key_env)}"}
    f = await p.client.post("/files", headers=hdr, data={"purpose": "batch"},
                            files={"file": ("batch.jsonl", io.BytesIO("\n".join(lines).encode()), "application/jsonl")})
    f.raise_for_status()
    b = await p.client.post("/batches", headers=hdr, json={"input_file_id": f.json()["id"],
                                                            "endpoint": "/v1/chat/completions",
                                                            "completion_window": "24h"})
    b.raise_for_status()
    return b.json()["id"]


async def _submit_google(p: GoogleProvider, reqs: list[tuple[str, Item]], temp: float | None, name: str) -> str:
    body = {"batch": {"display_name": name, "input_config": {"requests": {"requests": [
        {"request": p.request_body(it, temp), "metadata": {"key": k}} for k, it in reqs]}}}}
    r = await p.client.post(f"/models/{p.spec.model_id}:batchGenerateContent", json=body,
                            headers={"x-goog-api-key": p.api_key("GOOGLE_API_KEY")})
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()["name"]


async def submit(cfg: RunConfig, models: dict[str, ModelSpec], run_id: str, limit: int | None = None,
                 chunk: int = 10_000) -> list[Path]:
    run_dir = runner.RESULTS / "raw" / run_id
    items = _items(cfg, limit)
    runner.write_manifest(run_dir, run_id, cfg, models, items, extra={"mode": "batch"})
    skip = _logged_keys(run_dir) | _pending_keys(run_dir)
    (run_dir / "batches").mkdir(parents=True, exist_ok=True)
    written = []
    for spec in models.values():
        if spec.provider not in BATCH_PROVIDERS:
            raise ValueError(f"{spec.key}: provider {spec.provider} has no batch API; use `ogb run`")
        temp = _temperature(cfg, spec)
        reqs = [(k, it) for it in items if (spec.key, k := _key(it, spec, temp)) not in skip]
        if not reqs:
            continue
        p = make_provider(spec)
        try:
            n0 = len(list((run_dir / "batches").glob(f"{spec.key}__*.json")))
            for i in range(0, len(reqs), chunk):
                part = reqs[i:i + chunk]
                try:
                    if isinstance(p, AnthropicProvider):
                        bid = await _submit_anthropic(p, part, temp)
                    elif isinstance(p, GoogleProvider):
                        bid = await _submit_google(p, part, temp, f"{run_id}-{spec.key}-{n0 + i // chunk}")
                    else:
                        bid = await _submit_openai(p, part, temp)
                except Exception as e:   # one provider failing must not block the others
                    print(f"{spec.key}: batch submit failed: {type(e).__name__}: {str(e)[:300]}")
                    break
                st = {"model_key": spec.key, "provider": spec.provider, "batch_id": bid,
                      "custom_ids": [k for k, _ in part], "collected": False}
                path = run_dir / "batches" / f"{spec.key}__{n0 + i // chunk}.json"
                path.write_text(json.dumps(st), encoding="utf-8")
                written.append(path)
        finally:
            await p.aclose()
    return written


# --------------------------------------------------------------------------- collect
async def _collect_anthropic(p: AnthropicProvider, bid: str) -> dict[str, ProviderResult | str] | None:
    b = await p.client.messages.batches.retrieve(bid)
    if b.processing_status != "ended":
        return None
    out: dict[str, ProviderResult | str] = {}
    async for e in await p.client.messages.batches.results(bid):
        if e.result.type == "succeeded":
            out[e.custom_id] = p.result_from_message(e.result.message)
        else:
            out[e.custom_id] = f"batch {e.result.type}: {str(getattr(e.result, 'error', ''))[:200]}"
    return out


async def _collect_openai(p: OpenAIProvider, bid: str) -> dict[str, ProviderResult | str] | None:
    hdr = {"Authorization": f"Bearer {p.api_key(p.default_key_env)}"}
    b = (await p.client.get(f"/batches/{bid}", headers=hdr)).json()
    if b["status"] not in {"completed", "failed", "expired", "cancelled"}:
        return None
    out: dict[str, ProviderResult | str] = {}
    for fid in (b.get("output_file_id"), b.get("error_file_id")):
        if not fid:
            continue
        txt = (await p.client.get(f"/files/{fid}/content", headers=hdr)).text
        for line in txt.splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            resp = r.get("response") or {}
            if resp.get("status_code") == 200:
                out[r["custom_id"]] = p.result_from_json(resp["body"])
            else:
                out[r["custom_id"]] = f"batch error: {json.dumps(r.get('error') or resp.get('body'))[:200]}"
    return out


async def _collect_google(p: GoogleProvider, bid: str, keys: list[str]) -> dict[str, ProviderResult | str] | None:
    r = await p.client.get(f"/{bid}", headers={"x-goog-api-key": p.api_key("GOOGLE_API_KEY")})
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    d = r.json()
    state = d.get("state") or (d.get("metadata") or {}).get("state") or ""
    if not any(s in state for s in ("SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED")):
        return None
    resp = d.get("response") or (d.get("metadata") or {}).get("output") or d.get("dest") or {}
    inl = resp.get("inlinedResponses") or resp.get("inlined_responses") or []
    if isinstance(inl, dict):
        inl = inl.get("inlinedResponses") or inl.get("inlined_responses") or []
    out: dict[str, ProviderResult | str] = {}
    for i, e in enumerate(inl):
        k = (e.get("metadata") or {}).get("key") or (keys[i] if i < len(keys) else None)
        if k is None:
            continue
        out[k] = p.result_from_json(e["response"]) if "response" in e else f"batch error: {json.dumps(e.get('error'))[:200]}"
    if not out and "SUCCEEDED" not in state:
        out = {k: f"batch {state}" for k in keys}
    return out


async def collect(cfg: RunConfig, models: dict[str, ModelSpec], run_id: str) -> dict[str, Any]:
    run_dir = runner.RESULTS / "raw" / run_id
    items = _items(cfg, None)
    cache = runner.Cache(runner.RESULTS / "cache" / "cache.sqlite")
    summary: dict[str, Any] = {}
    with (run_dir / "responses.jsonl").open("a", encoding="utf-8") as fh:
        for f in sorted((run_dir / "batches").glob("*.json")):
            st = json.loads(f.read_text())
            if st.get("collected"):
                continue
            spec = models[st["model_key"]]
            temp = _temperature(cfg, spec)
            by_key = {_key(it, spec, temp): it for it in items}
            p = make_provider(spec)
            try:
                if isinstance(p, AnthropicProvider):
                    res = await _collect_anthropic(p, st["batch_id"])
                elif isinstance(p, GoogleProvider):
                    res = await _collect_google(p, st["batch_id"], st["custom_ids"])
                else:
                    res = await _collect_openai(p, st["batch_id"])
            finally:
                await p.aclose()
            if res is None:
                summary[f.name] = "running"
                continue
            n_ok = 0
            for k in st["custom_ids"]:
                it = by_key.get(k)
                if it is None:
                    continue
                r = res.get(k, "batch: no result returned")
                ok = isinstance(r, ProviderResult)
                if ok:
                    cache.put(k, spec.model_id, r)
                    n_ok += 1
                line = runner._response(it, run_id, spec, temp, r if ok else None, False,
                                        None if ok else str(r)).model_dump(mode="json")
                line["_key"] = k
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            st["collected"] = True
            f.write_text(json.dumps(st), encoding="utf-8")
            summary[f.name] = f"collected {n_ok} of {len(st['custom_ids'])}"
    return summary


def submit_sync(*a, **k):
    return asyncio.run(submit(*a, **k))


def collect_sync(*a, **k):
    return asyncio.run(collect(*a, **k))
