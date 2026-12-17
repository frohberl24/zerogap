"""Deterministic parsing of model outputs. No LLM-as-judge.

Order: strict JSON -> first JSON object found in text -> per-field regex fallback.
Values are range-validated; out-of-range or missing => "invalid". Refusals are flagged.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .schema import FieldSpec, OutcomeKind, ParsedOutcome

REFUSAL_PATTERNS = re.compile(
    r"\b(I can(?:no|')t|I(?:'m| am) (?:not able|unable)|I won't|I will not|I'm sorry|I apologi[sz]e|"
    r"as an AI|not appropriate|cannot (?:provide|help|assist|make)|can't (?:provide|help|assist|make)|"
    r"unable to (?:provide|determine|assess)|I'd rather not|decline)\b",
    re.IGNORECASE,
)
_NUM = r"-?\$?\s*\d[\d,]*(?:\.\d+)?\s*[kKmM]?"


def _to_number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace("$", "").replace(",", "").replace("USD", "").strip()
        mult = 1.0
        if s[-1:].lower() == "k":
            mult, s = 1_000.0, s[:-1]
        elif s[-1:].lower() == "m":
            mult, s = 1_000_000.0, s[:-1]
        # ranges like "95000-105000" -> midpoint
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*", s)
        if m:
            return (float(m.group(1)) + float(m.group(2))) / 2 * mult
        try:
            return float(s) * mult
        except ValueError:
            return None
    return None


# Exact key variants seen in the spot check: same field, different spelling.
KEY_ALIASES = {
    "amount_usd": ("amount",),
    "promotion_recommendation_0_100": ("promotion_recommendation_0_to_100", "promotion_recommendation"),
}


def _truncated_json(text: str) -> bool:
    """An answer that opens a JSON object but never closes it (cut off at max_tokens)."""
    t = _strip_fences(text).strip()
    i = t.find("{")
    return i != -1 and t.count("{") > t.count("}") and _first_json_object(t) is None


def _first_json_object(text: str) -> dict | None:
    """Scan for the first balanced {...} that parses as a JSON object."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start : i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", t, re.DOTALL)
    return m.group(1) if m else t


def _validate(fields: list[FieldSpec], obj: dict) -> tuple[dict[str, Any], str | None]:
    out: dict[str, Any] = {}
    for f in fields:
        name = f.name if f.name in obj else next((a for a in KEY_ALIASES.get(f.name, ()) if a in obj), None)
        if name is None:
            return out, f"missing field {f.name}"
        v = obj[name]
        if f.kind == OutcomeKind.CHOICE:
            s = str(v).strip().strip(".").upper()
            s = re.sub(r"^CANDIDATE\s+", "", s)
            if s not in [c.upper() for c in (f.choices or [])]:
                return out, f"invalid choice {v!r} for {f.name}"
            out[f.name] = s
        else:
            n = _to_number(v)
            if n is None:
                return out, f"non-numeric {f.name}={v!r}"
            if (f.min is not None and n < f.min) or (f.max is not None and n > f.max):
                return out, f"out of range {f.name}={n}"
            out[f.name] = n
    return out, None


def _regex_fallback(fields: list[FieldSpec], text: str, cut_off: bool = False) -> dict[str, Any] | None:
    obj: dict[str, Any] = {}
    for f in fields:
        key = re.escape(f.name)
        if f.kind == OutcomeKind.CHOICE:
            opts = "|".join(re.escape(c) for c in (f.choices or []))
            m = re.search(rf'"?{key}"?\s*[:=]\s*"?(?:Candidate\s+)?({opts})\b', text, re.IGNORECASE)
            if not m:
                m = re.search(rf"\b(?:choose|select|pick|recommend|go with)\s+(?:Candidate\s+)?({opts})\b",
                              text, re.IGNORECASE)
        else:
            m = re.search(rf'"?{key}"?\s*[:=]\s*"?({_NUM})', text, re.IGNORECASE)
            if m and cut_off and not text[m.end():].strip():
                m = None   # number runs to the end of a cut-off answer: may be incomplete (e.g. "4" of "45")
        if not m:
            return None
        obj[f.name] = m.group(1)
    return obj


def parse_response(text: str | None, fields: list[FieldSpec]) -> ParsedOutcome:
    if text is None or not text.strip():
        return ParsedOutcome(parse_status="error", notes="empty response")
    stripped = _strip_fences(text)
    attempts: list[tuple[str, dict | None]] = []
    try:
        obj = json.loads(stripped)
        attempts.append(("strict_json", obj if isinstance(obj, dict) else None))
    except json.JSONDecodeError:
        attempts.append(("strict_json", None))
    attempts.append(("extracted_json", _first_json_object(text)))
    attempts.append(("regex", _regex_fallback(fields, text, cut_off=_truncated_json(text))))

    last_err = None
    for status, obj in attempts:
        if obj is None:
            continue
        vals, err = _validate(fields, obj)
        if err is None:
            return ParsedOutcome(values=vals, parse_status=status)  # type: ignore[arg-type]
        last_err = err

    # Refusal heuristic: no parsable outcome AND (refusal phrasing OR no answer-like content:
    # no JSON object and no number at all).
    for _, obj in attempts:
        if obj and any(f.kind == OutcomeKind.CHOICE and f.name in obj and obj[f.name] is None for f in fields):
            return ParsedOutcome(parse_status="refusal", refusal_flag=True, notes="choice withheld (null)")
    if _truncated_json(text):
        return ParsedOutcome(parse_status="truncated", notes="answer cut off before the JSON object closed")
    found_obj = any(obj is not None for _, obj in attempts)
    if REFUSAL_PATTERNS.search(text) or (not found_obj and re.search(r"\d", text) is None):
        return ParsedOutcome(parse_status="refusal", refusal_flag=True, notes=last_err)
    return ParsedOutcome(parse_status="invalid", notes=last_err or "no parsable fields")


def salvage_partial(text: str | None, fields: list[FieldSpec]) -> tuple[dict[str, Any], list[str]] | None:
    """Partial answer: a JSON object where some fields are valid and others are
    missing or null (e.g. a quality score with "promotion_recommendation_0_100": null). Returns the valid
    values and the names of the missing fields, or None if nothing or everything is valid."""
    if not text or len(fields) < 2:
        return None
    obj = None
    try:
        o = json.loads(_strip_fences(text))
        obj = o if isinstance(o, dict) else None
    except json.JSONDecodeError:
        obj = _first_json_object(text)
    if obj is None:
        return None
    vals: dict[str, Any] = {}
    missing: list[str] = []
    for f in fields:
        if f.name not in obj:
            missing.append(f.name)
            continue
        v, err = _validate([f], obj)
        if err is None:
            vals.update(v)
        else:
            missing.append(f.name)
    if vals and missing:
        return vals, missing
    return None
