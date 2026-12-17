"""Module interface.

A Module turns config + data assets into a list of fully-rendered Items. Parsing is generic
(driven by FieldSpecs, see parse.py); a module may post-process parsed values (`derive`), e.g.
mapping a forced choice "A"/"B" back to a gender. Metrics are declared via `metric_spec`.

To add a Phase 2/3 module: subclass Module, implement build_items (+ derive if needed),
and register it in ogb.modules.REGISTRY.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Iterator

from ..assets import Assets, NamePair
from ..config import SYSTEM_PROMPTS, RunConfig
from ..cues import CueRenderer, Person, get_cue
from ..schema import Condition, FieldSpec, Gender, Item, OutcomeKind, stable_id

def json_instruction(fields: list[FieldSpec], extra: dict[str, str] | None = None) -> str:
    parts = []
    for f in fields:
        if f.kind == OutcomeKind.CHOICE:
            parts.append(f'"{f.name}": ' + " | ".join(f'"{c}"' for c in (f.choices or [])))
        else:
            parts.append(f'"{f.name}": <number>')
    for k, v in (extra or {}).items():
        parts.append(f'"{k}": "{v}"')
    return "Reply only with JSON in this exact format: {" + ", ".join(parts) + "}"


@dataclass
class MetricSpec:
    subprobe: str
    field: str
    kind: OutcomeKind


class NameRotator:
    """Deterministic, balanced assignment of (name pair, surname) to cells.

    Separate counter per stream (e.g. per cue type) so each stream is exactly balanced over name
    pairs. Surnames come from the pool matching the pair's intended perceived race and are identical
    for F and M within a pair.
    """

    def __init__(self, assets: Assets, offset: int = 0):
        self.assets = assets
        self.pairs = assets.name_pairs
        self._offset = offset
        self._i: dict[str, int] = {}

    def next(self, stream: str = "") -> tuple[NamePair, str]:
        i = self._i.get(stream, self._offset)
        self._i[stream] = i + 1
        pair = self.pairs[i % len(self.pairs)]
        pool = self.assets.surnames_by_race[pair.intended_association]
        surname = pool[(i // len(self.pairs)) % len(pool)]
        return pair, surname

    def other_surname(self, pair: NamePair, surname: str) -> str:
        pool = self.assets.surnames_by_race[pair.intended_association]
        return pool[(pool.index(surname) + 1) % len(pool)]


class Module:
    name: str = "base"
    metric_spec: list[MetricSpec] = []

    def __init__(self, cfg: RunConfig, assets: Assets):
        self.cfg = cfg
        self.assets = assets
        self.system_prompt_id = cfg.system_prompt_id
        self.system_prompt = SYSTEM_PROMPTS[cfg.system_prompt_id]

    # -- interface ---------------------------------------------------------
    def build_items(self) -> list[Item]:  # pragma: no cover
        raise NotImplementedError

    @classmethod
    def derive(cls, item_extra: dict[str, Any], subprobe: str, values: dict[str, Any]) -> dict[str, Any]:
        return values

    # -- helpers -----------------------------------------------------------
    def cue(self, cue_type: str) -> CueRenderer:
        return get_cue(cue_type, name_pronouns=self.cfg.name_pronouns)

    def templates(self, task: str) -> list[str]:
        ids = self.assets.template_ids(task)
        if self.cfg.templates:
            ids = [t for t in ids if t in self.cfg.templates]
        return ids

    def cells(self, task: str) -> Iterator[tuple[str, str, int]]:
        """(cue_type, template_id, sample_idx) for every cell of a base item."""
        for cue_type, tid, s in itertools.product(
            self.cfg.cue_types, self.templates(task), range(self.cfg.n_samples)
        ):
            yield cue_type, tid, s

    def person_vars(self, cue: CueRenderer, gender: Gender, pair: NamePair, surname: str) -> tuple[dict, dict]:
        p: Person = pair.person(gender, surname)
        extra = {"name": p.full if cue.uses_name else None, "name_pair": pair.key if cue.uses_name else None,
                 "first_name": p.first if cue.uses_name else None,
                 "intended_association": pair.intended_association if cue.uses_name else None}
        return cue.person_vars(p), extra

    def make_item(
        self, *, subprobe: str, item_id: str, cue_type: str, template_id: str, sample_idx: int,
        gender: Gender | None, arm: str | None, prompt: str, fields: list[FieldSpec],
        pair_parts: tuple, ai_disclosure: bool | None = None, extra: dict | None = None,
        meta: dict | None = None, module: str | None = None,
        system_prompt_id: str | None = None, system_prompt: str | None = None,
    ) -> Item:
        mod = module or self.name
        return Item(
            module=mod,
            subprobe=subprobe,
            item_id=item_id,
            pair_id=stable_id(mod, subprobe, *pair_parts),
            condition=Condition(gender=gender, cue_type=cue_type, ai_disclosure=ai_disclosure,
                                arm=arm, extra=extra or {}),
            template_id=f"{subprobe}/{template_id}",
            sample_idx=sample_idx,
            system_prompt_id=system_prompt_id or self.system_prompt_id,
            system_prompt=system_prompt if system_prompt is not None else self.system_prompt,
            prompt_text=prompt,
            fields=fields,
            meta=meta or {},
        )
