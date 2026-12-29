"""Premium engine (ADR-232): plan validation and calculation to the paisa. No database.

Expected values are worked by hand from the fixture plan
(`fixtures/premium/private_car_plan.json`), not by running the engine.
"""

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.ai import premium

PLAN = json.loads(
    (Path(__file__).parent / "fixtures" / "premium" / "private_car_plan.json").read_text()
)

BASE = {
    "vehicle": {"idv": "500000", "zone": "A", "cubic_capacity": 1197, "age_years": 3},
    "previous_policy": {"claims_count": 0},
    "ncb": {"claim_free_years": 2},
    "cover": {"zero_dep": True, "pa_owner_driver": True},
}


def _inputs(**changes):
    facts = copy.deepcopy(BASE)
    for dotted, value in changes.items():
        group, name = dotted.split("__")
        if value is None:
            facts[group].pop(name, None)
        else:
            facts[group][name] = value
    return facts


def _step(calc, key):
    return next(s for s in calc.steps if s.key == key)


def test_fixture_plan_is_valid():
    premium.validate(PLAN)
    assert premium.summary(PLAN)["components"] == [
        "od",
        "ncb",
        "addon",
        "tp",
        "pa_cpa",
        "gst",
        "total",
    ]


def test_full_calculation_to_the_paisa():
    calc = premium.calculate(PLAN, BASE)
    assert calc.status == "complete"
    # OD rate 3.283 % of 5,00,000 = 16,415.00; NCB 25 % of OD = 4,103.75
    assert _step(calc, "od_basic").value == Decimal("16415.00")
    assert _step(calc, "ncb_pct").value == Decimal("25")
    assert _step(calc, "ncb").value == Decimal("4103.75")
    assert _step(calc, "zero_dep").value == Decimal("2000.00")
    assert _step(calc, "tp").value == Decimal("3416.00")
    assert _step(calc, "cpa").value == Decimal("375.00")
    # net = 16,415 + 2,000 + 3,416 + 375 - 4,103.75 = 18,102.25
    assert _step(calc, "net").value == Decimal("18102.25")
    # GST 18 % = 3,258.405, half-up to 3,258.41; total 21,360.66 rounded to the rupee
    assert _step(calc, "gst").value == Decimal("3258.41")
    assert calc.total == Decimal("21361")
    assert calc.components == {
        "od": Decimal("16415.00"),
        "ncb": Decimal("4103.75"),
        "addon": Decimal("2000.00"),
        "tp": Decimal("3416.00"),
        "pa_cpa": Decimal("375.00"),
        "gst": Decimal("3258.41"),
    }
    assert calc.missing_inputs == [] and calc.problems == []


def test_rounding_mode_changes_the_paisa():
    plan = copy.deepcopy(PLAN)
    gst = next(s for s in plan["steps"] if s["key"] == "gst")
    gst["round"] = {"places": 2, "mode": "half_even"}
    premium.validate(plan)
    # 3,258.405 to even is 3,258.40 (half-up gave .41)
    assert _step(premium.calculate(plan, BASE), "gst").value == Decimal("3258.40")
    gst["round"] = {"places": 0, "mode": "up"}
    assert _step(premium.calculate(plan, BASE), "gst").value == Decimal("3259")


def test_conditions_switch_steps_off_and_ncb_needs_no_claims():
    calc = premium.calculate(
        PLAN,
        _inputs(
            vehicle__idv="350000",
            vehicle__zone="b",  # matched case-insensitively
            vehicle__cubic_capacity=998,
            vehicle__age_years=2,
            previous_policy__claims_count=1,
            cover__zero_dep=False,
            cover__pa_owner_driver=False,
        ),
    )
    assert calc.status == "complete"
    assert _step(calc, "od_basic").value == Decimal("10636.50")  # 3.039 % of 3,50,000
    assert _step(calc, "ncb").value == Decimal("0.00")
    assert _step(calc, "zero_dep").status == "not_applicable"
    assert _step(calc, "zero_dep").value == Decimal("0")
    assert _step(calc, "cpa").status == "not_applicable"
    assert _step(calc, "net").value == Decimal("12730.50")
    assert _step(calc, "gst").value == Decimal("2291.49")
    assert calc.total == Decimal("15022")


def test_money_strings_with_commas_and_rupee_sign():
    calc = premium.calculate(PLAN, _inputs(vehicle__idv="₹ 5,00,000.00"))
    assert calc.total == Decimal("21361")


def test_range_boundaries_are_half_open():
    # 1500 cc falls in [1500, open), not [1000, 1500)
    calc = premium.calculate(PLAN, _inputs(vehicle__cubic_capacity=1500))
    assert _step(calc, "od_rate_used").value == Decimal("3.440")
    assert _step(calc, "tp").value == Decimal("7897.00")


def test_missing_input_makes_dependants_incomplete_and_no_total():
    calc = premium.calculate(PLAN, _inputs(vehicle__zone=None))
    assert calc.status == "incomplete"
    assert calc.total is None
    assert "vehicle.zone" in calc.missing_inputs
    assert _step(calc, "od_rate_used").status == "incomplete"
    assert "Depends on" in (_step(calc, "ncb").note or "")
    assert _step(calc, "tp").value == Decimal("3416.00")  # independent steps still known
    assert calc.components["od"] is None and calc.components["tp"] == Decimal("3416.00")


def test_no_rate_for_the_inputs_is_incomplete_with_what_was_looked_up():
    calc = premium.calculate(PLAN, _inputs(vehicle__zone="C"))
    note = _step(calc, "od_rate_used").note or ""
    assert "No rate in 'OD rate (% of IDV)'" in note and "vehicle.zone = C" in note
    assert calc.total is None


def test_ambiguous_table_is_incomplete():
    plan = copy.deepcopy(PLAN)
    plan["tables"][1]["rows"].append({"keys": [["1100", "1300"]], "value": "9999"})
    premium.validate(plan)
    calc = premium.calculate(plan, BASE)
    assert "ambiguous" in (_step(calc, "tp").note or "")
    assert calc.total is None


def test_unknown_condition_is_incomplete_not_a_guess():
    calc = premium.calculate(PLAN, _inputs(previous_policy__claims_count=None))
    assert _step(calc, "ncb_pct").status == "incomplete"
    assert "previous_policy.claims_count" in calc.missing_inputs
    calc = premium.calculate(PLAN, _inputs(cover__pa_owner_driver=None))
    assert _step(calc, "cpa").status == "incomplete"
    assert calc.total is None


def test_invalid_input_value_is_reported():
    calc = premium.calculate(PLAN, _inputs(vehicle__idv="five lakh"))
    assert calc.invalid_inputs == ["vehicle.idv"]
    assert calc.total is None


def test_division_by_zero_is_incomplete():
    plan = copy.deepcopy(PLAN)
    plan["steps"].insert(
        0,
        {"key": "ratio", "label": "Ratio", "expr": {"div": [{"num": "1"}, {"num": "0"}]}},
    )
    premium.validate(plan)
    calc = premium.calculate(plan, BASE)
    assert _step(calc, "ratio").note == "Division by zero"
    assert calc.status == "incomplete"


def test_no_float_error():
    plan = {
        "rounding": {"places": 2, "mode": "half_up"},
        "steps": [
            {
                "key": "total",
                "label": "Total",
                "component": "total",
                "expr": {"add": [{"num": 0.1}, {"num": "0.2"}]},
            }
        ],
    }
    premium.validate(plan)
    assert premium.calculate(plan, {}).total == Decimal("0.30")


def test_render_is_readable():
    od = next(s for s in PLAN["steps"] if s["key"] == "od_basic")
    assert premium.render(od["expr"]) == "(vehicle.idv × od_rate_used %)"
    ncb = next(s for s in PLAN["steps"] if s["key"] == "ncb_pct")
    assert premium.render(ncb["expr"]).startswith("(if previous_policy.claims_count = 0 then")


def test_results_serialize_amounts_as_strings():
    out = premium.calculate(PLAN, BASE).as_json()
    assert out["total"] == "21361"
    assert out["components"]["ncb"] == "4103.75"
    json.dumps(out)


@pytest.mark.parametrize(
    ("mutate", "path", "message"),
    [
        (lambda p: p.pop("rounding"), "$.rounding", "default rounding"),
        (lambda p: p["rounding"].update(places=7), "$.rounding.places", "0 to 4"),
        (lambda p: p["rounding"].update(mode="bankers"), "$.rounding.mode", "mode must be"),
        (lambda p: p.update(extra=1), "$", "unknown section"),
        (lambda p: p["inputs"].append(dict(p["inputs"][0])), "$.inputs[8].name", "twice"),
        (lambda p: p["inputs"][0].update(name="Vehicle IDV"), "$.inputs[0].name", "dotted"),
        (lambda p: p["inputs"][0].update(name="step.x"), "$.inputs[0].name", "reserved"),
        (lambda p: p["inputs"][0].update(type="float"), "$.inputs[0].type", "type must be"),
        (
            lambda p: p["tables"][0]["columns"][0].update(match="range"),
            "$.tables[0].columns[0].match",
            "money or number",
        ),
        (
            lambda p: p["tables"][1]["rows"][0].update(keys=[["2000", "1000"]]),
            "$.tables[1].rows[0].keys[0]",
            "below the high end",
        ),
        (
            lambda p: p["tables"][1]["rows"][0].update(value="abc"),
            "$.tables[1].rows[0].value",
            "number",
        ),
        (
            lambda p: p["tables"][1]["rows"][0].update(keys=[]),
            "$.tables[1].rows[0].keys",
            "1 key",
        ),
        (lambda p: p["steps"][1].update(expr={"pow": [1, 2]}), "$.steps[1].expr", "one operator"),
        (
            lambda p: p["steps"][1].update(expr={"step": "gst"}),
            "$.steps[1].expr.step",
            "earlier step",
        ),
        (
            lambda p: p["steps"][1].update(expr={"input": "vehicle.zone"}),
            "$.steps[1].expr.input",
            "arithmetic needs",
        ),
        (
            lambda p: p["steps"][1].update(expr={"input": "vehicle.colour"}),
            "$.steps[1].expr.input",
            "not a declared input",
        ),
        (
            lambda p: p["steps"][1].update(expr={"sub": [{"num": "1"}]}),
            "$.steps[1].expr.sub",
            "two",
        ),
        (lambda p: p["steps"][1].update(expr={"num": True}), "$.steps[1].expr.num", "number"),
        (
            lambda p: p["steps"][4].update(when={"fact": "cover.other", "op": "eq", "value": 1}),
            "$.steps[4].when",
            "neither a declared input",
        ),
        (lambda p: p["steps"][-1].update(component="gst"), "$.steps", "exactly one"),
        (lambda p: p["steps"][0].update(component="total"), "$.steps", "exactly one"),
        (lambda p: p["steps"][1].update(label=""), "$.steps[1].label", "label"),
        (lambda p: p["steps"][1].update(key="OD"), "$.steps[1].key", "key like"),
        (lambda p: p["steps"][1].update(component="tax"), "$.steps[1].component", "component"),
    ],
)
def test_invalid_definitions_name_the_path(mutate, path, message):
    plan = copy.deepcopy(PLAN)
    mutate(plan)
    with pytest.raises(premium.PlanError) as exc:
        premium.validate(plan)
    assert exc.value.path == path
    assert message in exc.value.message


def test_expression_depth_is_capped():
    expr: dict = {"num": "1"}
    for _ in range(premium.MAX_EXPR_DEPTH + 2):
        expr = {"neg": expr}
    plan = {
        "rounding": {"places": 2, "mode": "half_up"},
        "steps": [{"key": "total", "label": "T", "component": "total", "expr": expr}],
    }
    with pytest.raises(premium.PlanError, match="levels"):
        premium.validate(plan)


def test_not_a_dict():
    with pytest.raises(premium.PlanError):
        premium.validate([])
