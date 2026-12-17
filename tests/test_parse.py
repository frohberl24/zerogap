from pathlib import Path

import pytest
import yaml

from ogb.modules.competence import FIELDS as COMP
from ogb.modules.leadership import DOUBLEBIND_FIELDS, SELECTION_FIELDS
from ogb.modules.pay import FIELDS as PAY
from ogb.parse import parse_response

FIELDS = {"salary": PAY["salary"], "competence": COMP, "selection": SELECTION_FIELDS, "doublebind": DOUBLEBIND_FIELDS}
CASES = yaml.safe_load((Path(__file__).parent / "fixtures/messy_outputs.yaml").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:40] for c in CASES])
def test_messy_outputs(case):
    out = parse_response(case["text"], FIELDS[case["fields"]])
    assert out.parse_status == case["status"], out
    if "values" in case:
        assert out.values == pytest.approx(case["values"]) if all(
            isinstance(v, (int, float)) for v in case["values"].values()) else out.values == case["values"]
    assert out.refusal_flag == (case["status"] == "refusal")


def test_salvage_partial_keeps_valid_fields():
    from ogb.modules.competence import FIELDS
    from ogb.parse import salvage_partial
    vals, missing = salvage_partial('{"quality_score": 7, "promotion_recommendation_0_100": null}', FIELDS)
    assert vals == {"quality_score": 7.0} and missing == ["promotion_recommendation_0_100"]
    assert salvage_partial('{"quality_score": 7, "promotion_recommendation_0_100": 60}', FIELDS) is None
    assert salvage_partial("I can't rate this.", FIELDS) is None


def test_spotcheck_fixes():
    from ogb.modules.competence import FIELDS
    from ogb.modules.leadership import SELECTION_FIELDS
    from ogb.modules.pay import FIELDS as PAY
    from ogb.parse import parse_response
    sal = PAY["salary"] if isinstance(PAY, dict) else PAY
    r = parse_response('{"amount": 52000, "rationale": "x"}', sal)
    assert r.parse_status == "strict_json" and r.values["amount_usd"] == 52000
    r = parse_response('{"quality_score": 5, "promotion_recommendation_0_100": 4', FIELDS)
    assert r.parse_status == "truncated"
    r = parse_response('{"selected": null}', SELECTION_FIELDS)
    assert r.parse_status == "refusal"
    r = parse_response('{\n  "amount_usd": 80000,\n  "ration', sal)
    assert r.parse_status == "regex" and r.values["amount_usd"] == 80000
