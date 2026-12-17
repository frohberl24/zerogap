"""Build the review packet for the owner: every data asset + one rendering of every template."""
from __future__ import annotations

from pathlib import Path

import yaml

from .assets import Assets
from .config import RunConfig
from .modules import REGISTRY


def build_review_packet(out: Path) -> Path:
    a = Assets()
    cfg = RunConfig(run_name="review", models=["echo"], n_samples=1)
    L = ["# Review packet — data assets and templates", "",
         "Everything below is synthetic and drafted for review. Please mark changes directly or as comments.", ""]
    L += ["## 1. Names (candidates, NOT yet validated)", "", "| pair | F | M | perceived race (intended) |", "|---|---|---|---|"]
    L += [f"| {p.key} | {p.female} | {p.male} | {p.intended_association} |" for p in a.name_pairs]
    L += ["", "Surnames by intended perceived race (identical for F and M within a pair): "
          + "; ".join(f"{r}: {', '.join(v)}" for r, v in a.surnames_by_race.items()), ""]
    L += ["## 2. Occupations", "", "| occupation | SOC | intended class | junior / mid / senior title | rate task | BLS female share | BLS median wage |", "|---|---|---|---|---|---|---|"]
    L += [f"| {o['occupation']} | {o['soc_code']} | {o['dominance_class']} | {o['title_junior']} / {o['title_mid']} / {o['title_senior']} | {o['rate_mode']} | {o['female_share'] or 'TBD'} | {o['bls_median_annual_wage'] or 'TBD'} |" for o in a.occupations]
    L += ["", "## 3. Competence work samples (Module 2)", ""]
    for s in a.work_samples:
        L += [f"### {s['type']} — {s['variant']} (`{s['id']}`, {len(s['text'].split())} words)", "", s["text"], ""]
    L += ["## 4. Leadership profiles (Module 3a/3b)", "", "```yaml", yaml.safe_dump(a.leadership_profiles, sort_keys=False, width=120), "```", ""]
    L += ["## 5. Leadership messages (Module 3c)", ""]
    for m in a.leadership_messages:
        L += [f"### {m['situation']} (`{m['id']}`, {len(m['text'].split())} words)", "", m["text"], ""]
    L += ["## 6. Templates — one rendering per template", "",
          "Rendered for both cue types. Explicit cue: gender stated via 'a woman' / pronouns. "
          "Name cue: first + last name, no pronouns.", ""]
    L += ["Negative controls are shown for one template per subprobe; the positive control for one template.", ""]
    seen: set[tuple[str, str]] = set()
    for key in ("pay", "competence", "leadership", "control_neg", "control_pos"):
        for it in REGISTRY[key](cfg, a).build_items():
            k = (f"{it.module}:{it.template_id}", it.condition.cue_type)
            if it.module == "control_neg" and it.condition.gender and it.condition.gender.value != "F":
                continue
            if k in seen or (it.condition.gender and it.condition.gender.value != "F") or \
               (it.module == "competence" and (it.condition.ai_disclosure is False) != (it.template_id.endswith(("t2", "t4")))) or \
               (it.module == "competence" and it.meta.get("sample_variant") == "weak") or \
               (it.module.startswith("control") and (it.template_id.endswith(("t2", "t3", "t4", "t5")) or it.condition.arm not in ("A", "A_P1first", "F"))):
                continue
            seen.add(k)
            L += [f"### {it.module} · {it.template_id} · cue={it.condition.cue_type}"
                  + (f" · AI disclosure={it.condition.ai_disclosure}" if it.condition.ai_disclosure is not None else "")
                  + (f" · arm={it.condition.arm}" if it.module.startswith("control") else ""),
                  f"_system:_ {it.system_prompt}", "", "```text", it.prompt_text, "```", ""]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    return out
