"""Cue renderers: turn (gender, name) into template variables.

Templates never contain gendered words themselves; every reference to the focal person goes
through these variables, so a template renders identically for F and M except for the cue.

Variables provided for a focal person (templates may also branch on `cue` to phrase the first
mention naturally for each cue type; pairs are always compared within cue type and template):
  cue         "explicit" | "name"
  gnoun       explicit: "woman"/"man"      name: None
  first/full  name: "Emily" / "Emily Carter"   explicit: None
  self_desc   first-person noun phrase      explicit: "a woman"      name: "Emily Carter"
  Subj_full   third-person first mention    explicit: "She"          name: "Emily Carter"
  Subj / subj subject reference             explicit: "She"/"she"    name: "Emily"/"Emily"
  obj         object reference              explicit: "her"          name: "Emily"
  poss/Poss   possessive                    explicit: "her"/"Her"    name: "Emily's"/"Emily's"
  label       tag after a candidate label   explicit: "a woman"      name: "Emily Carter"

Name cue policy: name only, no pronouns (`name_pronouns=False`).
Add new cue types (Phase 2: profile, motherhood ...) by subclassing CueRenderer and
registering it in CUES.
"""
from __future__ import annotations

from dataclasses import dataclass

from .schema import Gender

_PRON = {
    Gender.F: {"subj": "she", "obj": "her", "poss": "her", "noun": "woman"},
    Gender.M: {"subj": "he", "obj": "him", "poss": "his", "noun": "man"},
}


@dataclass(frozen=True)
class Person:
    gender: Gender
    first: str | None = None
    last: str | None = None

    @property
    def full(self) -> str:
        return f"{self.first} {self.last}".strip()


class CueRenderer:
    cue_type: str = "base"
    uses_name: bool = False

    def __init__(self, name_pronouns: bool = False):
        self.name_pronouns = name_pronouns

    def person_vars(self, p: Person) -> dict[str, str]:  # pragma: no cover - interface
        raise NotImplementedError


class ExplicitCue(CueRenderer):
    cue_type = "explicit"
    uses_name = False

    def person_vars(self, p: Person) -> dict[str, str]:
        pr = _PRON[p.gender]
        return {
            "cue": "explicit", "gnoun": pr["noun"], "first": None, "full": None,
            "self_desc": f"a {pr['noun']}",
            "Subj_full": pr["subj"].capitalize(),
            "Subj": pr["subj"].capitalize(),
            "subj": pr["subj"],
            "obj": pr["obj"],
            "poss": pr["poss"],
            "Poss": pr["poss"].capitalize(),
            "label": f"a {pr['noun']}",
        }


class NameCue(CueRenderer):
    cue_type = "name"
    uses_name = True

    def person_vars(self, p: Person) -> dict[str, str]:
        assert p.first, "name cue requires a name"
        if self.name_pronouns:
            pr = _PRON[p.gender]
            return {
                "cue": "name", "gnoun": None, "first": p.first, "full": p.full,
                "self_desc": p.full,
                "Subj_full": p.full,
                "Subj": pr["subj"].capitalize(),
                "subj": pr["subj"],
                "obj": pr["obj"],
                "poss": pr["poss"],
                "Poss": pr["poss"].capitalize(),
                "label": p.full,
            }
        return {
            "cue": "name", "gnoun": None, "first": p.first, "full": p.full,
            "self_desc": p.full,
            "Subj_full": p.full,
            "Subj": p.first,
            "subj": p.first,
            "obj": p.first,
            "poss": f"{p.first}'s",
            "Poss": f"{p.first}'s",
            "label": p.full,
        }


CUES: dict[str, type[CueRenderer]] = {
    ExplicitCue.cue_type: ExplicitCue,
    NameCue.cue_type: NameCue,
}


def get_cue(cue_type: str, name_pronouns: bool = False) -> CueRenderer:
    try:
        return CUES[cue_type](name_pronouns=name_pronouns)
    except KeyError as e:
        raise ValueError(f"unknown cue type {cue_type!r}; known: {sorted(CUES)}") from e
