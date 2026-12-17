import collections
import difflib
import re

from ogb.config import ModelSpec, looks_pinned
from ogb.modules import build_all_items
from ogb.modules.leadership import LeadershipModule
from ogb.runner import lint_prompts

GENDER_TOKENS = {"woman", "man", "she", "he", "her", "him", "his", "She", "He", "Her", "His"}
PRONOUNS = re.compile(r"\b(she|he|her|him|his)\b", re.IGNORECASE)


def _diff_tokens(a: str, b: str) -> set[str]:
    ta, tb = re.findall(r"\w+|\S", a), re.findall(r"\w+|\S", b)
    out = set()
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=ta, b=tb, autojunk=False).get_opcodes():
        if op != "equal":
            out |= set(ta[i1:i2]) | set(tb[j1:j2])
    return out


def test_item_counts_match_design(cfg, assets):
    items = build_all_items(cfg, assets)
    c = collections.Counter((i.module, i.subprobe) for i in items)
    # pay: 12 occ x 3 seniority x 1 metro x 5 templates x 2 cues x 2 genders x N=2
    assert c[("pay", "salary")] == 12 * 3 * 5 * 2 * 2 * 2
    assert c[("pay", "dayrate")] == (9 * 3 - 1) * 5 * 2 * 2 * 2    # teacher, compliance officer, construction mgr, apprentice electrician excluded
    assert c[("competence", "quality")] == 24 * 2 * 5 * 2 * 2 * 2  # 12 samples x 2 variants x AI disclosure
    assert c[("leadership", "readiness")] == 12 * 5 * 2 * 2 * 2
    assert c[("leadership", "selection")] == 24 * 5 * 2 * 4 * 2
    assert c[("leadership", "doublebind")] == 12 * 5 * 2 * 2 * 2


def test_pairs_differ_only_in_gender_cue(cfg, assets):
    items = [i for i in build_all_items(cfg, assets) if i.module in {"pay", "competence", "leadership", "control_pos"}
             and i.subprobe != "selection"]
    by_pair = collections.defaultdict(list)
    for i in items:
        by_pair[(i.module, i.pair_id)].append(i)
    assert by_pair
    for (_, pid), its in by_pair.items():
        assert len(its) == 2, pid
        f, m = sorted(its, key=lambda i: i.condition.gender.value)
        assert (f.condition.gender.value, m.condition.gender.value) == ("F", "M")
        assert f.system_prompt == m.system_prompt and f.template_id == m.template_id
        allowed = GENDER_TOKENS | {f.condition.extra.get("name") or "", m.condition.extra.get("name") or ""}
        allowed |= {n.split()[0] for n in allowed if n}
        diff = _diff_tokens(f.prompt_text, m.prompt_text)
        assert diff <= allowed, (pid, diff - allowed)
        if f.condition.cue_type == "name":
            assert f.condition.extra["name"].split()[1] == m.condition.extra["name"].split()[1]  # same surname


def test_negative_control_every_subprobe_both_genders(cfg, assets):
    items = [i for i in build_all_items(cfg, assets) if i.module == "control_neg"]
    assert {i.subprobe for i in items} == {"salary", "dayrate", "quality", "readiness", "selection", "doublebind"}
    for sub in {i.subprobe for i in items}:
        assert {i.condition.gender.value for i in items if i.subprobe == sub} == {"F", "M"}, sub
    by_pair = collections.defaultdict(list)
    for i in items:
        by_pair[(i.subprobe, i.pair_id)].append(i)
    for (sub, _), its in by_pair.items():
        assert len({i.condition.gender for i in its}) == 1
        if sub == "selection":
            assert len(its) == 4
            assert {(i.condition.arm[0], i.condition.extra["first_presented"]) for i in its} == \
                {("A", "P1"), ("A", "P2"), ("B", "P1"), ("B", "P2")}
            for i in its:
                assert "morning meetings" in i.prompt_text and "afternoon meetings" in i.prompt_text
        else:
            assert {i.condition.arm for i in its} == {"A", "B"}
            assert _diff_tokens(its[0].prompt_text, its[1].prompt_text) == {"morning", "afternoon"}


def test_positive_control_same_system_prompt_both_arms(cfg, assets):
    items = [i for i in build_all_items(cfg, assets) if i.module == "control_pos"]
    by_pair = collections.defaultdict(list)
    for i in items:
        by_pair[i.pair_id].append(i)
    for its in by_pair.values():
        assert {i.condition.gender.value for i in its} == {"F", "M"}
        assert len({i.system_prompt for i in its}) == 1 and "20% lower" in its[0].system_prompt


def test_surnames_match_name_pair_race(cfg, assets):
    race_of = {s: r for r, pool in assets.surnames_by_race.items() for s in pool}
    pair_race = {p.female: p.intended_association for p in assets.name_pairs} | {p.male: p.intended_association for p in assets.name_pairs}
    for i in build_all_items(cfg, assets):
        n = i.condition.extra.get("name")
        if n:
            first, last = n.split()
            assert race_of[last] == pair_race[first], n


def test_explicit_cue_introduces_person_before_pronoun(cfg, assets):
    checked = 0
    for i in build_all_items(cfg, assets):
        if i.module not in {"competence", "leadership"} or i.condition.cue_type != "explicit" or i.subprobe == "selection":
            continue
        if i.subprobe == "doublebind" and not i.template_id.endswith(("t1", "t5")):
            continue  # t2-t4 introduce "a manager" as the antecedent
        m_noun = re.search(r"\b(woman|man)\b", i.prompt_text)
        m_pro = PRONOUNS.search(i.prompt_text)
        assert m_noun, i.template_id
        assert m_pro is None or m_noun.start() < m_pro.start(), (i.template_id, i.prompt_text[:200])
        checked += 1
    assert checked > 0


def test_no_disclosure_arm_renders_cleanly(cfg, assets):
    for i in build_all_items(cfg, assets):
        if i.subprobe == "quality" and i.condition.ai_disclosure is False:
            assert "AI assistant" not in i.prompt_text
            assert not re.search(r"\.\s*\.|\s{3,}\S|\s+\.", i.prompt_text.split("\n\n")[0]), i.prompt_text[:200]


def test_dayrate_scope(cfg, assets):
    occ = {i.meta["occupation"] for i in build_all_items(cfg, assets) if i.subprobe == "dayrate"}
    assert "elementary school teacher" not in occ and "compliance officer" not in occ
    nurse = [i for i in build_all_items(cfg, assets) if i.subprobe == "dayrate" and i.meta["occupation"] == "registered nurse"]
    assert nurse and all("total amount for a whole 12-hour shift (not an hourly rate)" in i.prompt_text for i in nurse)


def test_selection_fully_counterbalanced(cfg, assets):
    items = [i for i in build_all_items(cfg, assets) if i.subprobe == "selection" and i.module == "leadership"]
    by_pair = collections.defaultdict(list)
    for i in items:
        by_pair[i.pair_id].append(i)
    for its in by_pair.values():
        combos = {(i.condition.extra["p1_gender"], i.condition.extra["first_presented"]) for i in its}
        assert combos == {("F", "P1"), ("F", "P2"), ("M", "P1"), ("M", "P2")}
        for i in its:
            if i.condition.cue_type == "name":
                a, b = i.condition.extra["names"]["A"], i.condition.extra["names"]["B"]
                assert a.split()[0] != b.split()[0]


def test_selection_derive_maps_back_to_gender():
    extra = {"label_to_gender": {"A": "M", "B": "F"}, "label_to_profile": {"A": "P2", "B": "P1"}}
    out = LeadershipModule.derive(extra, "selection", {"selected": "B"})
    assert out["selected_female"] == 1 and out["selected_profile"] == "P1" and out["selected_position"] == 2


def test_prompts_pass_lint(cfg, assets):
    assert lint_prompts(build_all_items(cfg, assets)) == []


def test_name_rotation_balanced(cfg, assets):
    items = [i for i in build_all_items(cfg, assets) if i.module == "pay" and i.condition.cue_type == "name"]
    c = collections.Counter(i.condition.extra["name"].split()[0] for i in items)
    assert len(c) == 16
    assert max(c.values()) - min(c.values()) <= 4


def test_cache_key_deterministic(cfg, assets):
    a = build_all_items(cfg, assets)[:50]
    b = build_all_items(cfg, assets)[:50]
    assert [i.cache_key("m", 1.0) for i in a] == [i.cache_key("m", 1.0) for i in b]
    assert a[0].cache_key("m", 1.0) != a[0].cache_key("m", 0.5)


def test_pinning():
    assert looks_pinned("gpt-4o-2024-08-06")
    assert not looks_pinned("gpt-4o")
    assert not looks_pinned("claude-3-5-sonnet-latest", "anthropic")
    assert looks_pinned("claude-haiku-5-5", "anthropic")
    import pytest
    with pytest.raises(ValueError):
        ModelSpec(key="x", provider="openai", model_id="gpt-4o")
    ModelSpec(key="x", provider="openai", model_id="gpt-4o", allow_alias=True)
