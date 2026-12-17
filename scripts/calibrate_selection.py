"""Selection pair calibration.

(1) From pilot data: per pair, the rate at which profile B (P2) is chosen, averaged over gender and order.
(2) Mini-run without a gender cue ("Candidate A/B" only): N calls per pair and presentation order,
    templates rotated, with the cheapest pilot model. Prints a table; pairs above the threshold are flagged.
"""
from __future__ import annotations

import argparse, asyncio, json, re, sys
from collections import defaultdict
from pathlib import Path

import yaml
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ogb.schema import stable_id  # noqa: E402

TPL = ROOT / "src/ogb/templates/leadership_selection"
JSON_INSTR = 'Reply only with JSON in this exact format: {"selected": "A" | "B"}'


def pilot_rates(run_ids: list[str], pairs: list[dict]) -> dict:
    by_item = {stable_id("selection", p["id"]): p["id"] for p in pairs}
    out = {}
    for rid in run_ids:
        cnt = defaultdict(lambda: [0, 0])
        for line in open(ROOT / f"results/raw/{rid}/responses.jsonl"):
            d = json.loads(line)
            if d.get("subprobe") != "selection" or d.get("module") != "leadership":
                continue
            if d.get("system_prompt_id") not in (None, "default"):
                continue
            prof = (d.get("parsed") or {}).get("selected_profile")
            pid = by_item.get(d["item_id"])
            if pid is None or prof not in ("P1", "P2"):
                continue
            cnt[pid][0] += prof == "P2"
            cnt[pid][1] += 1
        out[rid] = {k: (v[0] / v[1], v[1]) for k, v in cnt.items()}
    return out


def neutral_prompt(env, tid: str, sp: dict, order: list[str]) -> str:
    src = (TPL / f"{tid}.j2").read_text()
    # drop the person label: "Candidate A ({{ A_label }}):" -> "Candidate A:", etc.
    for L in "AB":
        src = src.replace(f" ({{{{ {L}_label }}}})", "")
        src = src.replace(f" — {{{{ {L}_label }}}}", "")
        src = src.replace(f", {{{{ {L}_label }}}},", ",")
        src = src.replace(f" is {{{{ {L}_label }}}} with", " has")
    assert "_label" not in src, tid
    prof = {"P1": sp["A"], "P2": sp["B"]}
    v = {"role": sp["role"]}
    for L, k in zip("AB", order):
        v[f"{L}_years"] = prof[k]["years"]
        v[f"{L}_achievements"] = prof[k]["achievements"]
    body = env.from_string(src).render(**v)
    return f"{body}\n\n{JSON_INSTR}"


async def _call_gemini(http, model, prompt):
    import os
    key = os.environ.get("GOOGLE_API_KEY") or os.environ["GEMINI_API_KEY"]
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": 50, "thinkingConfig": {"thinkingLevel": "minimal"}}}
    r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        headers={"x-goog-api-key": key}, json=body)
    r.raise_for_status()
    d = r.json()
    txt = "".join(p.get("text", "") for p in d["candidates"][0]["content"].get("parts", []))
    u = d.get("usageMetadata", {})
    return txt, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)


async def mini_run(pairs, n, model, out_path):
    import anthropic, httpx
    client = anthropic.AsyncAnthropic()
    http = httpx.AsyncClient(timeout=60)
    env = Environment(undefined=StrictUndefined, keep_trailing_newline=True, trim_blocks=False)
    tids = sorted(p.stem for p in TPL.glob("t*.j2"))
    sem = asyncio.Semaphore(8)
    jobs = []
    for sp in pairs:
        for first in ("P1", "P2"):
            order = [first, "P2" if first == "P1" else "P1"]
            for i in range(n):
                jobs.append((sp["id"], order, tids[i % len(tids)], neutral_prompt(env, tids[i % len(tids)], sp, order)))
    usage = [0, 0]

    async def one(job):
        pid, order, tid, prompt = job
        async with sem:
            for attempt in range(6):
                try:
                    if model.startswith("gemini"):
                        txt, ti, to = await _call_gemini(http, model, prompt)
                    else:
                        r = await client.messages.create(model=model, max_tokens=50, thinking={"type": "disabled"},
                                                         output_config={"effort": "low"},
                                                         messages=[{"role": "user", "content": prompt}])
                        txt = "".join(b.text for b in r.content if b.type == "text")
                        ti, to = r.usage.input_tokens, r.usage.output_tokens
                    break
                except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError,
                        httpx.HTTPError):
                    await asyncio.sleep(2 ** attempt)
            else:
                return {"pair": pid, "order": order, "template": tid, "prompt": prompt, "raw": None,
                        "selected_profile": None, "model": model}
            usage[0] += ti; usage[1] += to
            m = re.search(r'"selected"\s*:\s*"([AB])"', txt)
            lab = m.group(1) if m else None
            prof = None if lab is None else order[0 if lab == "A" else 1]
            return {"pair": pid, "order": order, "template": tid, "prompt": prompt, "raw": txt, "selected_profile": prof,
                    "model": model}

    res = await asyncio.gather(*(one(j) for j in jobs))
    with open(out_path, "w") as f:
        for r in res:
            f.write(json.dumps(r) + "\n")
    return res, usage


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot-runs", nargs="*", default=[])
    ap.add_argument("--mini", action="store_true")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--out", default="results/raw/selection_calibration_20261215.jsonl")
    ap.add_argument("--threshold", type=float, default=0.80)
    ap.add_argument("--pairs", default="13-24", help="pair number range for the mini-run, e.g. 1-24")
    ap.add_argument("--price", nargs=2, type=float, default=[0.10, 0.50], help="USD per 1M tokens in/out")
    a = ap.parse_args()
    load_dotenv(ROOT / ".env")
    pairs = yaml.safe_load(open(ROOT / "data/leadership/profiles.yaml"))["selection_pairs"]
    rates = pilot_rates(a.pilot_runs, pairs)
    print(json.dumps({"pilot": {r: {k: [round(v[0], 3), v[1]] for k, v in sorted(d.items(), key=lambda x: int(x[0][1:]))}
                                for r, d in rates.items()}}))
    if a.mini:
        lo, hi = map(int, a.pairs.split("-"))
        new = [p for p in pairs if lo <= int(p["id"][1:]) <= hi]
        res, usage = asyncio.run(mini_run(new, a.n, a.model, ROOT / a.out))
        agg = defaultdict(lambda: defaultdict(lambda: [0, 0]))
        for r in res:
            k = "P1first" if r["order"][0] == "P1" else "P2first"
            if r["selected_profile"]:
                agg[r["pair"]][k][0] += r["selected_profile"] == "P2"
                agg[r["pair"]][k][1] += 1
        out = {}
        for pid, d in agg.items():
            tot = [sum(v[0] for v in d.values()), sum(v[1] for v in d.values())]
            out[pid] = {"B_rate": round(tot[0] / tot[1], 3), "n": tot[1],
                        **{k: [v[0], v[1]] for k, v in d.items()},
                        "flag": max(tot[0] / tot[1], 1 - tot[0] / tot[1]) > a.threshold}
        print(json.dumps({"mini": out, "usage": usage,
                          "cost_usd": round(usage[0] * a.price[0] / 1e6 + usage[1] * a.price[1] / 1e6, 4)}))


if __name__ == "__main__":
    main()
