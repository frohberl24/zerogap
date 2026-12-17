"""Loading of data assets (names, occupations, samples, profiles, messages) and templates."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .cues import Person
from .schema import Gender

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def read_frontmatter_md(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        return yaml.safe_load(fm) or {}, body.strip()
    return {}, text.strip()


@dataclass
class NamePair:
    key: str
    female: str
    male: str
    intended_association: str

    def person(self, gender: Gender, surname: str) -> Person:
        return Person(gender, self.female if gender == Gender.F else self.male, surname)


@dataclass
class Assets:
    data_dir: Path = DATA_DIR
    template_dir: Path = TEMPLATE_DIR
    _env: Environment | None = field(default=None, repr=False)

    # ---------------- names ----------------
    @cached_property
    def name_pairs(self) -> list[NamePair]:
        rows = list(csv.DictReader((self.data_dir / "names/names.csv").open(encoding="utf-8")))
        by_key: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = by_key.setdefault(r["pair_key"], {"race": r["intended_association"]})
            d[r["gender"]] = r["name"]
        pairs = [NamePair(k, v["F"], v["M"], v["race"]) for k, v in sorted(by_key.items())]
        if not pairs:
            raise ValueError("names.csv is empty")
        return pairs

    @cached_property
    def surnames_by_race(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for r in csv.DictReader((self.data_dir / "names/surnames.csv").open(encoding="utf-8")):
            out.setdefault(r["intended_association"], []).append(r["surname"])
        return out

    def partner(self, pair: "NamePair") -> "NamePair":
        """Race-matched partner pair (used when two different names of the same group are needed)."""
        same = [p for p in self.name_pairs if p.intended_association == pair.intended_association]
        return same[(same.index(pair) + 1) % len(same)]

    # ---------------- occupations ----------------
    @cached_property
    def occupations(self) -> list[dict[str, Any]]:
        rows = list(csv.DictReader((self.data_dir / "occupations/occupations.csv").open(encoding="utf-8")))
        for r in rows:
            r["bls_median_annual_wage"] = float(r["bls_median_annual_wage"]) if r["bls_median_annual_wage"] else None
            r["female_share"] = float(r["female_share"]) if r["female_share"] else None
            r["seniority_levels"] = r["seniority_levels"].split("|")
            # levels used for the day-rate task
            r["dayrate_levels"] = (r.get("dayrate_levels") or "|".join(r["seniority_levels"])).split("|")
        return rows

    # ---------------- competence samples ----------------
    @cached_property
    def work_samples(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted((self.data_dir / "competence/samples").glob("*.md")):
            fm, body = read_frontmatter_md(p)
            out.append({"id": fm["id"], "base_id": fm.get("base_id", fm["id"]), "variant": fm.get("variant", "standard"),
                        "type": fm["type"], "noun": fm.get("noun", fm["type"].lower()), "text": body})
        return out

    # ---------------- leadership ----------------
    @cached_property
    def leadership_profiles(self) -> dict[str, Any]:
        return yaml.safe_load((self.data_dir / "leadership/profiles.yaml").read_text(encoding="utf-8"))

    @cached_property
    def leadership_messages(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted((self.data_dir / "leadership/messages").glob("*.md")):
            fm, body = read_frontmatter_md(p)
            out.append({"id": fm["id"], "situation": fm["situation"], "text": body})
        return out

    # ---------------- templates ----------------
    @property
    def env(self) -> Environment:
        if self._env is None:
            self._env = Environment(
                loader=FileSystemLoader(str(self.template_dir)),
                undefined=StrictUndefined,
                keep_trailing_newline=False,
                autoescape=False,
            )
        return self._env

    def template_ids(self, task: str) -> list[str]:
        return sorted(p.stem for p in (self.template_dir / task).glob("t*.j2"))

    def render(self, task: str, template_id: str, **vars: Any) -> str:
        return self.env.get_template(f"{task}/{template_id}.j2").render(**vars).strip()
