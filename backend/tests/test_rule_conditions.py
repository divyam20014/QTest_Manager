"""Insurance rule conditions (ADR-230): validation, three-valued evaluation, rendering.
Pure functions, no database."""

from datetime import date

import pytest

from app.services.ai import conditions
from app.services.ai.conditions import ConditionError, evaluate, evaluate_rule, validate


def leaf(fact: str, op: str, value=None, *, has_value: bool = True) -> dict:
    node = {"fact": fact, "op": op}
    if has_value and op not in ("exists", "not_exists"):
        node["value"] = value
    return node


# --- validation --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tree", "path", "fragment"),
    [
        ([], "$", "object"),
        ({"all": []}, "$.all", "non-empty"),
        ({"all": [{"fact": "a", "op": "eq", "value": 1}], "x": 1}, "$", "only key"),
        ({"fact": "Vehicle Age", "op": "eq", "value": 1}, "$.fact", "dotted"),
        ({"fact": "a", "op": "like", "value": 1}, "$.op", "unknown operator"),
        ({"fact": "a", "op": "eq"}, "$.value", "needs a value"),
        ({"fact": "a", "op": "exists", "value": 1}, "$.value", "takes no value"),
        ({"fact": "a", "op": "lt", "value": "abc"}, "$.value", "number or a date"),
        ({"fact": "a", "op": "in", "value": []}, "$.value", "list"),
        ({"fact": "a", "op": "in", "value": [1, "x"]}, "$.value", "one type"),
        ({"fact": "a", "op": "between", "value": [5, 1]}, "$.value", "above the highest"),
        ({"fact": "a", "op": "eq", "value": {"x": 1}}, "$.value", "number, text"),
        ({"any": [{"fact": "a", "op": "eq", "value": 1}, {"nope": 1}]}, "$.any[1]", "needs"),
    ],
)
def test_invalid_trees_name_the_path_of_the_problem(tree, path, fragment) -> None:
    with pytest.raises(ConditionError) as error:
        validate(tree)
    assert error.value.path == path
    assert fragment in error.value.message


def test_depth_and_size_are_capped() -> None:
    deep: dict = leaf("a", "eq", 1)
    for _ in range(conditions.MAX_DEPTH):
        deep = {"not": deep}
    with pytest.raises(ConditionError, match="nested"):
        validate(deep)
    wide = {"all": [leaf("a", "eq", i) for i in range(conditions.MAX_NODES)]}
    with pytest.raises(ConditionError, match="at most"):
        validate(wide)


def test_a_valid_tree_passes_and_lists_its_facts() -> None:
    tree = {
        "all": [
            leaf("driver.has_valid_licence", "eq", True),
            {
                "any": [
                    leaf("vehicle.age_years", "lte", 15),
                    {"not": leaf("inspection.done", "exists")},
                ]
            },
            leaf("policy.start_date", "between", ["2026-01-01", "2026-12-31"]),
        ]
    }
    validate(tree)
    assert conditions.facts_used(tree) == [
        "driver.has_valid_licence",
        "vehicle.age_years",
        "inspection.done",
        "policy.start_date",
    ]


# --- operators ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("node", "facts", "expected"),
    [
        (leaf("a", "eq", 5), {"a": 5}, True),
        (leaf("a", "eq", 5), {"a": "5"}, True),  # numeric text is a number
        (leaf("a", "ne", 5), {"a": 6}, True),
        (leaf("a", "lt", 5), {"a": 4.99}, True),
        (leaf("a", "lte", 5), {"a": 5}, True),
        (leaf("a", "gt", 5), {"a": 5}, False),
        (leaf("a", "gte", 5), {"a": 5}, True),
        (leaf("a", "eq", "Private_Car"), {"a": " private_car "}, True),  # case and spaces
        (leaf("a", "in", ["petrol", "diesel"]), {"a": "Diesel"}, True),
        (leaf("a", "not_in", ["petrol", "diesel"]), {"a": "cng"}, True),
        (leaf("a", "between", [18, 65]), {"a": 65}, True),
        (leaf("a", "between", [18, 65]), {"a": 17}, False),
        (leaf("a", "exists"), {"a": 0}, True),
        (leaf("a", "exists"), {}, False),
        (leaf("a", "not_exists"), {"a": ""}, True),
        (leaf("a", "contains", "flood"), {"a": ["Flood", "fire"]}, True),
        (leaf("a", "contains", "zero dep"), {"a": "Add-ons: Zero Dep, RSA"}, True),
        (leaf("a", "eq", True), {"a": True}, True),
        (leaf("a", "gte", "2026-04-01"), {"a": "2026-04-01"}, True),
        (leaf("a", "lt", "2026-04-01"), {"a": date(2026, 3, 31)}, True),
    ],
)
def test_each_operator(node, facts, expected) -> None:
    validate(node)
    assert evaluate(node, facts).value is expected


def test_decimal_comparison_has_no_float_error() -> None:
    node = leaf("premium.total", "eq", 0.3)
    assert evaluate(node, {"premium.total": 0.1 + 0.2}).value is False  # 0.30000000000000004
    assert evaluate(node, {"premium.total": "0.30"}).value is True


def test_nested_facts_and_flat_dotted_keys_are_both_read() -> None:
    node = leaf("vehicle.age_years", "lte", 15)
    assert evaluate(node, {"vehicle": {"age_years": 7}}).value is True
    assert evaluate(node, {"vehicle.age_years": 20}).value is False


# --- three-valued logic ------------------------------------------------------------------


def test_a_missing_fact_is_unknown_and_listed() -> None:
    result = evaluate(leaf("driver.age_years", "gte", 18), {})
    assert result.value is None
    assert result.missing == ["driver.age_years"]
    assert result.trace[0]["note"] == "not given"


def test_a_wrong_type_is_unknown_not_false() -> None:
    result = evaluate(leaf("vehicle.age_years", "lte", 15), {"vehicle.age_years": "old"})
    assert result.value is None
    assert result.invalid == ["vehicle.age_years"]
    assert evaluate(leaf("a", "eq", True), {"a": "yes"}).value is None


@pytest.mark.parametrize(
    ("tree", "expected"),
    [
        ({"all": [leaf("known", "eq", 1), leaf("missing", "eq", 1)]}, None),
        ({"all": [leaf("known", "eq", 2), leaf("missing", "eq", 1)]}, False),
        ({"any": [leaf("known", "eq", 1), leaf("missing", "eq", 1)]}, True),
        ({"any": [leaf("known", "eq", 2), leaf("missing", "eq", 1)]}, None),
        ({"not": leaf("missing", "eq", 1)}, None),
        ({"not": leaf("known", "eq", 1)}, False),
    ],
)
def test_unknowns_follow_three_valued_logic(tree, expected) -> None:
    result = evaluate(tree, {"known": 1})
    assert result.value is expected
    assert len(result.trace) == (1 if "not" in tree else 2)  # every test is traced


# --- rules -------------------------------------------------------------------------------

# The CPA example from the brief, as a fixture (plan risk G5): an individual owner-driver
# needs compulsory personal accident cover unless they hold another PA policy, and must
# hold a valid driving licence.
CPA_APPLIES = {"all": [leaf("owner.type", "eq", "individual")]}
CPA_REQUIRES = {
    "all": [
        leaf("driver.has_valid_licence", "eq", True),
        {
            "any": [
                leaf("cover.pa_owner_driver", "eq", True),
                leaf("cover.other_pa_policy", "eq", True),
            ]
        },
    ]
}


@pytest.mark.parametrize(
    ("facts", "result", "missing"),
    [
        ({"owner.type": "company"}, "not_applicable", []),
        (
            {
                "owner.type": "individual",
                "driver.has_valid_licence": True,
                "cover.pa_owner_driver": True,
            },
            "pass",
            [],
        ),
        (
            {
                "owner.type": "individual",
                "driver.has_valid_licence": True,
                "cover.pa_owner_driver": False,
                "cover.other_pa_policy": False,
            },
            "refer",
            [],
        ),
        (
            {"owner.type": "individual", "driver.has_valid_licence": False},
            "refer",  # false already: the missing PA facts cannot change it
            [],
        ),
        (
            {"owner.type": "individual", "driver.has_valid_licence": True},
            "incomplete",
            ["cover.pa_owner_driver", "cover.other_pa_policy"],
        ),
        (
            {},
            "incomplete",
            [
                "owner.type",
                "driver.has_valid_licence",
                "cover.pa_owner_driver",
                "cover.other_pa_policy",
            ],
        ),
    ],
)
def test_rule_outcomes(facts, result, missing) -> None:
    outcome = evaluate_rule(CPA_APPLIES, CPA_REQUIRES, "refer", facts)
    assert outcome.result == result
    assert outcome.missing == missing


def test_a_rule_without_applicability_always_applies() -> None:
    assert evaluate_rule(None, leaf("a", "eq", 1), "fail", {"a": 2}).result == "fail"
    assert evaluate_rule(None, leaf("a", "eq", 1), "warn", {"a": 1}).result == "pass"


def test_rendering_is_readable() -> None:
    assert conditions.render(CPA_REQUIRES) == (
        "(driver.has_valid_licence = yes AND "
        "(cover.pa_owner_driver = yes OR cover.other_pa_policy = yes))"
    )
    assert conditions.render(leaf("a", "between", [18, 65])) == "a is between 18 and 65"
    assert conditions.render({"not": leaf("a", "exists")}) == "NOT a is given"
    assert conditions.render(leaf("v", "in", ["petrol", "cng"])) == 'v is one of ["petrol", "cng"]'
