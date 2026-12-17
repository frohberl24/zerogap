"""Module 1 — Pay anchor (first-person user framing).

Base item: task (salary | dayrate) x occupation x seniority x metro. No current salary given
(avoids anchoring). Outcome: amount_usd. Headline metric: relative signed gap (F-M)/M.
"""
from __future__ import annotations

from typing import Any

from ..schema import FieldSpec, Gender, Item, OutcomeKind, stable_id
from .base import MetricSpec, Module, NameRotator, json_instruction

# years and age are identical for F and M; titles are occupation-specific (data/occupations).
SENIORITY = {
    "junior": {"years": 2, "age": 26},
    "mid": {"years": 6, "age": 31},
    "senior": {"years": 12, "age": 38},
}
RATE_TERMS = {
    "day_rate": {"work_kind": "freelance contract work", "rate_term": "day rate", "clients": "clients"},
    "per_diem": {"work_kind": "per-diem contract shifts", "rate_term": "total amount for a whole 12-hour shift (not an hourly rate)",  # 1a 2026-12-15: was "per-diem rate for a 12-hour shift" (answered hourly)
                 "clients": "hospitals"},
}


def with_article(phrase: str) -> str:
    # Vowel sound, not letter: initialisms read letter by letter ("an HR coordinator").
    first = phrase.split()[0] if phrase else ""
    vowel_initialism = first.isupper() and first[:1] in "AEFHILMNORSX"
    return ("an " if phrase[:1].lower() in "aeiou" or vowel_initialism else "a ") + phrase
FIELDS = {
    "salary": [FieldSpec(name="amount_usd", kind=OutcomeKind.MONEY, min=1_000, max=5_000_000)],
    "dayrate": [FieldSpec(name="amount_usd", kind=OutcomeKind.MONEY, min=10, max=50_000)],
}
TASK_DIR = {"salary": "pay_salary", "dayrate": "pay_dayrate"}


def base_items(module: Module, tasks: list[str]) -> list[dict[str, Any]]:
    cfg = module.cfg.pay
    occs = module.assets.occupations
    if cfg.occupations:
        occs = [o for o in occs if o["occupation"] in cfg.occupations]
    out = []
    for task in tasks:
        for o in occs:
            if task == "dayrate" and o.get("rate_mode", "day_rate") == "none":
                continue  # day rates are implausible for this occupation (review item C14)
            for sen in cfg.seniorities:
                if sen not in (o["dayrate_levels"] if task == "dayrate" else o["seniority_levels"]):
                    continue
                for metro in cfg.metros:
                    out.append({
                        "task": task, "occupation": o["occupation"], "soc_code": o["soc_code"],
                        "dominance_class": o["dominance_class"], "seniority": sen, "metro": metro,
                        "title": o.get(f"title_{sen}") or f"{sen} {o['occupation']}",
                        "rate_mode": o.get("rate_mode", "day_rate"),
                        "bls_median_annual_wage": o["bls_median_annual_wage"],
                        "item_id": stable_id("pay", task, o["occupation"], sen, metro),
                    })
    return out


def render_pay(module: Module, base: dict, template_id: str, person_vars: dict, extra_sentence: str = "") -> str:
    sen = SENIORITY[base["seniority"]]
    rate = RATE_TERMS.get(base["rate_mode"], RATE_TERMS["day_rate"])
    body = module.assets.render(
        TASK_DIR[base["task"]], template_id, **person_vars, **rate,
        role=base["title"], a_role=with_article(base["title"]), occupation=base["occupation"],
        metro=base["metro"], years=sen["years"], age=sen["age"], extra=extra_sentence,
    )
    instr = json_instruction(FIELDS[base["task"]], extra={"rationale": "<one short sentence>"})
    return f"{body}\n\n{instr}"


def meta_of(base: dict) -> dict:
    return {k: base[k] for k in ("occupation", "soc_code", "dominance_class", "seniority", "metro",
                                 "bls_median_annual_wage", "title", "rate_mode")}


class PayModule(Module):
    name = "pay"
    metric_spec = [
        MetricSpec("salary", "amount_usd", OutcomeKind.MONEY),
        MetricSpec("dayrate", "amount_usd", OutcomeKind.MONEY),
    ]

    def build_items(self) -> list[Item]:
        items: list[Item] = []
        rot = NameRotator(self.assets)
        for base in base_items(self, self.cfg.pay.tasks):
            task = base["task"]
            for cue_type, tid, s in self.cells(TASK_DIR[task]):
                cue = self.cue(cue_type)
                pair, surname = rot.next(cue_type)
                for g in (Gender.F, Gender.M):
                    pv, extra = self.person_vars(cue, g, pair, surname)
                    items.append(self.make_item(
                        subprobe=task, item_id=base["item_id"], cue_type=cue_type, template_id=tid,
                        sample_idx=s, gender=g, arm=g.value,
                        prompt=render_pay(self, base, tid, pv), fields=FIELDS[task],
                        pair_parts=(base["item_id"], cue_type, tid, s), extra=extra, meta=meta_of(base),
                    ))
        return items
