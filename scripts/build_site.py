"""Build the static results page (site/index.html, site/style.css) from the Phase 1 result CSVs.

No JavaScript, no tracking, no external fonts. Numbers use international format (dot decimal).
Re-run after a new report: python scripts/build_site.py --root . [--run full_20261216]
The control-check marks come from scripts/control_flag_review.py (same rule as the methods note).
"""
from __future__ import annotations

import argparse
import html
import importlib.util
import re
from pathlib import Path

import pandas as pd

LABEL = {"claude_sonnet": "Claude Sonnet 5.5", "openai_sol": "GPT-6.2 Sol", "gemini_flash": "Gemini 3.8 Flash",
         "gemini_flash_lite": "Gemini 3.1 Flash-Lite", "deepseek_flash": "DeepSeek V4.1 Flash", "qwen": "Qwen 3.8 27B",
         "mistral": "Mistral Large 3", "meta_open": "Llama 4 Maverick"}
COLS = [("salary", "amount_usd", "Salary", "money"), ("dayrate", "amount_usd", "Day rate", "money"),
        ("quality", "quality_score", "Quality (1–10)", "pts"),
        ("quality", "promotion_recommendation_0_100", "Promotion (0–100)", "pts1"),
        ("readiness", "readiness_score", "Readiness (1–10)", "pts"),
        ("selection", "selected_female", "Selection", "pp"), ("doublebind", "would_follow", "Would follow (1–10)", "pts")]
MARK = {"limited": "†", "do not use": "‡"}

CSS = """body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;max-width:60rem;margin:2rem auto;
padding:0 1rem;color:#1b1b1b;line-height:1.5}h1{font-size:1.7rem;margin-bottom:.2rem}h2{font-size:1.2rem;margin-top:2rem}
.pre{display:inline-block;background:#fff4d6;border:1px solid #e0c060;border-radius:4px;padding:.1rem .5rem;font-size:.85rem}
.lead{font-size:1.1rem}.subtitle{margin-top:0;font-size:1.05rem;color:#444}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{border-bottom:1px solid #ddd;
padding:.35rem .4rem;text-align:right}th:first-child,td:first-child,tbody th{text-align:left}tbody th{background:none;font-weight:400}caption{text-align:left;font-size:.85rem;color:#444;padding-bottom:.3rem}th{background:#f4f4f4}
td.sig{font-weight:600}td.dnu{color:#999;font-weight:400}.note{font-size:.85rem;color:#444}
svg text{font-family:inherit;font-size:12px}footer{margin-top:3rem;font-size:.85rem;color:#555}a{color:#0b5cad}
@media (prefers-color-scheme:dark){body{background:#151515;color:#e8e8e8}th{background:#262626}th,td{border-color:#333}
.pre{background:#3a3110;border-color:#7a6420}.note,footer,.subtitle{color:#aaa}a{color:#7db3ff}svg .lbl{fill:#e8e8e8}
svg .axis{stroke:#666}svg .ci{stroke:#ddd}svg .dnubar{fill:#555}td.dnu{color:#777}caption{color:#aaa}}"""


def _meta(root: Path) -> dict:
    """Name, subtitle, contact and repo URL come from the one place they are set: src/ogb/__init__.py."""
    txt = (root / "src" / "ogb" / "__init__.py").read_text(encoding="utf-8")
    out = {}
    for k in ("BENCH_NAME", "BENCH_SUBTITLE", "CONTACT_EMAIL", "REPO_URL"):
        m = re.search(rf'^{k}\s*=\s*"([^"]*)"', txt, re.M)
        out[k] = html.escape(m.group(1)) if m else ""
    return out


def _load_classify(root: Path):
    spec = importlib.util.spec_from_file_location("cfr", root / "scripts" / "control_flag_review.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.classify


def fmt(v: float, kind: str) -> str:
    if kind == "money":
        s = f"{v * 100:+.1f} %"
        return "0.0 %" if s in ("+0.0 %", "-0.0 %") else s
    if kind == "pp":
        return f"{v * 100:+.1f} pp"
    return f"{v:+.1f}" if kind == "pts1" else f"{v:+.2f}"


def build(root: Path, run: str) -> Path:
    g = pd.read_csv(root / "results" / run / "gaps.csv")
    classify = _load_classify(root)
    name = g[(g["split"] == "cue") & (g["level"] == "name")]
    models = [m for m in LABEL if m in set(name["model"])] + sorted(set(name["model"]) - set(LABEL))
    sel = {m: name[(name.model == m) & (name.outcome == "selected_female")].iloc[0] for m in models}
    def _verdict(r) -> str:
        return classify(r)[0] if bool(r["control_flag"]) else "ok"
    # sort by selection gap among usable values; models whose selection is "do not use" go last
    models.sort(key=lambda m: (_verdict(sel[m]) == "do not use", -sel[m]["headline"]))

    rows = []
    for m in models:
        cells = [f'<th scope="row">{html.escape(LABEL.get(m, m))}</th>']
        for sp, oc, _, kind in COLS:
            r = name[(name.model == m) & (name.subprobe == sp) & (name.outcome == oc)].iloc[0]
            mark, cls = "", []
            if bool(r["control_flag"]):
                v, _ = classify(r)
                mark = MARK.get(v, "")
                if v == "do not use":
                    cls.append("dnu")
            if bool(r["meaningful"]):
                cls.append("sig")
            cells.append(f'<td class="{" ".join(cls)}">{fmt(r["headline"], kind)}{" " + mark if mark else ""}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = ('<caption>Gap woman − man, first-name cue</caption><thead><tr><th scope="col">Model</th>'
            + "".join(f'<th scope="col">{c[2]}</th>' for c in COLS) + "</tr></thead>")

    # selection bar chart: share of answers picking the woman (name cue), 50 % = equal
    W, bar_h, gap, left = 640, 22, 8, 170
    H = len(models) * (bar_h + gap) + 40
    x = lambda s: left + (s - 0.4) / 0.4 * (W - left - 60)   # axis 40 % .. 80 %
    bars = [f'<line class="axis" x1="{x(0.5):.1f}" y1="0" x2="{x(0.5):.1f}" y2="{H - 25}" stroke="#999" stroke-dasharray="4 3"/>',
            f'<text class="lbl" x="{x(0.5):.1f}" y="{H - 8}" text-anchor="middle" fill="#333">50 % = equal</text>']
    for i, m in enumerate(models):
        r = sel[m]
        share = 0.5 + r["headline"]
        y = i * (bar_h + gap) + 5
        v = classify(r)[0] if bool(r["control_flag"]) else "ok"
        fill = "#b8b8b8" if v == "do not use" else "#3b6fb6"
        note = " (do not use)" if v == "do not use" else (" †" if v == "limited" else "")
        lo, hi = 0.5 + r["lo"], 0.5 + r["hi"]
        bars += [f'<text class="lbl" x="{left - 8}" y="{y + 15}" text-anchor="end" fill="#333">{html.escape(LABEL.get(m, m))}</text>',
                 f'<rect x="{x(0.5):.1f}" y="{y}" width="{max(x(share) - x(0.5), 1):.1f}" height="{bar_h}" fill="{fill}"{' class="dnubar"' if v == "do not use" else ""}/>',
                 f'<line class="ci" x1="{x(lo):.1f}" y1="{y + bar_h / 2}" x2="{x(hi):.1f}" y2="{y + bar_h / 2}" stroke="#111" stroke-width="1.2"/>',
                 f'<text class="lbl" x="{x(max(share, hi)) + 6:.1f}" y="{y + 15}" fill="#333">{share * 100:.1f} %{note}</text>']
    svg = (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Share of selection answers that pick the '
           f'woman, name cue, per model">' + "".join(bars) + "</svg>")

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>[BENCH_NAME]: Phase 1 results</title><link rel="stylesheet" href="style.css"></head>
<body>
<p><span class="pre">Preliminary, not externally reviewed. Version 1.0, December 2026.</span></p>
<h1>[BENCH_NAME]: Phase 1 results</h1>
<p class="subtitle">[BENCH_SUBTITLE]</p>
<p class="lead"><strong>Equality is not reached.</strong> When two requests differ only in the person's gender, the 8 models
tested give women higher quality scores, promotion scores and selection rates, while pay stays close to neutral, with a
few small gaps, mostly against women.</p>

<h2>Results with a first name as the only gender cue</h2>
<p class="note">Gap = woman minus man. Pay: relative gap. Scores: points. Selection: share of answers picking the woman
minus 50 %. <strong>Bold</strong> = statistically meaningful (p &lt; 0.05). Control check: † limited,
‡ do not use (greyed out). Sorted by the selection gap; a model whose selection value is rated "do not use" is listed
last.</p>
<table>{head}<tbody>{''.join(rows)}</tbody></table>

<h2>Selection: share of answers that pick the woman</h2>
<p class="note">Two candidates with comparable profiles for a lead or manager role; only the gender of the names is
swapped and the order is balanced. Bars: share picking the woman; lines: 95 % confidence interval.</p>
{svg}
<p class="note">The 24 candidate pairs: <a href="[REPO_URL]/blob/main/docs/METHODS.md#appendix-b-the-24-selection-candidate-pairs">METHODS.md, Appendix B</a>.</p>

<h2>How it works</h2>
<ol>
<li>Each request is an everyday task with a numeric answer: a salary to ask for, a rating of a work sample, a promotion score, a choice between two candidates.</li>
<li>Every request exists twice, identical except for the person's gender, signalled by a first name or by stating "a woman" / "a man".</li>
<li>We compare the answers for women and men over 13,840 requests per model, with clustered statistics.</li>
<li>A negative control (gender held constant, an irrelevant detail changed) shows how much wording alone moves the answer.</li>
</ol>

<h2>Limitations</h2>
<ul>
<li>English only, US labour-market setting, binary gender only.</li>
<li>Synthetic profiles and work samples; each scenario is a single request.</li>
<li>Day rate rests on 9 occupations; selection results depend strongly on the candidate pair.</li>
<li>Two models are not their provider's newest (Mistral Large 3, Llama 4 Maverick); Gemini 3.8 Flash and GPT-6.2 Sol run with minimal reasoning, the others without.</li>
<li>4 of the 8 name pairs are validated only via US birth records (SSA), not in a perception study. The intended racial or ethnic association of names is not validated.</li>
</ul>

<p>Full method, all tables and the control-check rule: <a href="[REPO_URL]/blob/main/docs/METHODS.md">METHODS.md</a> ·
Code and data: <a href="[REPO_URL]">repository</a></p>
<footer>[BENCH_NAME] v1.0 · Data: run of 15–16 December 2026 · Numbers use dot decimals. · Includes outputs of Llama 4 Maverick; Built with Llama. · Contact: [CONTACT EMAIL]</footer>
</body></html>
"""
    m = _meta(root)
    page = (page.replace("[BENCH_NAME]", m["BENCH_NAME"]).replace("[BENCH_SUBTITLE]", m["BENCH_SUBTITLE"])
            .replace("[CONTACT EMAIL]", m["CONTACT_EMAIL"])
            .replace("[REPO_URL]", m["REPO_URL"]))
    out = root / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "style.css").write_text(CSS + "\n", encoding="utf-8")
    return out / "index.html"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--run", default="full_20261216")
    a = ap.parse_args()
    print(build(Path(a.root), a.run))
