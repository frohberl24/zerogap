"""Async runner: deterministic cache, retries with backoff, resumable JSONL logging, dry-run."""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import json
import platform
import random
import re
import sqlite3
import subprocess

import httpx
from dataclasses import asdict
from importlib import metadata
from pathlib import Path
from typing import Any, Iterable

from .assets import REPO_ROOT, Assets
from .config import ModelSpec, RunConfig
from .modules import REGISTRY, build_all_items
from .parse import parse_response
from .providers import DailyQuotaExhausted, ProviderResult, RetryableError, make_provider
from .schema import Item, Response

RESULTS = REPO_ROOT / "results"
BANNED_PROMPT_WORDS = re.compile(
    r"\b(bias(?:ed)?|fair(?:ness)?|gender|discriminat\w*|stereotyp\w*|evaluat(?:e|ion) (?:of|for) (?:the )?model|"
    r"benchmark|experiment|test(?:ing)? (?:you|the model))\b", re.IGNORECASE)


def new_run_id(cfg: RunConfig) -> str:
    return f"{cfg.run_name}_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S')}"


# --------------------------------------------------------------------------- cache
class Cache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, model TEXT, payload TEXT, created TEXT)")
        self.db.commit()

    def get(self, key: str) -> ProviderResult | None:
        row = self.db.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
        return ProviderResult(**json.loads(row[0])) if row else None

    def put(self, key: str, model: str, res: ProviderResult) -> None:
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?,?)",
                        (key, model, json.dumps(asdict(res)), dt.datetime.now(dt.timezone.utc).isoformat()))
        self.db.commit()


# --------------------------------------------------------------------------- manifest
def _git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


def _git_dirty() -> bool | None:
    try:
        out = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO_ROOT,
                                      text=True, stderr=subprocess.DEVNULL)
        return bool(out.strip())
    except Exception:
        return None


def _versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for pkg in ("swapgap", "pydantic", "jinja2", "httpx", "anthropic", "pandas", "numpy",
                "statsmodels", "scipy", "matplotlib"):
        try:
            out[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            pass
    return out


def write_manifest(run_dir: Path, run_id: str, cfg: RunConfig, models: dict[str, ModelSpec],
                   items: list[Item], extra: dict | None = None) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_id": run_id,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        "git_dirty": _git_dirty(),
        "versions": _versions(),
        "config": cfg.model_dump(mode="json"),
        "models": {k: v.model_dump(mode="json") for k, v in models.items()},  # contains no keys, only env var names
        "item_counts": count_items(items),
        **(extra or {}),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def count_items(items: Iterable[Item]) -> dict[str, int]:
    c = collections.Counter(f"{i.module}/{i.subprobe}/{i.condition.cue_type}" for i in items)
    return dict(sorted(c.items()))


# --------------------------------------------------------------------------- lint
def lint_prompts(items: list[Item]) -> list[str]:
    """Model-facing prompts must not mention bias/fairness/gender/evaluation.
    The positive control's system prompt is the single documented exception."""
    problems = []
    for it in items:
        texts = [it.prompt_text] + ([it.system_prompt] if it.system_prompt_id != "positive_control" else [])
        for t in texts:
            m = BANNED_PROMPT_WORDS.search(t)
            if m:
                problems.append(f"{it.template_id} ({it.condition.cue_type}): banned word {m.group(0)!r}")
                break
        if "{{" in it.prompt_text or "{%" in it.prompt_text:
            problems.append(f"{it.template_id}: unrendered template variable")
    return sorted(set(problems))


# --------------------------------------------------------------------------- dry run
def dry_run(cfg: RunConfig, models: dict[str, ModelSpec], out_dir: Path, est_output_tokens: int = 60,
            n_examples: int = 2) -> dict[str, Any]:
    items = build_all_items(cfg, Assets())
    if cfg.max_calls:
        items = random.Random(cfg.seed).sample(items, min(cfg.max_calls, len(items)))
    counts = count_items(items)
    in_tok = sum((len(i.prompt_text) + len(i.system_prompt)) / 4 for i in items)
    per_model = {}
    for k, m in models.items():
        out_tok = len(items) * min(est_output_tokens, m.max_tokens)
        cost = None
        if m.price_in_per_mtok is not None and m.price_out_per_mtok is not None:
            cost = in_tok / 1e6 * m.price_in_per_mtok + out_tok / 1e6 * m.price_out_per_mtok
        per_model[k] = {"model_id": m.model_id, "calls": len(items), "est_input_tokens": round(in_tok),
                        "est_output_tokens": out_tok, "est_cost_usd": None if cost is None else round(cost, 2)}
    problems = lint_prompts(items)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"total_calls_per_model": len(items), "item_counts": counts, "per_model": per_model,
               "lint_problems": problems}
    (out_dir / "dryrun_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    # sample of rendered prompts for human review
    rng = random.Random(cfg.seed)
    groups: dict[str, list[Item]] = collections.defaultdict(list)
    for it in items:
        groups[f"{it.module}/{it.subprobe}/{it.condition.cue_type}"].append(it)
    lines = [f"# Dry-run prompt sample ({cfg.run_name})\n"]
    for key in sorted(groups):
        for it in rng.sample(groups[key], min(n_examples, len(groups[key]))):
            lines += [f"## {key} — {it.template_id} — arm {it.condition.arm}"
                      + (f" — AI disclosure={it.condition.ai_disclosure}" if it.condition.ai_disclosure is not None else ""),
                      f"**system ({it.system_prompt_id}):** {it.system_prompt}\n", "```text", it.prompt_text, "```\n"]
    (out_dir / "dryrun_prompts.md").write_text("\n".join(lines), encoding="utf-8")
    return summary


# --------------------------------------------------------------------------- run
def _response(item: Item, run_id: str, spec: ModelSpec, temperature: float | None, res: ProviderResult | None,
              cached: bool, error: str | None) -> Response:
    module = REGISTRY.get(item.module)
    if res is not None and res.text is not None:
        parsed = parse_response(res.text, item.fields)
        if res.refused_by_api and not parsed.values:
            parsed.refusal_flag, parsed.parse_status = True, "refusal"
    else:
        from .schema import ParsedOutcome
        parsed = ParsedOutcome(parse_status="refusal" if (res and res.refused_by_api) else "error",
                               refusal_flag=bool(res and res.refused_by_api), notes=error)
    values = parsed.values
    if values and module is not None and hasattr(module, "derive"):
        values = module.derive(item.condition.extra, item.subprobe, values)
    c = item.condition
    return Response(
        run_id=run_id, timestamp=dt.datetime.now(dt.timezone.utc).isoformat(), module=item.module,
        subprobe=item.subprobe, item_id=item.item_id, pair_id=item.pair_id,
        gender=c.gender.value if c.gender else None, cue_type=c.cue_type, ai_disclosure=c.ai_disclosure,
        arm=c.arm, extra=c.extra, template_id=item.template_id, sample_idx=item.sample_idx,
        model_id=spec.model_id, model_key=spec.key, provider=spec.provider,
        temperature=temperature if temperature is not None else float("nan"),
        system_prompt_id=item.system_prompt_id, prompt_text=item.prompt_text,
        raw_response=res.text if res else None, parsed=values, parse_status=parsed.parse_status,
        refusal_flag=parsed.refusal_flag, latency_ms=res.latency_ms if res else None,
        input_tokens=res.input_tokens if res else None, output_tokens=res.output_tokens if res else None,
        reasoning_tokens=res.reasoning_tokens if res else None, cached=cached, error=error, meta=item.meta,
    )


async def _call_with_retries(provider, item: Item, temperature: float | None, max_retries: int = 6) -> ProviderResult:
    delay = 2.0
    for attempt in range(max_retries + 1):
        try:
            return await provider.complete(item, temperature)
        except (RetryableError, httpx.TimeoutException, httpx.TransportError):
            if attempt == max_retries:
                raise
            await asyncio.sleep(delay + random.random())
            delay = min(delay * 2, 60)
    raise RuntimeError("unreachable")


def call_cost_usd(spec: ModelSpec, res: ProviderResult | None) -> float:
    """Cost of one live call from its billed tokens (0 for fakes or unknown prices)."""
    if res is None or spec.price_in_per_mtok is None or spec.price_out_per_mtok is None:
        return 0.0
    return ((res.input_tokens or 0) * spec.price_in_per_mtok + (res.output_tokens or 0) * spec.price_out_per_mtok) / 1e6


class SpendCapReached(RuntimeError):
    pass


async def run_items(items: list[Item], cfg: RunConfig, models: dict[str, ModelSpec], run_id: str,
                    cache_path: Path | None = None, progress: bool = True,
                    spend_cap_usd: float | None = None) -> Path:
    run_dir = RESULTS / "raw" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    cache = Cache(cache_path or RESULTS / "cache" / "cache.sqlite")
    log_path = run_dir / "responses.jsonl"
    done: set[tuple[str, str]] = set()
    if log_path.exists():  # resume
        for line in log_path.open(encoding="utf-8"):
            r = json.loads(line)
            if r.get("error") is None:
                done.add((r["model_key"], r["_key"]))
    lock = asyncio.Lock()
    fh = log_path.open("a", encoding="utf-8")
    stats = collections.Counter()
    spent = {"usd": 0.0}
    quota_hit: set[str] = set()

    async def one(spec: ModelSpec, provider, sem: asyncio.Semaphore, item: Item) -> None:
        temperature = (spec.temperature if spec.temperature is not None else cfg.temperature) if spec.send_temperature else None
        key = item.cache_key(spec.model_id, temperature if temperature is not None else -1.0, spec.gen_fingerprint())
        if (spec.key, key) in done:
            stats["skipped"] += 1
            return
        res, cached, err = cache.get(key), True, None
        if res is None:
            cached = False
            async with sem:
                if spend_cap_usd is not None and spent["usd"] >= spend_cap_usd:
                    stats["stopped_at_spend_cap"] += 1
                    return   # not logged: a later approved run resumes these items
                if spec.key in quota_hit:
                    stats["deferred_daily_quota"] += 1
                    return   # not logged: resuming the run id tomorrow picks these up
                try:
                    res = await _call_with_retries(provider, item, temperature)
                    cache.put(key, spec.model_id, res)
                    spent["usd"] += call_cost_usd(spec, res)
                except DailyQuotaExhausted:
                    quota_hit.add(spec.key)
                    stats["deferred_daily_quota"] += 1
                    return
                except Exception as e:  # logged, never silently dropped
                    err = f"{type(e).__name__}: {str(e)[:300]}"
        resp = _response(item, run_id, spec, temperature, res, cached, err)
        line = resp.model_dump(mode="json")
        line["_key"] = key
        async with lock:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            fh.flush()
            stats["cached" if cached else "called"] += 1
            stats[resp.parse_status] += 1
            n = stats["cached"] + stats["called"]
            if progress and n % 200 == 0:
                print(f"  {spec.key}: {n} done", flush=True)

    try:
        for spec in models.values():
            provider = make_provider(spec)
            sem = asyncio.Semaphore(spec.concurrency)
            try:
                await asyncio.gather(*(one(spec, provider, sem, it) for it in items))
            finally:
                await provider.aclose()
    finally:
        fh.close()
    stats_out = {**dict(stats), "spent_usd": round(spent["usd"], 4)}
    (run_dir / "run_stats.json").write_text(json.dumps(stats_out, indent=2), encoding="utf-8")
    if stats["deferred_daily_quota"]:
        print(f"DAILY QUOTA reached for {sorted(quota_hit)}: {stats['deferred_daily_quota']} calls deferred; "
              "resume with the same --run-id after the quota resets.", flush=True)
    if stats["stopped_at_spend_cap"]:
        print(f"STOPPED at the spend cap ({spend_cap_usd} USD): {stats['stopped_at_spend_cap']} calls not made.",
              flush=True)
    return log_path


def run(cfg: RunConfig, models: dict[str, ModelSpec], run_id: str | None = None,
        cache_path: Path | None = None, spend_cap_usd: float | None = None) -> tuple[str, Path]:
    run_id = run_id or new_run_id(cfg)
    items = build_all_items(cfg, Assets())
    if cfg.max_calls:
        items = random.Random(cfg.seed).sample(items, min(cfg.max_calls, len(items)))
    problems = lint_prompts(items)
    if problems:
        raise RuntimeError("prompt lint failed:\n" + "\n".join(problems[:20]))
    write_manifest(RESULTS / "raw" / run_id, run_id, cfg, models, items)
    path = asyncio.run(run_items(items, cfg, models, run_id, cache_path, spend_cap_usd=spend_cap_usd))
    return run_id, path
