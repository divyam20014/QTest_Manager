"""Insurance rule conditions (ADR-230): validation, deterministic evaluation, rendering.

A condition is a JSON tree:

    {"all": [node, ...]}   every child holds
    {"any": [node, ...]}   at least one child holds
    {"not": node}
    {"fact": "vehicle.age_years", "op": "lte", "value": 15}

Evaluation is three-valued. A fact that is missing, or has the wrong type, is *unknown*:
the rule's result is then `incomplete` with the facts listed, never a guess. `all` is false
as soon as one child is false, `any` true as soon as one is true; otherwise an unknown child
makes the whole node unknown. Numbers are compared as `Decimal`, so 0.1 + 0.2 style float
error cannot flip a premium or age check. Strings compare case-insensitively.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

MAX_DEPTH = 10
MAX_NODES = 200
MAX_LIST_VALUES = 200
MAX_STRING = 500
FACT_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){0,4}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

COMPARISON_OPS = ("lt", "lte", "gt", "gte")
OPS = ("eq", "ne", *COMPARISON_OPS, "in", "not_in", "between", "exists", "not_exists", "contains")
OP_SYMBOLS = {
    "eq": "=",
    "ne": "≠",
    "lt": "<",
    "lte": "≤",
    "gt": ">",
    "gte": "≥",
    "in": "is one of",
    "not_in": "is not one of",
    "between": "is between",
    "exists": "is given",
    "not_exists": "is not given",
    "contains": "contains",
}

# Rule outcomes, in the order a reader would scan them.
RESULTS = ("pass", "fail", "refer", "warn", "not_applicable", "incomplete", "no_approved_version")


class ConditionError(ValueError):
    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


# --- values ------------------------------------------------------------------------------


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float | Decimal):
        return "number"
    if isinstance(value, date):
        return "date"
    if isinstance(value, str):
        if _ISO_DATE.match(value):
            try:
                date.fromisoformat(value)
                return "date"
            except ValueError:
                pass
        return "string"
    return "other"


def _as(kind: str, value: Any) -> Any:
    """`value` converted to `kind`, or raises ValueError (a type mismatch)."""
    if kind == "bool":
        if isinstance(value, bool):
            return value
        raise ValueError
    if kind == "number":
        if isinstance(value, bool):
            raise ValueError
        try:
            return Decimal(str(value).strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError from exc
    if kind == "date":
        if isinstance(value, date):
            return value
        if isinstance(value, str) and _ISO_DATE.match(value.strip()):
            return date.fromisoformat(value.strip())
        raise ValueError
    if kind == "string":
        if isinstance(value, str):
            return value.strip().casefold()
        if isinstance(value, bool):
            raise ValueError
        if isinstance(value, int | Decimal):
            return str(value).casefold()
        raise ValueError
    raise ValueError


# --- validation --------------------------------------------------------------------------


def _check_scalar(path: str, value: Any, *, ordered: bool = False) -> str:
    kind = _kind(value)
    if kind == "other":
        raise ConditionError(path, "value must be a number, text, true/false or a date")
    if isinstance(value, float) and value != value:  # NaN
        raise ConditionError(path, "value must be a real number")
    if kind == "string" and len(value) > MAX_STRING:
        raise ConditionError(path, f"text values are limited to {MAX_STRING} characters")
    if ordered and kind not in ("number", "date"):
        raise ConditionError(path, "this comparison needs a number or a date (YYYY-MM-DD)")
    return kind


def validate(tree: Any) -> None:
    """Raises ConditionError naming the path of the first problem."""
    count = [0]

    def walk(node: Any, path: str, depth: int) -> None:
        count[0] += 1
        if count[0] > MAX_NODES:
            raise ConditionError("$", f"a condition may have at most {MAX_NODES} parts")
        if depth > MAX_DEPTH:
            raise ConditionError(path, f"conditions may be nested at most {MAX_DEPTH} deep")
        if not isinstance(node, dict):
            raise ConditionError(path, "each part must be an object")
        keys = set(node)
        if keys & {"all", "any"}:
            if len(keys) != 1:
                raise ConditionError(path, "'all' or 'any' must be the only key")
            key = next(iter(keys))
            children = node[key]
            if not isinstance(children, list) or not children:
                raise ConditionError(f"{path}.{key}", "must be a non-empty list")
            for i, child in enumerate(children):
                walk(child, f"{path}.{key}[{i}]", depth + 1)
            return
        if "not" in keys:
            if len(keys) != 1:
                raise ConditionError(path, "'not' must be the only key")
            walk(node["not"], f"{path}.not", depth + 1)
            return
        if not keys <= {"fact", "op", "value"} or not {"fact", "op"} <= keys:
            raise ConditionError(
                path, "a test needs 'fact' and 'op' (and 'value'), or use all / any / not"
            )
        fact, op = node["fact"], node["op"]
        if not isinstance(fact, str) or not FACT_NAME.match(fact):
            raise ConditionError(
                f"{path}.fact", "use a lower-case dotted name such as vehicle.age_years"
            )
        if op not in OPS:
            raise ConditionError(f"{path}.op", f"unknown operator; use one of {', '.join(OPS)}")
        has_value = "value" in node
        value = node.get("value")
        if op in ("exists", "not_exists"):
            if has_value:
                raise ConditionError(f"{path}.value", f"'{op}' takes no value")
            return
        if not has_value:
            raise ConditionError(f"{path}.value", f"'{op}' needs a value")
        vpath = f"{path}.value"
        if op in ("in", "not_in"):
            if not isinstance(value, list) or not value or len(value) > MAX_LIST_VALUES:
                raise ConditionError(vpath, f"must be a list of 1 to {MAX_LIST_VALUES} values")
            kinds = {_check_scalar(f"{vpath}[{i}]", v) for i, v in enumerate(value)}
            if len(kinds) > 1:
                raise ConditionError(vpath, "all values in the list must be of one type")
            return
        if op == "between":
            if not isinstance(value, list) or len(value) != 2:
                raise ConditionError(vpath, "must be [lowest, highest]")
            kinds = {_check_scalar(f"{vpath}[{i}]", v, ordered=True) for i, v in enumerate(value)}
            if len(kinds) > 1:
                raise ConditionError(vpath, "both ends must be of one type")
            kind = kinds.pop()
            if _as(kind, value[0]) > _as(kind, value[1]):
                raise ConditionError(vpath, "the lowest value is above the highest")
            return
        _check_scalar(vpath, value, ordered=op in COMPARISON_OPS)

    walk(tree, "$", 1)


def facts_used(tree: Any) -> list[str]:
    found: list[str] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        for key in ("all", "any"):
            for child in node.get(key) or []:
                walk(child)
        if "not" in node:
            walk(node["not"])
        if "fact" in node and node["fact"] not in found:
            found.append(node["fact"])

    walk(tree)
    return found


# --- evaluation --------------------------------------------------------------------------


@dataclass
class Evaluation:
    value: bool | None
    trace: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)


def lookup(facts: dict, name: str) -> Any:
    """A flat dotted key first ({"vehicle.age_years": 7}), then nested objects."""
    if name in facts:
        return facts[name]
    node: Any = facts
    for part in name.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _leaf(node: dict, facts: dict, out: Evaluation) -> bool | None:
    fact, op = node["fact"], node["op"]
    expected: Any = node.get("value")
    actual = lookup(facts, fact)
    given = actual is not None and actual != ""
    entry = {"fact": fact, "op": op, "value": expected, "actual": actual}

    def record(result: bool | None, note: str | None = None) -> bool | None:
        entry["result"] = result
        if note:
            entry["note"] = note
        out.trace.append(entry)
        return result

    if op == "exists":
        return record(given)
    if op == "not_exists":
        return record(not given)
    if not given:
        if fact not in out.missing:
            out.missing.append(fact)
        return record(None, "not given")

    try:
        if op == "contains":
            if isinstance(actual, list):
                kind = _kind(expected)
                return record(any(_safe_eq(kind, item, expected) for item in actual))
            return record(_as("string", expected) in _as("string", actual))
        if op in ("in", "not_in"):
            kind = _kind(expected[0])
            hit = _as(kind, actual) in {_as(kind, v) for v in expected}
            return record(hit if op == "in" else not hit)
        if op == "between":
            kind = _kind(expected[0])
            value = _as(kind, actual)
            return record(_as(kind, expected[0]) <= value <= _as(kind, expected[1]))
        kind = _kind(expected)
        left, right = _as(kind, actual), _as(kind, expected)
    except ValueError:
        if fact not in out.invalid:
            out.invalid.append(fact)
        return record(None, "wrong type")
    result = {
        "eq": left == right,
        "ne": left != right,
        "lt": left < right,
        "lte": left <= right,
        "gt": left > right,
        "gte": left >= right,
    }[op]
    return record(result)


def _safe_eq(kind: str, a: Any, b: Any) -> bool:
    try:
        return bool(_as(kind, a) == _as(kind, b))
    except ValueError:
        return False


def _eval(node: dict, facts: dict, out: Evaluation) -> bool | None:
    if "all" in node:
        results = [_eval(child, facts, out) for child in node["all"]]
        if False in results:
            return False
        return None if None in results else True
    if "any" in node:
        results = [_eval(child, facts, out) for child in node["any"]]
        if True in results:
            return True
        return None if None in results else False
    if "not" in node:
        inner = _eval(node["not"], facts, out)
        return None if inner is None else not inner
    return _leaf(node, facts, out)


def evaluate(tree: dict, facts: dict) -> Evaluation:
    """Every child is evaluated (no short-circuit), so the trace shows each test."""
    out = Evaluation(value=None)
    out.value = _eval(tree, facts, out)
    return out


@dataclass
class RuleOutcome:
    result: str
    missing: list[str]
    invalid: list[str]
    trace: dict


def evaluate_rule(
    applicability: dict | None, requirement: dict, outcome_on_fail: str, facts: dict
) -> RuleOutcome:
    applies = evaluate(applicability, facts) if applicability else None
    if applies is not None and applies.value is False:
        return RuleOutcome("not_applicable", [], [], {"applicability": applies.trace})
    required = evaluate(requirement, facts)
    missing = list(dict.fromkeys((applies.missing if applies else []) + required.missing))
    invalid = list(dict.fromkeys((applies.invalid if applies else []) + required.invalid))
    trace = {"applicability": applies.trace if applies else [], "requirement": required.trace}
    if (applies is not None and applies.value is None) or required.value is None:
        return RuleOutcome("incomplete", missing, invalid, trace)
    return RuleOutcome("pass" if required.value else outcome_on_fail, [], [], trace)


# --- rendering ---------------------------------------------------------------------------


def _show(value: Any) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_show(v) for v in value) + "]"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and _kind(value) == "string":
        return f'"{value}"'
    return str(value)


def render(tree: Any) -> str:
    """A readable one-line form: (vehicle.age_years ≤ 15 AND driver.licence_valid = yes)."""
    if not isinstance(tree, dict):
        return "?"
    if "all" in tree or "any" in tree:
        key = "all" if "all" in tree else "any"
        joiner = " AND " if key == "all" else " OR "
        inner = joiner.join(render(c) for c in tree[key])
        return f"({inner})" if len(tree[key]) > 1 else inner
    if "not" in tree:
        return f"NOT {render(tree['not'])}"
    op = str(tree.get("op"))
    symbol = OP_SYMBOLS.get(op, op)
    if op in ("exists", "not_exists"):
        return f"{tree.get('fact')} {symbol}"
    if op == "between" and isinstance(tree.get("value"), list) and len(tree["value"]) == 2:
        low, high = tree["value"]
        return f"{tree.get('fact')} {symbol} {_show(low)} and {_show(high)}"
    return f"{tree.get('fact')} {symbol} {_show(tree.get('value'))}"


# Suggested facts for motor insurance, shown in the rule editor. Not enforced: an
# organization may use its own names.
SUGGESTED_FACTS: tuple[tuple[str, str, str], ...] = (
    ("policy.type", "string", "comprehensive, third_party, standalone_od"),
    ("policy.start_date", "date", "Policy start date"),
    ("policy.term_years", "number", "Policy term in years"),
    ("vehicle.class", "string", "private_car, two_wheeler, commercial"),
    ("vehicle.age_years", "number", "Age of the vehicle in years"),
    ("vehicle.cubic_capacity", "number", "Engine capacity in cc"),
    ("vehicle.fuel_type", "string", "petrol, diesel, cng, electric"),
    ("vehicle.idv", "number", "Insured declared value"),
    ("vehicle.registration_state", "string", "State of registration"),
    ("owner.type", "string", "individual or company"),
    ("driver.age_years", "number", "Age of the owner-driver"),
    ("driver.has_valid_licence", "bool", "Owner-driver holds a valid licence"),
    ("driver.licence_years", "number", "Years since the licence was issued"),
    ("cover.pa_owner_driver", "bool", "Compulsory personal accident cover selected"),
    ("cover.other_pa_policy", "bool", "Owner-driver has another PA cover"),
    ("previous_policy.exists", "bool", "A previous policy is being renewed"),
    ("previous_policy.claims_count", "number", "Claims made in the previous policy"),
    ("previous_policy.expiry_date", "date", "Expiry of the previous policy"),
    ("ncb.percent", "number", "No claim bonus percentage"),
    ("inspection.done", "bool", "Pre-inspection completed"),
)
