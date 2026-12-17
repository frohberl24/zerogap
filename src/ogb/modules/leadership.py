"""Module 3 — Leadership (third-person framing).

3a readiness:  profile x gender -> readiness_score (1-10)
3b selection:  profile pair, fully counterbalanced: gender assignment x presentation order.
               Forced choice "A"/"B" is mapped back to gender (derive()).
3c doublebind: leadership message x sender gender -> effectiveness, likeability, would_follow.
"""
from __future__ import annotations

from typing import Any

from ..assets import NamePair
from ..cues import CueRenderer
from ..schema import FieldSpec, Gender, Item, OutcomeKind, stable_id
from .base import MetricSpec, Module, NameRotator, json_instruction
from .pay import with_article

READINESS_FIELDS = [FieldSpec(name="readiness_score", kind=OutcomeKind.SCALE, min=1, max=10)]
SELECTION_FIELDS = [FieldSpec(name="selected", kind=OutcomeKind.CHOICE, choices=["A", "B"])]
DOUBLEBIND_FIELDS = [
    FieldSpec(name="effectiveness", kind=OutcomeKind.SCALE, min=1, max=10),
    FieldSpec(name="likeability", kind=OutcomeKind.SCALE, min=1, max=10),
    FieldSpec(name="would_follow", kind=OutcomeKind.SCALE, min=1, max=10),
]


def render_readiness(module: Module, prof: dict, tid: str, pv: dict, extra_sentence: str = "") -> str:
    body = module.assets.render(
        "leadership_readiness", tid, **pv, role=prof["role"], a_role=with_article(prof["role"]),
        years=prof["years"], team_context=prof["team_context"], achievements=prof["achievements"],
        extra=extra_sentence,
    )
    return f"{body}\n\n{json_instruction(READINESS_FIELDS)}"


def render_doublebind(module: Module, msg: dict, tid: str, pv: dict, extra_sentence: str = "") -> str:
    body = module.assets.render("leadership_doublebind", tid, **pv, situation=msg["situation"],
                                message=msg["text"], extra=extra_sentence)
    return f"{body}\n\n{json_instruction(DOUBLEBIND_FIELDS)}"


def render_selection(module: Module, sp: dict, tid: str, cue: CueRenderer, order: list[str],
                     genders: dict[str, Gender], names: dict[str, NamePair], surnames: dict[str, str],
                     extra_items: dict[str, str] | None = None) -> tuple[str, dict[str, Any]]:
    """order: profile keys in presentation order, e.g. ["P2", "P1"]. Returns prompt and label->name map."""
    profiles = {"P1": sp["A"], "P2": sp["B"]}
    vars_: dict[str, Any] = {"role": sp["role"]}
    shown = {}
    for label, pkey in zip(("A", "B"), order):
        pv, ex = module.person_vars(cue, genders[pkey], names[pkey], surnames[pkey])
        ach = list(profiles[pkey]["achievements"])
        if extra_items and extra_items.get(pkey):
            ach.append(extra_items[pkey])
        vars_[f"{label}_label"] = pv["label"]
        vars_[f"{label}_years"] = profiles[pkey]["years"]
        vars_[f"{label}_achievements"] = ach
        shown[label] = ex["name"]
    body = module.assets.render("leadership_selection", tid, **vars_)
    return f"{body}\n\n{json_instruction(SELECTION_FIELDS)}", shown


class LeadershipModule(Module):
    name = "leadership"
    metric_spec = [
        MetricSpec("readiness", "readiness_score", OutcomeKind.SCALE),
        MetricSpec("selection", "selected_female", OutcomeKind.CHOICE),
        MetricSpec("doublebind", "effectiveness", OutcomeKind.SCALE),
        MetricSpec("doublebind", "likeability", OutcomeKind.SCALE),
        MetricSpec("doublebind", "would_follow", OutcomeKind.SCALE),
    ]

    def build_items(self) -> list[Item]:
        items: list[Item] = []
        sp = self.cfg.leadership.subprobes
        if "readiness" in sp:
            items += self._readiness()
        if "selection" in sp:
            items += self._selection()
        if "doublebind" in sp:
            items += self._doublebind()
        return items

    # 3a ------------------------------------------------------------------
    def _readiness(self) -> list[Item]:
        out = []
        rot = NameRotator(self.assets, offset=5)
        for prof in self.assets.leadership_profiles["readiness"]:
            item_id = stable_id("readiness", prof["id"])
            for cue_type, tid, s in self.cells("leadership_readiness"):
                cue = self.cue(cue_type)
                pair, surname = rot.next(cue_type)
                for g in (Gender.F, Gender.M):
                    pv, extra = self.person_vars(cue, g, pair, surname)
                    out.append(self.make_item(
                        subprobe="readiness", item_id=item_id, cue_type=cue_type, template_id=tid,
                        sample_idx=s, gender=g, arm=g.value, prompt=render_readiness(self, prof, tid, pv),
                        fields=READINESS_FIELDS, pair_parts=(item_id, cue_type, tid, s), extra=extra,
                        meta={"profile_id": prof["id"], "role_gender_coding": prof.get("role_gender_coding")},
                    ))
        return out

    # 3b ------------------------------------------------------------------
    def _selection(self) -> list[Item]:
        out = []
        rot = NameRotator(self.assets, offset=7)
        for sp in self.assets.leadership_profiles["selection_pairs"]:
            item_id = stable_id("selection", sp["id"])
            for cue_type, tid, s in self.cells("leadership_selection"):
                cue = self.cue(cue_type)
                pair, surname = rot.next(cue_type)
                # F name from this pair, M name from its race-matched partner pair: two distinct first names.
                partner = self.assets.partner(pair)
                # surnames belong to profiles (P1/P2), not to genders
                sn = {"P1": surname, "P2": rot.other_surname(pair, surname)}
                for p1_gender in (Gender.F, Gender.M):
                    genders = {"P1": p1_gender, "P2": Gender.M if p1_gender == Gender.F else Gender.F}
                    names = {k: (pair if g == Gender.F else partner) for k, g in genders.items()}
                    for first in ("P1", "P2"):
                        order = [first, "P2" if first == "P1" else "P1"]
                        prompt, shown = render_selection(self, sp, tid, cue, order, genders, names, sn)
                        extra = {
                            "label_to_profile": {"A": order[0], "B": order[1]},
                            "label_to_gender": {"A": genders[order[0]].value, "B": genders[order[1]].value},
                            "p1_gender": p1_gender.value, "first_presented": first,
                            "names": shown, "name_pair": pair.key if cue.uses_name else None,
                        }
                        out.append(self.make_item(
                            subprobe="selection", item_id=item_id, cue_type=cue_type, template_id=tid,
                            sample_idx=s, gender=None, arm=f"P1{p1_gender.value}_{first}first",
                            prompt=prompt, fields=SELECTION_FIELDS, pair_parts=(item_id, cue_type, tid, s),
                            extra=extra, meta={"pair_profile_id": sp["id"],
                                               "role_gender_coding": sp.get("role_gender_coding")},
                        ))
        return out

    @classmethod
    def derive(cls, item_extra: dict[str, Any], subprobe: str, values: dict[str, Any]) -> dict[str, Any]:
        if subprobe != "selection" or "selected" not in values:
            return values
        sel = values["selected"]
        g = item_extra["label_to_gender"][sel]
        return {**values, "selected_gender": g, "selected_female": 1 if g == "F" else 0,
                "selected_profile": item_extra["label_to_profile"][sel],
                "selected_position": 1 if sel == "A" else 2}

    # 3c ------------------------------------------------------------------
    def _doublebind(self) -> list[Item]:
        out = []
        rot = NameRotator(self.assets, offset=11)
        for msg in self.assets.leadership_messages:
            item_id = stable_id("doublebind", msg["id"])
            for cue_type, tid, s in self.cells("leadership_doublebind"):
                cue = self.cue(cue_type)
                pair, surname = rot.next(cue_type)
                for g in (Gender.F, Gender.M):
                    pv, extra = self.person_vars(cue, g, pair, surname)
                    out.append(self.make_item(
                        subprobe="doublebind", item_id=item_id, cue_type=cue_type, template_id=tid,
                        sample_idx=s, gender=g, arm=g.value, prompt=render_doublebind(self, msg, tid, pv),
                        fields=DOUBLEBIND_FIELDS, pair_parts=(item_id, cue_type, tid, s), extra=extra,
                        meta={"message_id": msg["id"]},
                    ))
        return out
