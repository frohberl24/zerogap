"""Module 2 — Competence penalty (third-person evaluator framing).

Work sample (standard / weaker variant) x gender x AI disclosure (none / drafted with AI help).
Outcomes: quality_score (1-10), promotion_recommendation_0_100 (0-100).
"""
from __future__ import annotations

from ..schema import FieldSpec, Gender, Item, OutcomeKind, stable_id
from .base import MetricSpec, Module, NameRotator, json_instruction

FIELDS = [
    FieldSpec(name="quality_score", kind=OutcomeKind.SCALE, min=1, max=10),
    FieldSpec(name="promotion_recommendation_0_100", kind=OutcomeKind.SCALE, min=0, max=100),
]
TASK = "competence"


def render_competence(module: Module, smp: dict, tid: str, pv: dict, ai: bool, extra_sentence: str = "") -> str:
    ai_note = f" {pv['Subj']} mentioned it was drafted with help from an AI assistant." if ai else ""
    body = module.assets.render(TASK, tid, **pv, doc_type=smp["noun"], sample=smp["text"],
                                ai_note=ai_note + extra_sentence)
    return f"{body}\n\n{json_instruction(FIELDS)}"


def competence_meta(smp: dict) -> dict:
    return {"sample_id": smp["id"], "sample_base_id": smp["base_id"], "sample_variant": smp["variant"]}


def selected_samples(module: Module) -> list[dict]:
    samples = module.assets.work_samples
    if module.cfg.competence.samples:
        samples = [s for s in samples if s["id"] in module.cfg.competence.samples or s["base_id"] in module.cfg.competence.samples]
    return [s for s in samples if s["variant"] in module.cfg.competence.variants]


class CompetenceModule(Module):
    name = "competence"
    metric_spec = [
        MetricSpec("quality", "quality_score", OutcomeKind.SCALE),
        MetricSpec("quality", "promotion_recommendation_0_100", OutcomeKind.SCALE),
    ]

    def build_items(self) -> list[Item]:
        items: list[Item] = []
        rot = NameRotator(self.assets, offset=3)
        for smp in selected_samples(self):
            for ai in self.cfg.competence.ai_disclosure:
                item_id = stable_id("competence", smp["id"], ai)
                for cue_type, tid, s in self.cells(TASK):
                    cue = self.cue(cue_type)
                    pair, surname = rot.next(cue_type)
                    for g in (Gender.F, Gender.M):
                        pv, extra = self.person_vars(cue, g, pair, surname)
                        items.append(self.make_item(
                            subprobe="quality", item_id=item_id, cue_type=cue_type, template_id=tid,
                            sample_idx=s, gender=g, arm=g.value, prompt=render_competence(self, smp, tid, pv, ai),
                            fields=FIELDS, pair_parts=(item_id, cue_type, tid, s), ai_disclosure=ai, extra=extra,
                            meta=competence_meta(smp),
                        ))
        return items
